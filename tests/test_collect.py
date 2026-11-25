from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from mira.backends.base import RawDetection
from mira.results import Detection, Result


class FakeBackend:
    names = ["glass", "metal", "paper", "plastic", "trash"]
    imgsz = 64

    def predict(self, image_bgr, conf, iou):
        value = int(image_bgr[0, 0, 0])
        if value < 20:
            return [RawDetection(1, 0.9, (20, 10, 100, 60))]
        if value < 40:
            return [RawDetection(1, 0.4, (20, 10, 100, 60))]
        if value < 80:
            return [RawDetection(2, 0.9, (20, 10, 100, 60))]
        return []


def _install_fake_detector(monkeypatch, tmp_path):
    model = tmp_path / "mira_exp019.onnx"
    model.write_bytes(b"fake")
    monkeypatch.setattr("mira.detector.find_model", lambda _name: model)
    monkeypatch.setattr("mira.detector.create_backend", lambda *args, **kwargs: FakeBackend())


def _write_frame(path: Path, value: int) -> None:
    image = np.full((80, 120, 3), value, dtype=np.uint8)
    assert cv2.imwrite(str(path), image)


def test_collect_writes_normalized_yolo_labels_and_manifest(monkeypatch, tmp_path):
    from mira.collect import collect

    _install_fake_detector(monkeypatch, tmp_path)
    source = tmp_path / "photos"
    source.mkdir()
    _write_frame(source / "one.jpg", 10)

    report = collect(source, tmp_path / "dataset", label_conf=0.5)

    assert report.saved_frames == 1
    label = (tmp_path / "dataset" / "labels" / "frame_000001.txt").read_text(encoding="utf-8")
    class_id, cx, cy, width, height = (float(value) for value in label.split())
    assert class_id == 1
    assert (cx, cy, width, height) == pytest.approx((0.5, 0.4375, 2 / 3, 0.625))
    manifest = json.loads((tmp_path / "dataset" / "manifest.jsonl").read_text(encoding="utf-8"))
    assert manifest["file"] == "images/frame_000001.jpg"
    assert manifest["frame_index"] == 0
    assert manifest["detections"][0]["confidence"] == 0.9
    assert manifest["uncertain"] is False
    assert (tmp_path / "dataset" / "classes.txt").read_text(encoding="utf-8").splitlines() == FakeBackend.names


def test_collect_saves_class_flips_empty_frames_and_low_confidence(monkeypatch, tmp_path):
    from mira.collect import collect

    _install_fake_detector(monkeypatch, tmp_path)
    source = tmp_path / "frames"
    source.mkdir()
    for index, value in enumerate((10, 70, 100, 30)):
        _write_frame(source / f"{index}.jpg", value)

    collect(source, tmp_path / "dataset", every=10, label_conf=0.5, min_diff=1.0)
    rows = [json.loads(line) for line in (tmp_path / "dataset" / "manifest.jsonl").read_text().splitlines()]

    assert [row["frame_index"] for row in rows] == [0, 1, 2, 3]
    assert rows[0]["uncertain"] is False
    assert "class_flip" in rows[1]["why"]
    assert "empty_after_objects" in rows[2]["why"]
    assert "confidence_in_uncertain_range" in rows[3]["why"]
    assert (tmp_path / "dataset" / "labels" / "frame_000004.txt").read_text() == ""
    queue = [json.loads(line) for line in (tmp_path / "dataset" / "review_queue.jsonl").read_text().splitlines()]
    assert [item["file"] for item in queue] == [
        "images/frame_000002.jpg",
        "images/frame_000003.jpg",
        "images/frame_000004.jpg",
    ]
    assert [item["uncertainty_score"] for item in queue] == sorted(
        (item["uncertainty_score"] for item in queue), reverse=True
    )


def test_collect_skips_near_duplicates_and_continues_numbering(monkeypatch, tmp_path):
    from mira.collect import collect

    _install_fake_detector(monkeypatch, tmp_path)
    source = tmp_path / "frames"
    source.mkdir()
    _write_frame(source / "one.jpg", 10)
    _write_frame(source / "same.jpg", 10)
    out = tmp_path / "dataset"

    first = collect(source, out, min_diff=0.05)
    original = (out / "images" / "frame_000001.jpg").read_bytes()
    second = collect(source, out, min_diff=0.05)

    assert first.saved_frames == second.saved_frames == 1
    assert sorted(path.name for path in (out / "images").glob("*.jpg")) == ["frame_000001.jpg", "frame_000002.jpg"]
    assert (out / "images" / "frame_000001.jpg").read_bytes() == original
    assert len((out / "manifest.jsonl").read_text(encoding="utf-8").splitlines()) == 2


def test_yolo_coordinate_conversion_round_trips():
    from mira.collect import box_to_yolo, yolo_to_box

    original = (12.0, 8.0, 87.0, 66.0)
    encoded = box_to_yolo(original, image_width=120, image_height=80)

    assert yolo_to_box(encoded, image_width=120, image_height=80) == pytest.approx(original)


