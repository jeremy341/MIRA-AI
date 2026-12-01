# Tests for MIRA research pipeline modules.

import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, call

import pytest
import yaml

_project_root = Path(__file__).resolve().parent.parent


def test_mira_yaml_exists():
    assert Path(_project_root, "mira.yaml").is_file()


def test_config_loads_classes():
    from mira.config import CLASS_NAMES, NUM_CLASSES

    assert CLASS_NAMES == ["glass", "metal", "paper", "plastic", "trash"]
    assert NUM_CLASSES == 5


def test_config_loads_thresholds():
    from mira.config import REJECT_THRESHOLD

    assert isinstance(REJECT_THRESHOLD, float)
    assert 0 < REJECT_THRESHOLD < 1


def test_project_config_returns_dict():
    from mira.config import get_project_config

    cfg = get_project_config()
    assert isinstance(cfg, dict) or hasattr(cfg, "get")
    assert "classes" in cfg
    assert "training" in cfg
    assert "inference" in cfg


def test_register_command():
    from mira.pipeline.registry import get_commands, register_command, _COMMANDS

    @register_command("test_cmd_pytest", "A test command")
    def _dummy(args):
        pass

    try:
        commands = get_commands()
        assert "test_cmd_pytest" in commands
        assert commands["test_cmd_pytest"].help_text == "A test command"
    finally:
        _COMMANDS.pop("test_cmd_pytest", None)


def test_model_adapters_keep_registration_order():
    from mira.pipeline.registry import get_model_adapters

    assert tuple(get_model_adapters()) == ("yolo_pt", "yolo_tflite", "third_party")


def test_training_pipeline_returns_strategy_result_unchanged(monkeypatch):
    from mira.pipeline import train as training_module
    from mira.pipeline.strategies import TrainConfig, TrainResult

    expected = TrainResult(
        name="run-1",
        model_path="runs/run-1/weights/last.pt",
        best_path="runs/run-1/weights/best.pt",
        epochs=3,
        metrics={"map50": 0.8},
        duration_seconds=12.5,
        exported=["runs/run-1/model.onnx"],
    )

    class Strategy:
        def train(self, config):
            return expected

    monkeypatch.setattr(training_module, "get_strategy", lambda _task: Strategy())

    result = training_module.TrainingPipeline().train("detection", TrainConfig())

    assert result is expected
    assert result.exported == ["runs/run-1/model.onnx"]


def test_model_export_keeps_format_options_and_result_order(monkeypatch):
    import sys

    from mira.pipeline.train import TrainingPipeline

    model = MagicMock()
    model.export.side_effect = ["first.tflite", "second.tflite", "third.onnx", "fourth.engine"]
    monkeypatch.setitem(sys.modules, "ultralytics", SimpleNamespace(YOLO=lambda _path: model))

    exported = TrainingPipeline().export_model(
        "model.pt",
        ["tflite-int8", "tflite_fp32", "onnx", "tensorrt", "unknown"],
        dataset="data.yaml",
    )

    assert exported == ["first.tflite", "second.tflite", "third.onnx", "fourth.engine"]
    assert model.export.call_args_list == [
        call(format="tflite", int8=True, data="data.yaml"),
        call(format="tflite", int8=False),
        call(format="onnx"),
        call(format="engine", quantize=True, imgsz=640, workspace=4),
    ]


def test_discover_loads_yaml_files():
    from mira.pipeline.dataset import DatasetRegistry

    reg = DatasetRegistry()
    count = reg.discover()
    assert count >= 3


def test_list_sources_returns_dicts():
    from mira.pipeline.dataset import DatasetRegistry

    reg = DatasetRegistry()
    reg.discover()
    sources = reg.list_sources()
    assert len(sources) >= 3
    for s in sources:
        assert "key" in s
        assert "name" in s
        assert "exists" in s
        assert isinstance(s["exists"], bool)


def test_get_source_by_key():
    from mira.pipeline.dataset import DatasetRegistry

    reg = DatasetRegistry()
    reg.discover()
    src = reg.get_source("roboflow")
    assert src.key == "roboflow"


def test_get_source_unknown_raises():
    from mira.pipeline.dataset import DatasetRegistry

    reg = DatasetRegistry()
    reg.discover()
    with pytest.raises(KeyError, match="nonexistent"):
        reg.get_source("nonexistent")


def test_yaml_descriptors_valid():
    registry_dir = Path(_project_root) / "datasets" / "registry"
    yaml_files = sorted(registry_dir.glob("*.yaml"))
    assert len(yaml_files) >= 3
    for yf in yaml_files:
        data = yaml.safe_load(yf.read_text())
        assert "key" in data, f"{yf.name} missing 'key'"
        assert "name" in data, f"{yf.name} missing 'name'"
        assert "source_format" in data, f"{yf.name} missing 'source_format'"


