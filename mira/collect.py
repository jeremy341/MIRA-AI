"""Collect camera frames into a reviewable YOLO dataset and evaluate saved labels."""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from .exceptions import DatasetError, MiraError
from .pipeline.validators import IMAGE_EXTENSIONS


@dataclass
class CollectionReport:
    source: str
    output_dir: Path
    processed_frames: int = 0
    saved_frames: int = 0
    uncertain_frames: int = 0
    skipped_duplicates: int = 0
    files: list[str] = field(default_factory=list)


@dataclass
class DataCheckReport:
    dataset_dir: Path
    total_images: int = 0
    labeled_images: int = 0
    background_images: int = 0
    class_counts: dict[str, int] = field(default_factory=dict)
    images_without_labels: list[str] = field(default_factory=list)
    labels_without_images: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return not self.errors

    @property
    def verdict(self) -> str:
        if self.is_valid:
            return (
                f"PASS: {self.total_images} images, {self.labeled_images} with boxes, "
                f"{self.background_images} background images."
            )
        return f"FAIL: {len(self.errors)} data issue(s) across {self.total_images} images."


def box_to_yolo(box: tuple[float, float, float, float], image_width: int, image_height: int) -> tuple[float, ...]:
    """Convert a pixel xyxy box to normalized YOLO class-independent cxcywh coordinates."""
    if image_width <= 0 or image_height <= 0:
        raise ValueError("image dimensions must be positive")
    x1, y1, x2, y2 = box
    return (
        ((x1 + x2) / 2) / image_width,
        ((y1 + y2) / 2) / image_height,
        (x2 - x1) / image_width,
        (y2 - y1) / image_height,
    )


def yolo_to_box(
    box: tuple[float, float, float, float], image_width: int, image_height: int
) -> tuple[float, float, float, float]:
    """Convert normalized YOLO cxcywh coordinates to pixel xyxy coordinates."""
    cx, cy, width, height = box
    return (
        (cx - width / 2) * image_width,
        (cy - height / 2) * image_height,
        (cx + width / 2) * image_width,
        (cy + height / 2) * image_height,
    )


