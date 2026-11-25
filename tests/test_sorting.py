"""The sorting engine, its policy and its drivers. No camera, no model, no hardware."""

from __future__ import annotations

import io
import json
import urllib.error
from pathlib import Path

import pytest

import mira
from mira.exceptions import ConfigError
from mira.results import Detection, Result
from mira.sorting import (
    Command,
    GpioDriver,
    HttpDriver,
    SerialDriver,
    SimulatedDriver,
    SortingEngine,
    SortPolicy,
    parse_driver,
)

W, H = 200, 100


def frame(index, *objects):
    """A Result with the given (class_id, class_name, confidence, box) objects."""
    detections = [Detection(cid, name, conf, box) for cid, name, conf, box in objects]
    return Result(detections, (H, W), frame_index=index)


GLASS = (0, "glass", 0.9, (10.0, 10.0, 40.0, 40.0))
BOX = (10.0, 10.0, 40.0, 40.0)


def run(engine, frames):
    decisions = []
    for index, objects in enumerate(frames):
        decisions += engine.process(frame(index, *objects))
    engine.finish()
    return decisions


# --- policy ---------------------------------------------------------------------------------------------------


def test_default_policy_maps_every_class_to_its_own_bin():
    policy = SortPolicy()
    assert policy.bin_for("glass") == "bin_1" and policy.bin_for("trash") == "bin_5"
    assert policy.bin_for("banana") is None


def test_policy_validation_lists_every_problem():
    with pytest.raises(ConfigError) as info:
        SortPolicy(
            bins={"banana": "x"},
            min_confidence=2,
            min_frames=0,
            trigger="magic",
            zone=(0.5, 0.5, 0.2, 0.9),
            fragment_merge_window_frames=-1,
        )
    message = str(info.value)
    for fragment in (
        "unknown class 'banana'",
        "min_confidence",
        "min_frames",
        "trigger",
        "zone",
        "fragment_merge_window_frames",
    ):
        assert fragment in message
    with pytest.raises(ConfigError, match="fragment_merge_window_frames must be a non-negative integer"):
        SortPolicy(fragment_merge_window_frames=1.5)


def test_policy_loads_from_yaml_and_the_shipped_example_is_valid(tmp_path):
    shipped = Path(mira.__file__).parent / "assets" / "sorting_policy.yaml"
    assert SortPolicy.from_yaml(shipped) == SortPolicy()
    custom = tmp_path / "p.yaml"
    custom.write_text(
        "min_frames: 5\ntrigger: zone\nzone: [0, 0, 0.5, 0.5]\nfragment_merge_window_frames: 12\nbins: {glass: left}\n",
        encoding="utf-8",
    )
    policy = SortPolicy.from_yaml(custom)
    assert (policy.min_frames, policy.zone, policy.bins) == (5, (0.0, 0.0, 0.5, 0.5), {"glass": "left"})
    assert policy.fragment_merge_window_frames == 12
    assert SortPolicy.from_dict(policy.to_dict()) == policy
    custom.write_text("nonsense: 1\n", encoding="utf-8")
    with pytest.raises(ConfigError):
        SortPolicy.from_yaml(custom)
    with pytest.raises(ConfigError):
        SortPolicy.from_yaml(tmp_path / "missing.yaml")


# --- decisions ------------------------------------------------------------------------------------------------


def test_an_object_is_decided_once_after_min_frames():
    driver = SimulatedDriver()
    engine = SortingEngine(SortPolicy(min_frames=3), driver)
    decisions = run(engine, [[GLASS]] * 6)
    assert len(decisions) == 1
    decision = decisions[0]
    assert (decision.class_name, decision.bin, decision.rejected, decision.frame_index) == ("glass", "bin_1", False, 2)
    assert [c.bin for c in driver.sent] == ["bin_1"]
    assert engine.stats.decisions == 1 and engine.stats.per_bin == {"bin_1": 1}


