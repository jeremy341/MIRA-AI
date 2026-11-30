"""Structured benchmarking module for MIRA detection models."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Literal

import numpy as np

from ..config import CLASS_NAMES
from ..detector import Detection, class_id_to_name
from .models import DetectionModel, ModelRegistry, evaluation_backend, predict_for_evaluation


DatasetSplit = Literal["train", "val", "test"]
DATASET_SPLITS: tuple[DatasetSplit, ...] = ("train", "val", "test")

IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff")


@dataclass
class PerClassMetrics:
    """Per-class detection evaluation metrics."""

    tp: int = 0
    fp: int = 0
    fn: int = 0

    @property
    def precision(self) -> float:
        predicted_positive = self.tp + self.fp
        if predicted_positive == 0:
            return 0.0
        return self.tp / predicted_positive

    @property
    def recall(self) -> float:
        actual_positive = self.tp + self.fn
        if actual_positive == 0:
            return 0.0
        return self.tp / actual_positive

    @property
    def f1(self) -> float:
        precision = self.precision
        recall = self.recall
        combined_score = precision + recall
        if combined_score == 0:
            return 0.0
        return 2 * precision * recall / combined_score

    def to_dict(self) -> dict:
        return {
            "tp": self.tp,
            "fp": self.fp,
            "fn": self.fn,
            "precision": self.precision,
            "recall": self.recall,
            "f1": self.f1,
        }


@dataclass(frozen=True)
class MatchResult:
    true_positives: int
    false_positives: int
    false_negatives: int


def match_predictions(
    predictions: list[Detection],
    ground_truth: list[Detection],
    iou_threshold: float,
) -> MatchResult:
    if not 0 <= iou_threshold <= 1:
        raise ValueError("iou_threshold must be between 0 and 1")
    used_ground_truth_indices: set[int] = set()
    true_positives = 0
    confidence_ordered_predictions = sorted(
        predictions,
        key=lambda prediction: prediction.confidence,
        reverse=True,
    )
    for prediction in confidence_ordered_predictions:
        best_ground_truth_index = None
        best_overlap = iou_threshold
        for ground_truth_index, truth in enumerate(ground_truth):
            if ground_truth_index in used_ground_truth_indices:
                continue
            if truth.class_id != prediction.class_id:
                continue
            overlap = compute_iou(prediction.bbox, truth.bbox)
            if overlap >= best_overlap:
                best_overlap = overlap
                best_ground_truth_index = ground_truth_index
        if best_ground_truth_index is not None:
            used_ground_truth_indices.add(best_ground_truth_index)
            true_positives += 1
    return MatchResult(
        true_positives=true_positives,
        false_positives=len(predictions) - true_positives,
        false_negatives=len(ground_truth) - true_positives,
    )


def compute_iou(box_a: Sequence[float], box_b: Sequence[float]) -> float:
    """Compute IoU between two bounding boxes in xyxy format."""
    intersection_left = max(box_a[0], box_b[0])
    intersection_top = max(box_a[1], box_b[1])
    intersection_right = min(box_a[2], box_b[2])
    intersection_bottom = min(box_a[3], box_b[3])
    intersection_width = max(0, intersection_right - intersection_left)
    intersection_height = max(0, intersection_bottom - intersection_top)
    intersection_area = intersection_width * intersection_height

    area_a = max(0, box_a[2] - box_a[0]) * max(0, box_a[3] - box_a[1])
    area_b = max(0, box_b[2] - box_b[0]) * max(0, box_b[3] - box_b[1])
    union_area = area_a + area_b - intersection_area
    if union_area == 0:
        return 0.0
    return intersection_area / union_area


@dataclass
class BenchmarkResult:
    model_name: str
    model_path: str
    model_type: str
    total_images: int = 0
    per_class: dict[str, PerClassMetrics] = field(default_factory=dict)
    overall_f1: float = 0.0
    overall_precision: float = 0.0
    overall_recall: float = 0.0
    avg_latency_ms: float = 0.0
    total_detections: int = 0
    map50: float = 0.0
    map50_95: float = 0.0
    errors: list[str] = field(default_factory=list)
    evaluated_on_train: bool = False
    dataset_split: DatasetSplit | None = None
    inference_backend: str | None = None

    def to_dict(self) -> dict:
        return {
            "model_name": self.model_name,
            "model_path": self.model_path,
            "model_type": self.model_type,
            "total_images": self.total_images,
            "per_class": {k: v.to_dict() for k, v in self.per_class.items()},
            "overall_f1": self.overall_f1,
            "overall_precision": self.overall_precision,
            "overall_recall": self.overall_recall,
            "avg_latency_ms": self.avg_latency_ms,
            "total_detections": self.total_detections,
            "map50": self.map50,
            "map50_95": self.map50_95,
            "errors": self.errors,
            "evaluated_on_train": self.evaluated_on_train,
            "dataset_split": self.dataset_split,
            "inference_backend": self.inference_backend,
        }


@dataclass
class _CollectedModelEvaluation:
    per_class: dict[str, PerClassMetrics]
    total_detections: int
    total_latency_ms: float
    successful_predictions: int
    errors: list[str]
    map_predictions: list[list[dict]]
    ground_truths: list[list[dict]]


@dataclass(frozen=True)
class _ModelSummaryMetrics:
    avg_latency_ms: float
    overall_f1: float
    overall_precision: float
    overall_recall: float
    map50: float
    map50_95: float


def load_yolo_dataset(dataset_path: Path | str, *, split: DatasetSplit) -> tuple[list[tuple[Path, list[dict]]], bool]:
    """Load only the explicitly chosen split; reject missing, malformed or ambiguous inputs."""
    from PIL import Image
    import yaml

    if split not in DATASET_SPLITS:
        raise ValueError(f"Unknown dataset split {split!r}; choose train, val or test.")
    dataset_path = Path(dataset_path).expanduser()
    dataset_root = dataset_path
    config: dict[str, Any] = {}
    if dataset_path.is_file() and dataset_path.suffix.lower() in {".yaml", ".yml"}:
        try:
            config = yaml.safe_load(dataset_path.read_text(encoding="utf-8"))
        except (UnicodeError, yaml.YAMLError) as exc:
            raise ValueError(f"Invalid dataset YAML: {dataset_path}") from exc
        if not isinstance(config, dict):
            raise ValueError(f"Dataset YAML must be a mapping: {dataset_path}")
        configured_root = config.get("path", ".")
        if not isinstance(configured_root, str) or not configured_root.strip():
            raise ValueError("YOLO dataset 'path' must be a directory path.")
        dataset_root = dataset_path.parent / Path(configured_root).expanduser()
        configured_split = config.get(split)
        if not isinstance(configured_split, str) or not configured_split.strip():
            raise ValueError(f"Dataset YAML must name the '{split}' image directory (one directory, not a list).")

        image_dir = dataset_root / Path(configured_split).expanduser()
        parts = list(image_dir.parts)
        if "images" in parts:
            images_index = len(parts) - 1 - parts[::-1].index("images")
            parts[images_index] = "labels"
            label_dir = Path(*parts)
        else:
            label_dir = dataset_root / "labels" / split
    elif dataset_path.is_dir():
        image_dir = dataset_root / "images" / split
        label_dir = dataset_root / "labels" / split
    else:
        raise FileNotFoundError(f"Dataset YAML or directory not found: {dataset_path}")

    if not image_dir.is_dir():
        raise FileNotFoundError(f"Image directory for dataset split '{split}' not found: {image_dir}")
    if split != "train":
        train = config.get("train")
        train_paths = train if isinstance(train, list) else [train or "images/train"]
        if any(
            image_dir.resolve() == (dataset_root / Path(path).expanduser()).resolve()
            for path in train_paths
            if isinstance(path, str) and path.strip()
        ):
            raise ValueError(f"Dataset split '{split}' points at the training image directory: {image_dir}")
    if not label_dir.is_dir():
        raise FileNotFoundError(f"Label directory for dataset split '{split}' not found: {label_dir}")
    image_paths = sorted(
        path for path in image_dir.iterdir() if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
    )
    if not image_paths:
        raise ValueError(f"Dataset split '{split}' has no supported images: {image_dir}")
    if len({path.stem for path in image_paths}) != len(image_paths):
        raise ValueError(f"Dataset split '{split}' has duplicate image stems: {image_dir}")

    samples: list[tuple[Path, list[dict]]] = []
    for img_path in image_paths:
        label_path = label_dir / f"{img_path.stem}.txt"
        try:
            with Image.open(img_path) as img:
                image_width, image_height = img.size
                img.verify()
        except (OSError, ValueError) as exc:
            raise ValueError(f"Cannot read image in dataset split '{split}': {img_path}") from exc

        if not label_path.is_file():
            raise FileNotFoundError(f"Missing label: {label_path}. Use an empty label file for a negative image.")
        try:
            label_lines = label_path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError) as exc:
            raise ValueError(f"Cannot read label in dataset split '{split}': {label_path}") from exc
        objects_for_image: list[dict] = []
        for line_number, label_line in enumerate(label_lines, 1):
            fields = label_line.split()
            if not fields:
                continue
            try:
                class_id = int(fields[0])
                coordinates = [float(value) for value in fields[1:]]
                if not 0 <= class_id < len(CLASS_NAMES) or not all(0.0 <= value <= 1.0 for value in coordinates):
                    raise ValueError("invalid class ID or normalized coordinate")
                if len(coordinates) == 4:
                    center_x, center_y, box_width, box_height = coordinates
                    left, top = center_x - box_width / 2, center_y - box_height / 2
                    right, bottom = center_x + box_width / 2, center_y + box_height / 2
                elif len(coordinates) >= 6 and len(coordinates) % 2 == 0:
                    x_coordinates, y_coordinates = coordinates[0::2], coordinates[1::2]
                    left, top = min(x_coordinates), min(y_coordinates)
                    right, bottom = max(x_coordinates), max(y_coordinates)
                else:
                    raise ValueError("expected a bounding box or polygon")
                if right <= left or bottom <= top:
                    raise ValueError("bounding box has no area")
            except ValueError as exc:
                raise ValueError(f"Invalid YOLO label {label_path}:{line_number}: {exc}") from exc
            objects_for_image.append(
                {
                    "class_id": class_id,
                    "bbox": [left * image_width, top * image_height, right * image_width, bottom * image_height],
                }
            )
        samples.append((img_path, objects_for_image))

    print(f"  Loaded {len(samples)} images from dataset split '{split}': {image_dir}")
    return samples, split == "train"


def _compute_ap_for_class(
    all_detections_for_class: list[dict],
    all_gts_for_class: list[dict],
    iou_thresh: float,
) -> float:
    # Compute AP for a single class using 101-point interpolation.
    num_gt = len(all_gts_for_class)
    if num_gt == 0:
        return float("nan")

    all_detections_for_class.sort(
        key=lambda detection: detection["confidence"],
        reverse=True,
    )

    true_positive_flags = np.zeros(len(all_detections_for_class))
    false_positive_flags = np.zeros(len(all_detections_for_class))
    used_ground_truth_indices = set()

    for detection_index, detection in enumerate(all_detections_for_class):
        best_overlap = iou_thresh
        best_ground_truth_index = -1
        for ground_truth_index, ground_truth in enumerate(all_gts_for_class):
            if ground_truth_index in used_ground_truth_indices:
                continue
            if ground_truth["img_idx"] != detection["img_idx"]:
                continue
            overlap = compute_iou(detection["bbox_pixel"], ground_truth["bbox"])
            if overlap >= best_overlap:
                best_overlap = overlap
                best_ground_truth_index = ground_truth_index
        if best_ground_truth_index >= 0:
            true_positive_flags[detection_index] = 1
            used_ground_truth_indices.add(best_ground_truth_index)
        else:
            false_positive_flags[detection_index] = 1

    cumulative_true_positives: np.ndarray = np.cumsum(true_positive_flags)
    cumulative_false_positives: np.ndarray = np.cumsum(false_positive_flags)
    recall_values = cumulative_true_positives / num_gt
    precision_denominators = cumulative_true_positives + cumulative_false_positives
    precision_values = cumulative_true_positives / np.maximum(precision_denominators, 1e-6)

    ap = 0.0
    recall_samples = np.linspace(0, 1, 101)
    for recall_sample in recall_samples:
        eligible_precisions = precision_values[recall_values >= recall_sample]
        if len(eligible_precisions) > 0:
            ap += np.max(eligible_precisions) / 101
    return ap


def compute_map(preds: list[list[dict]], gts: list[list[dict]], iou_thresh: float = 0.5) -> float:
    # Compute mAP at given IoU threshold using 101-point interpolation. Averages per-class AP (COCO-style macro-averaged mAP).
    class_ids: set[int] = set()
    for image_ground_truth in gts:
        for ground_truth in image_ground_truth:
            if ground_truth["class_id"] >= 0:
                class_ids.add(ground_truth["class_id"])
    for image_predictions in preds:
        for prediction in image_predictions:
            if prediction["class_id"] >= 0:
                class_ids.add(prediction["class_id"])

    if not class_ids:
        return 0.0

    per_class_aps: list[float] = []
    for class_id in class_ids:
        class_predictions = []
        class_ground_truth = []
        if len(preds) != len(gts):
            raise ValueError("preds and gts must contain the same number of images")
        for image_index, (image_predictions, image_ground_truth) in enumerate(zip(preds, gts, strict=False)):
            for prediction in image_predictions:
                if prediction["class_id"] == class_id:
                    prediction_for_ap = {**prediction, "img_idx": image_index}
                    class_predictions.append(prediction_for_ap)
            for ground_truth in image_ground_truth:
                if ground_truth["class_id"] == class_id:
                    ground_truth_for_ap = {**ground_truth, "img_idx": image_index}
                    class_ground_truth.append(ground_truth_for_ap)
        average_precision = _compute_ap_for_class(
            class_predictions,
            class_ground_truth,
            iou_thresh,
        )
        if not np.isnan(average_precision):
            per_class_aps.append(average_precision)

    if not per_class_aps:
        return 0.0
    return float(np.mean(per_class_aps))


class ModelBenchmark:
    # Run one or more detection models against a validation dataset.

    def __init__(
        self,
        models: list[DetectionModel] | None = None,
        dataset: Path | str | None = None,
        conf: float = 0.5,
        inference_iou: float = 0.7,
        evaluation_iou: float = 0.5,
        max_images: int | None = None,
        *,
        split: DatasetSplit | None = None,
        samples: list[tuple[Path, list[dict]]] | None = None,
    ):
        if models:
            self.models = models
        else:
            self.models = []
        self.dataset: Path | None
        if isinstance(dataset, Path | str):
            self.dataset = Path(dataset)
        else:
            self.dataset = None
        self.conf = conf
        self.inference_iou = inference_iou
        self.evaluation_iou = evaluation_iou
        self.max_images = max_images
        self.dataset_split = split
        self.evaluated_on_train = split == "train"
        self.samples = [] if samples is None else samples
        if self.dataset is not None or samples is not None:
            if split not in DATASET_SPLITS:
                raise ValueError("A benchmark requires an explicit dataset split: train, val or test.")
            if samples is None and self.dataset is not None:
                self.samples, self.evaluated_on_train = load_yolo_dataset(self.dataset, split=split)

    @classmethod
    def from_registry(
        cls,
        model_names: list[str],
        dataset_path: Path | str,
        conf: float = 0.5,
        inference_iou: float = 0.7,
        evaluation_iou: float = 0.5,
        max_images: int | None = None,
        *,
        split: DatasetSplit,
        samples: list[tuple[Path, list[dict]]] | None = None,
    ) -> ModelBenchmark:
        # Validate the requested split before loading model weights.
        if samples is None:
            samples, _ = load_yolo_dataset(dataset_path, split=split)
        model_registry = ModelRegistry()
        model_registry.discover()
        models = []
        for model_name in model_names:
            model = model_registry.load_model(model_name)
            models.append(model)
        return cls(
            models=models,
            dataset=dataset_path,
            conf=conf,
            inference_iou=inference_iou,
            evaluation_iou=evaluation_iou,
            max_images=max_images,
            split=split,
            samples=samples,
        )

    def run(self) -> list[BenchmarkResult]:
        # Evaluate every model and return structured results.

        samples = self.samples[: self.max_images] if self.max_images else self.samples
        if not samples:
            raise ValueError("Cannot run a benchmark without images.")
        results: list[BenchmarkResult] = []

        for model in self.models:
            print(f"  Running {model.name}... ", end="", flush=True)
            evaluation = self._collect_per_image_results(model, samples)
            summary = self._calculate_summary_metrics(evaluation)
            benchmark_result = self._build_benchmark_result(
                model,
                len(samples),
                evaluation,
                summary,
            )
            results.append(benchmark_result)
            print("done")

        return results

    def _collect_per_image_results(
        self,
        model: DetectionModel,
        samples: list[tuple[Path, list[dict]]],
    ) -> _CollectedModelEvaluation:
        per_class: dict[str, PerClassMetrics] = {name: PerClassMetrics() for name in CLASS_NAMES}
        total_detections = 0
        total_latency_ms = 0.0
        successful_predictions = 0
        errors: list[str] = []
        map_predictions_by_image: list[list[dict]] = []
        ground_truths_by_image: list[list[dict]] = []

        for img_path, gt_objects in samples:
            try:
                start_time = time.perf_counter()
                result = predict_for_evaluation(model, str(img_path), conf=0.0, iou=self.inference_iou)
                elapsed_seconds = time.perf_counter() - start_time
                total_latency_ms += elapsed_seconds * 1000
                successful_predictions += 1

                predictions_for_map: list[dict[str, Any]] = []
                for det in result.detections:
                    prediction: dict[str, Any] = {
                        "class_id": det.class_id,
                        "confidence": det.confidence,
                        "bbox_pixel": list(det.bbox),
                    }
                    predictions_for_map.append(prediction)

                predictions_for_f1 = [
                    prediction for prediction in predictions_for_map if prediction["confidence"] >= self.conf
                ]
                total_detections += len(predictions_for_f1)

                prediction_objects: list[Detection] = []
                for prediction in predictions_for_f1:
                    class_id = prediction["class_id"]
                    class_name = class_id_to_name(class_id, CLASS_NAMES)
                    prediction_objects.append(
                        Detection(
                            class_id=class_id,
                            class_name=class_name,
                            confidence=prediction["confidence"],
                            bbox=tuple(prediction["bbox_pixel"]),
                        )
                    )

                ground_truth_objects: list[Detection] = []
                for ground_truth in gt_objects:
                    class_id = ground_truth["class_id"]
                    if 0 <= class_id < len(CLASS_NAMES):
                        class_name = CLASS_NAMES[class_id]
                    else:
                        class_name = f"class_{class_id}"
                    ground_truth_objects.append(
                        Detection(
                            class_id=class_id,
                            class_name=class_name,
                            confidence=1.0,
                            bbox=tuple(ground_truth["bbox"]),
                        )
                    )

                class_ids = {detection.class_id for detection in prediction_objects + ground_truth_objects}
                for class_id in class_ids:
                    class_predictions = [
                        detection for detection in prediction_objects if detection.class_id == class_id
                    ]
                    class_ground_truth = [
                        detection for detection in ground_truth_objects if detection.class_id == class_id
                    ]
                    match_result = match_predictions(
                        class_predictions,
                        class_ground_truth,
                        self.evaluation_iou,
                    )
                    if 0 <= class_id < len(CLASS_NAMES):
                        class_name = CLASS_NAMES[class_id]
                    else:
                        class_name = f"class_{class_id}"
                    if class_name not in per_class:
                        per_class[class_name] = PerClassMetrics()
                    metrics = per_class[class_name]
                    metrics.tp += match_result.true_positives
                    metrics.fp += match_result.false_positives
                    metrics.fn += match_result.false_negatives

                map_predictions_by_image.append(predictions_for_map)
                ground_truths_by_image.append(gt_objects)

            except (
                RuntimeError,
                ValueError,
                OSError,
                FileNotFoundError,
                ImportError,
                AttributeError,
                KeyError,
            ) as exc:
                errors.append(f"{img_path.name}: {exc}")
                map_predictions_by_image.append([])
                ground_truths_by_image.append(gt_objects)

        return _CollectedModelEvaluation(
            per_class=per_class,
            total_detections=total_detections,
            total_latency_ms=total_latency_ms,
            successful_predictions=successful_predictions,
            errors=errors,
            map_predictions=map_predictions_by_image,
            ground_truths=ground_truths_by_image,
        )

    def _calculate_summary_metrics(
        self,
        evaluation: _CollectedModelEvaluation,
    ) -> _ModelSummaryMetrics:
        if evaluation.successful_predictions > 0:
            average_latency_ms = evaluation.total_latency_ms / evaluation.successful_predictions
        else:
            average_latency_ms = 0.0

        total_true_positives = sum(metrics.tp for metrics in evaluation.per_class.values())
        total_false_positives = sum(metrics.fp for metrics in evaluation.per_class.values())
        total_false_negatives = sum(metrics.fn for metrics in evaluation.per_class.values())

        precision_denominator = total_true_positives + total_false_positives
        if precision_denominator > 0:
            overall_precision = total_true_positives / precision_denominator
        else:
            overall_precision = 0.0

        recall_denominator = total_true_positives + total_false_negatives
        if recall_denominator > 0:
            overall_recall = total_true_positives / recall_denominator
        else:
            overall_recall = 0.0

        combined_score = overall_precision + overall_recall
        if combined_score > 0:
            overall_f1 = 2 * overall_precision * overall_recall / combined_score
        else:
            overall_f1 = 0.0

        map_thresholds = np.linspace(0.5, 0.95, 10)
        map_scores = np.array(
            [
                compute_map(evaluation.map_predictions, evaluation.ground_truths, iou_thresh=threshold)
                for threshold in map_thresholds
            ]
        )
        map50 = float(map_scores[0])
        map50_95 = float(np.mean(map_scores))
        return _ModelSummaryMetrics(
            avg_latency_ms=average_latency_ms,
            overall_f1=overall_f1,
            overall_precision=overall_precision,
            overall_recall=overall_recall,
            map50=map50,
            map50_95=map50_95,
        )

    def _build_benchmark_result(
        self,
        model: DetectionModel,
        total_images: int,
        evaluation: _CollectedModelEvaluation,
        summary: _ModelSummaryMetrics,
    ) -> BenchmarkResult:
        model_type = getattr(model, "model_type", str(model.path.suffix))
        return BenchmarkResult(
            model_name=model.name,
            model_path=str(model.path),
            model_type=model_type,
            total_images=total_images,
            per_class=evaluation.per_class,
            overall_f1=summary.overall_f1,
            overall_precision=summary.overall_precision,
            overall_recall=summary.overall_recall,
            avg_latency_ms=summary.avg_latency_ms,
            total_detections=evaluation.total_detections,
            map50=summary.map50,
            map50_95=summary.map50_95,
            errors=evaluation.errors,
            evaluated_on_train=self.evaluated_on_train,
            dataset_split=self.dataset_split,
            inference_backend=evaluation_backend(model),
        )

    @staticmethod
    def export(results: list[BenchmarkResult], output_path: Path | str) -> None:
        # Save benchmark results to a JSON file.
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        serialized_results = []
        for result in results:
            serialized_results.append(result.to_dict())
        with open(output_path, "w", encoding="utf-8") as results_file:
            json.dump(serialized_results, results_file, indent=2)
        print(f"  Results exported to {output_path}")

    @staticmethod
    def comparison_table(results: list[BenchmarkResult]) -> str:
        # Return a markdown table comparing models, sorted by F1 descending.
        sorted_results = sorted(
            results,
            key=lambda result: result.overall_f1,
            reverse=True,
        )

        header = "| Model | Images | Precision | Recall | F1 | mAP50 | Latency (ms) |"
        sep = "|---|---:|---:|---:|---:|---:|---:|"
        rows = [header, sep]

        for result in sorted_results:
            rows.append(
                f"| {result.model_name} "
                f"| {result.total_images} "
                f"| {result.overall_precision:.1%} "
                f"| {result.overall_recall:.1%} "
                f"| {result.overall_f1:.1%} "
                f"| {result.map50:.1%} "
                f"| {result.avg_latency_ms:.1f} |"
            )

        table = "\n".join(rows)
        return table
