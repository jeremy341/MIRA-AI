"""What a detection run returns: `Detection` (one box) and `Result` (all boxes of one image)."""

from __future__ import annotations

import csv
import io
import json
from collections import Counter
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from .config import CLASS_NAMES

# BGR colours for drawing, one per class (the data colours of the website and the dashboard).
CLASS_COLORS_BGR: dict[str, tuple[int, int, int]] = {
    "glass": (74, 138, 42),
    "metal": (130, 116, 100),
    "paper": (197, 92, 40),
    "plastic": (40, 165, 235),
    "trash": (60, 60, 60),
}
_FALLBACK_COLOR = (120, 120, 120)

CSV_FIELDS = ("frame_index", "class_id", "class_name", "confidence", "x1", "y1", "x2", "y2", "track_id")


@dataclass(frozen=True)
class Detection:
    """One object: its class, how sure the model is, and the box in pixels of the input image."""

    class_id: int
    class_name: str
    confidence: float
    box: tuple[float, float, float, float]  # x1, y1, x2, y2
    track_id: int | None = None

    @property
    def width(self) -> float:
        return self.box[2] - self.box[0]

    @property
    def height(self) -> float:
        return self.box[3] - self.box[1]

    @property
    def center(self) -> tuple[float, float]:
        return ((self.box[0] + self.box[2]) / 2, (self.box[1] + self.box[3]) / 2)

    @property
    def area(self) -> float:
        return max(self.width, 0.0) * max(self.height, 0.0)

    def with_track(self, track_id: int | None) -> Detection:
        return Detection(self.class_id, self.class_name, self.confidence, self.box, track_id)

    def to_dict(self) -> dict[str, Any]:
        x1, y1, x2, y2 = self.box
        return {
            "class_id": self.class_id,
            "class_name": self.class_name,
            "confidence": round(self.confidence, 4),
            "box": [round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)],
            "track_id": self.track_id,
        }


@dataclass
class Result:
    """The detections of one image or video frame, plus where they came from and how long the model took."""

    detections: list[Detection]
    image_shape: tuple[int, int]  # height, width
    latency_ms: float = 0.0
    source: str | None = None
    frame_index: int | None = None
    model: str | None = None
    #: The input image (BGR). Kept so `plot()` and `save()` work; set to None to free the memory.
    image: np.ndarray | None = field(default=None, repr=False, compare=False)

    def __len__(self) -> int:
        return len(self.detections)

    def __iter__(self) -> Iterator[Detection]:
        return iter(self.detections)

    def __getitem__(self, index: int) -> Detection:
        return self.detections[index]

    def counts(self) -> dict[str, int]:
        """Objects per class. Every class of the model appears, with 0 when none was found."""
        found = Counter(detection.class_name for detection in self.detections)
        return {name: found.get(name, 0) for name in CLASS_NAMES} | {
            k: v for k, v in found.items() if k not in CLASS_NAMES
        }

    def filter(self, min_confidence: float = 0.0, classes: Iterable[str] | None = None) -> Result:
        """A copy with only the detections at or above `min_confidence` and, if given, in `classes`."""
        wanted = set(classes) if classes is not None else None
        kept = [
            d for d in self.detections if d.confidence >= min_confidence and (wanted is None or d.class_name in wanted)
        ]
        return Result(kept, self.image_shape, self.latency_ms, self.source, self.frame_index, self.model, self.image)

    def to_dict(self) -> dict[str, Any]:
        height, width = self.image_shape
        return {
            "source": self.source,
            "frame_index": self.frame_index,
            "model": self.model,
            "image": {"width": width, "height": height},
            "latency_ms": round(self.latency_ms, 2),
            "counts": self.counts(),
            "detections": [d.to_dict() for d in self.detections],
        }

    def to_json(self, indent: int | None = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent)

    def to_csv(self, header: bool = True) -> str:
        """One row per detection. `CSV_FIELDS` lists the columns."""
        buffer = io.StringIO()
        writer = csv.writer(buffer, lineterminator="\n")
        if header:
            writer.writerow(CSV_FIELDS)
        for d in self.detections:
            x1, y1, x2, y2 = d.box
            writer.writerow(
                [
                    "" if self.frame_index is None else self.frame_index,
                    d.class_id,
                    d.class_name,
                    f"{d.confidence:.4f}",
                    f"{x1:.1f}",
                    f"{y1:.1f}",
                    f"{x2:.1f}",
                    f"{y2:.1f}",
                    "" if d.track_id is None else d.track_id,
                ]
            )
        return buffer.getvalue()

    def plot(self, image: np.ndarray | None = None, line_width: int = 2) -> np.ndarray:
        """The image with a box and a label per detection (returns a new BGR array)."""
        import cv2

        base = image if image is not None else self.image
        if base is None:
            raise ValueError("No image to draw on. Pass one to plot(image=...) or keep Result.image.")
        canvas = base.copy()
        for d in self.detections:
            x1, y1, x2, y2 = (int(round(v)) for v in d.box)
            color = CLASS_COLORS_BGR.get(d.class_name, _FALLBACK_COLOR)
            cv2.rectangle(canvas, (x1, y1), (x2, y2), color, line_width)
            tag = f"{d.class_name} {d.confidence:.0%}" + (f" #{d.track_id}" if d.track_id is not None else "")
            (tw, th), baseline = cv2.getTextSize(tag, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
            top = max(y1 - th - baseline - 2, 0)
            cv2.rectangle(canvas, (x1, top), (x1 + tw + 6, top + th + baseline + 2), color, -1)
            cv2.putText(
                canvas, tag, (x1 + 3, top + th + 1), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA
            )
        return canvas

    def save(self, path: str | Path, image: np.ndarray | None = None) -> Path:
        """Write the annotated image to `path` and return the path."""
        import cv2

        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        if not cv2.imwrite(str(target), self.plot(image)):
            raise OSError(f"Could not write {target}")
        return target


def merge_counts(results: Sequence[Result]) -> dict[str, int]:
    """Total objects per class over many results."""
    total: Counter[str] = Counter()
    for result in results:
        total.update(result.counts())
    return {name: total.get(name, 0) for name in CLASS_NAMES} | {k: v for k, v in total.items() if k not in CLASS_NAMES}