def collect(
    source: str | Path | int,
    output_dir: str | Path,
    *,
    model: str = "exp019",
    conf: float = 0.25,
    label_conf: float = 0.25,
    every: int = 1,
    min_diff: float = 0.05,
    uncertain_range: tuple[float, float] = (0.25, 0.6),
    max_frames: int | None = None,
    jpeg_quality: int = 95,
    pull: bool = False,
    overwrite: bool = False,
    detector: Any | None = None,
) -> CollectionReport:
    """Run a detector stream and save selected frames, pre-labels and review metadata."""
    import cv2

    if every < 1:
        raise MiraError("--every must be 1 or more.")
    if not 0 <= conf <= 1 or not 0 <= label_conf <= 1:
        raise MiraError("--conf and --label-conf must be between 0 and 1.")
    if not 0 <= min_diff <= 1:
        raise MiraError("--min-diff must be between 0 and 1.")
    if not 1 <= jpeg_quality <= 100:
        raise MiraError("--jpeg-quality must be between 1 and 100.")
    low, high = uncertain_range
    if not 0 <= low <= high <= 1:
        raise MiraError("--uncertain-range must be two values between 0 and 1, with LOW <= HIGH.")
    if max_frames is not None and max_frames < 1:
        raise MiraError("--max-frames must be 1 or more.")

    if detector is None:
        from .detector import Detector

        detector = Detector(model, conf=conf, auto_pull=pull)

    output = Path(output_dir)
    images_dir = output / "images"
    labels_dir = output / "labels"
    images_dir.mkdir(parents=True, exist_ok=True)
    labels_dir.mkdir(parents=True, exist_ok=True)
    classes_path = output / "classes.txt"
    class_names = list(detector.names)
    if not class_names:
        raise DatasetError("The selected model has no class names.")
    if classes_path.exists() and not overwrite:
        existing = classes_path.read_text(encoding="utf-8").splitlines()
        if existing != class_names:
            raise DatasetError(f"{classes_path} already exists with different class names; use --overwrite.")
    elif not classes_path.exists() or overwrite:
        classes_path.write_text("\n".join(class_names) + "\n", encoding="utf-8")

    if overwrite:
        for folder, suffix in ((images_dir, ".jpg"), (labels_dir, ".txt")):
            for path in folder.glob(f"frame_*{suffix}"):
                path.unlink()
    next_number = 1
    if not overwrite:
        for folder in (images_dir, labels_dir):
            for path in folder.glob("frame_*"):
                match = re.fullmatch(r"frame_(\d+)\.(?:jpg|txt)", path.name)
                if match:
                    next_number = max(next_number, int(match.group(1)) + 1)

    manifest_path = output / "manifest.jsonl"
    queue_path = output / "review_queue.jsonl"
    write_mode = "w" if overwrite else "a"
    report = CollectionReport(str(source), output)
    last_saved_thumbnail: np.ndarray | None = None
    previous_detections: list[Any] = []
    saw_objects = False
    queue_rows: list[dict[str, Any]] = []

    with manifest_path.open(write_mode, encoding="utf-8") as manifest_file:
        for result in detector.stream(source, conf=conf, max_frames=max_frames, keep_image=True):
            report.processed_frames += 1
            if result.image is None:
                raise MiraError("The detector stream did not retain frame pixels needed for collection.")
            image = result.image
            frame_index = result.frame_index if result.frame_index is not None else report.processed_frames - 1
            detections = list(result.detections)
            reasons: list[str] = []
            confidence_scores = [
                1.0 - detection.confidence for detection in detections if low <= detection.confidence <= high
            ]
            if confidence_scores:
                reasons.append("confidence_in_uncertain_range")
            if _has_class_flip(previous_detections, detections):
                reasons.append("class_flip")
            if not detections and saw_objects:
                reasons.append("empty_after_objects")
            if detections:
                saw_objects = True
            previous_detections = detections

            uncertain = bool(reasons)
            scheduled = frame_index % every == 0
            near_duplicate = (
                last_saved_thumbnail is not None and _frame_difference(last_saved_thumbnail, image) < min_diff
            )
            if not uncertain and (not scheduled or near_duplicate):
                if near_duplicate:
                    report.skipped_duplicates += 1
                continue

            height, width = image.shape[:2]
            while True:
                stem = f"frame_{next_number:06d}"
                image_path = images_dir / f"{stem}.jpg"
                label_path = labels_dir / f"{stem}.txt"
                if overwrite or (not image_path.exists() and not label_path.exists()):
                    break
                next_number += 1
            if not cv2.imwrite(str(image_path), image, [cv2.IMWRITE_JPEG_QUALITY, jpeg_quality]):
                raise MiraError(f"Could not write collected image {image_path}.")
            label_lines: list[str] = []
            for detection in detections:
                if detection.confidence < label_conf:
                    continue
                if not 0 <= detection.class_id < len(class_names):
                    raise DatasetError(f"Model returned class id {detection.class_id} outside classes.txt.")
                cx, cy, box_width, box_height = box_to_yolo(detection.box, width, height)
                label_lines.append(f"{detection.class_id} {cx:.6f} {cy:.6f} {box_width:.6f} {box_height:.6f}")
            label_path.write_text("\n".join(label_lines) + ("\n" if label_lines else ""), encoding="utf-8")
            row: dict[str, Any] = {
                "file": f"images/{image_path.name}",
                "source": str(result.source or source),
                "frame_index": frame_index,
                "detections": [detection.to_dict() for detection in detections],
                "uncertain": uncertain,
                "why": reasons,
                "uncertainty_score": round(_uncertainty_score(reasons, confidence_scores), 6),
            }
            manifest_file.write(json.dumps(row, ensure_ascii=False) + "\n")
            if uncertain:
                queue_rows.append(row)
                report.uncertain_frames += 1
            report.saved_frames += 1
            report.files.append(row["file"])
            last_saved_thumbnail = _thumbnail(image)
            next_number += 1

    if report.processed_frames == 0:
        raise MiraError(f"No frames found in {source}.")
    if queue_rows:
        queue_rows.sort(key=lambda row: row["uncertainty_score"], reverse=True)
        with queue_path.open("a", encoding="utf-8") as queue_file:
            for row in queue_rows:
                queue_file.write(json.dumps(row, ensure_ascii=False) + "\n")
    elif overwrite:
        queue_path.write_text("", encoding="utf-8")
    else:
        queue_path.touch(exist_ok=True)
    return report


