"""`Detector`: the public way to run a MIRA model from Python.

from mira import Detector

detector = Detector("exp019")            # a bundled model, a published name or a path
result = detector("photo.jpg")           # a Result: boxes, classes, confidences
print(result.counts())                   # {'glass': 1, 'metal': 0, ...}
result.save("annotated.jpg")

for result in detector.stream("conveyor.mp4", track=True):   # video, camera index or folder
    ...
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np

from .backends import Backend, create_backend
from .exceptions import MiraError, ModelError
from .model_store import DEFAULT_MODEL, find_model, pull
from .results import Detection, Result
from .tracking import IouTracker

IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".bmp", ".webp")
VIDEO_SUFFIXES = (".mp4", ".avi", ".mov", ".mkv", ".webm")

Source = str | Path | int | np.ndarray | Any


def _as_bgr(image: Any) -> np.ndarray:
    """A BGR uint8 array from an array or a PIL image."""
    if hasattr(image, "convert") and hasattr(image, "size"):  # PIL.Image without importing PIL
        array = np.asarray(image.convert("RGB"))
        return np.ascontiguousarray(array[:, :, ::-1])
    array = np.asarray(image)
    if array.ndim == 2:
        import cv2

        return cv2.cvtColor(array, cv2.COLOR_GRAY2BGR)
    if array.ndim == 3 and array.shape[2] == 4:
        return np.ascontiguousarray(array[:, :, :3])
    if array.ndim != 3 or array.shape[2] != 3:
        raise MiraError(f"Expected an image array of shape HxWx3, got {array.shape}.")
    return array if array.dtype == np.uint8 else array.astype(np.uint8)


def _read_image(path: Path) -> np.ndarray:
    import cv2

    image = cv2.imread(str(path))
    if image is None:
        raise MiraError(f"Could not read the image {path}.")
    return image


def list_images(folder: Path) -> list[Path]:
    return sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES)


def check_source(source: str | Path | int) -> None:
    """Fail on a source that cannot work, before the slow model load. Opens no camera and decodes nothing."""
    text = str(source).strip()
    if text.isdigit():
        return
    if not text:
        raise MiraError("The source is empty. Give an image, a folder, a video file or a camera number.")
    path = Path(text)
    if path.is_dir():
        if not list_images(path):
            raise MiraError(f"No images or frames found in {text}. Images: {', '.join(IMAGE_SUFFIXES)}.")
    elif not path.is_file():
        raise MiraError(f"File not found: {text}")


class Detector:
    """Runs one model. Create it once and reuse it: loading the model is the slow part."""

    def __init__(
        self,
        model: str | Path = DEFAULT_MODEL,
        *,
        conf: float = 0.25,
        iou: float = 0.45,
        imgsz: int | None = None,
        device: str | None = None,
        auto_pull: bool = False,
    ):
        if not 0.0 <= conf <= 1.0 or not 0.0 <= iou <= 1.0:
            raise MiraError("conf and iou must be between 0 and 1.")
        try:
            self.model_path = find_model(model)
        except ModelError:
            if not auto_pull:
                raise
            self.model_path = pull(str(model))
        self.conf = conf
        self.iou = iou
        self._backend: Backend = create_backend(self.model_path, imgsz=imgsz, device=device)
        self.names: list[str] = list(self._backend.names)
        self.imgsz: int = self._backend.imgsz
        self.model_name: str = self.model_path.name

    def __repr__(self) -> str:
        return f"Detector({self.model_name!r}, conf={self.conf}, backend={type(self._backend).__name__})"

    # --- one image --------------------------------------------------------------------------------------------

    def detect_frame(
        self,
        frame_bgr: np.ndarray,
        *,
        conf: float | None = None,
        iou: float | None = None,
        source: str | None = None,
        frame_index: int | None = None,
        keep_image: bool = True,
    ) -> Result:
        """Run the model on one BGR frame."""
        started = time.perf_counter()
        raw = self._backend.predict(frame_bgr, self.conf if conf is None else conf, self.iou if iou is None else iou)
        latency_ms = (time.perf_counter() - started) * 1000
        detections = [
            Detection(
                class_id=d.class_id,
                class_name=self.names[d.class_id] if 0 <= d.class_id < len(self.names) else f"class_{d.class_id}",
                confidence=d.confidence,
                box=d.box,
            )
            for d in raw
        ]
        detections.sort(key=lambda d: d.confidence, reverse=True)
        height, width = frame_bgr.shape[:2]
        return Result(
            detections,
            (height, width),
            latency_ms,
            source=source,
            frame_index=frame_index,
            model=self.model_name,
            image=frame_bgr if keep_image else None,
        )

    def predict(
        self,
        source: Source,
        *,
        conf: float | None = None,
        iou: float | None = None,
        keep_image: bool = True,
    ) -> Result | list[Result]:
        """Detect objects in an image (path, array or PIL image), a folder of images, or a list of those.

        One image gives one `Result`; a folder or a list gives a list of results.
        """
        if isinstance(source, list | tuple):
            return [self._predict_one(item, conf, iou, keep_image) for item in source]
        if isinstance(source, str | Path) and Path(source).is_dir():
            return [self._predict_one(p, conf, iou, keep_image) for p in list_images(Path(source))]
        return self._predict_one(source, conf, iou, keep_image)

    __call__ = predict

    def _predict_one(self, item: Any, conf: float | None, iou: float | None, keep_image: bool) -> Result:
        if isinstance(item, str | Path):
            path = Path(item)
            if not path.is_file():
                raise MiraError(f"File not found: {path}")
            return self.detect_frame(_read_image(path), conf=conf, iou=iou, source=str(path), keep_image=keep_image)
        return self.detect_frame(_as_bgr(item), conf=conf, iou=iou, keep_image=keep_image)

    # --- video, camera, folders -------------------------------------------------------------------------------

    def stream(
        self,
        source: str | Path | int,
        *,
        conf: float | None = None,
        iou: float | None = None,
        stride: int = 1,
        max_frames: int | None = None,
        track: bool = False,
        keep_image: bool = True,
    ) -> Iterator[Result]:
        """Yield one `Result` per frame of a video file, a camera (index such as 0), or a folder of images.

        `stride` runs the model on every Nth frame. With `track=True` the detections carry a `track_id` that stays
        the same for the same object from frame to frame.
        """
        if stride < 1:
            raise MiraError("stride must be 1 or more.")
        tracker = IouTracker() if track else None
        produced = 0
        for index, frame, label in self._frames(source):
            if index % stride:
                continue
            result = self.detect_frame(
                frame, conf=conf, iou=iou, source=label, frame_index=index, keep_image=keep_image
            )
            if tracker is not None:
                result.detections = tracker.update(result.detections)
            yield result
            produced += 1
            if max_frames is not None and produced >= max_frames:
                return

    def _frames(self, source: str | Path | int) -> Iterator[tuple[int, np.ndarray, str]]:
        import cv2

        if isinstance(source, str) and source.isdigit():
            source = int(source)
        if isinstance(source, str | Path):
            path = Path(source)
            if path.is_dir():
                for index, image_path in enumerate(list_images(path)):
                    yield index, _read_image(image_path), str(image_path)
                return
            if path.suffix.lower() in IMAGE_SUFFIXES:
                yield 0, _read_image(path), str(path)
                return
            if not path.is_file():
                raise MiraError(f"File not found: {path}")
            label = str(path)
            capture = cv2.VideoCapture(label)
        else:
            label = f"camera:{source}"
            capture = cv2.VideoCapture(int(source))
        if not capture.isOpened():
            raise MiraError(f"Could not open {label}.")
        try:
            index = 0
            while True:
                ok, frame = capture.read()
                if not ok or frame is None:
                    break
                yield index, frame, label
                index += 1
        finally:
            capture.release()


def detect(source: Source, model: str | Path = DEFAULT_MODEL, **options: Any) -> Result | list[Result]:
    """One-liner: `mira.detect("photo.jpg")`. Loads the model on every call, so use `Detector` in loops."""
    return Detector(model, **{k: v for k, v in options.items() if k in {"conf", "iou", "imgsz", "device"}})(source)
