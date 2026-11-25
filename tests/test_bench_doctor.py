from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


def test_optional_extra_import_failure_is_a_warning_with_exact_install_hint():
    from mira.cli import system

    def blocked_import(name):
        if name == "tensorflow":
            raise ImportError("blocked for test")
        return object()

    checks = system._dependency_checks(import_module=blocked_import, version_for=lambda _name: "1.2.3")
    train = next(check for check in checks if check["name"] == "Optional extra train")

    assert train["status"] == "WARN"
    assert train["required"] is False
    assert 'pip install "mira-ai[train]"' in train["message"]


def test_doctor_json_file_contains_checks_and_verdict(tmp_path, monkeypatch):
    from mira.cli import system

    report = {
        "checks": [{"status": "WARN", "name": "Optional extra train", "required": False, "message": "missing"}],
        "verdict": "ISSUES FOUND",
        "exit_code": 0,
    }
    monkeypatch.setattr(system, "build_doctor_report", lambda camera=None: report)
    output = tmp_path / "doctor.json"

    system.cmd_doctor(argparse.Namespace(camera=None, json_path=str(output)))

    assert json.loads(output.read_text(encoding="utf-8")) == report


def test_doctor_exits_one_only_for_required_failures(monkeypatch):
    from mira.cli import system

    warning = {
        "checks": [{"status": "WARN", "name": "optional", "message": "missing", "required": False}],
        "verdict": "ISSUES FOUND",
        "exit_code": 0,
    }
    monkeypatch.setattr(system, "build_doctor_report", lambda camera=None: warning)
    system.cmd_doctor(argparse.Namespace(camera=None, json_path=None))

    missing_required = {
        "checks": [{"status": "FAIL", "name": "core", "message": "missing", "required": True}],
        "verdict": "FAILED",
        "exit_code": 1,
    }
    monkeypatch.setattr(system, "build_doctor_report", lambda camera=None: missing_required)
    with pytest.raises(SystemExit) as exit_error:
        system.cmd_doctor(argparse.Namespace(camera=None, json_path=None))

    assert exit_error.value.code == 1


def test_doctor_json_stdout_is_machine_readable(capsys, monkeypatch):
    from mira.cli import system

    report = {"machine": {}, "checks": [], "verdict": "HEALTHY", "exit_code": 0}
    monkeypatch.setattr(system, "build_doctor_report", lambda camera=None: report)

    system.cmd_doctor(argparse.Namespace(camera=None, json_path="-"))

    assert json.loads(capsys.readouterr().out) == report


def test_doctor_camera_argument_is_optional():
    from mira.cli.system import _add_doctor_args

    parser = argparse.ArgumentParser()
    _add_doctor_args(parser)

    assert parser.parse_args([]).camera is None
    assert parser.parse_args(["--camera", "2"]).camera == 2


def test_camera_check_opens_requested_index_and_releases_it(monkeypatch):
    from mira.cli import system

    calls = []

    class FakeCapture:
        def isOpened(self):
            return True

        def release(self):
            calls.append("released")

    fake_cv2 = SimpleNamespace(VideoCapture=lambda index: calls.append(index) or FakeCapture())
    monkeypatch.setitem(sys.modules, "cv2", fake_cv2)

    check = system._camera_check(3)

    assert calls == [3, "released"]
    assert check["status"] == "OK"
    assert check["name"] == "Camera 3"


def test_models_command_lists_detector_models_and_keeps_project_table(capsys, monkeypatch):
    import mira.model_store as model_store
    from mira.cli import system

    monkeypatch.setattr(
        model_store,
        "list_models",
        lambda: [SimpleNamespace(name="mira_exp019.onnx", size_mb=10.12, location="bundled", path=Path("model.onnx"))],
    )

    class FakeRegistry:
        def discover(self):
            return 1

        def list_models(self):
            return [{"label": "legacy.pt", "model_type": "YOLO", "size_mb": 5.0}]

    monkeypatch.setattr("mira.pipeline.models.ModelRegistry", FakeRegistry)
    system.cmd_models(argparse.Namespace())
    output = capsys.readouterr().out

    assert "Detector models" in output
    assert "mira_exp019.onnx" in output
    assert "bundled" in output
    assert "onnx" in output
    assert "Project model registry" in output
    assert "legacy.pt" in output
    assert "|" in output or "Label" in output