def check_data(dataset_dir: str | Path) -> DataCheckReport:
    """Validate a flat collected YOLO dataset and summarize its boxes and backgrounds."""
    root = Path(dataset_dir)
    report = DataCheckReport(root)
    classes_path = root / "classes.txt"
    if not classes_path.is_file():
        report.errors.append("Missing classes.txt")
        class_names: list[str] = []
    else:
        class_names = [name.strip() for name in classes_path.read_text(encoding="utf-8").splitlines()]
        if not class_names or any(not name for name in class_names) or len(set(class_names)) != len(class_names):
            report.errors.append("classes.txt must contain unique, non-empty class names")
            class_names = [name for name in class_names if name]
    report.class_counts = {name: 0 for name in class_names}

    images_dir = root / "images"
    labels_dir = root / "labels"
    if not images_dir.is_dir():
        report.errors.append("Missing images directory")
        images: dict[str, Path] = {}
    else:
        images = {}
        for path in sorted(images_dir.iterdir()):
            if not path.is_file() or path.suffix.lower() not in IMAGE_EXTENSIONS:
                continue
            if path.stem in images:
                report.errors.append(f"Duplicate image name {path.stem!r} in images directory")
            images[path.stem] = path
    if not labels_dir.is_dir():
        report.errors.append("Missing labels directory")
        labels: dict[str, Path] = {}
    else:
        labels = {path.stem: path for path in sorted(labels_dir.glob("*.txt")) if path.is_file()}

    report.total_images = len(images)
    if not images:
        report.errors.append("No images found in images directory")
    report.images_without_labels = [str(path) for stem, path in images.items() if stem not in labels]
    report.labels_without_images = [str(path) for stem, path in labels.items() if stem not in images]
    for image_file in report.images_without_labels:
        report.errors.append(f"Image has no matching label file: {image_file}")
    for label_file in report.labels_without_images:
        report.errors.append(f"Label has no matching image: {label_file}")

    for stem in images:
        label_path = labels.get(stem)
        if label_path is None:
            continue
        lines = [line.strip() for line in label_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if not lines:
            report.background_images += 1
            continue
        report.labeled_images += 1
        for line_number, line in enumerate(lines, 1):
            parts = line.split()
            if len(parts) != 5:
                report.errors.append(f"{label_path}: line {line_number}: expected class_id cx cy w h")
                continue
            try:
                if not re.fullmatch(r"[+-]?\d+", parts[0]):
                    raise ValueError("class id is not an integer")
                class_id = int(parts[0])
                coordinates = [float(value) for value in parts[1:]]
            except ValueError:
                report.errors.append(f"{label_path}: line {line_number}: invalid number")
                continue
            if not 0 <= class_id < len(class_names):
                report.errors.append(f"{label_path}: line {line_number}: class id {class_id} out of range")
                continue
            if not all(math.isfinite(value) and 0 <= value <= 1 for value in coordinates):
                report.errors.append(f"{label_path}: line {line_number}: box coordinates outside 0..1")
                continue
            if coordinates[2] <= 0 or coordinates[3] <= 0:
                report.errors.append(f"{label_path}: line {line_number}: box width and height must be positive")
                continue
            class_name = class_names[class_id]
            report.class_counts[class_name] += 1
    return report


def evaluate_on_folder(
    detector: Any, images_dir: str | Path, labels_dir: str | Path, iou: float = 0.5
) -> dict[str, dict[str, float]]:
    """Evaluate detector predictions against normalized YOLO labels using NumPy only."""
    if not 0 <= iou <= 1:
        raise ValueError("iou must be between 0 and 1")
    image_root, label_root = Path(images_dir), Path(labels_dir)
    names = list(detector.names)
    if not image_root.is_dir() or not label_root.is_dir():
        raise DatasetError("Evaluation needs existing images and labels directories.")
    image_paths = sorted(
        path for path in image_root.iterdir() if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
    )
    if not image_paths:
        raise DatasetError(f"No images found in {image_root}.")

    ground_truths: dict[str, list[dict[str, Any]]] = {}
    for image_path in image_paths:
        label_path = label_root / f"{image_path.stem}.txt"
        if not label_path.is_file():
            raise DatasetError(f"Missing label file for {image_path.name}.")
        boxes: list[dict[str, Any]] = []
        for line_number, line in enumerate(label_path.read_text(encoding="utf-8").splitlines(), 1):
            parts = line.strip().split()
            if not parts:
                continue
            if len(parts) != 5:
                raise DatasetError(f"{label_path}: line {line_number}: expected class_id cx cy w h")
            try:
                class_id = int(parts[0])
                coordinates = [float(value) for value in parts[1:]]
            except ValueError as exc:
                raise DatasetError(f"{label_path}: line {line_number}: invalid number") from exc
            box = (coordinates[0], coordinates[1], coordinates[2], coordinates[3])
            if not 0 <= class_id < len(names):
                raise DatasetError(f"{label_path}: line {line_number}: class id {class_id} out of range")
            if not all(math.isfinite(value) and 0 <= value <= 1 for value in box):
                raise DatasetError(f"{label_path}: line {line_number}: box coordinates outside 0..1")
            if box[2] <= 0 or box[3] <= 0:
                raise DatasetError(f"{label_path}: line {line_number}: box width and height must be positive")
            boxes.append({"class_id": class_id, "box": _yolo_box_normalized(box)})
        ground_truths[image_path.stem] = boxes

    predictions: list[dict[str, Any]] = []
    for result in detector.stream(image_root, keep_image=False):
        stem = Path(result.source).stem if result.source else ""
        if stem not in ground_truths:
            continue
        height, width = result.image_shape
        for detection in result.detections:
            if width <= 0 or height <= 0:
                continue
            if not 0 <= detection.class_id < len(names):
                raise DatasetError(f"Detector returned class id {detection.class_id} outside its class names.")
            x1, y1, x2, y2 = detection.box
            predictions.append(
                {
                    "image": stem,
                    "class_id": detection.class_id,
                    "confidence": detection.confidence,
                    "box": (x1 / width, y1 / height, x2 / width, y2 / height),
                }
            )

    metrics: dict[str, dict[str, float]] = {}
    for class_id, class_name in enumerate(names):
        class_predictions = sorted(
            (prediction for prediction in predictions if prediction["class_id"] == class_id),
            key=lambda prediction: prediction["confidence"],
            reverse=True,
        )
        total_truths = sum(
            1 for objects in ground_truths.values() for truth in objects if truth["class_id"] == class_id
        )
        matched: dict[str, set[int]] = {stem: set() for stem in ground_truths}
        true_positive_flags: list[int] = []
        false_positive_flags: list[int] = []
        true_positives = 0
        for prediction in class_predictions:
            stem = prediction["image"]
            candidates = [
                (index, truth)
                for index, truth in enumerate(ground_truths[stem])
                if truth["class_id"] == class_id and index not in matched[stem]
            ]
            best_index: int | None = None
            best_overlap = iou
            for index, truth in candidates:
                overlap = _box_iou(prediction["box"], truth["box"])
                if overlap >= best_overlap:
                    best_index, best_overlap = index, overlap
            if best_index is None:
                false_positive_flags.append(1)
                true_positive_flags.append(0)
            else:
                matched[stem].add(best_index)
                true_positives += 1
                false_positive_flags.append(0)
                true_positive_flags.append(1)
        false_positives = len(class_predictions) - true_positives
        precision = true_positives / (true_positives + false_positives) if true_positives + false_positives else 0.0
        recall = true_positives / total_truths if total_truths else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        ap50 = _average_precision(true_positive_flags, false_positive_flags, total_truths)
        metrics[class_name] = {
            "precision": float(precision),
            "recall": float(recall),
            "f1": float(f1),
            "ap50": float(ap50),
        }
    return metrics


def _thumbnail(image: np.ndarray) -> np.ndarray:
    import cv2

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    return cv2.resize(gray, (64, 64), interpolation=cv2.INTER_AREA)


def _frame_difference(previous: np.ndarray, current: np.ndarray) -> float:
    current_thumbnail = _thumbnail(current)
    return float(np.mean(np.abs(previous.astype(np.float32) - current_thumbnail.astype(np.float32))) / 255.0)


def _has_class_flip(previous: list[Any], current: list[Any]) -> bool:
    for old in previous:
        for new in current:
            if old.class_id != new.class_id and _box_iou(old.box, new.box) >= 0.5:
                return True
    return False


def _uncertainty_score(reasons: list[str], confidence_scores: list[float]) -> float:
    score = max(confidence_scores, default=0.0)
    if "class_flip" in reasons:
        score = max(score, 0.9)
    if "empty_after_objects" in reasons:
        score = max(score, 0.8)
    return score


def _yolo_box_normalized(box: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    cx, cy, width, height = box
    return (cx - width / 2, cy - height / 2, cx + width / 2, cy + height / 2)


def _box_iou(first: tuple[float, ...], second: tuple[float, ...]) -> float:
    first_array: NDArray[np.float64] = np.asarray(first, dtype=np.float64)
    second_array: NDArray[np.float64] = np.asarray(second, dtype=np.float64)
    intersection_min = np.maximum(first_array[:2], second_array[:2])
    intersection_max = np.minimum(first_array[2:], second_array[2:])
    intersection = np.prod(np.maximum(0.0, intersection_max - intersection_min))
    first_area = np.prod(np.maximum(0.0, first_array[2:] - first_array[:2]))
    second_area = np.prod(np.maximum(0.0, second_array[2:] - second_array[:2]))
    union = first_area + second_area - intersection
    return float(intersection / union) if union > 0 else 0.0


def _average_precision(true_positive_flags: list[int], false_positive_flags: list[int], total_truths: int) -> float:
    if not total_truths:
        return 0.0
    if not true_positive_flags:
        return 0.0
    cumulative_true: NDArray[np.float64] = np.cumsum(np.asarray(true_positive_flags, dtype=np.float64))
    cumulative_false: NDArray[np.float64] = np.cumsum(np.asarray(false_positive_flags, dtype=np.float64))
    recalls = cumulative_true / total_truths
    precisions = cumulative_true / np.maximum(cumulative_true + cumulative_false, 1e-12)
    return float(
        np.mean(
            [
                np.max(precisions[recalls >= level]) if np.any(recalls >= level) else 0.0
                for level in np.linspace(0, 1, 101)
            ]
        )
    )
