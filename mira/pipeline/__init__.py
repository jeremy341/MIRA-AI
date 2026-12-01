# MIRA Research Pipeline - modular ML pipeline for recycling detection.

from importlib import import_module

# Loaded on first use. The CLI imports `mira.pipeline.registry` at startup, and that must stay fast:
# several of these modules import OpenCV.
_EXPORTS = {
    "DatasetRegistry": "dataset",
    "DatasetSource": "dataset",
    "MergeResult": "dataset",
    "TrainingPipeline": "train",
    "TrainConfig": "strategies",
    "TrainResult": "strategies",
    "DetectionModel": "models",
    "YOLOAdapter": "models",
    "ModelRegistry": "models",
    "ModelBenchmark": "benchmark",
    "validate_yolo_dataset": "validators",
    "dataset_summary": "validators",
    "register_strategy": "strategies",
    "get_strategy": "strategies",
}

__all__ = list(_EXPORTS)


def __getattr__(name: str):
    if name not in _EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(f".{_EXPORTS[name]}", __name__), name)
    globals()[name] = value
    return value
