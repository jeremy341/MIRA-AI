from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from mira.cli import main
from mira.exceptions import ConfigError
from mira.pipeline.strategies import TrainConfig, YOLOStrategy
from mira.pipeline.training_data import load_detection_training_classes


def _write_dataset(tmp_path, **overrides):
    path = tmp_path / "dataset.yaml"
    path.write_text(
        yaml.safe_dump({"train": "images/train", "val": "images/val", "names": ["square", "circle"], **overrides}),
        encoding="utf-8",
    )
    return path


def test_custom_labels_use_numeric_class_id_order(tmp_path):
    path = _write_dataset(tmp_path, names={"1": "circle", "0": "square"}, nc=2)
    assert load_detection_training_classes(path) == ["square", "circle"]


@pytest.mark.parametrize(
    ("override", "match"),
    [
        ({"names": {0: "square", 2: "circle"}}, "consecutive"),
        ({"names": ["square", "SQUARE"]}, "duplicate"),
        ({"names": ["square", ""]}, "non-empty class labels"),
        ({"nc": 5}, "does not match"),
        ({"val": None}, "must declare.*'val'"),
        ({"download": "external-hook"}, "must not include a download hook"),
    ],
)
def test_invalid_custom_dataset_rejected(tmp_path, override, match):
    with pytest.raises(ConfigError, match=match):
        load_detection_training_classes(_write_dataset(tmp_path, **override))


def test_dataset_from_training_config_uses_generic_starter_unless_explicit(tmp_path):
    config = tmp_path / "training.yaml"
    config.write_text("dataset: custom.yaml\n")
    assert TrainConfig.from_yaml(config, custom_detection_dataset=False).model == "yolo11n.pt"
    config.write_text("dataset: custom.yaml\nmodel: mira_exp014.pt\n")
    assert TrainConfig.from_yaml(config, custom_detection_dataset=False).model == "mira_exp014.pt"


def test_cli_dry_run_prints_custom_labels_and_auto_keeps_dataset(tmp_path, capsys, monkeypatch):
    path = _write_dataset(tmp_path)
    monkeypatch.setattr("src.deploy.detect_hardware", lambda: SimpleNamespace(has_cuda=False))
    monkeypatch.setattr("sys.argv", ["mira", "train", "--dataset", str(path), "--auto", "--dry-run"])
    main()
    output = capsys.readouterr().out
    assert "model: yolo11n.pt" in output
    assert f"dataset: {path}" in output
    assert "classes: square, circle" in output


def test_run_metadata_uses_actual_trainer_directory_and_checkpoint_labels(tmp_path, monkeypatch):
    import sys

    run = tmp_path / "actual-run"
    best = run / "weights" / "best.pt"
    best.parent.mkdir(parents=True)
    best.write_bytes(b"fixture")
    last = best.with_name("last.pt")

    class TrainerModel:
        names = {1: "circle", 0: "square"}
        trainer = SimpleNamespace(save_dir=run, best=best, last=last)

        def train(self, **kwargs):
            return SimpleNamespace()

    monkeypatch.setitem(sys.modules, "ultralytics", SimpleNamespace(YOLO=lambda _: TrainerModel()))
    result = YOLOStrategy().train(TrainConfig(project=str(tmp_path), name="requested", imgsz=320))
    assert result.best_path == str(best)
    assert result.model_path == str(last)
    metadata = Path(result.model_metadata_path)
    assert metadata == best.with_suffix(".yaml")
    data = yaml.safe_load(metadata.read_text())
    assert data["class_names"] == ["square", "circle"]
    assert (data["task"], data["runtime"], data["imgsz"]) == ("detection", "ultralytics", 320)