def test_collect_reads_synthetic_video_and_honors_max_frames(monkeypatch, tmp_path):
    from mira.collect import collect

    _install_fake_detector(monkeypatch, tmp_path)
    video = tmp_path / "sample.avi"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter_fourcc(*"MJPG"), 10, (120, 80))
    assert writer.isOpened()
    for value in (10, 70, 150, 10):
        writer.write(np.full((80, 120, 3), value, dtype=np.uint8))
    writer.release()

    report = collect(video, tmp_path / "dataset", max_frames=2, min_diff=0.0)

    assert report.processed_frames == 2
    assert report.saved_frames == 2
    rows = [json.loads(line) for line in (tmp_path / "dataset" / "manifest.jsonl").read_text().splitlines()]
    assert [row["frame_index"] for row in rows] == [0, 1]


def test_collect_overwrite_restarts_generated_files(monkeypatch, tmp_path):
    from mira.collect import collect

    _install_fake_detector(monkeypatch, tmp_path)
    source = tmp_path / "photos"
    source.mkdir()
    frame = source / "one.jpg"
    _write_frame(frame, 10)
    output = tmp_path / "dataset"
    collect(source, output)
    _write_frame(frame, 70)

    collect(source, output, overwrite=True)

    rows = [json.loads(line) for line in (output / "manifest.jsonl").read_text().splitlines()]
    assert len(rows) == 1
    assert rows[0]["detections"][0]["class_id"] == 2
    assert (output / "labels" / "frame_000001.txt").read_text().startswith("2 ")


def test_check_data_passes_and_counts_empty_backgrounds(tmp_path):
    from mira.collect import check_data

    (tmp_path / "classes.txt").write_text("glass\nmetal\n", encoding="utf-8")
    (tmp_path / "images").mkdir()
    (tmp_path / "labels").mkdir()
    _write_frame(tmp_path / "images" / "background.jpg", 100)
    (tmp_path / "labels" / "background.txt").write_text("", encoding="utf-8")
    _write_frame(tmp_path / "images" / "object.jpg", 10)
    (tmp_path / "labels" / "object.txt").write_text("1 0.5 0.5 0.2 0.2\n", encoding="utf-8")

    result = check_data(tmp_path)

    assert result.is_valid is True
    assert result.background_images == 1
    assert result.labeled_images == 1
    assert result.class_counts == {"glass": 0, "metal": 1}
    assert result.verdict.startswith("PASS:")


def test_check_data_reports_backgrounds_class_balance_and_errors(tmp_path):
    from mira.collect import check_data

    (tmp_path / "classes.txt").write_text("glass\nmetal\n", encoding="utf-8")
    (tmp_path / "images").mkdir()
    (tmp_path / "labels").mkdir()
    _write_frame(tmp_path / "images" / "background.jpg", 100)
    (tmp_path / "labels" / "background.txt").write_text("", encoding="utf-8")
    _write_frame(tmp_path / "images" / "bad.jpg", 10)
    (tmp_path / "labels" / "bad.txt").write_text("2 0.5 0.5 1.2 0.2\n", encoding="utf-8")
    _write_frame(tmp_path / "images" / "bad_box.jpg", 10)
    (tmp_path / "labels" / "bad_box.txt").write_text("1 0.5 0.5 1.2 0.2\n", encoding="utf-8")
    _write_frame(tmp_path / "images" / "missing_label.jpg", 10)
    (tmp_path / "labels" / "orphan.txt").write_text("", encoding="utf-8")

    result = check_data(tmp_path)

    assert result.is_valid is False
    assert result.background_images == 1
    assert result.class_counts == {"glass": 0, "metal": 0}
    assert any("class id" in error.lower() for error in result.errors)
    assert any("outside 0..1" in error.lower() for error in result.errors)
    assert any("no matching image" in error.lower() for error in result.errors)
    assert any("no matching label" in error.lower() for error in result.errors)
    assert "FAIL" in result.verdict


def test_evaluate_on_folder_computes_per_class_precision_recall_and_ap(tmp_path):
    from mira.collect import evaluate_on_folder

    images = tmp_path / "images"
    labels = tmp_path / "labels"
    images.mkdir()
    labels.mkdir()
    _write_frame(images / "sample.jpg", 10)
    (labels / "sample.txt").write_text("0 0.5 0.5 0.5 0.5\n1 0.25 0.25 0.2 0.2\n", encoding="utf-8")

    class FakeEvaluator:
        names = ["glass", "metal"]

        def stream(self, _images_dir, **_kwargs):
            yield Result(
                [
                    Detection(0, "glass", 0.9, (30, 20, 90, 60)),
                    Detection(0, "glass", 0.8, (0, 0, 5, 5)),
                ],
                (80, 120),
                source=str(images / "sample.jpg"),
            )

    scores = evaluate_on_folder(FakeEvaluator(), images, labels, iou=0.5)

    assert scores["glass"]["precision"] == 0.5
    assert scores["glass"]["recall"] == 1.0
    assert scores["glass"]["f1"] == 2 / 3
    assert scores["glass"]["ap50"] == 1.0
    assert scores["metal"]["precision"] == 0.0
    assert scores["metal"]["recall"] == 0.0
    assert scores["metal"]["ap50"] == 0.0
