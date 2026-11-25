"""Replay a video through the sorting engine and print its summary."""

from __future__ import annotations

import argparse
from pathlib import Path

from mira import Detector
from mira.sorting import SimulatedDriver, SortingEngine, SortPolicy

from _common import make_demo_video, output_dir


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", nargs="?", type=Path)
    parser.add_argument("--stride", type=int, default=8)
    args = parser.parse_args()

    video = args.video or make_demo_video(output_dir("sort-replay"))
    detector = Detector("exp019")
    engine = SortingEngine(SortPolicy(), SimulatedDriver())
    for result in detector.stream(video, stride=args.stride, track=True, keep_image=False):
        engine.process(result)
    stats = engine.finish()

    print(
        f"Sorting summary: {stats.frames} frames, {stats.decisions} decisions, "
        f"{stats.commands_sent} simulated commands, {stats.commands_failed} failed, {stats.dropped} dropped."
    )
    print(f"Bins: {stats.per_bin}")
    print(f"Rejected: {stats.rejected_reasons}")


if __name__ == "__main__":
    main()
