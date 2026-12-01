"""The small interface every backend implements."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import numpy as np


@dataclass(frozen=True)
class RawDetection:
    class_id: int
    confidence: float
    box: tuple[float, float, float, float]  # x1, y1, x2, y2 in pixels of the image given to predict()


class Backend(Protocol):
    names: list[str]
    imgsz: int

    def predict(self, image_bgr: np.ndarray, conf: float, iou: float) -> list[RawDetection]: ...