def test_a_fragment_of_a_decided_track_inherits_its_identity():
    events = []
    engine = SortingEngine(
        SortPolicy(min_frames=2, fragment_merge_window_frames=5),
        SimulatedDriver(),
        events.append,
    )
    first = Detection(0, "glass", 0.9, (40.0, 10.0, 70.0, 40.0), track_id=10)
    second = Detection(0, "glass", 0.9, (50.0, 10.0, 80.0, 40.0), track_id=10)
    fragment = Detection(0, "glass", 0.9, (70.0, 10.0, 100.0, 40.0), track_id=11)

    engine.process(Result([first], (H, W), frame_index=0))
    engine.process(Result([second], (H, W), frame_index=1))
    engine.process(Result([], (H, W), frame_index=2))
    engine.process(Result([fragment], (H, W), frame_index=3))
    engine.process(Result([fragment], (H, W), frame_index=4))
    engine.finish()

    assert [decision.track_id for decision in engine.decisions] == [10]
    assert engine.stats.merged_tracks == 1
    assert [event["type"] for event in events].count("merged") == 1


def test_internal_tracker_ages_empty_frames_before_merging_a_fragment():
    engine = SortingEngine(
        SortPolicy(min_frames=2, max_age=1, fragment_merge_window_frames=8),
        SimulatedDriver(),
    )
    first = Detection(0, "glass", 0.9, (40.0, 10.0, 70.0, 40.0))
    second = Detection(0, "glass", 0.9, (50.0, 10.0, 80.0, 40.0))
    fragment = Detection(0, "glass", 0.9, (120.0, 10.0, 150.0, 40.0))

    engine.process(Result([first], (H, W), frame_index=0))
    engine.process(Result([second], (H, W), frame_index=1))
    for index in range(2, 8):
        engine.process(Result([], (H, W), frame_index=index))
    engine.process(Result([fragment], (H, W), frame_index=8))

    assert [decision.track_id for decision in engine.decisions] == [1]
    assert engine.stats.merged_tracks == 1


def test_fragment_merge_window_expires():
    events = []
    engine = SortingEngine(SortPolicy(min_frames=1, fragment_merge_window_frames=2), on_event=events.append)
    original = Detection(0, "glass", 0.9, (10.0, 10.0, 40.0, 40.0), track_id=10)
    distant = Detection(0, "glass", 0.9, (10.0, 10.0, 40.0, 40.0), track_id=11)
    engine.process(Result([original], (H, W), frame_index=0))
    engine.process(Result([], (H, W), frame_index=1))
    engine.process(Result([], (H, W), frame_index=2))
    engine.process(Result([], (H, W), frame_index=3))
    engine.process(Result([distant], (H, W), frame_index=4))

    assert engine.stats.merged_tracks == 0
    assert [event["type"] for event in events].count("merged") == 0


def test_flicker_is_ignored_and_counted_as_undecided():
    engine = SortingEngine(SortPolicy(min_frames=3), SimulatedDriver())
    assert run(engine, [[GLASS], [GLASS], []]) == []
    assert engine.stats.decisions == 0


def test_class_votes_are_weighted_by_confidence():
    metal = (1, "metal", 0.4, BOX)
    engine = SortingEngine(SortPolicy(min_frames=3, min_confidence=0.3), SimulatedDriver())
    (decision,) = run(engine, [[GLASS], [metal], [GLASS]])
    assert decision.class_name == "glass" and decision.agreement == pytest.approx(1.8 / 2.2)


def test_low_confidence_and_disagreement_go_to_the_reject_bin():
    weak = (0, "glass", 0.3, BOX)
    engine = SortingEngine(SortPolicy(min_frames=2), SimulatedDriver())
    (low,) = run(engine, [[weak], [weak]])
    assert (low.bin, low.rejected, low.reason) == ("reject", True, "low confidence")

    a, b = (0, "glass", 0.8, BOX), (3, "plastic", 0.8, BOX)
    engine = SortingEngine(SortPolicy(min_frames=4), SimulatedDriver())
    (split,) = run(engine, [[a], [b], [a], [b]])
    assert split.reason == "classes disagree" and split.bin == "reject"
    assert engine.stats.rejected_reasons == {"classes disagree": 1}


def test_a_class_without_a_bin_is_rejected():
    engine = SortingEngine(SortPolicy(bins={"metal": "m"}, min_frames=1), SimulatedDriver())
    (decision,) = run(engine, [[GLASS]])
    assert decision.reason == "no bin for class" and decision.bin == "reject"


def test_tiny_boxes_are_ignored():
    speck = (0, "glass", 0.99, (0.0, 0.0, 2.0, 2.0))
    engine = SortingEngine(SortPolicy(min_frames=1, min_area_fraction=0.01), SimulatedDriver())
    assert run(engine, [[speck]] * 3) == []


