# MIRA - Machine Intelligence for Recycling Automation.
#
#   from mira import Detector
#   result = Detector("exp019")("photo.jpg")
#
# The heavy modules (OpenCV, ONNX Runtime, PyTorch) are imported when you first use them, not here.

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .exceptions import CameraError, ConfigError, DatasetError, MiraError, ModelError, PipelineError
from .version import __version__

if TYPE_CHECKING:
    from .detector import Detector, detect
    from .model_store import list_models, pull
    from .results import Detection, Result
    from .tracking import IouTracker

_LAZY = {
    "Detector": "detector",
    "detect": "detector",
    "Detection": "results",
    "Result": "results",
    "IouTracker": "tracking",
    "list_models": "model_store",
    "pull": "model_store",
}


def __getattr__(name: str) -> Any:
    module_name = _LAZY.get(name)
    if module_name is None:
        raise AttributeError(f"module 'mira' has no attribute {name!r}")
    import importlib

    value = getattr(importlib.import_module(f".{module_name}", __name__), name)
    globals()[name] = value
    return value


__all__ = [
    "__version__",
    "Detector",
    "detect",
    "Detection",
    "Result",
    "IouTracker",
    "list_models",
    "pull",
    "MiraError",
    "ConfigError",
    "ModelError",
    "DatasetError",
    "CameraError",
    "PipelineError",
]
