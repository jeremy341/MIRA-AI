"""Fine-tune a published MIRA detector on a user's collected images."""

from __future__ import annotations

import json
import random
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TextIO

import yaml

from .collect import check_data, evaluate_on_folder
from .detector import Detector
from .exceptions import DatasetError, MiraError
from .model_store import find_model, user_models_dir
from .pipeline.validators import validate_yolo_dataset


@dataclass
class FinetuneResult:
    run_dir: Path
    report_path: Path
    model_path: Path
    onnx_path: Path
    train_images: int
    val_images: int


def create_split(
    data_dir: str | Path,
    split_dir: str | Path,
    *,
    val_fraction: float = 0.2,
    seed: int = 0,
) -> dict[str, list[str]]:
    """Copy a flat images/labels dataset into deterministic train and val folders."""
    if not 0 < val_fraction < 1:
        raise ValueError("val_fraction must be greater than 0 and less than 1")
    root, output = Path(data_dir), Path(split_dir)
    checked = check_data(root)
    if not checked.is_valid:
        raise DatasetError("Invalid dataset:\n" + "\n".join(checked.errors))
    images = sorted(
        path for path in (root / "images").iterdir() if path.is_file() and path.suffix.lower() in _IMAGE_SUFFIXES
    )
    if len(images) < 2:
        raise DatasetError("At least two images are needed to create train and validation splits.")
    shuffled = images.copy()
    random.Random(seed).shuffle(shuffled)
    val_count = min(len(images) - 1, max(1, round(len(images) * val_fraction)))
    split_files = {"val": shuffled[:val_count], "train": shuffled[val_count:]}
    output.mkdir(parents=True, exist_ok=True)
    result: dict[str, list[str]] = {"train": [], "val": []}
    for split_name, files in split_files.items():
        image_destination = output / "images" / split_name
        label_destination = output / "labels" / split_name
        image_destination.mkdir(parents=True, exist_ok=True)
        label_destination.mkdir(parents=True, exist_ok=True)
        for image_path in files:
            label_path = root / "labels" / f"{image_path.stem}.txt"
            shutil.copy2(image_path, image_destination / image_path.name)
            shutil.copy2(label_path, label_destination / label_path.name)
            result[split_name].append(image_path.name)
    shutil.copy2(root / "classes.txt", output / "classes.txt")
    validation = validate_yolo_dataset(output)
    if not validation.is_valid:
        raise DatasetError("Prepared train/validation split is invalid:\n" + "\n".join(validation.errors))
    return result


