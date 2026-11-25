from __future__ import annotations

import json

import cv2
import numpy as np
import pytest

from mira.backends.base import RawDetection


class FakeBackend:
    names = ["glass", "metal", "paper", "plastic", "trash"]
    imgsz = 64

    def predict(self, image_bgr, conf, iou):
        if int(image_bgr[0, 0, 0]) < 20:
            return [RawDetection(1, 0.9, (20, 10, 100, 60))]
        return []


def _setup_fake_detector(monkeypatch, tmp_path):
    model = tmp_path / "mira_exp019.onnx"
    model.write_bytes(b"fake")
    monkeypatch.setattr("mira.detector.find_model", lambda _name: model)
    monkeypatch.setattr("mira.detector.create_backend", lambda *args, **kwargs: FakeBackend())


def test_collect_and_evaluate_cli_commands(monkeypatch, capsys, tmp_path):
    from mira.cli import main

    _setup_fake_detector(monkeypatch, tmp_path)
    source = tmp_path / "photos"
    source.mkdir()
    assert cv2.imwrite(str(source / "one.jpg"), np.full((80, 120, 3), 10, dtype=np.uint8))
    output = tmp_path / "dataset"
    monkeypatch.setattr("sys.argv", ["mira", "collect", str(source), "--out", str(output)])

    main()

    assert "Collected 1 of 1 frames" in capsys.readouterr().out
    metrics_path = tmp_path / "metrics.json"
    monkeypatch.setattr(
        "sys.argv",
        ["mira", "evaluate", "--data", str(output), "--model", "exp019", "--json", str(metrics_path)],
    )

    main()

    assert "| metal | 100.0% | 100.0%" in capsys.readouterr().out
    assert json.loads(metrics_path.read_text(encoding="utf-8"))["metal"]["ap50"] == 1.0


def test_check_data_cli_exits_with_error_for_invalid_data(monkeypatch, capsys, tmp_path):
    from mira.cli import main

    (tmp_path / "images").mkdir()
    (tmp_path / "labels").mkdir()
    monkeypatch.setattr("sys.argv", ["mira", "check-data", str(tmp_path)])

    with pytest.raises(SystemExit) as error:
        main()

    assert error.value.code == 1
    assert "FAIL:" in capsys.readouterr().out
