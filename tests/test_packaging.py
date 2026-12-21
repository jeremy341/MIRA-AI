"""Packaging checks that do not build or install the distribution."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HEAVY_CORE_DEPENDENCIES = {
    "fastapi",
    "lap",
    "pyarrow",
    "python-multipart",
    "pydantic",
    "tensorflow",
    "torch",
    "torchvision",
    "ultralytics",
    "uvicorn",
    "websockets",
}


def _metadata() -> dict:
    import tomllib

    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def _requirement_names(requirements: list[str]) -> set[str]:
    return {re.split(r"[<>=!~;\[]", requirement, maxsplit=1)[0].lower() for requirement in requirements}


def test_core_dependencies_and_extras_are_split_by_feature():
    project = _metadata()["project"]
    dependencies = _requirement_names(project["dependencies"])
    optional = project["optional-dependencies"]

    assert dependencies == {"numpy", "opencv-python", "pyyaml", "pillow", "psutil", "onnxruntime"}
    assert dependencies.isdisjoint(HEAVY_CORE_DEPENDENCIES)
    assert {"torch", "dashboard", "train", "all", "dev"}.issubset(optional)
    assert {"ultralytics", "torch", "torchvision", "lap"}.issubset(_requirement_names(optional["torch"]))
    assert {"fastapi", "uvicorn", "websockets", "python-multipart", "pydantic", "torch"}.issubset(
        _requirement_names(optional["dashboard"])
    )
    assert "pyarrow" in _requirement_names(optional["train"])
    assert "tensorflow" in optional
    assert "mira-ai[torch,dashboard,train,analysis,tensorflow]" in optional["all"]
    assert "mira-ai[torch,dashboard,train,analysis]" in optional["dev"]
    assert not any(dependency == "mira-ai[all]" or "tensorflow" in dependency for dependency in optional["dev"])


def test_package_data_patterns_exist_on_disk():
    package_data = _metadata()["tool"]["setuptools"]["package-data"]

    assert "assets/models/detection/*.onnx" in package_data["mira"]
    assert "py.typed" in package_data["mira"]
    assert (ROOT / "mira" / "assets" / "models" / "detection" / "mira_exp019.yaml").is_file()

    for package, patterns in package_data.items():
        package_dir = ROOT.joinpath(*package.split("."))
        for pattern in patterns:
            if pattern.startswith("frontend/") and not (package_dir / "frontend").exists():
                continue
            if pattern.startswith("frontend/dist/") and not (package_dir / "frontend" / "dist").exists():
                continue
            assert any(path.is_file() for path in package_dir.glob(pattern)), f"No files for {package}: {pattern}"


def test_bundled_pytorch_weights_keep_defaults_and_exp020_without_exp018():
    patterns = _metadata()["tool"]["setuptools"]["package-data"]["mira"]
    package = ROOT / "mira"
    pt_weights = {file.name for pattern in patterns for file in package.glob(pattern) if file.suffix == ".pt"}
    assert pt_weights == {"mira_exp014.pt", "mira_exp019.pt", "mira_exp020.pt"}


def test_exp020_is_a_bundled_selectable_pt_model_without_changing_the_default(monkeypatch, tmp_path):
    import yaml

    from mira import model_store
    from mira.cli.inference import AVAILABLE_MODELS

    monkeypatch.setattr(model_store, "DETECTION_DIR", tmp_path)
    monkeypatch.setenv("MIRA_MODELS_DIR", str(tmp_path))
    path = model_store.find_model("EXP-020")
    assert path == model_store.bundled_models_dir() / "mira_exp020.pt"
    assert AVAILABLE_MODELS[path.name]["category"] == "detection"
    assert model_store.DEFAULT_MODEL == "mira_exp019"
    metadata = yaml.safe_load(path.with_suffix(".yaml").read_text(encoding="utf-8"))
    assert metadata["model_file"] == path.name and metadata["input_size"] == 640
    assert metadata["benchmark"]["images"] == 805
    assert metadata["benchmark"]["tp"] == 771
    assert not metadata.get("exports")


def test_cli_help_does_not_import_optional_runtime_packages():
    code = r"""
import builtins
import json
import sys

blocked = {"fastapi", "lap", "pyarrow", "tensorflow", "torch", "torchvision", "ultralytics", "uvicorn", "websockets", "multipart", "pydantic"}
attempts = []
real_import = builtins.__import__

def blocked_import(name, *args, **kwargs):
    if name.partition(".")[0] in blocked:
        attempts.append(name)
        raise ModuleNotFoundError(name=name)
    return real_import(name, *args, **kwargs)

builtins.__import__ = blocked_import
import mira
import mira.inference_engine
import mira.cli.inference
from mira.cli import main
sys.argv = ["mira", "--help"]
try:
    main()
except SystemExit as error:
    assert error.code == 0
