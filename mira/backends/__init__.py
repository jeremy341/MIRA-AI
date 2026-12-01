"""Inference backends: ONNX Runtime (light, no PyTorch) and Ultralytics (PyTorch, for .pt and .tflite files)."""

from __future__ import annotations

from pathlib import Path

from .base import Backend, RawDetection


def create_backend(path: str | Path, *, imgsz: int | None = None, device: str | None = None) -> Backend:
    """The right backend for a model file: `.onnx` runs on ONNX Runtime, everything else on Ultralytics."""
    model_path = Path(path)
    if model_path.suffix.lower() == ".onnx":
        from .onnx import OnnxBackend

        return OnnxBackend(model_path, imgsz=imgsz, device=device)
    from .yolo import UltralyticsBackend

    return UltralyticsBackend(model_path, imgsz=imgsz, device=device)


__all__ = ["Backend", "RawDetection", "create_backend"]
