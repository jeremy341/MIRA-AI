"""`mira detect` and `mira pull`, run through the real argument parser with a fake model."""

from __future__ import annotations

import csv
import io
import json

import cv2
import numpy as np
import pytest

from mira.backends.base import RawDetection
from mira.cli import main


class FakeBackend:
    names = ["glass", "metal", "paper", "plastic", "trash"]
    imgsz = 640

    def predict(self, image_bgr, conf, iou):
        return [RawDetection(1, 0.8, (2, 2, 30, 30)), RawDetection(3, 0.6, (40, 10, 60, 40))]


@pytest.fixture(autouse=True)
def fake_model(monkeypatch, tmp_path):
    model = tmp_path / "mira_exp019.onnx"
    model.write_bytes(b"x")
    monkeypatch.setattr("mira.detector.find_model", lambda name: model)
    monkeypatch.setattr("mira.detector.create_backend", lambda *a, **k: FakeBackend())


def run(monkeypatch, *argv):
    monkeypatch.setattr("sys.argv", ["mira", *argv])
    main()


@pytest.fixture
def photos(tmp_path):
    folder = tmp_path / "photos"
    folder.mkdir()
    for name in ("a.jpg", "b.jpg"):
        cv2.imwrite(str(folder / name), np.full((80, 120, 3), 200, dtype=np.uint8))
    return folder


def test_detect_folder_saves_annotated_images_and_json(monkeypatch, capsys, photos, tmp_path):
    out_dir, report = tmp_path / "out", tmp_path / "report.json"
    run(monkeypatch, "detect", str(photos), "--save", str(out_dir), "--json", str(report))
    captured = capsys.readouterr().out
    assert "a.jpg: 2 objects (metal 1, plastic 1)" in captured and "Done: 2 frames, 4 objects" in captured
    assert sorted(p.name for p in out_dir.iterdir()) == ["a_mira.jpg", "b_mira.jpg"]
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["totals"]["metal"] == 2 and len(data["results"]) == 2


def test_detect_csv_to_stdout_keeps_stdout_clean(monkeypatch, capsys, photos):
    run(monkeypatch, "detect", str(photos / "a.jpg"), "--csv", "-")
    captured = capsys.readouterr()
    rows = list(csv.DictReader(io.StringIO(captured.out)))
    assert [r["class_name"] for r in rows] == ["metal", "plastic"]
    assert "Model mira_exp019.onnx" in captured.err  # the progress text goes to stderr


def test_detect_video_with_stride_writes_a_video(monkeypatch, capsys, tmp_path):
    clip = tmp_path / "clip.avi"
    writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"MJPG"), 10, (64, 48))
    for _ in range(6):
        writer.write(np.zeros((48, 64, 3), dtype=np.uint8))
    writer.release()
    run(monkeypatch, "detect", str(clip), "--stride", "2", "--track", "--save", str(tmp_path / "v"))
    assert "Done: 3 frames" in capsys.readouterr().out
    assert (tmp_path / "v" / "clip_mira.mp4").exists()


def test_detect_errors_are_clear(monkeypatch, capsys, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(SystemExit):
        run(monkeypatch, "detect", str(empty))
    assert "No images or frames found" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        run(monkeypatch, "detect", str(tmp_path), "--json", "-", "--csv", "-")
    with pytest.raises(SystemExit):
        run(monkeypatch, "detect", str(tmp_path / "missing.mp4"))


def test_pull_reports_the_download(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr("mira.model_store.pull", lambda name, force=False, progress=None: tmp_path / f"{name}.pt")
    monkeypatch.setenv("MIRA_MODELS_DIR", str(tmp_path))
    run(monkeypatch, "pull", "exp019", "exp018")
    output = capsys.readouterr().out
    assert "exp019:" in output and "exp018:" in output and str(tmp_path) in output
