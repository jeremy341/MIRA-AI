from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


def _make_dataset(root: Path, count: int = 20) -> None:
    (root / "images").mkdir(parents=True)
    (root / "labels").mkdir()
    (root / "classes.txt").write_text("glass\nmetal\npaper\nplastic\ntrash\n", encoding="utf-8")
    for index in range(count):
        (root / "images" / f"image_{index:03}.jpg").write_bytes(b"image")
        (root / "labels" / f"image_{index:03}.txt").write_text(f"{index % 5} 0.5 0.5 0.2 0.2\n", encoding="utf-8")


def test_split_is_deterministic_and_copies_without_touching_source(tmp_path):
    from mira.finetune import create_split

    data = tmp_path / "dataset"
    run = tmp_path / "run"
    _make_dataset(data)

    first = create_split(data, run / "first", val_fraction=0.25, seed=17)
    second = create_split(data, run / "second", val_fraction=0.25, seed=17)

    assert first == second
    assert len(first["train"]) == 15
    assert len(first["val"]) == 5
    assert (run / "first" / "images" / "train" / Path(first["train"][0]).name).exists()
    assert not (run / "first" / "images" / "train" / Path(first["train"][0]).name).is_symlink()
    assert len(list((data / "images").iterdir())) == 20


def test_finetune_trains_exports_copies_and_writes_comparable_report(monkeypatch, tmp_path, capsys):
    from mira.finetune import finetune_dataset

    data = tmp_path / "dataset"
    _make_dataset(data)
    base = tmp_path / "mira_exp019.pt"
    base.write_bytes(b"base")
    copied = tmp_path / "models"
    monkeypatch.setattr("mira.finetune.find_model", lambda _name: base)
    monkeypatch.setattr("mira.finetune.user_models_dir", lambda: copied)

    calls = []

    class FakeYOLO:
        def __init__(self, path, **kwargs):
            self.path = Path(path)
            calls.append(("init", str(path), kwargs))

        def train(self, **kwargs):
            calls.append(("train", kwargs))
            weights = Path(kwargs["project"]) / kwargs["name"] / "weights"
            weights.mkdir(parents=True)
            (weights / "best.pt").write_bytes(b"trained")

        def export(self, **kwargs):
            calls.append(("export", kwargs))
            exported = self.path.with_suffix(".onnx")
            exported.write_bytes(b"onnx")
            return str(exported)

    monkeypatch.setitem(sys.modules, "ultralytics", SimpleNamespace(YOLO=FakeYOLO))
    monkeypatch.setattr(
        "mira.finetune.Detector",
        lambda model, **kwargs: SimpleNamespace(
            model_name=str(model), names=["glass", "metal", "paper", "plastic", "trash"]
        ),
    )
    monkeypatch.setattr(
        "mira.finetune.evaluate_on_folder",
        lambda detector, images, labels: {"glass": {"precision": 1.0, "recall": 0.5, "f1": 2 / 3, "ap50": 0.5}},
    )

    result = finetune_dataset(
        data, model="exp019", epochs=2, imgsz=64, batch=4, name="my_bin", run_root=tmp_path / "runs"
    )

    report = json.loads(result.report_path.read_text(encoding="utf-8"))
    assert report["train_images"] == 16
    assert report["val_images"] == 4
    assert sum(report["class_counts"]["train"].values()) == 16
    assert sum(report["class_counts"]["val"].values()) == 4
    assert report["finetuned_metrics"]["glass"]["ap50"] == 0.5
    assert report["base_metrics"]["glass"]["precision"] == 1.0
    assert (copied / "mira_custom_my_bin.pt").read_bytes() == b"trained"
    assert (copied / "mira_custom_my_bin.onnx").read_bytes() == b"onnx"
    assert (result.run_dir / "dataset.yaml").exists()
    train_kwargs = next(rest[0] for kind, *rest in calls if kind == "train")
    assert train_kwargs["epochs"] == 2
    assert train_kwargs["imgsz"] == 64
    assert train_kwargs["batch"] == 4
    assert train_kwargs["seed"] == 0
    assert train_kwargs["device"] is None
    assert "fewer than 30" in capsys.readouterr().err


def test_finetune_refuses_fewer_than_twenty_labeled_images_without_force(monkeypatch, tmp_path):
    from mira.finetune import finetune_dataset

    data = tmp_path / "dataset"
    _make_dataset(data, count=19)

    from mira.exceptions import DatasetError

    with pytest.raises(DatasetError, match="20 labeled images"):
        finetune_dataset(data, run_root=tmp_path / "runs")
