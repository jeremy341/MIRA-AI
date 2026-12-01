"""`mira sort` through the real argument parser, with a fake model and a generated video."""

from __future__ import annotations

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
        return [RawDetection(0, 0.9, (5, 5, 40, 40))]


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
def clip(tmp_path):
    path = tmp_path / "clip.avi"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10, (96, 64))
    for _ in range(8):
        writer.write(np.full((64, 96, 3), 100, dtype=np.uint8))
    writer.release()
    return path


def test_sort_replays_a_video_and_writes_log_report_and_video(monkeypatch, capsys, clip, tmp_path):
    log, report, video = tmp_path / "events.jsonl", tmp_path / "report.json", tmp_path / "out" / "sorted.mp4"
    run(monkeypatch, "sort", str(clip), "--log", str(log), "--report", str(report), "--save-video", str(video))
    output = capsys.readouterr().out
    assert "object 1 glass sort -> bin_1" in output
    assert "Objects decided:  1" in output and "The driver is simulated" in output
    events = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert [e["type"] for e in events] == ["decision", "command"]
    summary = json.loads(report.read_text(encoding="utf-8"))
    assert summary["per_bin"] == {"bin_1": 1} and summary["driver"] == "simulated" and summary["frames"] == 8
    assert video.exists() and video.stat().st_size > 0


def test_sort_uses_a_policy_file(monkeypatch, capsys, clip, tmp_path):
    policy = tmp_path / "policy.yaml"
    policy.write_text("bins: {glass: left_chute}\nmin_frames: 2\n", encoding="utf-8")
    run(monkeypatch, "sort", str(clip), "--policy", str(policy), "--max-frames", "4")
    assert "-> left_chute" in capsys.readouterr().out


def test_print_policy_needs_no_source(monkeypatch, capsys):
    run(monkeypatch, "sort", "--print-policy")
    printed = capsys.readouterr().out
    assert "bins:" in printed and "min_frames: 3" in printed


def test_sort_errors_are_clear(monkeypatch, capsys, clip, tmp_path):
    with pytest.raises(SystemExit):
        run(monkeypatch, "sort")
    assert "Give a source" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        run(monkeypatch, "sort", str(clip), "--driver", "magic")
    assert "Unknown driver" in capsys.readouterr().err
    bad = tmp_path / "bad.yaml"
    bad.write_text("min_frames: 0\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        run(monkeypatch, "sort", str(clip), "--policy", str(bad))
    assert "min_frames" in capsys.readouterr().err
