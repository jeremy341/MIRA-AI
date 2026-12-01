"""Dashboard sorting API tests."""

from __future__ import annotations

import json
import threading
import time
from types import SimpleNamespace

import numpy as np
from fastapi.testclient import TestClient

from mira.dashboard.backend import main
from mira.dashboard.backend.main import app
from mira.dashboard.backend.models import Detection as DashboardDetection, WasteClass
from mira.dashboard.backend.v1.events import EVENT_TYPES
from mira.dashboard.backend.v1.state import get_db, get_events
from mira.dashboard.backend.v1.storage import Database
from mira.dashboard.backend.engine.streaming_worker import StreamingWorker
from mira.sorting import SortPolicy


def _insert_session(session_id: str, config: dict | None = None) -> None:
    get_db().execute(
        "INSERT INTO sessions (id, name, source, status, started_at_ts, config_json) VALUES (?, ?, 'video', ?, ?, ?)",
        (session_id, session_id, "completed", time.time(), json.dumps(config or {})),
    )


def _insert_detection(
    session_id: str,
    *,
    ts: float,
    frame_index: int | None,
    track_id: int,
    class_name: str = "glass",
    confidence: float = 0.8,
    box: tuple[int, int, int, int] = (10, 10, 50, 50),
) -> None:
    get_db().execute(
        "INSERT INTO detections (session_id, ts, frame_index, class_name, confidence, x1, y1, x2, y2, track_id) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (session_id, ts, frame_index, class_name, confidence, *box, track_id),
    )


def test_policy_routes_validate_persist_and_refuse_changes_while_sorting(monkeypatch):
    monkeypatch.delenv("MIRA_SORT_DRIVER", raising=False)
    with TestClient(app) as client:
        default = client.get("/api/v1/sorting/policy/default")
        assert default.status_code == 200
        assert default.json() == SortPolicy().to_dict()
        assert client.get("/api/v1/sorting/policy").json() == default.json()

        saved = client.put("/api/v1/sorting/policy", json={"min_frames": 1, "min_confidence": 0.7})
        assert saved.status_code == 200
        assert saved.json()["min_frames"] == 1
        assert saved.json()["min_confidence"] == 0.7
        assert saved.json()["bins"] == default.json()["bins"]
        assert client.get("/api/v1/sorting/policy").json() == saved.json()

        invalid = client.put(
            "/api/v1/sorting/policy",
            json={"min_confidence": 1.5, "min_frames": 0, "trigger": "unknown", "line_axis": "z"},
        )
        assert invalid.status_code == 422
        detail = invalid.json()["detail"]
        for problem in ("min_confidence", "min_frames", "trigger", "line_axis"):
            assert problem in detail
        malformed = client.put(
            "/api/v1/sorting/policy",
            json={"min_confidence": "high", "min_frames": "many", "zone": [0.2, 0.3]},
        )
        assert malformed.status_code == 422
        for problem in ("min_confidence", "min_frames", "zone"):
            assert problem in malformed.json()["detail"]

        assert client.post("/api/v1/sorting/start").status_code == 409
        monkeypatch.setattr(main.camera_service, "is_streaming", True)
        started = client.post("/api/v1/sorting/start", json={"driver": "simulated"})
        assert started.status_code == 200
        assert started.json()["running"] is True
        assert started.json()["driver"] == "simulated"
        assert client.post("/api/v1/sorting/start").status_code == 409
        assert client.put("/api/v1/sorting/policy", json={"min_frames": 2}).status_code == 409
        assert client.put("/api/v1/sorting/policy", json={"trigger": "invalid"}).status_code == 409

        stopped = client.post("/api/v1/sorting/stop")
        assert stopped.status_code == 200
        assert stopped.json()["running"] is False
        assert stopped.json()["stats"]["frames"] == 0
        assert client.post("/api/v1/sorting/stop").status_code == 409
        assert client.post("/api/v1/sorting/start", json={"driver": "http:http://localhost"}).status_code == 422


def test_start_uses_server_driver_environment_and_status_shape(monkeypatch):
    monkeypatch.setenv("MIRA_SORT_DRIVER", "http:http://localhost:1")
    with TestClient(app) as client:
        monkeypatch.setattr(main.camera_service, "is_streaming", True)
        started = client.post("/api/v1/sorting/start")
        assert started.status_code == 200
        assert started.json()["driver"] == "http"

        status = client.get("/api/v1/sorting/status")
        assert status.status_code == 200
        payload = status.json()
        assert set(payload) == {"running", "driver", "started_at", "policy", "stats", "recent_decisions", "bins"}
        assert payload["running"] is True
        assert payload["recent_decisions"] == []
        assert payload["bins"] == {}
        assert client.post("/api/v1/sorting/stop").status_code == 200


