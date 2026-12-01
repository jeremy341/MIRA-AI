"""Stream a local video with IoU tracking enabled."""

from __future__ import annotations

import argparse
from pathlib import Path

from mira import Detector

from _common import make_demo_video, output_dir


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", nargs="?", type=Path)
    parser.add_argument("--stride", type=int, default=8)
    parser.add_argument("--max-frames", type=int, default=24)
    args = parser.parse_args()

    video = args.video or make_demo_video(output_dir("stream-video"), count=3)
    detector = Detector("exp019")
    tracked_ids: set[int] = set()
    detections = 0
    frames = 0
    for result in detector.stream(
        video,
        stride=args.stride,
        max_frames=args.max_frames,
        track=True,
        keep_image=False,
    ):
        frames += 1
        for detection in result:
            detections += 1
            if detection.track_id is not None:
                tracked_ids.add(detection.track_id)

    print(f"Streamed {frames} frames; {detections} detections had {len(tracked_ids)} track id(s).")
    print(f"Track ids: {sorted(tracked_ids)}")


if __name__ == "__main__":
    main()
