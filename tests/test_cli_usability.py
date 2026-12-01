# How the command line behaves when something is wrong: help, typos, hints, missing files and missing terminals.

from __future__ import annotations

import argparse
import io
import re
import subprocess
import sys
from pathlib import Path

import pytest

import mira.cli as cli
from mira.cli import _help, _terminal, inference, system
from mira.exceptions import MiraError
from mira.pipeline.registry import get_commands

ROOT = Path(__file__).resolve().parents[1]


def run(monkeypatch, *argv):
    monkeypatch.setattr("sys.argv", ["mira", *argv])
    cli.main()


def exit_code(monkeypatch, *argv) -> int:
    with pytest.raises(SystemExit) as raised:
        run(monkeypatch, *argv)
    return raised.value.code


def test_every_command_is_grouped_or_hidden():
    grouped = [name for _title, names in _help.GROUPS for name in names]

    assert len(grouped) == len(set(grouped)), "a command is listed twice"
    assert set(grouped) | _help.HIDDEN == set(get_commands())


def test_help_is_grouped_and_hides_deprecated_commands(monkeypatch, capsys):
    run(monkeypatch)
    out = capsys.readouterr().out

    assert out.startswith("usage: mira <command>")
    assert "Detect and sort:" in out and "Examples:" in out
    assert not re.search(r"^\s+download\s", out, re.MULTILINE)


def test_subcommand_help_uses_the_program_name(monkeypatch, capsys):
    assert exit_code(monkeypatch, "detect", "--help") == 0

    assert capsys.readouterr().out.startswith("usage: mira detect [-h]")


@pytest.mark.parametrize(("typed", "meant"), [("detct", "detect"), ("docter", "doctor"), ("Sort", "sort")])
def test_a_typo_suggests_the_command(monkeypatch, capsys, typed, meant):
    assert exit_code(monkeypatch, typed) == 2
    captured = capsys.readouterr()

    assert f"Did you mean '{meant}'" in captured.err
    assert captured.out == ""


def _command_hints() -> list[tuple[str, str]]:
    """Every `mira ...` command that the Python sources tell a user to type."""
    hints = []
    for path in sorted((ROOT / "mira").rglob("*.py")):
        if "node_modules" in path.parts:
            continue
        for match in re.finditer(r"[`']mira ([a-z][a-z0-9-]*(?: [^`'\n]*)?)[`']", path.read_text(encoding="utf-8")):
            hints.append((path.relative_to(ROOT).as_posix(), match.group(1)))
    return hints


def test_commands_suggested_in_messages_exist():
    hints = _command_hints()
    assert any(text.startswith("pull") for _path, text in hints), "the scan found no hints"

    commands = get_commands()
    wrong = []
    for path, text in hints:
        name, *rest = text.split()
        if name not in commands:
            wrong.append(f"{path}: mira {text}")
            continue
        parser = argparse.ArgumentParser()
        if commands[name].add_args:
            commands[name].add_args(parser)
        takes_positionals = any(not action.option_strings for action in parser._actions)
        if rest and not rest[0].startswith(("-", "<")) and not takes_positionals:
            wrong.append(f"{path}: mira {text}")

    assert not wrong, wrong


def test_help_does_not_import_the_heavy_libraries():
    code = (
        "import sys; sys.argv = ['mira', '--help']\n"
        "from mira.cli import main\n"
        "try:\n    main()\nexcept SystemExit:\n    pass\n"
        "print('HEAVY', sorted({'torch', 'torchvision', 'ultralytics', 'cv2'} & set(sys.modules)))"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120)

    assert done.returncode == 0, done.stderr
    assert "HEAVY []" in done.stdout


@pytest.mark.parametrize(
    "argv",
    [
        ("detect", "no-such-photo.jpg"),
        ("detect", ""),
        ("sort", "no-such-clip.mp4"),
        ("collect", "no-such-folder", "--out", "unused"),
    ],
)
def test_a_bad_source_fails_before_the_model_loads(monkeypatch, capsys, argv):
    def no_model(*args, **kwargs):
        raise AssertionError("the model must not load for a source that cannot work")

    monkeypatch.setattr("mira.detector.create_backend", no_model)

    assert exit_code(monkeypatch, *argv) == 1
    assert capsys.readouterr().err.startswith("Error: ")


