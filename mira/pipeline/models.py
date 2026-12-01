# Detection model adapters for MIRA benchmarking pipeline. Provides abstract base + concrete adapters so third-party models can be benchmarked alongside YOLO models.

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import cv2

if TYPE_CHECKING:
    import torch

from ..config import (
    CLASS_NAMES,
    DEFAULT_CONF,
    DEFAULT_IMGSZ,
    DEFAULT_IOU,
    DETECTION_DIR,
    TFLITE_INT8_CONF,
    get_tflite_imgsz,
)
from ..detection_common import Detection as Detection, class_id_to_name, iter_yolo_detections, run_yolo
from ..exceptions import ModelError, missing_extra_message
from ..logger import get_logger

log = get_logger(__name__)


def _require_torch() -> Any:
    try:
        import torch
    except ImportError:
        raise ModelError(missing_extra_message("torch", "This model operation")) from None
    return torch


def letterbox_preprocess(
    image_path: str | Path,
    imgsz: int,
) -> tuple[torch.Tensor, int, int, int, int, float, int, int]:
    # Load and preprocess an image for YOLO inference. Returns (tensor, top, bottom, left, right, scale, orig_w, orig_h).
    torch = _require_torch()

    img_bgr = cv2.imread(str(image_path))
    if img_bgr is None:
        raise FileNotFoundError(f"Cannot read image: {image_path}")
    h0, w0 = img_bgr.shape[:2]
    if h0 == 0 or w0 == 0:
        raise ValueError(f"Image has zero dimension ({w0}x{h0}): {image_path}")
    scale = min(imgsz / h0, imgsz / w0)
    resized_height = int(h0 * scale)
    resized_width = int(w0 * scale)
    vertical_padding = imgsz - resized_height
    horizontal_padding = imgsz - resized_width
    top = vertical_padding // 2
    bottom = vertical_padding - top
    left = horizontal_padding // 2
    right = horizontal_padding - left

    resized_image = cv2.resize(
        img_bgr,
        (resized_width, resized_height),
        interpolation=cv2.INTER_LINEAR,
    )
    padded_image = cv2.copyMakeBorder(
        resized_image,
        top,
        bottom,
        left,
        right,
        cv2.BORDER_CONSTANT,
        value=(114, 114, 114),
    )
    rgb_image = padded_image.transpose(2, 0, 1)[::-1].copy()
    image_tensor = torch.from_numpy(rgb_image).float() / 255.0
    image_tensor = image_tensor.unsqueeze(0)
    return image_tensor, top, bottom, left, right, scale, w0, h0


def adjust_boxes_to_original(
    preds,
    left: int,
    top: int,
    r: float,
    w0: int,
    h0: int,
):
    # Convert letterbox-adjusted box coords back to original image space.
    torch = _require_torch()

    boxes = preds[:, :4].clone()
    boxes[:, 0] = boxes[:, 0] - left
    boxes[:, 1] = boxes[:, 1] - top
    boxes[:, 2] = boxes[:, 2] - left
    boxes[:, 3] = boxes[:, 3] - top
    boxes = torch.clamp(boxes / r, min=0)
    boxes[:, 0::2] = torch.clamp(boxes[:, 0::2], min=0, max=w0 - 1)
    boxes[:, 1::2] = torch.clamp(boxes[:, 1::2], min=0, max=h0 - 1)
    return boxes


