"""Shared detector input and output for live, still, batch and evaluation workflows."""

from __future__ import annotations

import math
import struct
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, BinaryIO

import numpy as np
from PIL import Image, ImageOps, JpegImagePlugin, PngImagePlugin

from .config import BYTE_TRACK_CONFIG_PATH

MAX_STILL_PIXELS = 16_000_000
PREVIEW_SIZE = (1280, 1280)


def decode_still_image(stream: BinaryIO, *, thumbnail: tuple[int, int] | None = None) -> tuple[Image.Image, np.ndarray]:
    """Decode only JPEG/PNG; normalize orientation and return RGB preview and contiguous BGR input."""
    try:
        header = stream.read(8)
        stream.seek(0)
        # Use the format-specific Pillow decoder. Ultralytics globally wraps Image.open
        # and may try to download optional HEIF support on malformed JPEG/PNG input.
        if header.startswith(b"\xff\xd8\xff"):
            decoder = JpegImagePlugin.JpegImageFile
        elif header == b"\x89PNG\r\n\x1a\n":
            decoder = PngImagePlugin.PngImageFile
        else:
            raise OSError("Unexpected still-image format.")
        with decoder(stream) as source:
            if source.width <= 0 or source.height <= 0 or source.width * source.height > MAX_STILL_PIXELS:
                raise Image.DecompressionBombError("Still-image bounds exceeded")
            image = ImageOps.exif_transpose(source).convert("RGB")
    except Image.DecompressionBombError as exc:
        raise ValueError("Choose an image no larger than 16 megapixels.") from exc
    except (OSError, SyntaxError, IndexError, struct.error) as exc:
        raise ValueError("Choose a valid JPEG or PNG image.") from exc

    if thumbnail is not None:
        image.thumbnail(thumbnail)
    return image, np.asarray(image)[:, :, ::-1].copy()


@dataclass(frozen=True)
class Detection:
    class_id: int
    class_name: str
    confidence: float
    bbox: tuple[float, float, float, float]
    track_id: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "class_id": self.class_id,
            "class_name": self.class_name,
            "confidence": self.confidence,
            "bbox": list(self.bbox),
        }


def class_id_to_name(class_id: int, names: Mapping[int, str] | Sequence[str] | None = None) -> str:
    if isinstance(names, Mapping):
        return names.get(class_id, f"class_{class_id}")
    if names is not None and 0 <= class_id < len(names):
        return names[class_id]
    return f"class_{class_id}"


def run_yolo(
    model: Any,
    source: Any,
    *,
    imgsz: int,
    conf: float,
    iou: float,
    tracking: bool = False,
    device: str | None = None,
) -> Any:
    """Use Ultralytics for resize, inference and NMS. Only live callers opt in to persistent tracking."""
    options: dict[str, Any] = {"imgsz": imgsz, "conf": conf, "iou": iou, "verbose": False}
    if device is not None:
        options["device"] = device
    if tracking:
        return model.track(source, persist=True, tracker=str(BYTE_TRACK_CONFIG_PATH), **options)
    return model.predict(source, **options)


def _box_rows(boxes: Any) -> Iterator[tuple[Any, Any, Any, Any]]:
    # Ultralytics Boxes are iterable, but also expose vectorized fields. Test and adapter
    # doubles may only expose one of these shapes.
    try:
        rows = iter(boxes)
    except TypeError:
        ids = getattr(boxes, "id", None)
        for index in range(len(boxes)):
            yield boxes.conf[index], boxes.cls[index], boxes.xyxy[index], None if ids is None else ids[index]
        return

    for box in rows:
        if box.conf is None or not len(box.conf) or box.cls is None or not len(box.cls):
            continue
        track = getattr(box, "id", None)
        yield box.conf[0], box.cls[0], box.xyxy[0], track[0] if track is not None and len(track) else None


def iter_yolo_detections(results: Any, names: Mapping[int, str] | Sequence[str] | None = None) -> Iterator[Detection]:
    """Normalize detector output in original-image pixel coordinates, without UI-specific filtering."""
    if results is None:
        return
    # A result list is the normal contract; indexing also supports list-like result wrappers.
    for index in range(len(results)):
        result = results[index]
        boxes = getattr(result, "boxes", None)
        if boxes is None:
            continue
        class_names = names if names is not None else getattr(result, "names", None)
        for score, raw_class, raw_box, raw_track in _box_rows(boxes):
            if hasattr(raw_box, "cpu"):
                raw_box = raw_box.cpu().numpy()
            x1, y1, x2, y2 = map(float, raw_box)
            confidence = float(score)
            if not all(math.isfinite(value) for value in (x1, y1, x2, y2, confidence)):
                continue
            class_id = int(raw_class)
            yield Detection(
                class_id,
                class_id_to_name(class_id, class_names),
                confidence,
                (x1, y1, x2, y2),
                int(raw_track) if raw_track is not None else None,
            )