def finetune_dataset(
    data_dir: str | Path,
    *,
    model: str = "exp019",
    epochs: int = 40,
    imgsz: int = 640,
    batch: int = 16,
    val_fraction: float = 0.2,
    seed: int = 0,
    name: str = "my_bin",
    device: str | None = None,
    force: bool = False,
    run_root: str | Path = "runs/finetune",
) -> FinetuneResult:
    """Train and export a custom detector, preserving the source dataset."""
    if epochs < 1 or imgsz < 1 or batch < 1:
        raise ValueError("epochs, imgsz and batch must be 1 or more")
    if not 0 < val_fraction < 1:
        raise ValueError("val_fraction must be greater than 0 and less than 1")
    safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_-")
    if not safe_name:
        raise ValueError("name must contain letters or numbers")

    root = Path(data_dir)
    checked = check_data(root)
    if not checked.is_valid:
        raise DatasetError("Invalid dataset:\n" + "\n".join(checked.errors))
    if checked.labeled_images < 20 and not force:
        raise DatasetError(
            f"Fine-tuning requires at least 20 labeled images; found {checked.labeled_images}. "
            "Add more corrected images or pass --force."
        )

    base_weights = find_model(model)
    if base_weights.suffix.lower() != ".pt":
        raise DatasetError(f"Fine-tuning needs a PyTorch .pt base model, got {base_weights.name}.")
    destination_dir = user_models_dir()
    custom_stem = f"mira_custom_{safe_name}"
    final_weights = destination_dir / f"{custom_stem}.pt"
    final_onnx = destination_dir / f"{custom_stem}.onnx"
    if final_weights.exists() or final_onnx.exists():
        raise DatasetError(f"Custom model already exists in {destination_dir}; choose a different --name.")

    try:
        import torch  # noqa: F401
        from ultralytics import YOLO
    except ImportError as exc:
        raise MiraError('Fine-tuning needs the torch extra. Install it with: pip install "mira-ai[torch]"') from exc

    base_detector = Detector(base_weights)
    class_names = [line.strip() for line in (root / "classes.txt").read_text(encoding="utf-8").splitlines()]
    if class_names != list(base_detector.names):
        raise DatasetError("Dataset classes.txt must match the selected model's class names and order.")

    run_dir = _new_run_dir(Path(run_root), safe_name)
    split = create_split(root, run_dir / "dataset", val_fraction=val_fraction, seed=seed)
    dataset_yaml = run_dir / "dataset.yaml"
    dataset_yaml.write_text(
        yaml.safe_dump(
            {
                "path": str((run_dir / "dataset").resolve()),
                "train": "images/train",
                "val": "images/val",
                "names": {class_id: class_name for class_id, class_name in enumerate(class_names)},
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    warnings = _validation_warnings(run_dir / "dataset", split, class_names)
    for warning in warnings:
        print(f"WARNING: {warning}", file=_stderr())

    validation_images = run_dir / "dataset" / "images" / "val"
    validation_labels = run_dir / "dataset" / "labels" / "val"
    base_metrics = evaluate_on_folder(base_detector, validation_images, validation_labels)

    model_instance = YOLO(str(base_weights), task="detect")
    training_project = run_dir / "training"
    training_name = "finetune"
    model_instance.train(
        data=str(dataset_yaml),
        epochs=epochs,
        imgsz=imgsz,
        batch=batch,
        seed=seed,
        device=device,
        project=str(training_project),
        name=training_name,
        exist_ok=True,
    )
    expected_best = training_project / training_name / "weights" / "best.pt"
    best_weights = _best_weights(model_instance, expected_best)
    if not best_weights.is_file():
        raise MiraError(f"Training finished without producing best weights at {best_weights}.")

    trained_detector = Detector(best_weights)
    finetuned_metrics = evaluate_on_folder(trained_detector, validation_images, validation_labels)
    export_model = YOLO(str(best_weights), task="detect")
    exported_path = export_model.export(format="onnx")
    onnx_source = Path(exported_path) if exported_path else best_weights.with_suffix(".onnx")
    if not onnx_source.is_file():
        raise MiraError(f"ONNX export did not create {onnx_source}.")

    destination_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(best_weights, final_weights)
    shutil.copy2(onnx_source, final_onnx)
    train_counts, val_counts = _class_counts(run_dir / "dataset", split, class_names)
    report = {
        "model": model,
        "base_weights": str(base_weights),
        "custom_weights": str(final_weights),
        "custom_onnx": str(final_onnx),
        "train_images": len(split["train"]),
        "val_images": len(split["val"]),
        "class_counts": {"train": train_counts, "val": val_counts},
        "seed": seed,
        "val_fraction": val_fraction,
        "warnings": warnings,
        "base_metrics": base_metrics,
        "finetuned_metrics": finetuned_metrics,
    }
    report_path = run_dir / "finetune_report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return FinetuneResult(run_dir, report_path, final_weights, final_onnx, len(split["train"]), len(split["val"]))


_IMAGE_SUFFIXES = (".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tiff")


def _new_run_dir(root: Path, name: str) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    candidate = root / name
    suffix = 2
    while candidate.exists():
        candidate = root / f"{name}-{suffix}"
        suffix += 1
    candidate.mkdir(parents=True)
    return candidate


def _best_weights(model_instance: Any, expected: Path) -> Path:
    trainer = getattr(model_instance, "trainer", None)
    trainer_best = getattr(trainer, "best", None)
    if trainer_best:
        candidate = Path(trainer_best)
        if candidate.is_file():
            return candidate
    save_dir = getattr(trainer, "save_dir", None)
    if save_dir:
        candidate = Path(save_dir) / "weights" / "best.pt"
        if candidate.is_file():
            return candidate
    return expected


def _validation_warnings(split_root: Path, split: dict[str, list[str]], class_names: list[str]) -> list[str]:
    warnings = []
    if len(split["val"]) < 30:
        warnings.append(f"validation split has only {len(split['val'])} images, fewer than 30; metrics will be noisy")
    _, val_counts = _class_counts(split_root, split, class_names)
    for class_name, count in val_counts.items():
        if count < 5:
            warnings.append(
                f"validation class {class_name} has {count} boxes, fewer than 5; class metrics will be noisy"
            )
    return warnings


def _class_counts(
    split_root: Path, split: dict[str, list[str]], class_names: list[str]
) -> tuple[dict[str, int], dict[str, int]]:
    counts: dict[str, dict[str, int]] = {group: {name: 0 for name in class_names} for group in ("train", "val")}
    for group in ("train", "val"):
        for image_name in split[group]:
            label_path = split_root / "labels" / group / f"{Path(image_name).stem}.txt"
            for line in label_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    class_id = int(line.split()[0])
                    if 0 <= class_id < len(class_names):
                        counts[group][class_names[class_id]] += 1
    return counts["train"], counts["val"]


def _stderr() -> TextIO:
    import sys

    return sys.stderr
