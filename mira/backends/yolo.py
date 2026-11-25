"""Ultralytics backend: runs `.pt` (and `.tflite`) models through PyTorch / the Ultralytics runtime."""

from __future__ import annotations

from pathlib import Path

import numpy as np

from ..config import CLASS_NAMES, get_tflite_imgsz
from ..exceptions import ModelError
from .base import RawDetection


class UltralyticsBackend:
    def __init__(self, path: Path, *, imgsz: int | None = None, device: str | None = None):
        try:
            from ultralytics import YOLO
        except ImportError as exc:  # pragma: no cover - depends on the install
            raise ModelError("This model needs Ultralytics. Install it with: pip install ultralytics") from exc
        try:
            self.model = YOLO(str(path), task="detect")
        except Exception as exc:
            raise ModelError(f"Could not load {path.name}: {exc}") from exc
        self.device = device
        suffix = path.suffix.lower()
        self.imgsz = int(imgsz or (get_tflite_imgsz(path) if suffix == ".tflite" else 640))
        names = getattr(self.model, "names", None)
        if isinstance(names, dict) and names:
            self.names = [str(names[key]) for key in sorted(names)]
        else:
            self.names = list(CLASS_NAMES)

    def predict(self, image_bgr: np.ndarray, conf: float, iou: float) -> list[RawDetection]:
        kwargs: dict = {"imgsz": self.imgsz, "conf": conf, "iou": iou, "verbose": False}
        if self.device:
            kwargs["device"] = self.device
        detections: list[RawDetection] = []
        for result in self.model.predict(image_bgr, **kwargs):
            boxes = getattr(result, "boxes", None)
            if boxes is None:
                continue
            for index in range(len(boxes)):
                x1, y1, x2, y2 = (float(v) for v in boxes.xyxy[index])
                detections.append(RawDetection(int(boxes.cls[index]), float(boxes.conf[index]), (x1, y1, x2, y2)))
        return detections