def build_inference_result(
    *,
    image,
    raw_predictions,
    preprocess_info,
    confidence,
    iou,
    names,
    model_name,
    confidence_limit=None,
):
    try:
        from ultralytics.utils.ops import non_max_suppression
    except ImportError:
        try:
            # Current Ultralytics releases moved NMS to a dedicated module.
            from ultralytics.utils.nms import non_max_suppression
        except ImportError as exc:
            raise ModelError(missing_extra_message("torch", "YOLO inference")) from exc

    top, bottom, left, right, scale, width, height = preprocess_info
    threshold = confidence if confidence_limit is None else min(confidence, confidence_limit)
    predictions = non_max_suppression(
        raw_predictions,
        conf_thres=threshold,
        iou_thres=iou,
        max_det=300,
        multi_label=True,
    )[0]
    if len(predictions):
        boxes = adjust_boxes_to_original(predictions, left, top, scale, width, height)
    else:
        boxes = []

    detections = []
    for index in range(len(predictions)):
        class_id = int(predictions[index, 5].item())
        class_name = class_id_to_name(class_id, names)
        detection = Detection(
            class_id=class_id,
            class_name=class_name,
            confidence=float(predictions[index, 4].item()),
            bbox=tuple(boxes[index].cpu().tolist()),
        )
        detections.append(detection)
    return InferenceResult(
        detections=detections,
        latency_ms=0.0,
        model_name=model_name,
        image_path=image,
    )


def _get_device(backend: Any):
    torch = _require_torch()

    if hasattr(backend, "device"):
        return backend.device
    if hasattr(backend, "parameters"):
        parameters = list(backend.parameters())
        if parameters:
            return next(backend.parameters()).device
    return torch.device("cpu")


@dataclass
class InferenceResult:
    detections: list[Detection]
    latency_ms: float
    model_name: str
    image_path: str | None = None


class DetectionModel(ABC):
    def __init__(self, path: str | Path, name: str):
        self.path = Path(path)
        self.name = name
        self._loaded = False

    @abstractmethod
    def load(self) -> None: ...

    @abstractmethod
    def predict(
        self,
        image: str | Path,
        conf: float | None = None,
        iou: float | None = None,
    ) -> InferenceResult: ...

    def __repr__(self) -> str:
        if self._loaded:
            load_state = "loaded"
        else:
            load_state = "not loaded"
        return f"{type(self).__name__}({self.name!r}, {load_state})"


def predict_for_evaluation(model: DetectionModel, image: str, *, conf: float, iou: float) -> InferenceResult:
    """Evaluate the live detector path for first-party weights, or a custom adapter's own inference."""
    shared_predict = getattr(model, "predict_with_detector", None)
    if callable(shared_predict):
        return shared_predict(image, conf=conf, iou=iou)
    return model.predict(image, conf=conf, iou=iou)


def evaluation_backend(model: DetectionModel) -> str:
    return "shared-ultralytics" if callable(getattr(model, "predict_with_detector", None)) else "adapter-specific"


def _predict_with_detector(
    adapter: Any, image: str, *, conf: float, iou: float, device: str | None = None
) -> InferenceResult:
    if not adapter._loaded:
        adapter.load()
    start = time.perf_counter()
    results = run_yolo(adapter._model, image, imgsz=adapter._imgsz, conf=conf, iou=iou, device=device)
    latency_ms = (time.perf_counter() - start) * 1000
    return InferenceResult(
        detections=list(iter_yolo_detections(results, CLASS_NAMES)),
        latency_ms=latency_ms,
        model_name=adapter.name,
        image_path=image,
    )


