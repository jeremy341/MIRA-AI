"""ONNX Runtime backend: runs an exported YOLO detector with numpy and OpenCV only, no PyTorch.

The model is expected to be an Ultralytics YOLO export without NMS: input `[1, 3, H, W]` float32 RGB in 0..1,
output `[1, 4 + classes, anchors]` with boxes as centre x, centre y, width, height in input pixels.
`letterbox`, `decode` and `nms` are plain functions so they can be tested without a model.
"""

from __future__ import annotations

import ast
from pathlib import Path

import numpy as np

from ..config import CLASS_NAMES
from ..exceptions import ModelError
from .base import RawDetection

PAD_VALUE = 114


def letterbox(image_bgr: np.ndarray, size: int) -> tuple[np.ndarray, float, tuple[float, float]]:
    """Resize with the aspect ratio kept and pad to `size` x `size`. Returns (image, scale, (pad_x, pad_y))."""
    import cv2

    height, width = image_bgr.shape[:2]
    scale = min(size / height, size / width)
    new_w, new_h = round(width * scale), round(height * scale)
    resized = (
        image_bgr
        if (new_w, new_h) == (width, height)
        else cv2.resize(image_bgr, (new_w, new_h), interpolation=cv2.INTER_LINEAR)
    )
    pad_x, pad_y = (size - new_w) / 2, (size - new_h) / 2
    top, bottom = round(pad_y - 0.1), round(pad_y + 0.1)
    left, right = round(pad_x - 0.1), round(pad_x + 0.1)
    padded = cv2.copyMakeBorder(resized, top, bottom, left, right, cv2.BORDER_CONSTANT, value=(PAD_VALUE,) * 3)
    return padded, scale, (pad_x, pad_y)


def to_tensor(image_bgr: np.ndarray) -> np.ndarray:
    """BGR HxWx3 uint8 -> RGB 1x3xHxW float32 in 0..1."""
    rgb = image_bgr[:, :, ::-1]
    tensor = np.ascontiguousarray(rgb.transpose(2, 0, 1), dtype=np.float32) / 255.0
    return tensor[None]


def nms(boxes: np.ndarray, scores: np.ndarray, iou: float) -> list[int]:
    """Greedy non-maximum suppression. `boxes` is N x 4 (x1, y1, x2, y2). Returns the kept indices, best first."""
    if len(boxes) == 0:
        return []
    x1, y1, x2, y2 = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
    areas = np.maximum(x2 - x1, 0) * np.maximum(y2 - y1, 0)
    order = scores.argsort()[::-1]
    keep: list[int] = []
    while order.size:
        best = int(order[0])
        keep.append(best)
        if order.size == 1:
            break
        rest = order[1:]
        inter_w = np.maximum(np.minimum(x2[best], x2[rest]) - np.maximum(x1[best], x1[rest]), 0)
        inter_h = np.maximum(np.minimum(y2[best], y2[rest]) - np.maximum(y1[best], y1[rest]), 0)
        inter = inter_w * inter_h
        union = areas[best] + areas[rest] - inter
        overlap = np.where(union > 0, inter / np.maximum(union, 1e-9), 0.0)
        order = rest[overlap <= iou]
    return keep


def decode(
    output: np.ndarray,
    conf: float,
    iou: float,
    scale: float,
    pad: tuple[float, float],
    image_shape: tuple[int, int],
    max_detections: int = 300,
) -> list[RawDetection]:
    """Turn the raw model output into detections in pixels of the original image."""
    predictions = output[0].T if output.ndim == 3 else output.T  # anchors x (4 + classes)
    scores_all = predictions[:, 4:]
    class_ids = scores_all.argmax(axis=1)
    confidences = scores_all[np.arange(len(scores_all)), class_ids]
    keep = confidences >= conf
    if not keep.any():
        return []
    boxes_xywh = predictions[keep, :4]
    class_ids, confidences = class_ids[keep], confidences[keep]
    centre_x, centre_y, width, height = boxes_xywh.T
    boxes = np.stack([centre_x - width / 2, centre_y - height / 2, centre_x + width / 2, centre_y + height / 2], axis=1)
    # Class-aware NMS: boxes of different classes are moved apart so they never suppress each other.
    offset = class_ids[:, None].astype(np.float32) * (max(float(boxes.max()), 1.0) + 1.0)
    kept = nms(boxes + offset, confidences, iou)[:max_detections]
    image_h, image_w = image_shape
    detections: list[RawDetection] = []
    for index in kept:
        x1, y1, x2, y2 = boxes[index]
        x1, x2 = (x1 - pad[0]) / scale, (x2 - pad[0]) / scale
        y1, y2 = (y1 - pad[1]) / scale, (y2 - pad[1]) / scale
        box = (
            float(np.clip(x1, 0, image_w)),
            float(np.clip(y1, 0, image_h)),
            float(np.clip(x2, 0, image_w)),
            float(np.clip(y2, 0, image_h)),
        )
        detections.append(RawDetection(int(class_ids[index]), float(confidences[index]), box))
    return detections


def _read_names(session) -> list[str]:
    raw = session.get_modelmeta().custom_metadata_map.get("names")
    if raw:
        try:
            parsed = ast.literal_eval(raw)
            if isinstance(parsed, dict):
                return [str(parsed[key]) for key in sorted(parsed)]
            if isinstance(parsed, (list, tuple)):
                return [str(name) for name in parsed]
        except (ValueError, SyntaxError):
            pass
    return list(CLASS_NAMES)


class OnnxBackend:
    def __init__(self, path: Path, *, imgsz: int | None = None, device: str | None = None):
        try:
            import onnxruntime as ort
        except ImportError as exc:  # pragma: no cover - depends on the install
            raise ModelError("ONNX models need onnxruntime. Install it with: pip install onnxruntime") from exc
        providers = ["CPUExecutionProvider"]
        if (
            device
            and device.lower() in {"cuda", "gpu", "0"}
            and "CUDAExecutionProvider" in ort.get_available_providers()
        ):
            providers.insert(0, "CUDAExecutionProvider")
        try:
            self.session = ort.InferenceSession(str(path), providers=providers)
        except Exception as exc:
            raise ModelError(f"Could not load {path.name}: {exc}") from exc
        model_input = self.session.get_inputs()[0]
        self.input_name = model_input.name
        shape = model_input.shape
        fixed = shape[2] if isinstance(shape[2], int) else None
        self.imgsz = int(fixed or imgsz or 640)
        self.names = _read_names(self.session)

    def predict(self, image_bgr: np.ndarray, conf: float, iou: float) -> list[RawDetection]:
        padded, scale, pad = letterbox(image_bgr, self.imgsz)
        output = self.session.run(None, {self.input_name: to_tensor(padded)})[0]
        return decode(np.asarray(output), conf, iou, scale, pad, image_bgr.shape[:2])
