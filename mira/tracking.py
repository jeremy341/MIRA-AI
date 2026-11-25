"""A small, dependency-free tracker: it gives the same object the same id from frame to frame.

Boxes are matched to existing tracks by overlap (IoU), best match first. By default the class does not matter, so an
object whose label flips between frames (plastic, then glass) stays one track and its class is decided by vote later;
pass `class_aware=True` to match only within the same class. A track
that is not seen for `max_age` frames is dropped. This is enough for a conveyor or a table where objects move
slowly between frames; it is not meant to follow fast, crossing or occluded objects.
"""

from __future__ import annotations

from dataclasses import dataclass

from .results import Detection


def iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    inter_w = max(min(a[2], b[2]) - max(a[0], b[0]), 0.0)
    inter_h = max(min(a[3], b[3]) - max(a[1], b[1]), 0.0)
    inter = inter_w * inter_h
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


@dataclass
class _Track:
    track_id: int
    class_id: int
    box: tuple[float, float, float, float]
    missed: int = 0
    hits: int = 1


class IouTracker:
    def __init__(self, iou_threshold: float = 0.3, max_age: int = 5, class_aware: bool = False):
        self.iou_threshold = iou_threshold
        self.max_age = max_age
        self.class_aware = class_aware
        self._tracks: list[_Track] = []
        self._next_id = 1

    def reset(self) -> None:
        self._tracks.clear()
        self._next_id = 1

    def update(self, detections: list[Detection]) -> list[Detection]:
        """Return the same detections with `track_id` set."""
        pairs = sorted(
            (
                (iou(track.box, detection.box), track_index, detection_index)
                for track_index, track in enumerate(self._tracks)
                for detection_index, detection in enumerate(detections)
                if not self.class_aware or track.class_id == detection.class_id
            ),
            reverse=True,
        )
        matched_tracks: set[int] = set()
        assigned: dict[int, _Track] = {}
        for overlap, track_index, detection_index in pairs:
            if overlap < self.iou_threshold:
                break
            if track_index in matched_tracks or detection_index in assigned:
                continue
            matched_tracks.add(track_index)
            track = self._tracks[track_index]
            track.box = detections[detection_index].box
            track.missed = 0
            track.hits += 1
            assigned[detection_index] = track
        for track_index, track in enumerate(self._tracks):
            if track_index not in matched_tracks:
                track.missed += 1
        self._tracks = [track for track in self._tracks if track.missed <= self.max_age]
        tracked: list[Detection] = []
        for detection_index, detection in enumerate(detections):
            track = assigned.get(detection_index)
            if track is None:
                track = _Track(self._next_id, detection.class_id, detection.box)
                self._next_id += 1
                self._tracks.append(track)
            tracked.append(detection.with_track(track.track_id))
        return tracked

    def hits(self, track_id: int) -> int:
        """How many frames this track has been seen in."""
        for track in self._tracks:
            if track.track_id == track_id:
                return track.hits
        return 0
