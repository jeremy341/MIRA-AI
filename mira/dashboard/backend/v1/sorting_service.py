"""Thread-safe live sorting lifecycle and replay helpers for the dashboard API."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections import deque
from datetime import datetime, timezone
from itertools import groupby
from typing import Any

from fastapi import HTTPException

from mira.config import CLASS_NAMES
from mira.exceptions import ConfigError
from mira.results import Detection, Result
from mira.sorting import SortingEngine, SortingStats, SortPolicy, parse_driver

from .recorder import recorder
from .state import get_db, get_events

logger = logging.getLogger(__name__)
MAX_REPLAY_DETECTIONS = 200_000
NO_FRAME_SIZE_DETAIL = "This session has no frame size, so line and zone triggers cannot be replayed"


def _iso(timestamp: float | None) -> str | None:
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat() if timestamp is not None else None


def _detection_group_key(row) -> tuple[str, int | float]:
    if row["frame_index"] is not None:
        return "frame", int(row["frame_index"])
    return "ts", float(row["ts"])


class SortingService:
    """Own the current policy and engine; frame processing stays on the camera worker thread."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.policy = SortPolicy()
        self.engine: SortingEngine | None = None
        self.started_at: str | None = None
        self.driver_name = "simulated"
        self._last_stats = SortingStats()
        self._recent_decisions: deque[dict[str, Any]] = deque(maxlen=50)
        self._camera_service: Any | None = None
        self._previous_frame_callback: Any | None = None
        self._frame_callback: Any | None = None

    @staticmethod
    def parse_policy(data: dict[str, Any]) -> SortPolicy:
        try:
            return SortPolicy.from_dict(data)
        except ConfigError:
            raise
        except (TypeError, ValueError, OverflowError) as original_error:
            problems = []
            for key, value in data.items():
                try:
                    SortPolicy.from_dict({key: value})
                except ConfigError as exc:
                    detail = str(exc).removeprefix("Invalid sorting policy: ")
                    problems.extend(problem for problem in detail.split("; ") if problem)
                except (TypeError, ValueError, OverflowError) as exc:
                    problems.append(f"{key}: {exc}")
            if not problems:
                problems.append(str(original_error))
            raise ConfigError("Invalid sorting policy: " + "; ".join(dict.fromkeys(problems))) from None

    def load_policy(self) -> SortPolicy:
        row = get_db().query_one("SELECT policy_json FROM sorting_policy WHERE id=1")
        if row is None:
            policy = SortPolicy()
        else:
            try:
                policy = self.parse_policy(json.loads(row["policy_json"]))
            except (ConfigError, TypeError, ValueError, json.JSONDecodeError) as exc:
                logger.warning("Stored sorting policy is invalid; using defaults: %s", exc)
                policy = SortPolicy()
        with self._lock:
            self.policy = policy
        return policy

    def get_policy(self) -> dict[str, Any]:
        with self._lock:
            return self.policy.to_dict()

    def save_policy(self, data: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if self.engine is not None:
                raise HTTPException(status_code=409, detail="Stop live sorting before changing the policy")
            policy = self.parse_policy(data)
            with get_db().transaction():
                get_db().execute(
                    "INSERT INTO sorting_policy (id, policy_json) VALUES (1, ?) "
                    "ON CONFLICT(id) DO UPDATE SET policy_json=excluded.policy_json",
                    (json.dumps(policy.to_dict()),),
                )
            self.policy = policy
        return policy.to_dict()

    def start(self, requested_driver: str | None = None) -> dict[str, Any]:
        with self._lock:
            if self.engine is not None:
                raise HTTPException(status_code=409, detail="Live sorting is already running")
            driver_spec = os.environ.get("MIRA_SORT_DRIVER") or requested_driver or "simulated"
            try:
                driver = parse_driver(driver_spec)
            except Exception as exc:
                raise HTTPException(status_code=422, detail=f"Invalid sorting driver: {exc}") from None
            self.driver_name = driver.name
            self.started_at = datetime.now(timezone.utc).isoformat()
            self._recent_decisions.clear()
            self._last_stats = SortingStats()
            self.engine = SortingEngine(self.policy, driver=driver, on_event=self._on_engine_event)
            state = self._status_locked()
        get_events().publish("sorting_state", {"running": True, "driver": self.driver_name})
        return state

    def stop(self) -> dict[str, Any]:
        with self._lock:
            engine = self.engine
            if engine is None:
                raise HTTPException(status_code=409, detail="Live sorting is not running")
            self.engine = None
            self.started_at = None

        stats = engine.finish()
        with self._lock:
            self._last_stats = stats
            state = self._status_locked()
        get_events().publish("sorting_state", {"running": False, "driver": self.driver_name})
        return state

    def status(self) -> dict[str, Any]:
        with self._lock:
            return self._status_locked()

    def _status_locked(self) -> dict[str, Any]:
        running = self.engine is not None
        stats = self.engine.stats if self.engine is not None else self._last_stats
        return {
            "running": running,
            "driver": self.driver_name,
            "started_at": self.started_at,
            "policy": self.policy.to_dict(),
            "stats": stats.to_dict(),
            "recent_decisions": list(self._recent_decisions),
            "bins": dict(stats.per_bin),
        }

    def attach_camera_service(self, camera_service: Any) -> None:
        with self._lock:
            if camera_service is self._camera_service:
                return
            self._detach_camera_service_locked()
            if not hasattr(camera_service, "on_processed_frame"):
                return
            self._camera_service = camera_service
            self._previous_frame_callback = camera_service.on_processed_frame

            def frame_callback(frame, detections, frame_index) -> None:
                previous = self._previous_frame_callback
                if previous is not None:
                    try:
                        previous(frame, detections, frame_index)
                    except Exception:
                        logger.exception("The previous processed-frame callback failed")
                self.process_frame(frame, detections, frame_index)

            self._frame_callback = frame_callback
            camera_service.on_processed_frame = frame_callback

    def _detach_camera_service_locked(self) -> None:
        camera_service = self._camera_service
        if camera_service is not None and getattr(camera_service, "on_processed_frame", None) is self._frame_callback:
            camera_service.on_processed_frame = self._previous_frame_callback
        self._camera_service = None
        self._previous_frame_callback = None
        self._frame_callback = None

    def process_frame(self, frame: Any, detections: list[Any], frame_index: int) -> None:
        """Convert one dashboard frame and feed it to the active engine, if any."""
        with self._lock:
            engine = self.engine
            if engine is None:
                return
            height, width = frame.shape[:2]
            converted = []
            for detection in detections:
                class_name = getattr(detection.class_name, "value", detection.class_name)
                try:
                    class_id = CLASS_NAMES.index(class_name)
                except ValueError:
                    class_id = -1
                x1, y1, x2, y2 = detection.bbox
                converted.append(
                    Detection(
                        class_id=class_id,
                        class_name=str(class_name),
                        confidence=float(detection.confidence),
                        box=(float(x1), float(y1), float(x2), float(y2)),
                        track_id=int(detection.track_id) if detection.track_id is not None else None,
                    )
                )
            engine.process(Result(converted, (height, width), source="camera", frame_index=frame_index))

    def _on_engine_event(self, event: dict[str, Any]) -> None:
        event_type = event.get("type")
        data = {key: value for key, value in event.items() if key != "type"}
        if event_type == "decision":
            ts = time.time()
            decision = {**data, "ts": _iso(ts)}
            session_id = recorder.active_session_id
            try:
                get_db().execute(
                    "INSERT INTO sort_decisions (ts, session_id, track_id, class_name, bin, confidence, agreement,"
                    " frames_seen, rejected, reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        ts,
                        session_id,
                        data["track_id"],
                        data["class_name"],
                        data["bin"],
                        data["confidence"],
                        data["agreement"],
                        data["frames_seen"],
                        int(data["rejected"]),
                        data["reason"],
                    ),
                )
            except Exception:
                logger.exception("Could not persist a sorting decision")
            with self._lock:
                self._recent_decisions.append(decision)
            get_events().publish("sorting_decision", decision)
        elif event_type == "command":
            get_events().publish("sorting_command", data)

    def list_decisions(self, limit: int, offset: int) -> dict[str, Any]:
        total_row = get_db().query_one("SELECT COUNT(*) AS total FROM sort_decisions")
        rows = get_db().query(
            "SELECT id, ts, session_id, track_id, class_name, bin, confidence, agreement, frames_seen, rejected, reason "
            "FROM sort_decisions ORDER BY id DESC LIMIT ? OFFSET ?",
            (limit, offset),
        )
        return {"decisions": [self._serialize_stored_decision(row) for row in rows], "total": int(total_row["total"])}

    @staticmethod
    def _serialize_stored_decision(row) -> dict[str, Any]:
        return {
            "id": int(row["id"]),
            "ts": _iso(row["ts"]),
            "session_id": row["session_id"],
            "track_id": int(row["track_id"]),
            "class_name": row["class_name"],
            "bin": row["bin"],
            "confidence": round(float(row["confidence"]), 4),
            "agreement": round(float(row["agreement"]), 4),
            "frames_seen": int(row["frames_seen"]),
            "rejected": bool(row["rejected"]),
            "reason": row["reason"],
        }

    def replay(
        self, session_id: str, policy: SortPolicy, max_detections: int = MAX_REPLAY_DETECTIONS
    ) -> dict[str, Any]:
        session = get_db().query_one("SELECT config_json FROM sessions WHERE id=?", (session_id,))
        if session is None:
            raise HTTPException(status_code=404, detail="Session not found")
        try:
            config = json.loads(session["config_json"] or "{}")
        except (TypeError, json.JSONDecodeError):
            config = {}
        if not isinstance(config, dict):
            config = {}
        width, height = config.get("frame_width"), config.get("frame_height")
        if type(width) is not int or type(height) is not int or width <= 0 or height <= 0:
            raise HTTPException(status_code=422, detail=NO_FRAME_SIZE_DETAIL)

        rows = get_db().query(
            "SELECT frame_index, ts, class_name, confidence, x1, y1, x2, y2, track_id FROM detections "
            "WHERE session_id=? ORDER BY CASE WHEN frame_index IS NULL THEN 1 ELSE 0 END, frame_index, ts, id LIMIT ?",
            (session_id, max_detections + 1),
        )
        if len(rows) > max_detections:
            raise HTTPException(status_code=413, detail=f"This session has more than {max_detections} detections")

        engine = SortingEngine(policy)
        for fallback_index, (key, grouped_rows) in enumerate(groupby(rows, key=_detection_group_key)):
            frame_index = int(key[1]) if key[0] == "frame" else fallback_index
            converted = []
            for row in grouped_rows:
                class_name = str(row["class_name"])
                try:
                    class_id = CLASS_NAMES.index(class_name)
                except ValueError:
                    class_id = -1
                box = tuple(float(row[name] or 0) for name in ("x1", "y1", "x2", "y2"))
                converted.append(
                    Detection(
                        class_id=class_id,
                        class_name=class_name,
                        confidence=float(row["confidence"] or 0),
                        box=box,
                        track_id=int(row["track_id"]) if row["track_id"] is not None else None,
                    )
                )
            engine.process(Result(converted, (height, width), source=session_id, frame_index=frame_index))

        stats = engine.finish().to_dict()
        return {
            "session_id": session_id,
            "frames": stats["frames"],
            "decisions": [decision.to_dict() for decision in engine.decisions],
            "stats": stats,
            "policy": policy.to_dict(),
        }

    async def on_startup(self) -> None:
        self.load_policy()
        with self._lock:
            running = self.engine is not None
        if running:
            self.stop()
        with self._lock:
            self.started_at = None
            self.driver_name = "simulated"
            self._last_stats = SortingStats()
            self._recent_decisions.clear()
        try:
            from mira.dashboard.backend.main import camera_service
        except ImportError:
            return
        self.attach_camera_service(camera_service)

    async def on_shutdown(self) -> None:
        with self._lock:
            running = self.engine is not None
        if running:
            self.stop()
        with self._lock:
            self._detach_camera_service_locked()


sorting_service = SortingService()