def test_discover_finds_models():
    from mira.pipeline.models import ModelRegistry

    reg = ModelRegistry()
    count = reg.discover()
    assert isinstance(count, int)
    assert count >= 0


def test_detection_dataclass():
    from mira.pipeline.models import Detection

    det = Detection(class_id=0, class_name="glass", confidence=0.95, bbox=(10, 20, 100, 200))
    d = det.to_dict()
    assert d["class_id"] == 0
    assert d["class_name"] == "glass"
    assert d["confidence"] == 0.95
    assert d["bbox"] == [10, 20, 100, 200]


def test_third_party_adapter():
    from mira.pipeline.models import ThirdPartyAdapter

    with tempfile.NamedTemporaryFile(suffix=".tflite") as f:
        adapter = ThirdPartyAdapter(path=f.name, name="test_model")
        assert adapter.name == "test_model"
        assert adapter.model_type == "third_party"


def test_per_class_metrics():
    from mira.pipeline.benchmark import PerClassMetrics

    m = PerClassMetrics(tp=10, fp=2, fn=3)
    assert abs(m.precision - 10 / 12) < 1e-9
    assert abs(m.recall - 10 / 13) < 1e-9
    expected_f1 = 2 * (10 / 12) * (10 / 13) / ((10 / 12) + (10 / 13))
    assert abs(m.f1 - expected_f1) < 1e-9


def test_per_class_metrics_zero():
    from mira.pipeline.benchmark import PerClassMetrics

    m = PerClassMetrics(tp=0, fp=0, fn=0)
    assert m.precision == 0.0
    assert m.recall == 0.0
    assert m.f1 == 0.0


def test_benchmark_result_serialization():
    from mira.pipeline.benchmark import BenchmarkResult, PerClassMetrics

    result = BenchmarkResult(
        model_name="test_model",
        model_path="/fake/model.pt",
        model_type=".pt",
        total_images=100,
        per_class={"glass": PerClassMetrics(tp=80, fp=5, fn=10)},
        overall_f1=0.85,
        overall_precision=0.90,
        overall_recall=0.80,
        avg_latency_ms=42.5,
        total_detections=85,
    )
    d = result.to_dict()
    assert d["model_name"] == "test_model"
    assert d["total_images"] == 100
    assert d["per_class"]["glass"]["tp"] == 80
    assert d["overall_f1"] == 0.85
    assert "errors" in d


def test_comparison_table():
    from mira.pipeline.benchmark import BenchmarkResult, ModelBenchmark

    results = [
        BenchmarkResult(model_name="model_a", model_path="/a.pt", model_type=".pt", overall_f1=0.9),
        BenchmarkResult(model_name="model_b", model_path="/b.pt", model_type=".pt", overall_f1=0.7),
    ]
    table = ModelBenchmark.comparison_table(results)
    assert isinstance(table, str)
    assert "model_a" in table
    assert "model_b" in table


def test_default_config():
    from mira.pipeline.strategies import TrainConfig

    cfg = TrainConfig()
    assert cfg.model == "mira_exp014.pt"
    assert cfg.epochs == 120
    assert cfg.batch_size == 32
    assert cfg.imgsz == 640
    assert cfg.patience == 30
    assert cfg.amp is True


def test_config_from_yaml():
    from mira.pipeline.strategies import TrainConfig

    with tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False) as f:
        yaml.dump(
            {
                "name": "test_exp",
                "model": "yolov8n.pt",
                "epochs": 50,
                "batch_size": 16,
                "imgsz": 320,
                "dataset": "datasets/test/data.yaml",
            },
            f,
        )
        f.flush()

        cfg = TrainConfig.from_yaml(f.name)
        assert cfg.name == "test_exp"
        assert cfg.model == "yolov8n.pt"
        assert cfg.epochs == 50
        assert cfg.batch_size == 16
        assert cfg.imgsz == 320

    Path(f.name).unlink()


def test_exception_hierarchy():
    from mira.exceptions import MiraError, ConfigError, ModelError, DatasetError, CameraError, PipelineError

    assert issubclass(ConfigError, MiraError)
    assert issubclass(ModelError, MiraError)
    assert issubclass(DatasetError, MiraError)
    assert issubclass(CameraError, MiraError)
    assert issubclass(PipelineError, MiraError)
    assert issubclass(ConfigError, Exception)


def test_config_roundtrip():
    from mira.pipeline.strategies import TrainConfig

    original = TrainConfig(name="roundtrip", epochs=25, batch_size=8)
    data = {f.name: getattr(original, f.name) for f in original.__dataclass_fields__.values()}
    loaded = TrainConfig(**data)
    assert loaded.name == original.name
    assert loaded.epochs == original.epochs
    assert loaded.batch_size == original.batch_size
    assert loaded.imgsz == original.imgsz
    assert loaded.model == original.model
