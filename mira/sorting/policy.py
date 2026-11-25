"""The rules that turn detections into sorting decisions, kept in one small, validated object.

A policy can be written as YAML (see `mira/assets/sorting_policy.yaml`) and loaded with `SortPolicy.from_yaml`.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

from ..config import CLASS_NAMES
from ..exceptions import ConfigError

TRIGGERS = ("immediate", "line", "zone")
DIRECTIONS = ("any", "positive", "negative")


def default_bins() -> dict[str, str]:
    return {name: f"bin_{index + 1}" for index, name in enumerate(CLASS_NAMES)}


@dataclass
class SortPolicy:
    #: Which bin each class goes to. A class that is not listed goes to `reject_bin`.
    bins: dict[str, str] = field(default_factory=default_bins)
    reject_bin: str = "reject"
    #: The winning class must have at least this mean confidence over the frames the object was seen in.
    min_confidence: float = 0.5
    #: The winning class must have at least this share of the confidence votes (1.0 means all frames agree).
    min_agreement: float = 0.6
    #: An object must be seen in this many frames before a decision is made (filters flicker).
    min_frames: int = 3
    #: Boxes smaller than this fraction of the image are ignored.
    min_area_fraction: float = 0.002
    #: When to decide: "immediate" (as soon as min_frames is reached), "line" (the object centre crosses a line)
    #: or "zone" (the object centre is inside a rectangle).
    trigger: str = "immediate"
    line_axis: str = "y"  # the line is at line_position along this axis ("y" is a horizontal line)
    line_position: float = 0.5  # 0 to 1, a fraction of the image height (y) or width (x)
    line_direction: str = "any"  # "positive" (increasing y or x), "negative" or "any"
    zone: tuple[float, float, float, float] = (0.25, 0.25, 0.75, 0.75)  # x1, y1, x2, y2 as fractions
    #: Frames to wait between two commands to the actuator. Decisions made in between wait in a queue.
    min_gap_frames: int = 0
    #: How many decisions may wait. More than this are dropped (and counted), never silently.
    max_queue: int = 5
    #: Frames after which an object that has not been seen is forgotten.
    max_age: int = 5
    #: Frames in which a new track can inherit the identity of a recently lost or decided object.
    fragment_merge_window_frames: int = 10

    def __post_init__(self) -> None:
        self.validate()

    def validate(self) -> None:
        problems: list[str] = []
        for name in self.bins:
            if name not in CLASS_NAMES:
                problems.append(f"bins: unknown class '{name}' (classes are {', '.join(CLASS_NAMES)})")
        if not self.reject_bin:
            problems.append("reject_bin must not be empty")
        for key in ("min_confidence", "min_agreement", "min_area_fraction", "line_position"):
            if not 0.0 <= getattr(self, key) <= 1.0:
                problems.append(f"{key} must be between 0 and 1")
        for key in ("min_frames",):
            if getattr(self, key) < 1:
                problems.append(f"{key} must be 1 or more")
        for key in ("min_gap_frames", "max_queue", "max_age"):
            if getattr(self, key) < 0:
                problems.append(f"{key} must be 0 or more")
        if (
            isinstance(self.fragment_merge_window_frames, bool)
            or not isinstance(self.fragment_merge_window_frames, int)
            or self.fragment_merge_window_frames < 0
        ):
            problems.append("fragment_merge_window_frames must be a non-negative integer")
        if self.trigger not in TRIGGERS:
            problems.append(f"trigger must be one of {', '.join(TRIGGERS)}")
        if self.line_axis not in ("x", "y"):
            problems.append("line_axis must be x or y")
        if self.line_direction not in DIRECTIONS:
            problems.append(f"line_direction must be one of {', '.join(DIRECTIONS)}")
        x1, y1, x2, y2 = self.zone
        if not (0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1):
            problems.append("zone must be x1, y1, x2, y2 as fractions with x1 < x2 and y1 < y2")
        if problems:
            raise ConfigError("Invalid sorting policy: " + "; ".join(problems))

    def bin_for(self, class_name: str) -> str | None:
        return self.bins.get(class_name)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> SortPolicy:
        known = {f for f in cls.__dataclass_fields__}
        unknown = sorted(set(data) - known)
        if unknown:
            raise ConfigError(f"Invalid sorting policy: unknown keys {', '.join(unknown)}")
        values = dict(data)
        if "zone" in values:
            values["zone"] = tuple(float(v) for v in values["zone"])
        if "bins" in values:
            values["bins"] = {str(k): str(v) for k, v in dict(values["bins"]).items()}
        return cls(**values)

    @classmethod
    def from_yaml(cls, path: str | Path) -> SortPolicy:
        try:
            data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError) as exc:
            raise ConfigError(f"Could not read the sorting policy {path}: {exc}") from None
        if not isinstance(data, dict):
            raise ConfigError(f"Sorting policy {path} must be a YAML mapping.")
        return cls.from_dict(data)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["zone"] = list(self.zone)
        return data

    def to_yaml(self) -> str:
        return yaml.safe_dump(self.to_dict(), sort_keys=False)