@pytest.mark.parametrize("command", ["live", "eval-yolo"])
def test_no_model_and_no_terminal_fails_at_once(monkeypatch, capsys, command):
    def no_menu(*args, **kwargs):
        raise AssertionError("the menu waits for a keypress and must not open")

    monkeypatch.setattr(inference, "is_interactive", lambda: False)
    monkeypatch.setattr(inference, "pick_model", no_menu)

    assert exit_code(monkeypatch, command) == 1
    assert "Pass --model" in capsys.readouterr().err


def test_menu_lists_models_the_user_made(monkeypatch, tmp_path):
    monkeypatch.setenv("MIRA_MODELS_DIR", str(tmp_path))
    (tmp_path / "mira_custom_mine.pt").write_bytes(b"x")
    offered: list[str] = []
    monkeypatch.setattr(inference, "is_interactive", lambda: True)
    monkeypatch.setattr(inference, "pick_model", lambda names, **kwargs: offered.extend(names))

    inference._pick_model_interactive()

    assert "mira_custom_mine.pt" in offered and "mira_exp019.pt" in offered


def test_not_a_terminal_when_input_is_piped(monkeypatch):
    monkeypatch.setattr(sys, "stdin", io.StringIO())

    assert _terminal.is_interactive() is False


def test_live_takes_the_same_short_names_as_detect(monkeypatch):
    started = {}

    class FakeEngine:
        def __init__(self, **kwargs):
            started.update(kwargs)

        def run(self):
            pass

    monkeypatch.setattr("mira.inference_engine.InferenceEngine", FakeEngine)
    run(monkeypatch, "live", "--model", "exp014")

    assert started["model_name"] == "mira_exp014.pt"
    assert started["model_path"].is_file()


def test_live_finds_a_finetuned_model_in_the_user_folder(monkeypatch, tmp_path):
    from mira.inference_engine import InferenceEngine

    monkeypatch.setenv("MIRA_MODELS_DIR", str(tmp_path))
    custom = tmp_path / "mira_custom_mine.pt"
    custom.write_bytes(b"x")
    monkeypatch.setattr("mira.inference_engine.YOLO", lambda *args, **kwargs: object())
    monkeypatch.setattr("mira.inference_engine.USBCamera", lambda *args: None)

    engine = InferenceEngine(custom.name, model_path=custom)

    assert engine.model_path == custom.resolve()


def test_download_still_works_and_says_it_is_deprecated(monkeypatch, capsys):
    run(monkeypatch, "download", "mira_exp019.pt")
    captured = capsys.readouterr()

    assert "already available" in captured.out
    assert "deprecated" in captured.err


@pytest.mark.parametrize("name", ["exp019", "EXP-014"])
def test_download_does_not_fetch_a_bundled_model_by_its_short_name(monkeypatch, capsys, name):
    def no_network(*args, **kwargs):
        raise AssertionError("a bundled model must not be downloaded")

    monkeypatch.setattr(inference, "pull", no_network)
    run(monkeypatch, "download", name)

    assert "already available" in capsys.readouterr().out


def test_doctor_treats_a_missing_extra_as_information():
    def only_core(name):
        if name == "torch":
            raise ModuleNotFoundError(name=name)
        return object()

    checks = system._dependency_checks(import_module=only_core, version_for=lambda _name: "1")
    torch_extra = next(check for check in checks if check["name"] == "Optional extra torch")

    assert torch_extra["status"] == "INFO"
    assert 'pip install "mira-ai[torch]"' in torch_extra["message"]


def test_doctor_does_not_import_optional_packages(monkeypatch):
    imported: list[str] = []
    real_import_module = system.importlib.import_module
    monkeypatch.setattr(
        system.importlib, "import_module", lambda name: imported.append(name) or real_import_module(name)
    )

    system._dependency_checks()

    assert set(imported) == {module for module, _distribution in system.CORE_DEPENDENCIES}


def test_doctor_flags_a_model_file_too_small_to_be_real(monkeypatch, tmp_path):
    monkeypatch.setenv("MIRA_MODELS_DIR", str(tmp_path))
    (tmp_path / "mira_custom_stub.onnx").write_bytes(b"onnx")

    report = system.build_doctor_report()
    stub = next(check for check in report["checks"] if check["name"] == "Model mira_custom_stub.onnx")

    assert stub["status"] == "WARN"
    assert "4 bytes" in stub["message"]


def test_check_source_accepts_a_camera_number():
    from mira.detector import check_source

    check_source("0")
    check_source(1)
    with pytest.raises(MiraError, match="File not found"):
        check_source("missing.mp4")