def test_replay_decisions_match_hand_computed_weighted_vote_and_status_codes():
    with TestClient(app) as client:
        _insert_session("replay", {"frame_width": 100, "frame_height": 100})
        _insert_detection("replay", ts=10.0, frame_index=0, track_id=7, confidence=0.8)
        _insert_detection("replay", ts=10.1, frame_index=1, track_id=7, confidence=0.6)

        response = client.post(
            "/api/v1/sorting/replay",
            json={"session_id": "replay", "policy": {"min_frames": 2, "min_area_fraction": 0}},
        )
        assert response.status_code == 200
        payload = response.json()
        assert payload["session_id"] == "replay"
        assert payload["frames"] == 2
        assert payload["stats"]["decisions"] == 1
        assert payload["decisions"] == [
            {
                "track_id": 7,
                "frame_index": 1,
                "class_name": "glass",
                "bin": "bin_1",
                "confidence": 0.7,
                "agreement": 1.0,
                "frames_seen": 2,
                "rejected": False,
                "reason": "ok",
            }
        ]
        assert payload["stats"]["per_bin"] == {"bin_1": 1}
        assert payload["policy"]["min_frames"] == 2
        assert client.post("/api/v1/sorting/replay", json={"session_id": "missing"}).status_code == 404
        assert client.post("/api/v1/sorting/replay", json={}).status_code == 422


def test_replay_groups_by_timestamp_checks_frame_size_and_enforces_detection_limit(monkeypatch):
    with TestClient(app) as client:
        _insert_session("timestamp-replay", {"frame_width": 100, "frame_height": 100})
        _insert_detection("timestamp-replay", ts=12.0, frame_index=None, track_id=4)
        _insert_detection("timestamp-replay", ts=12.0, frame_index=None, track_id=4)
        replayed = client.post(
            "/api/v1/sorting/replay",
            json={"session_id": "timestamp-replay", "policy": {"min_frames": 1, "min_area_fraction": 0}},
        )
        assert replayed.status_code == 200
        assert replayed.json()["frames"] == 1
        assert replayed.json()["stats"]["decisions"] == 1

        _insert_session("no-frame-size")
        no_size = client.post("/api/v1/sorting/replay", json={"session_id": "no-frame-size"})
        assert no_size.status_code == 422
        assert (
            no_size.json()["detail"] == "This session has no frame size, so line and zone triggers cannot be replayed"
        )

        _insert_session("too-many", {"frame_width": 100, "frame_height": 100})
        for index in range(4):
            _insert_detection("too-many", ts=float(index), frame_index=index, track_id=index)
        monkeypatch.setattr("mira.dashboard.backend.v1.routers.sorting.MAX_REPLAY_DETECTIONS", 3)
        too_many = client.post("/api/v1/sorting/replay", json={"session_id": "too-many"})
        assert too_many.status_code == 413


def test_decisions_pagination_and_live_processing_persistence_and_events(monkeypatch):
    published: list[tuple[str, dict]] = []
    monkeypatch.setattr(get_events(), "publish", lambda event_type, data: published.append((event_type, data)))
    db_path = get_db().path

    with TestClient(app) as client:
        assert client.get("/api/v1/sorting/decisions").json() == {"decisions": [], "total": 0}
        assert client.get("/api/v1/sorting/decisions?limit=0").status_code == 422
        saved = client.put("/api/v1/sorting/policy", json={"min_frames": 1, "min_area_fraction": 0})
        assert saved.status_code == 200

        created = client.post("/api/v1/sessions", json={"source": "camera", "name": "Sorting live"})
        assert created.status_code == 201
        monkeypatch.setattr(main.camera_service, "is_streaming", True)
        assert client.post("/api/v1/sorting/start").status_code == 200

        detection = DashboardDetection(
            class_name=WasteClass.GLASS,
            confidence=0.9,
            bbox=[10, 20, 40, 60],
            track_id=99,
        )
        frame = np.zeros((100, 120, 3), dtype=np.uint8)
        callback = main.camera_service.on_processed_frame
        worker = threading.Thread(target=callback, args=(frame, [detection], 0))
        worker.start()
        worker.join(timeout=2)
        assert not worker.is_alive()
        assert client.get("/api/v1/sorting/status").json()["stats"]["decisions"] == 1
        assert client.post("/api/v1/sorting/stop").status_code == 200
        assert client.post(f"/api/v1/sessions/{created.json()['id']}/stop").status_code == 200

        page = client.get("/api/v1/sorting/decisions?limit=1&offset=0")
        assert page.status_code == 200
        assert page.json()["total"] == 1
        decision = page.json()["decisions"][0]
        assert decision["session_id"] == created.json()["id"]
        assert decision["track_id"] == 99
        assert decision["class_name"] == "glass"
        assert decision["bin"] == "bin_1"
        assert set(kind for kind, _ in published) >= {"sorting_decision", "sorting_command", "sorting_state"}
        assert {"sorting_decision", "sorting_command", "sorting_state"} <= set(EVENT_TYPES)
        decision_event = next(data for kind, data in published if kind == "sorting_decision")
        assert decision_event["track_id"] == 99 and decision_event["ts"]
        assert client.get("/api/v1/sorting/status").json()["bins"] == {"bin_1": 1}
        command_event = next(data for kind, data in published if kind == "sorting_command")
        assert command_event["ok"] is True

    restarted = Database(db_path)
    try:
        policy = restarted.query_one("SELECT policy_json FROM sorting_policy WHERE id=1")
        assert json.loads(policy["policy_json"])["min_frames"] == 1
        decision = restarted.query_one("SELECT session_id, track_id, class_name, bin FROM sort_decisions")
        assert decision["session_id"] is not None
        assert decision["track_id"] == 99
        assert decision["class_name"] == "glass"
        assert decision["bin"] == "bin_1"

        config = json.loads(
            restarted.query_one("SELECT config_json FROM sessions WHERE id=?", (decision["session_id"],))["config_json"]
        )
        assert config["frame_width"] == 120 and config["frame_height"] == 100
    finally:
        restarted.close()


