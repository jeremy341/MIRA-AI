"""Shared paths and temporary output handling for the runnable examples."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PHOTO_DIR = ROOT / "website" / "static" / "figures"


def output_dir(example_name: str) -> Path:
    configured = os.environ.get("MIRA_EXAMPLE_OUTPUT_DIR")
    path = Path(configured) if configured else Path(tempfile.gettempdir()) / f"mira-{example_name}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def make_demo_video(folder: Path, count: int = 5) -> Path:
    from scripts.make_conveyor_demo import build

    path = folder / "conveyor-demo.mp4"
    build(path, count=count)
    return path