class YOLOAdapter(DetectionModel):
    model_type = "yolo_pt"

    def load(self) -> None:
        try:
            from ultralytics import YOLO
            from ultralytics.nn.autobackend import AutoBackend
            from ultralytics.utils.torch_utils import select_device
        except ImportError:
            raise ModelError(missing_extra_message("torch", "YOLO model loading")) from None

        if not self.path.exists():
            raise ModelError(f"Model file not found: {self.path}")
        self._model = YOLO(str(self.path))
        if callable(self._model.model):
            self._backend = self._model.model
            if hasattr(self._backend, "eval"):
                self._backend.eval()
        else:
            self._backend = AutoBackend(
                model=str(self.path),
                device=select_device("auto"),
                dnn=False,
                data=None,
                fp16=False,
            )
        names = self._model.names if hasattr(self._model, "names") else {}
        self._names = names if isinstance(names, dict) else dict(enumerate(names))
        try:
            if callable(self._model.model):
                self._imgsz = (
                    self._model.args.get("imgsz", DEFAULT_IMGSZ) if hasattr(self._model, "args") else DEFAULT_IMGSZ
                )
            else:
                self._imgsz = DEFAULT_IMGSZ
                if hasattr(self._backend, "backend") and hasattr(self._backend.backend, "get_input_details"):
                    inp = self._backend.backend.get_input_details()
                    self._imgsz = inp[0]["shape"][-1] if inp else DEFAULT_IMGSZ
        except (IndexError, KeyError, AttributeError, TypeError):
            self._imgsz = DEFAULT_IMGSZ
        self._loaded = True

    def predict_with_detector(self, image: str, *, conf: float, iou: float) -> InferenceResult:
        return _predict_with_detector(self, image, conf=conf, iou=iou)

    def predict(
        self,
        image: str | Path,
        conf: float | None = None,
        iou: float | None = None,
    ) -> InferenceResult:
        if conf is None:
            conf = DEFAULT_CONF
        if iou is None:
            iou = DEFAULT_IOU
        if not (0.0 <= conf <= 1.0):
            raise ValueError(f"conf must be in [0, 1], got {conf}")
        if not (0.0 <= iou <= 1.0):
            raise ValueError(f"iou must be in [0, 1], got {iou}")
        if not self._loaded:
            self.load()

        torch = _require_torch()

        im_tensor, top, bottom, left, right, r, w0, h0 = letterbox_preprocess(image, self._imgsz)
        dev = _get_device(self._backend)
        im_tensor = im_tensor.to(dev)

        start = time.perf_counter()
        with torch.no_grad():
            raw_preds = self._backend(im_tensor)
        latency_ms = (time.perf_counter() - start) * 1000

        result = build_inference_result(
            image=str(image),
            raw_predictions=raw_preds,
            preprocess_info=(top, bottom, left, right, r, w0, h0),
            confidence=conf,
            iou=iou,
            names=self._names,
            model_name=self.name,
        )
        result.latency_ms = latency_ms
        return result


class YOLOTFLiteAdapter(DetectionModel):
    model_type = "yolo_tflite"

    def load(self) -> None:
        try:
            from ultralytics import YOLO
            from ultralytics.nn.autobackend import AutoBackend
            from ultralytics.utils.torch_utils import select_device
        except ImportError:
            raise ModelError(missing_extra_message("torch", "YOLO TFLite model loading")) from None

        if not self.path.exists():
            raise ModelError(f"Model file not found: {self.path}")
        self._model = YOLO(str(self.path), task="detect")
        self._backend = AutoBackend(
            model=str(self.path),
            device=select_device("cpu"),
            dnn=False,
            data=None,
            fp16=False,
        )
        names = self._model.names if hasattr(self._model, "names") else {}
        self._names = names if isinstance(names, dict) else dict(enumerate(names))
        # Detect correct input size from model
        if hasattr(self._backend, "backend") and hasattr(self._backend.backend, "interpreter"):
            self._imgsz = get_tflite_imgsz(self.path)
        else:
            self._imgsz = (
                self._model.args.get("imgsz", DEFAULT_IMGSZ) if hasattr(self._model, "args") else DEFAULT_IMGSZ
            )
        self._loaded = True

    def predict_with_detector(self, image: str, *, conf: float, iou: float) -> InferenceResult:
        confidence = min(conf, TFLITE_INT8_CONF) if "int8" in self.path.name.lower() else conf
        return _predict_with_detector(self, image, conf=confidence, iou=iou, device="cpu")

    def predict(
        self,
        image: str | Path,
        conf: float | None = None,
        iou: float | None = None,
    ) -> InferenceResult:
        if conf is None:
            conf = DEFAULT_CONF
        if iou is None:
            iou = DEFAULT_IOU
        if not (0.0 <= conf <= 1.0):
            raise ValueError(f"conf must be in [0, 1], got {conf}")
        if not (0.0 <= iou <= 1.0):
            raise ValueError(f"iou must be in [0, 1], got {iou}")
        if not self._loaded:
            self.load()
        confidence_limit = TFLITE_INT8_CONF if "int8" in self.path.name.lower() else None

        torch = _require_torch()

        im_tensor, top, bottom, left, right, r, w0, h0 = letterbox_preprocess(image, self._imgsz)
        dev = getattr(self._backend, "device", torch.device("cpu"))
        im_tensor = im_tensor.to(dev)

        start = time.perf_counter()
        with torch.no_grad():
            raw_preds = self._backend(im_tensor)
        latency_ms = (time.perf_counter() - start) * 1000

        result = build_inference_result(
            image=str(image),
            raw_predictions=raw_preds,
            preprocess_info=(top, bottom, left, right, r, w0, h0),
            confidence=conf,
            iou=iou,
            names=self._names,
            model_name=self.name,
            confidence_limit=confidence_limit,
        )
        result.latency_ms = latency_ms
        return result