def test_live_engine_tracks_frames_without_dashboard_track_ids(monkeypatch):
    monkeypatch.delenv("MIRA_SORT_DRIVER", raising=False)
    with TestClient(app) as client:
        monkeypatch.setattr(main.camera_service, "is_streaming", True)
        policy = client.put("/api/v1/sorting/policy", json={"min_frames": 2, "min_area_fraction": 0.1})
        assert policy.status_code == 200
        assert client.post("/api/v1/sorting/start").status_code == 200

        detection = DashboardDetection(class_name=WasteClass.PLASTIC, confidence=0.8, bbox=[10, 10, 50, 50])
        frame = np.zeros((100, 100, 3), dtype=np.uint8)
        callback = main.camera_service.on_processed_frame
        callback(frame, [detection], 0)
        callback(frame, [detection], 1)

        recent = client.get("/api/v1/sorting/status").json()["recent_decisions"]
        assert len(recent) == 1
        assert recent[0]["track_id"] is not None
        assert recent[0]["class_name"] == "plastic"
        assert recent[0]["frame_index"] == 1
        assert client.post("/api/v1/sorting/stop").status_code == 200


def test_streaming_worker_feeds_each_processed_frame_to_live_sorting(monkeypatch):
    class FakeCamera:
        def read(self):
            return True, np.zeros((60, 80, 3), dtype=np.uint8)

        def release(self):
            return None

    class FakeModel:
        def predict(self, *_args, **_kwargs):
            return []

    with TestClient(app) as client:
        camera_service = main.camera_service
        monkeypatch.setattr(camera_service, "camera", FakeCamera())
        monkeypatch.setattr(camera_service, "model", FakeModel())
        monkeypatch.setattr(
            camera_service,
            "model_config",
            SimpleNamespace(
                conf_threshold=0.5,
                reject_threshold=0.5,
                iou_threshold=0.45,
                enable_tracking=False,
                target_latency_ms=500,
            ),
        )
        monkeypatch.setattr(camera_service, "is_streaming", True)
        assert client.post("/api/v1/sorting/start").status_code == 200

        original_callback = camera_service.on_processed_frame
        seen_indices = []

        def stop_after_two_frames(frame, detections, frame_index):
            original_callback(frame, detections, frame_index)
            seen_indices.append(frame_index)
            if len(seen_indices) == 2:
                camera_service.is_streaming = False

        camera_service.on_processed_frame = stop_after_two_frames
        worker = threading.Thread(target=StreamingWorker(camera_service).run)
        worker.start()
        worker.join(timeout=2)
        camera_service.on_processed_frame = original_callback

        assert not worker.is_alive()
        assert seen_indices == [0, 1]
        assert client.get("/api/v1/sorting/status").json()["stats"]["frames"] == 2
        assert client.post("/api/v1/sorting/stop").status_code == 200


def test_batch_frame_size_helper_preserves_config_and_first_size():
    from mira.dashboard.backend.v1.batch_runner import _record_frame_size

    with TestClient(app):
        _insert_session("batch-size", {"confidence": 0.3})
        _record_frame_size("batch-size", np.zeros((48, 64, 3), dtype=np.uint8))
        _record_frame_size("batch-size", np.zeros((32, 32, 3), dtype=np.uint8))
        config = json.loads(get_db().query_one("SELECT config_json FROM sessions WHERE id='batch-size'")["config_json"])
        assert config == {"confidence": 0.3, "frame_width": 64, "frame_height": 48}