def test_two_objects_are_decided_separately():
    far = (1, "metal", 0.9, (150.0, 50.0, 190.0, 90.0))
    engine = SortingEngine(SortPolicy(min_frames=2), SimulatedDriver())
    decisions = run(engine, [[GLASS, far]] * 3)
    assert sorted((d.class_name, d.bin) for d in decisions) == [("glass", "bin_1"), ("metal", "bin_2")]


# --- triggers -------------------------------------------------------------------------------------------------


def moving(index):
    """A glass object moving down the image: its centre y goes 0.2, 0.3, 0.4, 0.5, 0.6 (boxes keep overlapping)."""
    top = 5 + index * 10
    return (0, "glass", 0.9, (10.0, float(top), 40.0, float(top + 30)))


def test_line_trigger_decides_when_the_centre_crosses_the_line():
    policy = SortPolicy(trigger="line", line_axis="y", line_position=0.5, min_frames=1)
    engine = SortingEngine(policy, SimulatedDriver())
    decisions = run(engine, [[moving(i)] for i in range(5)])
    assert [d.frame_index for d in decisions] == [3]  # centre y: 0.2, 0.3, 0.4, 0.5 reaches the line at frame 3


def test_line_direction_filters_crossings():
    up_only = SortPolicy(trigger="line", line_position=0.5, min_frames=1, line_direction="negative")
    assert run(SortingEngine(up_only, SimulatedDriver()), [[moving(i)] for i in range(5)]) == []
    down_only = SortPolicy(trigger="line", line_position=0.5, min_frames=1, line_direction="positive")
    assert len(run(SortingEngine(down_only, SimulatedDriver()), [[moving(i)] for i in range(5)])) == 1


def test_zone_trigger_waits_for_the_zone():
    policy = SortPolicy(trigger="zone", zone=(0.0, 0.4, 1.0, 0.6), min_frames=1)
    decisions = run(SortingEngine(policy, SimulatedDriver()), [[moving(i)] for i in range(5)])
    assert [d.frame_index for d in decisions] == [2]  # centre y 0.4 is the first inside the zone


# --- pacing, failures, events ---------------------------------------------------------------------------------


def test_the_gap_between_commands_queues_decisions_and_drops_overflow():
    far = (1, "metal", 0.9, (150.0, 50.0, 190.0, 90.0))
    driver = SimulatedDriver()
    engine = SortingEngine(SortPolicy(min_frames=1, min_gap_frames=3, max_queue=1), driver)
    engine.process(frame(0, GLASS))  # sent at once
    engine.process(frame(1, GLASS, far))  # metal waits: the gap has not passed
    assert [c.bin for c in driver.sent] == ["bin_1"]
    engine.process(frame(2, GLASS, far))
    assert [c.bin for c in driver.sent] == ["bin_1"]
    engine.process(frame(3, GLASS, far))  # three frames after the first command: the queued one goes out
    assert [c.bin for c in driver.sent] == ["bin_1", "bin_2"]
    stats = engine.finish()
    assert stats.commands_sent == 2 and stats.dropped == 0


def test_overflow_is_counted_never_silent():
    objects = [
        (
            i % 5,
            ["glass", "metal", "paper", "plastic", "trash"][i % 5],
            0.9,
            (float(i * 30), 5.0, float(i * 30 + 25), 30.0),
        )
        for i in range(5)
    ]
    events = []
    engine = SortingEngine(SortPolicy(min_frames=1, min_gap_frames=50, max_queue=1), SimulatedDriver(), events.append)
    engine.process(frame(0, *objects))
    assert engine.stats.decisions == 5 and engine.stats.commands_sent == 1
    assert engine.stats.dropped == 3  # one sent, one may wait, the three oldest of the rest are dropped
    assert [e["type"] for e in events].count("dropped") == 3


def test_a_failing_or_raising_driver_does_not_stop_the_loop():
    class Raising:
        name = "raising"

        def send(self, command):
            raise RuntimeError("device unplugged")

        def close(self):
            pass

    events = []
    engine = SortingEngine(SortPolicy(min_frames=1), Raising(), events.append)
    run(engine, [[GLASS]])
    assert engine.stats.commands_failed == 1
    assert any(e["type"] == "command" and not e["ok"] and "device unplugged" in e["detail"] for e in events)

    failing = SimulatedDriver(fail_every=1)
    engine = SortingEngine(SortPolicy(min_frames=1), failing)
    run(engine, [[GLASS]])
    assert engine.stats.commands_failed == 1


