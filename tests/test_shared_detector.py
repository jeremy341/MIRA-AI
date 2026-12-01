from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from PIL import Image

from src.config import BYTE_TRACK_CONFIG_PATH
from src.dashboard.backend.engine.result_processing import ResultProcessor
from mira.detection_common import class_id_to_name, iter_yolo_detections, run_yolo
from src.pipeline.benchmark import ModelBenchmark, load_yolo_dataset
from src.pipeline.models import YOLOAdapter, evaluation_backend, predict_for_evaluation


def make_sample(root: Path, split: str, name: str, label: str = "0 0.5 0.5 0.2 0.2") -> Path:
    images = root / "images" / split
    labels = root / "labels" / split
    images.mkdir(parents=True, exist_ok=True)
    labels.mkdir(parents=True, exist_ok=True)
    image = images / f"{name}.png"
    Image.new("RGB", (64, 64)).save(image)
    (labels / f"{name}.txt").write_text(label, encoding="utf-8")
    return image


def test_split_is_explicit_and_ground_truth_from_the_requested_yaml_directory(tmp_path):
    root = tmp_path / "images" / "fixture"
    make_sample(root, "train", "training")
    make_sample(root, "val", "validation")
    test = make_sample(root, "test", "holdout")
    make_sample(root, "test", "negative", "")
    yaml_path = tmp_path / "dataset.yaml"
    yaml_path.write_text("path: images/fixture\ntrain: images/train\nval: images/val\ntest: images/test\n")
    samples, training = load_yolo_dataset(yaml_path, split="test")
    assert not training
    assert [path for path, _ in samples] == [test, test.with_name("negative.png")]
    assert samples[0][1][0]["class_id"] == 0
    assert samples[1][1] == []
    with pytest.raises(ValueError, match="explicit dataset split"):
        ModelBenchmark(dataset=yaml_path)

    yaml_path.write_text("path: images/fixture\ntrain: images/train\nval: images/val\n")
    with pytest.raises(ValueError, match="must name the 'test'"):
        load_yolo_dataset(yaml_path, split="test")

    yaml_path.write_text("path: images/fixture\ntrain: images/train\ntest: images/train\n")
    with pytest.raises(ValueError, match="points at the training image directory"):
        load_yolo_dataset(yaml_path, split="test")


def test_missing_or_invalid_labels_prevent_benchmarking(tmp_path):
    make_sample(tmp_path, "test", "holdout")
    label = tmp_path / "labels" / "test" / "holdout.txt"
    label.unlink()
    with pytest.raises(FileNotFoundError, match="Missing label"):
        load_yolo_dataset(tmp_path, split="test")
    label.write_text("1 x 0.5 0.2 0.2")
    with pytest.raises(ValueError, match="Invalid YOLO label"):
        load_yolo_dataset(tmp_path, split="test")


def test_detector_uses_tracking_only_when_requested():
    model = Mock()
    frame = object()
    run_yolo(model, frame, imgsz=640, conf=0.5, iou=0.45, tracking=True)
    run_yolo(model, frame, imgsz=640, conf=0.5, iou=0.45)
    model.track.assert_called_once_with(
        frame, imgsz=640, conf=0.5, iou=0.45, verbose=False, persist=True, tracker=str(BYTE_TRACK_CONFIG_PATH)
    )
    model.predict.assert_called_once_with(frame, imgsz=640, conf=0.5, iou=0.45, verbose=False)


def test_benchmark_and_live_normalize_same_boxes_and_preserve_threshold_intent():
    def box(class_id, confidence, track=None):
        return SimpleNamespace(conf=[confidence], cls=[class_id], xyxy=[np.array([1, 2, 5, 6])], id=track)

    raw = [SimpleNamespace(boxes=[box(0, 0.4, [7]), box(2, 0.8), box(8, 0.9)], names={0: "glass", 2: "paper"})]
    adapter = YOLOAdapter("mira.pt", "mira")
    adapter._model = Mock()
    adapter._loaded = True
    adapter._imgsz = 640
    adapter._model.predict.return_value = raw

    assert evaluation_backend(adapter) == "shared-ultralytics"
    evaluated = predict_for_evaluation(adapter, "holdout.png", conf=0.0, iou=0.7)
    adapter._model.predict.assert_called_once_with("holdout.png", imgsz=640, conf=0.0, iou=0.7, verbose=False)
    adapter._model.track.assert_not_called()
    assert evaluated.detections == list(iter_yolo_detections(raw, ["glass", "metal", "paper", "plastic", "trash"]))
    assert evaluated.detections[0].track_id == 7
    assert evaluated.detections[-1].class_name == "class_8"

    live = ResultProcessor(lambda i: class_id_to_name(i, ["glass", "metal", "paper"])).process(raw, 0.25, 0.55)
    assert [detection.class_name.value for detection in live] == ["paper"]
    still = ResultProcessor(lambda i: class_id_to_name(i, ["glass", "metal", "paper"])).process(raw, 0.25)
    assert [detection.class_name.value for detection in still] == ["glass", "paper"]
