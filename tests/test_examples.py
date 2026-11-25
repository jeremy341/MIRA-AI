"""Opt-in smoke tests for the runnable examples, including real bundled-model inference."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = Path("examples")


@pytest.mark.skipif(os.environ.get("MIRA_RUN_EXAMPLES") != "1", reason="set MIRA_RUN_EXAMPLES=1 to run examples")
@pytest.mark.parametrize(
    ("script", "marker"),
    [
        ("detect_image.py", "Detected"),
        ("detect_folder_to_csv.py", "CSV written:"),
        ("stream_video.py", "Streamed"),
        ("sort_replay.py", "Sorting summary:"),
        ("custom_driver.py", "Command written:"),
    ],
)
def test_example_runs_as_a_standalone_script(script: str, marker: str, tmp_path: Path) -> None:
    example_output = tmp_path / Path(script).stem
    env = os.environ.copy()
    env["PYTHONPATH"] = "."
    env["MIRA_EXAMPLE_OUTPUT_DIR"] = str(example_output)
    completed = subprocess.run(
        [sys.executable, str(EXAMPLES / script)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )

    assert completed.returncode == 0, f"{script} failed\nstdout:\n{completed.stdout}\nstderr:\n{completed.stderr}"
    assert marker in completed.stdout, completed.stdout
