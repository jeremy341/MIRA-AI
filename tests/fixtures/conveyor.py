"""Seeded detections for measuring tracker and sorting behavior on a moving conveyor."""

from __future__ import annotations

import random
from dataclasses import dataclass

from mira.results import Detection

CLASS_NAMES = ("glass", "metal", "paper", "plastic", "trash")


@dataclass(frozen=True)
class ConveyorScenario:
    """Per-frame detections plus the true object index for each detection in matching order."""

    frames: list[list[Detection]]
    truth_ids: list[list[int]]
    object_count: int
    width: int
    height: int


def make_conveyor(
    *,
    object_count: int = 5,
    frame_count: int = 64,
    width: int = 320,
    height: int = 200,
    speed: float = 8.0,
    jitter_px: float = 0.0,
    miss_rate: float = 0.0,
    one_frame_flicker: bool = False,
    label_flip_rate: float = 0.0,
    occlusion_gap: tuple[int, int] | None = None,
    overlapping_neighbors: bool = False,
    seed: int = 0,
) -> ConveyorScenario:
    """Make a deterministic sequence with optional jitter, misses, flicker, label flips and occlusion."""
    if object_count < 1 or frame_count < 1 or width < 1 or height < 1:
        raise ValueError("object_count, frame_count, width and height must be positive")
    if not 0 <= miss_rate <= 1 or not 0 <= label_flip_rate <= 1 or jitter_px < 0:
        raise ValueError("noise rates must be between 0 and 1 and jitter_px must not be negative")
    rng = random.Random(seed)
    frames: list[list[Detection]] = []
    truth_ids: list[list[int]] = []
    box_width, box_height = 16.0, 14.0
    center_y = height / 2 if overlapping_neighbors else None
    for frame_index in range(frame_count):
        detections: list[Detection] = []
        truths: list[int] = []
        for object_id in range(object_count):
            object_speed = speed
            start_x = -12.0 - object_id * (10.0 if overlapping_neighbors else 28.0)
            center_x = start_x + frame_index * object_speed
            y = center_y if center_y is not None else 24.0 + object_id * 36.0
            flicker_frame = 18 + object_id
            hidden = occlusion_gap is not None and occlusion_gap[0] <= frame_index < occlusion_gap[1]
            hidden = hidden or (one_frame_flicker and frame_index == flicker_frame)
            if hidden or rng.random() < miss_rate:
                continue
            center_x += rng.uniform(-jitter_px, jitter_px)
            center_y_jitter = y + rng.uniform(-jitter_px, jitter_px)
            if center_x + box_width / 2 <= 0 or center_x - box_width / 2 >= width:
                continue
            class_id = object_id % len(CLASS_NAMES)
            if rng.random() < label_flip_rate:
                class_id = (class_id + rng.randint(1, len(CLASS_NAMES) - 1)) % len(CLASS_NAMES)
            detections.append(
                Detection(
                    class_id,
                    CLASS_NAMES[class_id],
                    rng.uniform(0.35, 0.95),
                    (
                        center_x - box_width / 2,
                        center_y_jitter - box_height / 2,
                        center_x + box_width / 2,
                        center_y_jitter + box_height / 2,
                    ),
                )
            )
            truths.append(object_id)
        frames.append(detections)
        truth_ids.append(truths)
    return ConveyorScenario(frames, truth_ids, object_count, width, height)
