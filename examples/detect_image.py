"""Detect the example image and save an annotated copy."""

from __future__ import annotations

import argparse
from pathlib import Path

from mira import Detector

from _common import PHOTO_DIR, output_dir


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", nargs="?", type=Path, default=PHOTO_DIR / "detect-01.jpg")
    args = parser.parse_args()

    detector = Detector("exp019")
    result = detector(args.image)
    output = output_dir("detect-image") / f"{args.image.stem}_annotated.jpg"
    result.save(output)

    print(f"Detected {len(result)} object(s) in {args.image.name}.")
    for detection in result:
        print(f"  {detection.class_name}: {detection.confidence:.3f}")
    print(f"Annotated image: {output}")


if __name__ == "__main__":
    main()
