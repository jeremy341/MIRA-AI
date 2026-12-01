"""Run detection on the example photo folder and write one CSV row per box."""

from __future__ import annotations

import argparse
from pathlib import Path

from mira import Detector
from mira.results import CSV_FIELDS

from _common import PHOTO_DIR, output_dir


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", nargs="?", type=Path, default=PHOTO_DIR)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    results = Detector("exp019")(args.folder)
    output = args.output or output_dir("detect-folder") / "detections.csv"
    output.parent.mkdir(parents=True, exist_ok=True)
    rows = [",".join(CSV_FIELDS) + "\n"]
    rows.extend(result.to_csv(header=False) for result in results)
    output.write_text("".join(rows), encoding="utf-8", newline="")

    detections = sum(len(result) for result in results)
    print(f"Processed {len(results)} images and found {detections} objects.")
    print(f"CSV written: {output}")


if __name__ == "__main__":
    main()
