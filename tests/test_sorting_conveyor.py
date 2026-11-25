"""Seeded conveyor benchmark for identity stability and one-decision-per-object behavior."""

from __future__ import annotations

from collections import Counter, defaultdict

from mira.results import Result
from mira.sorting import SortingEngine, SortPolicy
from mira.tracking import IouTracker
from tests.fixtures.conveyor import make_conveyor


def tracker_id_switches(scenario) -> int:
    tracker = IouTracker(iou_threshold=0.3, max_age=2)
    previous: dict[int, int] = {}
    switches = 0
    for detections, truth_ids in zip(scenario.frames, scenario.truth_ids, strict=True):
        tracked = tracker.update(detections)
        for detection, truth_id in zip(tracked, truth_ids, strict=True):
            if truth_id in previous and previous[truth_id] != detection.track_id:
                switches += 1
            previous[truth_id] = detection.track_id
    return switches


def run_engine(scenario):
    events: list[dict] = []
    engine = SortingEngine(
        SortPolicy(
            trigger="line",
            line_axis="x",
            line_position=0.6,
            line_direction="positive",
            min_frames=3,
            min_confidence=0.3,
            min_area_fraction=0.001,
            max_age=2,
            fragment_merge_window_frames=12,
        ),
        on_event=events.append,
    )
    observed_truth: dict[int, Counter[int]] = defaultdict(Counter)
    original_update = engine._tracker.update

    def recording_update(detections):
        tracked = original_update(detections)
        current_truth = scenario.truth_ids[engine.stats.frames - 1]
        for detection, truth_id in zip(tracked, current_truth, strict=True):
            observed_truth[detection.track_id][truth_id] += 1
        return tracked

    engine._tracker.update = recording_update
    for frame_index, detections in enumerate(scenario.frames):
        engine.process(Result(detections, (scenario.height, scenario.width), frame_index=frame_index))
    engine.finish()
    aliases: dict[int, int] = {}
    for event in events:
        if event["type"] == "merged":
            aliases[event["track_id"]] = event["merged_into"]

    def root(track_id: int) -> int:
        while track_id in aliases:
            track_id = aliases[track_id]
        return track_id

    truth_by_root: dict[int, Counter[int]] = defaultdict(Counter)
    for track_id, counts in observed_truth.items():
        truth_by_root[root(track_id)].update(counts)
    decisions_by_truth: Counter[int] = Counter()
    for decision in engine.decisions:
        counts = truth_by_root.get(root(decision.track_id), Counter())
        if counts:
            decisions_by_truth[counts.most_common(1)[0][0]] += 1
    return engine, decisions_by_truth


def test_seeded_conveyor_noise_decides_each_object_once_in_at_least_99_percent_of_runs():
    successful_runs = 0
    total_switches = 0
    total_merges = 0
    for seed in range(100):
        scenario = make_conveyor(
            jitter_px=1.2,
            miss_rate=0.025,
            one_frame_flicker=True,
            label_flip_rate=0.04,
            occlusion_gap=(26, 30),
            seed=seed,
        )
        engine, decisions_by_truth = run_engine(scenario)
        total_switches += tracker_id_switches(scenario)
        total_merges += engine.stats.merged_tracks
        duplicates = sum(count - 1 for count in decisions_by_truth.values() if count > 1)
        misses = scenario.object_count - len(decisions_by_truth)
        if engine.stats.decisions == scenario.object_count and duplicates == 0 and misses == 0:
            successful_runs += 1

    assert successful_runs >= 99
    assert total_switches <= 550
    assert total_merges >= 100


def test_overlapping_neighbors_remain_distinct_objects():
    scenario = make_conveyor(
        object_count=3,
        frame_count=45,
        overlapping_neighbors=True,
        jitter_px=0.5,
        seed=17,
    )

    engine, decisions_by_truth = run_engine(scenario)

    assert engine.stats.decisions == 3
    assert set(decisions_by_truth) == {0, 1, 2}
    assert all(count == 1 for count in decisions_by_truth.values())