class ThirdPartyAdapter(DetectionModel):
    model_type = "third_party"

    def __init__(
        self,
        path: str | Path,
        name: str,
        model_type: str = "third_party",
        class_names: list[str] | None = None,
    ):
        super().__init__(path, name)
        self.model_type = model_type
        self.class_names = class_names or CLASS_NAMES
        self._model = None
        self._load_failed = False

    def load(self) -> None:
        suffix = self.path.suffix.lower()
        if suffix in (".tflite", ".onnx", ".pt"):
            try:
                from ultralytics import YOLO
            except ImportError:
                raise ModelError(missing_extra_message("torch", "YOLO model loading")) from None
            try:
                task = "detect" if suffix == ".tflite" else None
                self._model = YOLO(str(self.path), task=task)
                self._loaded = True
                log.info("ThirdPartyAdapter loaded %s via ultralytics YOLO", self.path.name)
                return
            except Exception as exc:
                log.warning("Failed to load %s with ultralytics: %s", self.path.name, exc)
                self._loaded = False
                self._load_failed = True
                raise RuntimeError(f"Failed to load model {self.path.name}: {exc}") from exc
        else:
            log.warning(
                "ThirdPartyAdapter cannot auto-load %s (suffix %s). "
                "Subclass ThirdPartyAdapter and override load()/predict().",
                self.path.name,
                suffix,
            )
            self._load_failed = True
        self._loaded = False

    def predict(
        self,
        image: str | Path,
        conf: float | None = None,
        iou: float | None = None,
    ) -> InferenceResult:
        if conf is None:
            conf = DEFAULT_CONF
        if iou is None:
            iou = DEFAULT_IOU
        if not (0.0 <= conf <= 1.0):
            raise ValueError(f"conf must be in [0, 1], got {conf}")
        if not (0.0 <= iou <= 1.0):
            raise ValueError(f"iou must be in [0, 1], got {iou}")
        if not self._loaded and not self._load_failed:
            self.load()
        if self._model is None:
            log.warning("ThirdPartyAdapter.predict() called before load() - returning empty result")
            return InferenceResult(detections=[], latency_ms=0.0, model_name=self.name, image_path=str(image))

        torch = _require_torch()

        try:
            imgsz = self._model.args.get("imgsz", DEFAULT_IMGSZ) if hasattr(self._model, "args") else DEFAULT_IMGSZ
            im_tensor, top, bottom, left, right, r, w0, h0 = letterbox_preprocess(image, imgsz)

            device = _get_device(self._model.model) if hasattr(self._model, "model") else torch.device("cpu")
            if isinstance(device, torch.device):
                im_tensor = im_tensor.to(device)

            start = time.perf_counter()
            with torch.no_grad():
                raw_preds = self._model.model(im_tensor)
            latency_ms = (time.perf_counter() - start) * 1000

            result = build_inference_result(
                image=str(image),
                raw_predictions=raw_preds,
                preprocess_info=(top, bottom, left, right, r, w0, h0),
                confidence=conf,
                iou=iou,
                names=self.class_names,
                model_name=self.name,
            )
            result.latency_ms = latency_ms
            return result
        except Exception as e:
            log.error(f"Prediction failed: {type(e).__name__}: {e}")
            log.exception("ThirdPartyAdapter.predict failed for %s", image)
            raise RuntimeError(f"Prediction backend failed for {self.name}") from e


