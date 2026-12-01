"""Map YOLO results into the dashboard's typed detection records."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from mira.dashboard.backend.models import Detection, WasteClass
from mira.detection_common import iter_yolo_detections


class ResultProcessor:
    def __init__(self, class_id_to_name: Callable[[int], str]):
        self._class_id_to_name = class_id_to_name

    def process(
        self,
        results: Any,
        conf_threshold: float = 0.5,
        reject_threshold: float | None = None,
    ) -> list[Detection]:
        detections = []
        effective_threshold = max(conf_threshold, reject_threshold or conf_threshold)

        for detection in iter_yolo_detections(results):
            if detection.confidence < effective_threshold:
                continue
            try:
                waste_class = WasteClass(self._class_id_to_name(detection.class_id))
            except ValueError:
                continue

            detections.append(
                Detection(
                    class_name=waste_class,
                    confidence=detection.confidence,
                    bbox=list(map(int, detection.bbox)),
                    track_id=detection.track_id,
                )
            )

        return detections