assert attempts == [], json.dumps(attempts)
"""
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        check=False,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "usage: mira" in result.stdout.lower()


def test_yolo_backend_missing_extra_has_install_hint(monkeypatch, tmp_path):
    import builtins

    from mira.backends.yolo import UltralyticsBackend
    from mira.exceptions import ModelError

    real_import = builtins.__import__

    def block_ultralytics(name, *args, **kwargs):
        if name.partition(".")[0] == "ultralytics":
            raise ModuleNotFoundError(name=name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", block_ultralytics)
    with pytest.raises(ModelError) as error:
        UltralyticsBackend(tmp_path / "model.pt")

    assert str(error.value) == 'This model requires the torch extra. Install it with: pip install "mira-ai[torch]".'


def test_live_engine_missing_extra_has_install_hint(monkeypatch, tmp_path):
    import builtins

    from mira.exceptions import ModelError
    from mira.inference_engine import InferenceEngine
    import mira.inference_engine as inference_engine

    model_path = tmp_path / "model.pt"
    model_path.touch()
    monkeypatch.setattr(inference_engine, "DETECTION_DIR", tmp_path)
    real_import = builtins.__import__

    def block_ultralytics(name, *args, **kwargs):
        if name.partition(".")[0] == "ultralytics":
            raise ModuleNotFoundError(name=name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", block_ultralytics)
    with pytest.raises(ModelError) as error:
        InferenceEngine("model.pt")

    assert (
        str(error.value) == 'The live command requires the torch extra. Install it with: pip install "mira-ai[torch]".'
    )


def test_dashboard_missing_extra_has_one_line_install_hint(monkeypatch, capsys):
    import builtins
    from argparse import Namespace

    from mira.cli.dashboard import cmd_dashboard

    real_import = builtins.__import__

    def block_dashboard_dependencies(name, *args, **kwargs):
        if name.partition(".")[0] in {"uvicorn", "fastapi", "pydantic", "websockets", "multipart", "ultralytics"}:
            raise ModuleNotFoundError(name=name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", block_dashboard_dependencies)
    with pytest.raises(SystemExit) as error:
        cmd_dashboard(Namespace(host="127.0.0.1", port=8000))

    assert error.value.code == 1
    assert capsys.readouterr().out.strip() == (
        'Dashboard support requires the dashboard extra. Install it with: pip install "mira-ai[dashboard]".'
    )


def test_training_missing_extra_has_install_hint(monkeypatch):
    import builtins

    from mira.exceptions import PipelineError
    from mira.pipeline.strategies import YOLOStrategy

    real_import = builtins.__import__

    def block_ultralytics(name, *args, **kwargs):
        if name.partition(".")[0] == "ultralytics":
            raise ModuleNotFoundError(name=name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", block_ultralytics)
    with pytest.raises(PipelineError) as error:
        YOLOStrategy().train(None)

    assert str(error.value) == 'YOLO training requires the train extra. Install it with: pip install "mira-ai[train]".'


def test_classifier_training_missing_extra_has_install_hint(monkeypatch):
    import builtins

    from mira.exceptions import PipelineError
    from mira.pipeline.strategies import ClassifierStrategy

    real_import = builtins.__import__

    def block_tensorflow(name, *args, **kwargs):
        if name.partition(".")[0] == "tensorflow":
            raise ModuleNotFoundError(name=name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", block_tensorflow)
    with pytest.raises(PipelineError) as error:
        ClassifierStrategy().train(None)

    assert str(error.value) == (
        'Classifier training requires the tensorflow extra. Install it with: pip install "mira-ai[tensorflow]".'
    )


def test_models_command_lists_bundled_onnx_without_torch(monkeypatch, tmp_path, capsys):
    from argparse import Namespace

    from mira import model_store
    from mira.cli.system import cmd_models

    (tmp_path / "mira_exp019.onnx").write_bytes(b"onnx")
    monkeypatch.setattr(model_store, "_search_dirs", lambda: [("bundled", tmp_path)])

    cmd_models(Namespace())

    output = capsys.readouterr().out
    assert "mira_exp019.onnx" in output
    assert "onnx" in output.lower()


@pytest.mark.parametrize(
    ("has_yolo", "expected_suffix"),
    [(False, ".onnx"), (True, ".pt")],
)
def test_find_model_prefers_backend_available_suffix(monkeypatch, tmp_path, has_yolo, expected_suffix):
    from mira import model_store

    monkeypatch.setattr(model_store, "_search_dirs", lambda: [("bundled", tmp_path)])
    monkeypatch.setattr(model_store, "_has_yolo_backend", lambda: has_yolo)
    (tmp_path / "mira_exp123.onnx").touch()
    (tmp_path / "mira_exp123.pt").touch()

    assert model_store.find_model("exp123").suffix == expected_suffix
