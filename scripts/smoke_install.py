"""Build and install a core-only wheel in a temporary environment, then exercise it."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tempfile
import venv
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run(
    command: list[str], *, label: str, cwd: Path, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess:
    completed = subprocess.run(command, cwd=cwd, env=env, capture_output=True, check=False, text=True)
    if completed.returncode:
        details = "\n".join(part for part in (completed.stdout.strip(), completed.stderr.strip()) if part)
        raise RuntimeError(f"{label} failed with exit code {completed.returncode}.\n{details}")
    print(f"PASS {label}")
    return completed


def _venv_python(environment: Path) -> Path:
    scripts_dir = environment / ("Scripts" if os.name == "nt" else "bin")
    return scripts_dir / ("python.exe" if os.name == "nt" else "python")


def _check_wheel(wheel: Path) -> None:
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
        exp020 = "mira/assets/models/detection/mira_exp020.pt"
        expected = "5907854445a080e004be0d720936353676d9c64e83909ba773e697a89b7dde63"
        if exp020 not in names or hashlib.sha256(archive.read(exp020)).hexdigest() != expected:
            raise RuntimeError("The wheel must contain the selected EXP-020 checkpoint, not an LFS pointer.")

    if "mira/assets/models/detection/mira_exp018.pt" in names:
        raise RuntimeError("Legacy EXP-018 weights must not be bundled in the wheel.")

    required = {
        "mira/assets/models/detection/mira_exp019.onnx",
        "mira/assets/models/detection/mira_exp019.yaml",
        "mira/assets/models/detection/mira_exp020.yaml",
        "mira/py.typed",
    }
    missing = required - names
    if missing:
        raise RuntimeError(f"Wheel is missing required package files: {', '.join(sorted(missing))}")

    migration_prefix = "mira/dashboard/backend/v1/migrations/"
    if not any(name.startswith(migration_prefix) and name.endswith(".sql") for name in names):
        raise RuntimeError("Wheel is missing dashboard v1 SQL migrations.")

    frontend_index = ROOT / "mira" / "dashboard" / "frontend" / "dist" / "index.html"
    if frontend_index.is_file() and "mira/dashboard/frontend/dist/index.html" not in names:
        raise RuntimeError("Wheel is missing dashboard frontend/dist/index.html.")

    print("PASS wheel contains mira_exp019.onnx, mira_exp019.yaml, py.typed, and SQL migrations")
    if frontend_index.is_file():
        print("PASS wheel contains dashboard frontend/dist/index.html")


def main() -> None:
    if sys.version_info < (3, 11) or sys.version_info >= (3, 13):
        raise RuntimeError("Run this smoke script with Python 3.11 or 3.12.")

    with tempfile.TemporaryDirectory(prefix="mira-core-smoke-") as temporary:
        temp_root = Path(temporary)
        wheel_dir = temp_root / "wheelhouse"
        wheel_dir.mkdir()

        _run(
            [sys.executable, "-m", "build", "--wheel", "--outdir", str(wheel_dir)],
            label="build wheel",
            cwd=ROOT,
        )
        wheels = list(wheel_dir.glob("*.whl"))
        if len(wheels) != 1:
            raise RuntimeError(f"Expected one wheel in {wheel_dir}, found {len(wheels)}.")
        wheel = wheels[0]
        _check_wheel(wheel)

        environment = temp_root / "venv"
        venv.EnvBuilder(with_pip=True).create(environment)
        python = _venv_python(environment)
        _run(
            [str(python), "-m", "pip", "install", "--disable-pip-version-check", "--no-input", str(wheel)],
            label="install wheel with core dependencies and no extras",
            cwd=temp_root,
        )

        scripts_dir = environment / ("Scripts" if os.name == "nt" else "bin")
        mira = scripts_dir / ("mira.exe" if os.name == "nt" else "mira")
        env = os.environ.copy()
        env.pop("MIRA_HOME", None)
        env.pop("MIRA_MODELS_DIR", None)
        env.pop("PYTHONPATH", None)
        env["PYTHONNOUSERSITE"] = "1"
        env["PATH"] = str(scripts_dir) + os.pathsep + env.get("PATH", "")

        for args, label in (
            (["--version"], "mira --version"),
            (["--help"], "mira --help"),
            (["sort", "--print-policy"], "mira sort --print-policy"),
            (["pull", "--help"], "mira pull --help"),
            (["models"], "mira models"),
            (["doctor"], "mira doctor"),
        ):
            completed = _run([str(mira), *args], label=label, cwd=temp_root, env=env)
            if args == ["models"]:
                for bundled in ("mira_exp019.onnx", "mira_exp020.pt"):
                    if bundled not in completed.stdout:
                        raise RuntimeError(f"mira models did not list {bundled}.")

        image_dir = temp_root / "images"
        image_dir.mkdir()
        image = image_dir / "smoke.png"
        image_code = (
            "import cv2, numpy as np, sys; assert cv2.imwrite(sys.argv[1], np.zeros((64, 64, 3), dtype=np.uint8))"
        )
        _run([str(python), "-c", image_code, str(image)], label="generate a small smoke image", cwd=temp_root, env=env)

        detector_code = "\n".join(
            (
                "import sys",
                "from mira import Detector",
                "from mira.results import Result",
                "result = Detector('exp019')(sys.argv[1])",
                "assert isinstance(result, Result), type(result)",
                "assert 'torch' not in sys.modules",
                "assert 'ultralytics' not in sys.modules",
            )
        )
        _run(
            [str(python), "-c", detector_code, str(image)],
            label="run the bundled ONNX model without torch or Ultralytics",
            cwd=temp_root,
            env=env,
        )
        _run(
            [str(mira), "detect", str(image_dir), "--model", "exp019", "--max-frames", "1"],
            label="mira detect on the generated image folder",
            cwd=temp_root,
            env=env,
        )

    print("SMOKE SUCCESS: core-only wheel install and CLI checks completed.")


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as error:
        print(f"SMOKE FAILED: {error}", file=sys.stderr)
        raise SystemExit(1) from None
