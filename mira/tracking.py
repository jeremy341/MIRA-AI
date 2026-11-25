"""A small, dependency-free tracker with motion prediction and confidence-aware matching."""

from __future__ import annotations

from dataclasses import dataclass
from math import hypot

from .results import Detection


Box = tuple[float, float, float, float]
_HIGH_CONFIDENCE = 0.5
_MAX_CENTER_DISTANCE = 1.0


def iou(a: Box, b: Box) -> float:
    inter_w = max(min(a[2], b[2]) - max(a[0], b[0]), 0.0)
    inter_h = max(min(a[3], b[3]) - max(a[1], b[1]), 0.0)
    inter = inter_w * inter_h
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def _center(box: Box) -> tuple[float, float]:
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def _diagonal(box: Box) -> float:
    return hypot(max(box[2] - box[0], 0.0), max(box[3] - box[1], 0.0))


@dataclass
class _Track:
    track_id: int
    class_id: int
    box: Box
    missed: int = 0
    hits: int = 1
    velocity: Box = (0.0, 0.0, 0.0, 0.0)
    confirmed: bool = False

    def project(self, steps: int) -> Box:
        return tuple(edge + speed * steps for edge, speed in zip(self.box, self.velocity, strict=True))  # type: ignore[return-value]


class IouTracker:
    """Assign stable ids using predicted IoU and center distance.

    High-confidence detections are matched first. Remaining tracks are then offered to lower-confidence detections,
    which can keep a track alive but do not take matches away from the high-confidence pass. All detections receive
    an id; `confirmed()` distinguishes tracks that have reached `min_hits` observations.
    """

    def __init__(
        self,
        iou_threshold: float = 0.3,
        max_age: int = 5,
        class_aware: bool = False,
        *,
        min_hits: int = 3,
        high_confidence: float = _HIGH_CONFIDENCE,
        max_center_distance: float = _MAX_CENTER_DISTANCE,
    ):
        if not 0.0 <= iou_threshold <= 1.0:
            raise ValueError("iou_threshold must be between 0 and 1")
        if max_age < 0 or min_hits < 1:
            raise ValueError("max_age must be non-negative and min_hits must be positive")
        if not 0.0 <= high_confidence <= 1.0:
            raise ValueError("high_confidence must be between 0 and 1")
        if max_center_distance <= 0:
            raise ValueError("max_center_distance must be positive")
        self.iou_threshold = iou_threshold
        self.max_age = max_age
        self.class_aware = class_aware
        self.min_hits = min_hits
        self.high_confidence = high_confidence
        self.max_center_distance = max_center_distance
        self._tracks: list[_Track] = []
        self._next_id = 1

    def reset(self) -> None:
        """Clear tracks without reusing ids already returned by this tracker."""
        self._tracks.clear()

    def update(self, detections: list[Detection]) -> list[Detection]:
        """Return the same detections with `track_id` set."""
        assigned: dict[int, _Track] = {}
        matched_tracks: set[int] = set()
        unmatched_detections = set(range(len(detections)))

        for high_pass in (True, False):
            detection_indices = [
                index
                for index, detection in enumerate(detections)
                if index in unmatched_detections and (detection.confidence >= self.high_confidence) == high_pass
            ]
            available_tracks = [index for index in range(len(self._tracks)) if index not in matched_tracks]
            for track_index, detection_index in self._match(available_tracks, detection_indices, detections):
                matched_tracks.add(track_index)
                unmatched_detections.remove(detection_index)
                track = self._tracks[track_index]
                self._update_track(track, detections[detection_index])
                assigned[detection_index] = track

        for track_index, track in enumerate(self._tracks):
            if track_index not in matched_tracks:
                track.missed += 1
        self._tracks = [track for track in self._tracks if track.missed <= self.max_age]

        for detection_index in sorted(unmatched_detections):
            detection = detections[detection_index]
            track = _Track(
                self._next_id,
                detection.class_id,
                detection.box,
                confirmed=self.min_hits <= 1,
            )
            self._next_id += 1
            self._tracks.append(track)
            assigned[detection_index] = track

        return [detection.with_track(assigned[index].track_id) for index, detection in enumerate(detections)]

    def hits(self, track_id: int) -> int:
        """How many frames this active track has been seen in."""
        for track in self._tracks:
            if track.track_id == track_id:
                return track.hits
        return 0

    def confirmed(self, track_id: int) -> bool:
        """Whether this active track has reached the configured hit count."""
        for track in self._tracks:
            if track.track_id == track_id:
                return track.confirmed
        return False

    def predicted_box(self, track_id: int) -> Box | None:
        """The box predicted at the most recently processed frame, or None for an inactive id."""
        for track in self._tracks:
            if track.track_id == track_id:
                return track.project(track.missed)
        return None

    def _match(
        self,
        track_indices: list[int],
        detection_indices: list[int],
        detections: list[Detection],
    ) -> list[tuple[int, int]]:
        candidates: list[tuple[float, float, int, int]] = []
        for track_index in track_indices:
            track = self._tracks[track_index]
            predicted = track.project(track.missed + 1)
            for detection_index in detection_indices:
                detection = detections[detection_index]
                if self.class_aware and track.class_id != detection.class_id:
                    continue
                overlap = iou(predicted, detection.box)
                distance = self._normalized_center_distance(predicted, detection.box)
                if overlap < self.iou_threshold and distance > self.max_center_distance:
                    continue
                affinity = max(0.0, 1.0 - distance / self.max_center_distance)
                score = overlap + 0.5 * affinity
                candidates.append((-score, distance, track.track_id, detection_index))

        candidates.sort()
        used_tracks: set[int] = set()
        used_detections: set[int] = set()
        matches: list[tuple[int, int]] = []
        by_id = {track.track_id: index for index, track in enumerate(self._tracks)}
        for _score, _distance, track_id, detection_index in candidates:
            track_index = by_id[track_id]
            if track_index in used_tracks or detection_index in used_detections:
                continue
            used_tracks.add(track_index)
            used_detections.add(detection_index)
            matches.append((track_index, detection_index))
        return matches

    def _normalized_center_distance(self, a: Box, b: Box) -> float:
        ax, ay = _center(a)
        bx, by = _center(b)
        scale = max((_diagonal(a) + _diagonal(b)) / 2, 1.0)
        return hypot(ax - bx, ay - by) / scale

    def _update_track(self, track: _Track, detection: Detection) -> None:
        elapsed = track.missed + 1
        measured = tuple((new - old) / elapsed for old, new in zip(track.box, detection.box, strict=True))
        if track.hits == 1:
            track.velocity = measured  # type: ignore[assignment]
        else:
            track.velocity = tuple(old * 0.35 + new * 0.65 for old, new in zip(track.velocity, measured, strict=True))  # type: ignore[assignment]
        track.box = detection.box
        track.missed = 0
        track.hits += 1
        track.confirmed = track.hits >= self.min_hits
