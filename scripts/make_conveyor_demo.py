"""Compose a synthetic conveyor video from the example photos in website/static/figures.

Each photo slides from left to right over a grey belt. Use it to try `mira sort` without a camera:

    python scripts/make_conveyor_demo.py conveyor.mp4
    mira sort conveyor.mp4 --policy conveyor_policy.yaml --save-video sorted.mp4

This is a demo and a regression fixture, not evidence of real-world accuracy: the objects are pasted photos on a flat
background, which is a different look from the training photos.
"""

from __future__ import annotations

import argparse
import glob
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
PHOTOS = ROOT / "website" / "static" / "figures"


def build(out: Path, count: int = 5, width: int = 960, height: int = 540, fps: int = 25, speed: int = 8) -> int:
    paths = sorted(glob.glob(str(PHOTOS / "detect-0[1-8].jpg")))[:count]
    if not paths:
        raise SystemExit(f"No example photos found in {PHOTOS}")
    sprites = [cv2.resize(cv2.imread(p), (260, 195)) for p in paths]
    belt = np.full((height, width, 3), (92, 92, 92), dtype=np.uint8)
    for x in range(0, width, 48):
        cv2.line(belt, (x, 0), (x, height), (80, 80, 80), 2)
    spacing = 330
    frames = int((width + len(sprites) * spacing + 300) / speed)
    out.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(out), cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height))
    for index in range(frames):
        frame = belt.copy()
        for i, sprite in enumerate(sprites):
            x = -260 - i * spacing + index * speed
            if x >= width or x + 260 <= 0:
                continue
            y = 170 + (i % 2) * 20
            x0, x1 = max(x, 0), min(x + 260, width)
            frame[y : y + 195, x0:x1] = sprite[:, x0 - x : x1 - x]
        writer.write(frame)
    writer.release()
    return frames


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("output", type=Path, help="Where to write the video, for example conveyor.mp4")
    parser.add_argument("--count", type=int, default=5, help="Number of photos on the belt (1 to 8).")
    args = parser.parse_args()
    frames = build(args.output, count=max(1, min(8, args.count)))
    print(f"Wrote {args.output} ({frames} frames)", file=sys.stderr)


if __name__ == "__main__":
    main()
