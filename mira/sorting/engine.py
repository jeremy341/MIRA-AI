"""The sorting engine: turns a stream of detection results into one decision per physical object.

For every object (a track) it collects the class votes over the frames the object was seen in, waits until the
policy's trigger fires (enough frames, and a line crossed or a zone entered if the policy asks for it), decides the
class by weighted vote, picks the bin, and sends the command to the driver. Nothing in here needs a camera or a
robot: feed it the results of a recorded video and it tells you what it would have sorted.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from math import hypot
from typing import Any

from ..results import Detection, Result
from ..tracking import IouTracker
from .drivers import Command, Driver, DriverResult
from .policy import SortPolicy


@dataclass(frozen=True)
class Decision:
    track_id: int
    frame_index: int
    class_name: str | None
    bin: str
    confidence: float
    agreement: float
    frames_seen: int
    rejected: bool
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "track_id": self.track_id,
            "frame_index": self.frame_index,
            "class_name": self.class_name,
            "bin": self.bin,
            "confidence": round(self.confidence, 4),
            "agreement": round(self.agreement, 4),
            "frames_seen": self.frames_seen,
            "rejected": self.rejected,
            "reason": self.reason,
        }


@dataclass
class _Track:
    first_frame: int
    last_frame: int
    frames: int = 0
    votes: dict[str, float] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    center: tuple[float, float] | None = None  # fractions of the image
    previous_center: tuple[float, float] | None = None
    center_velocity: tuple[float, float] = (0.0, 0.0)  # fractions of image size per frame
    box_diagonal: float = 0.0  # normalized to image dimensions
    tracker_id: int | None = None
    crossed: bool = False
    decided: bool = False


@dataclass
class SortingStats:
    decisions: int = 0
    per_bin: dict[str, int] = field(default_factory=dict)
    per_class: dict[str, int] = field(default_factory=dict)
    rejected_reasons: dict[str, int] = field(default_factory=dict)
    commands_sent: int = 0
    commands_failed: int = 0
    dropped: int = 0
    undecided_tracks: int = 0
    frames: int = 0
    merged_tracks: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "frames": self.frames,
            "decisions": self.decisions,
            "per_bin": dict(self.per_bin),
            "per_class": dict(self.per_class),
            "rejected_reasons": dict(self.rejected_reasons),
            "commands_sent": self.commands_sent,
            "commands_failed": self.commands_failed,
            "dropped": self.dropped,
            "undecided_tracks": self.undecided_tracks,
            "merged_tracks": self.merged_tracks,
        }


EventCallback = Callable[[dict[str, Any]], None]


class SortingEngine:
    def __init__(self, policy: SortPolicy, driver: Driver | None = None, on_event: EventCallback | None = None):
        self.policy = policy
        self.driver = driver
        self.on_event = on_event
        self.stats = SortingStats()
        self.decisions: list[Decision] = []
        self._tracker = IouTracker(max_age=policy.max_age)
        self._tracks: dict[int, _Track] = {}
        self._aliases: dict[int, int] = {}
        self._queue: deque[tuple[Decision, Command]] = deque()
        self._last_command_frame: int | None = None

    # --- public ------------------------------------------------------------------------------------------------

    def process(self, result: Result, frame_index: int | None = None) -> list[Decision]:
        """Feed one frame's result. Returns the decisions made on this frame."""
        index = (
            frame_index
            if frame_index is not None
            else (result.frame_index if result.frame_index is not None else self.stats.frames)
        )
        self.stats.frames += 1
        height, width = result.image_shape
        detections = self._usable(result.detections, height * width)
        if not detections or any(d.track_id is None for d in detections):
            detections = self._tracker.update(detections)

        present_track_ids = {
            self._canonical_track_id(detection.track_id) for detection in detections if detection.track_id is not None
        }

        made: list[Decision] = []
        for detection in detections:
            track_id = detection.track_id or 0
            canonical_id = self._canonical_track_id(track_id)
            track = self._tracks.get(canonical_id)
            if track is None:
                inherited_id = self._find_fragment_identity(
                    detection,
                    index,
                    width,
                    height,
                    present_track_ids,
                )
                if inherited_id is not None:
                    canonical_id = inherited_id
                    self._aliases[track_id] = canonical_id
                    self.stats.merged_tracks += 1
                    track = self._tracks[canonical_id]
                    track.tracker_id = track_id
                    self._emit(
                        {
                            "type": "merged",
                            "track_id": track_id,
                            "merged_into": canonical_id,
                            "frame_index": index,
                        }
                    )
            if track is None:
                track = self._tracks.setdefault(canonical_id, _Track(index, index, tracker_id=track_id))
            self._observe(track, detection, width, height, index)
            if not track.decided and self._ready(track):
                decision = self._decide(canonical_id, track, index)
                track.decided = True
                made.append(decision)
                self._record(decision, index)
        self._forget_old(index)
        self._flush(index)
        self._trim_queue()
        return made

    def finish(self) -> SortingStats:
        """Call once at the end. Sends what is still queued and counts objects that never got a decision."""
        self._flush(None, force=True)
        self.stats.undecided_tracks = sum(
            1 for t in self._tracks.values() if not t.decided and t.frames >= self.policy.min_frames
        )
        if self.driver is not None:
            self.driver.close()
        return self.stats

    # --- steps -------------------------------------------------------------------------------------------------

    def _usable(self, detections: list[Detection], image_area: float) -> list[Detection]:
        floor = self.policy.min_area_fraction * image_area
        return [d for d in detections if d.area >= floor]

    def _observe(self, track: _Track, detection: Detection, width: int, height: int, index: int) -> None:
        elapsed = index - track.last_frame
        track.frames += 1
        track.votes[detection.class_name] = track.votes.get(detection.class_name, 0.0) + detection.confidence
        track.counts[detection.class_name] = track.counts.get(detection.class_name, 0) + 1
        cx, cy = detection.center
        track.previous_center = track.center
        track.center = (cx / width, cy / height)
        if track.previous_center is not None and elapsed > 0:
            measured = (
                (track.center[0] - track.previous_center[0]) / elapsed,
                (track.center[1] - track.previous_center[1]) / elapsed,
            )
            track.center_velocity = (
                0.35 * track.center_velocity[0] + 0.65 * measured[0],
                0.35 * track.center_velocity[1] + 0.65 * measured[1],
            )
        track.box_diagonal = hypot(detection.width / width, detection.height / height)
        track.tracker_id = detection.track_id
        track.last_frame = index
        if self.policy.trigger == "line" and not track.crossed and track.previous_center is not None:
            axis = 1 if self.policy.line_axis == "y" else 0
            before, now = track.previous_center[axis], track.center[axis]
            line = self.policy.line_position
            down = before < line <= now
            up = before > line >= now
            direction = self.policy.line_direction
            track.crossed = (down or up) if direction == "any" else down if direction == "positive" else up

    def _canonical_track_id(self, track_id: int | None) -> int:
        canonical = track_id or 0
        while canonical in self._aliases:
            canonical = self._aliases[canonical]
        return canonical

    def _find_fragment_identity(
        self,
        detection: Detection,
        index: int,
        width: int,
        height: int,
        present_track_ids: set[int],
    ) -> int | None:
        window = self.policy.fragment_merge_window_frames
        if window == 0:
            return None
        cx, cy = detection.center
        center = (cx / width, cy / height)
        diagonal = hypot(detection.width / width, detection.height / height)
        candidates: list[tuple[float, int, int]] = []
        for track_id, track in self._tracks.items():
            if track_id in present_track_ids or track.center is None:
                continue
            elapsed = index - track.last_frame
            if elapsed < 1 or elapsed > window:
                continue
            predicted_box = self._tracker.predicted_box(track.tracker_id or track_id)
            if predicted_box is None:
                predicted = (
                    track.center[0] + track.center_velocity[0] * elapsed,
                    track.center[1] + track.center_velocity[1] * elapsed,
                )
            else:
                predicted = (
                    ((predicted_box[0] + predicted_box[2]) / 2) / width,
                    ((predicted_box[1] + predicted_box[3]) / 2) / height,
                )
            distance = hypot(center[0] - predicted[0], center[1] - predicted[1])
            tolerance = max(0.025, max(track.box_diagonal, diagonal) * 0.75)
            if distance > tolerance or not self._motion_is_compatible(track, center, elapsed, tolerance):
                continue
            candidates.append((distance / tolerance, -track.last_frame, track_id))
        return min(candidates)[2] if candidates else None

    @staticmethod
    def _motion_is_compatible(track: _Track, center: tuple[float, float], elapsed: int, tolerance: float) -> bool:
        assert track.center is not None
        movement = (center[0] - track.center[0], center[1] - track.center[1])
        movement_speed = hypot(*movement)
        expected_speed = hypot(*track.center_velocity)
        if expected_speed < 1e-6 or movement_speed <= tolerance * 0.35:
            return True
        dot = movement[0] * track.center_velocity[0] + movement[1] * track.center_velocity[1]
        cosine = dot / (movement_speed * expected_speed)
        ratio = movement_speed / (expected_speed * elapsed)
        return cosine >= 0.35 and 0.25 <= ratio <= 3.5

    def _ready(self, track: _Track) -> bool:
        if track.frames < self.policy.min_frames:
            return False
        if self.policy.trigger == "immediate":
            return True
        if self.policy.trigger == "line":
            return track.crossed
        x1, y1, x2, y2 = self.policy.zone
        return track.center is not None and x1 <= track.center[0] <= x2 and y1 <= track.center[1] <= y2

    def _decide(self, track_id: int, track: _Track, index: int) -> Decision:
        total = sum(track.votes.values())
        winner = max(track.votes, key=lambda name: track.votes[name])
        confidence = track.votes[winner] / track.counts[winner]
        agreement = track.votes[winner] / total if total else 0.0
        bin_name = self.policy.bin_for(winner)
        reason = "ok"
        if confidence < self.policy.min_confidence:
            reason = "low confidence"
        elif agreement < self.policy.min_agreement:
            reason = "classes disagree"
        elif bin_name is None:
            reason = "no bin for class"
        rejected = reason != "ok"
        return Decision(
            track_id=track_id,
            frame_index=index,
            class_name=winner,
            bin=self.policy.reject_bin if rejected else (bin_name or self.policy.reject_bin),
            confidence=confidence,
            agreement=agreement,
            frames_seen=track.frames,
            rejected=rejected,
            reason=reason,
        )

    def _record(self, decision: Decision, index: int) -> None:
        self.decisions.append(decision)
        stats = self.stats
        stats.decisions += 1
        stats.per_bin[decision.bin] = stats.per_bin.get(decision.bin, 0) + 1
        if decision.class_name:
            stats.per_class[decision.class_name] = stats.per_class.get(decision.class_name, 0) + 1
        if decision.rejected:
            stats.rejected_reasons[decision.reason] = stats.rejected_reasons.get(decision.reason, 0) + 1
        self._emit({"type": "decision", **decision.to_dict()})
        if self.driver is None:
            return
        command = Command("sort", decision.bin, decision.class_name, decision.track_id, decision.confidence, index)
        self._queue.append((decision, command))

    def _can_send(self, index: int | None) -> bool:
        if index is None or self._last_command_frame is None:
            return True
        return index - self._last_command_frame >= self.policy.min_gap_frames

    def _flush(self, index: int | None, force: bool = False) -> None:
        while self._queue and (force or self._can_send(index)):
            _decision, command = self._queue.popleft()
            self._send(command, index)

    def _trim_queue(self) -> None:
        """Decisions that wait longer than the queue allows are dropped, oldest first, and counted."""
        while len(self._queue) > self.policy.max_queue:
            _decision, command = self._queue.popleft()
            self.stats.dropped += 1
            self._emit({"type": "dropped", "reason": "queue full", **command.to_dict()})

    def _send(self, command: Command, index: int | None) -> None:
        assert self.driver is not None
        try:
            outcome = self.driver.send(command)
        except Exception as exc:  # a driver that raises must not stop the loop
            outcome = DriverResult(False, f"{type(exc).__name__}: {exc}")
        self._last_command_frame = index if index is not None else self._last_command_frame
        self.stats.commands_sent += 1
        if not outcome.ok:
            self.stats.commands_failed += 1
        self._emit(
            {
                "type": "command",
                "ok": outcome.ok,
                "detail": outcome.detail,
                "duration_ms": round(outcome.duration_ms, 2),
                **command.to_dict(),
            }
        )

    def _forget_old(self, index: int) -> None:
        limit = self.policy.max_age + self.policy.fragment_merge_window_frames
        stale = [tid for tid, track in self._tracks.items() if index - track.last_frame > limit]
        for track_id in stale:
            track = self._tracks[track_id]
            if not track.decided and track.frames >= self.policy.min_frames:
                self.stats.undecided_tracks += 1
            del self._tracks[track_id]
        if stale:
            expired = set(stale)
            self._aliases = {
                alias: canonical
                for alias, canonical in self._aliases.items()
                if alias not in expired and canonical not in expired
            }

    def _emit(self, event: dict[str, Any]) -> None:
        if self.on_event is not None:
            self.on_event(event)