class ModelRegistry:
    def __init__(self, detection_dir: Path | str | None = None):
        self.detection_dir = Path(detection_dir) if detection_dir else DETECTION_DIR
        self._models: dict[str, dict[str, Any]] = {}
        self._adapters: dict[str, DetectionModel] = {}

    def discover(self) -> int:
        self._models.clear()
        self._adapters.clear()

        if not self.detection_dir.exists():
            return 0

        sidecar_meta = self._discover_sidecar_metadata()
        self._register_sidecar_models(sidecar_meta)
        self._register_standalone_models()
        return len(self._models)

    def _discover_sidecar_metadata(self) -> dict[str, dict]:
        sidecar_meta: dict[str, dict] = {}

        for p in sorted(self.detection_dir.iterdir()):
            if p.suffix.lower() in (".yaml", ".yml") and not p.name.startswith("example"):
                registered = self._load_descriptor(p)
                name = p.stem
                if not registered:
                    meta = self._load_sidecar_meta(p)
                    if meta:
                        sidecar_meta[name] = meta
        return sidecar_meta

    def _register_sidecar_models(self, sidecar_meta: dict[str, dict]) -> None:
        for name, meta in sidecar_meta.items():
            pt_path = self.detection_dir / f"{name}.pt"
            if pt_path.exists():
                self._models[f"{name}.pt"] = {
                    "path": pt_path,
                    "model_type": "yolo_pt",
                    "label": meta.get("display_name", meta.get("label", name)),
                    "is_third_party": False,
                    "class_names": meta.get("class_names"),
                    "tags": meta.get("tags", []),
                    "metrics": meta.get("metrics", {}),
                }
                tflite_path = self.detection_dir / f"{name}_int8.tflite"
                if tflite_path.exists():
                    self._models[f"{name}_int8.tflite"] = {
                        "path": tflite_path,
                        "model_type": "yolo_tflite",
                        "label": f"{meta.get('display_name', name)} INT8",
                        "is_third_party": False,
                    }
                onnx_path = self.detection_dir / f"{name}.onnx"
                if onnx_path.exists():
                    self._models[f"{name}.onnx"] = {
                        "path": onnx_path,
                        "model_type": "yolo_onnx",
                        "label": f"{meta.get('display_name', name)} ONNX",
                        "is_third_party": False,
                    }

    def _register_standalone_models(self) -> None:
        for p in sorted(self.detection_dir.iterdir()):
            if not p.is_file():
                continue
            if p.suffix.lower() in (".pt", ".pth"):
                if f"{p.name}" in self._models:
                    continue
                self._models[p.name] = {
                    "path": p,
                    "model_type": "yolo_pt",
                    "label": p.stem,
                    "is_third_party": False,
                }
            elif p.suffix.lower() == ".tflite":
                if f"{p.name}" in self._models:
                    continue
                self._models[p.name] = {
                    "path": p,
                    "model_type": "yolo_tflite",
                    "label": p.stem,
                    "is_third_party": False,
                }
            elif p.suffix.lower() == ".onnx":
                if p.name in self._models:
                    continue
                self._models[p.name] = {
                    "path": p,
                    "model_type": "yolo_onnx",
                    "label": p.stem,
                    "is_third_party": False,
                }

    def _load_sidecar_meta(self, yaml_path: Path) -> dict | None:
        import yaml

        try:
            with open(yaml_path, encoding="utf-8") as f:
                data = yaml.safe_load(f)
            if not data or not isinstance(data, dict):
                return None
            return data
        except Exception as exc:
            log.warning("Failed to load sidecar %s: %s", yaml_path.name, exc)
            return None

    def _load_descriptor(self, yaml_path: Path) -> bool:
        import yaml

        try:
            with open(yaml_path, encoding="utf-8") as f:
                data = yaml.safe_load(f)
        except Exception:
            return False

        if not data or not isinstance(data, dict):
            return False

        # Support both "type" and "model_type" as the type field
        if "model_type" in data and "type" not in data:
            data["type"] = data["model_type"]

        required = ["name", "type"]
        missing = [f for f in required if f not in data]
        if missing:
            log.warning("Model descriptor %s missing fields: %s", yaml_path.name, missing)
            return False

        name = data.get("name", yaml_path.stem)
        model_file = data.get("model_file", "")
        if not model_file:
            return False

        model_path = (self.detection_dir / model_file).resolve()
        try:
            model_path.relative_to(self.detection_dir.resolve())
        except ValueError:
            log.warning(
                "Model file %s for %s escapes detection directory, skipping",
                model_file,
                name,
            )
            return False
        if not model_path.exists():
            raw = Path(model_file).expanduser()
            if not raw.is_absolute():
                raw = (self.detection_dir / raw).resolve()
            else:
                raw = raw.resolve()
            try:
                raw.relative_to(self.detection_dir.resolve())
            except ValueError:
                log.warning(
                    "Model file %s for %s escapes detection directory, skipping",
                    model_file,
                    name,
                )
                return False
            model_path = raw
        if not model_path.exists():
            log.warning("Model file %s for %s not found, skipping", model_file, name)
            return False

        model_name = Path(model_file).name
        self._models[model_name] = {
            "path": model_path,
            "model_type": data.get("type", "third_party"),
            "label": data.get("display_name", data.get("label", name)),
            "class_names": data.get("class_names", CLASS_NAMES),
            "is_third_party": True,
        }
        return True

    def list_models(self) -> list[dict[str, Any]]:
        def _safe_stat(p: Path) -> float | None:
            try:
                return round(p.stat().st_size / 1_048_576, 1) if p.exists() else None
            except (OSError, FileNotFoundError):
                return None

        return [
            {
                "name": name,
                "path": str(info["path"]),
                "model_type": info["model_type"],
                "label": info["label"],
                "exists": info["path"].exists(),
                "size_mb": _safe_stat(info["path"]),
            }
            for name, info in self._models.items()
        ]

    def get_model(self, name: str) -> dict[str, Any]:
        if name not in self._models:
            candidate = Path(name).name
            if candidate in self._models:
                name = candidate
        if name not in self._models:
            available = ", ".join(self._models.keys())
            raise KeyError(f"Unknown model '{name}'. Available: {available}")
        return self._models[name]

    def load_model(self, name: str) -> DetectionModel:
        if name in self._adapters and self._adapters[name]._loaded:
            return self._adapters[name]

        info = self.get_model(name)
        model_type = info["model_type"]
        path = info["path"]
        adapter: DetectionModel

        if info.get("is_third_party"):
            adapter = ThirdPartyAdapter(
                path=path,
                name=name,
                model_type=model_type,
                class_names=info.get("class_names"),
            )
        else:
            try:
                from .registry import get_model_adapters

                adapters = get_model_adapters()
                if model_type in adapters:
                    cls = adapters[model_type].adapter_class
                    adapter = cls(path=path, name=name)
                else:
                    raise KeyError(model_type)
            except (ImportError, KeyError):
                if model_type == "yolo_pt" or model_type == "yolo_onnx":
                    adapter = YOLOAdapter(path=path, name=name)
                elif model_type == "yolo_tflite":
                    adapter = YOLOTFLiteAdapter(path=path, name=name)
                else:
                    raise ValueError(f"Unknown model_type '{model_type}' for model '{name}'") from None

        adapter.load()
        self._adapters[name] = adapter
        return adapter
