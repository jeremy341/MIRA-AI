"""Send one image-based sorting decision to a driver that appends JSON to a file."""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

from mira import Detector
from mira.sorting import Command, DriverResult, SortingEngine, SortPolicy

from _common import PHOTO_DIR, output_dir


@dataclass
class AppendFileDriver:
    """A minimal driver that records commands as JSON Lines instead of moving hardware."""

    path: Path
    name: str = "append-file"

    def send(self, command: Command) -> DriverResult:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(command.to_dict()) + "\n")
        return DriverResult(True, f"appended to {self.path}")

    def close(self) -> None:
        pass


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image", nargs="?", type=Path, default=PHOTO_DIR / "detect-01.jpg")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    command_file = args.output or output_dir("custom-driver") / "commands.jsonl"
    policy = SortPolicy(min_confidence=0.0, min_agreement=0.0, min_frames=1, min_area_fraction=0.0)
    engine = SortingEngine(policy, AppendFileDriver(command_file))
    engine.process(Detector("exp019")(args.image))
    stats = engine.finish()

    if stats.commands_sent:
        print(f"Command written: {command_file}")
        print(command_file.read_text(encoding="utf-8"), end="")
    else:
        print(f"No detection passed the policy for {args.image}.")


if __name__ == "__main__":
    main()