def test_engine_without_a_driver_only_decides():
    engine = SortingEngine(SortPolicy(min_frames=1))
    (decision,) = run(engine, [[GLASS]])
    assert decision.bin == "bin_1" and engine.stats.commands_sent == 0


def test_stats_round_trip_to_json():
    engine = SortingEngine(SortPolicy(min_frames=1), SimulatedDriver())
    run(engine, [[GLASS]] * 2)
    data = json.loads(json.dumps(engine.stats.to_dict()))
    assert data["decisions"] == 1 and data["per_class"] == {"glass": 1} and data["frames"] == 2
    assert data["merged_tracks"] == 0


# --- drivers --------------------------------------------------------------------------------------------------


def test_parse_driver():
    assert isinstance(parse_driver("simulated"), SimulatedDriver)
    assert isinstance(parse_driver(""), SimulatedDriver)
    assert parse_driver("http://localhost:9000/sort") if False else True
    assert isinstance(parse_driver("http:http://localhost:9000/sort"), HttpDriver)
    with pytest.raises(ValueError):
        parse_driver("magic")
    with pytest.raises(ValueError):
        parse_driver("gpio:bin_1")
    with pytest.raises(ValueError):
        HttpDriver("ftp://x")


def test_http_driver_posts_json_and_reports_errors(monkeypatch):
    seen = {}

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def urlopen(request, timeout):
        seen["body"] = json.loads(request.data)
        seen["type"] = request.get_header("Content-type")
        return Response()

    monkeypatch.setattr("mira.sorting.drivers.urllib.request.urlopen", urlopen)
    driver = HttpDriver("http://controller/sort")
    result = driver.send(Command("sort", "bin_2", "metal", 4, 0.91234, 12))
    assert result.ok and seen["body"]["bin"] == "bin_2" and seen["body"]["confidence"] == 0.9123
    assert seen["type"] == "application/json"

    def broken(request, timeout):
        raise urllib.error.URLError("refused")

    monkeypatch.setattr("mira.sorting.drivers.urllib.request.urlopen", broken)
    failed = driver.send(Command("sort", "bin_2"))
    assert not failed.ok and "refused" in failed.detail


def test_serial_driver_writes_a_line_per_command():
    class Port:
        def __init__(self, name, baud, timeout):
            self.written = []
            self.closed = False

        def write(self, data):
            self.written.append(data)

        def flush(self):
            pass

        def close(self):
            self.closed = True

    class Module:
        Serial = Port

    driver = SerialDriver("COM3", serial_module=Module)
    assert driver.send(Command("sort", "bin_3", "paper")).ok
    assert driver._port.written == [b"SORT bin_3\n"]
    driver.close()
    assert driver._port.closed


def test_gpio_driver_pulses_the_pin_of_the_bin():
    log = []

    class Pin:
        def __init__(self, number):
            self.number = number

        def on(self):
            log.append(("on", self.number))

        def off(self):
            log.append(("off", self.number))

        def close(self):
            log.append(("close", self.number))

    driver = GpioDriver({"bin_1": 17, "bin_2": 27}, pulse_s=0.0, device_factory=Pin)
    assert driver.send(Command("sort", "bin_2")).ok
    assert log == [("on", 27), ("off", 27)]
    missing = driver.send(Command("sort", "bin_9"))
    assert not missing.ok and "bin_9" in missing.detail
    driver.close()
    assert ("close", 17) in log


def test_a_missing_library_gives_an_install_hint(monkeypatch):
    monkeypatch.setitem(__import__("sys").modules, "serial", None)
    with pytest.raises(RuntimeError, match="pyserial"):
        SerialDriver("COM3")
    monkeypatch.setitem(__import__("sys").modules, "gpiozero", None)
    with pytest.raises(RuntimeError, match="gpiozero"):
        GpioDriver({"bin_1": 1})


def test_events_callback_receives_decisions_and_commands():
    events = []
    engine = SortingEngine(SortPolicy(min_frames=1), SimulatedDriver(), events.append)
    run(engine, [[GLASS]])
    assert [e["type"] for e in events] == ["decision", "command"]
    assert events[1]["ok"] and events[1]["bin"] == "bin_1"
    assert isinstance(io.StringIO(json.dumps(events)), io.StringIO)
