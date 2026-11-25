# Sorting layer

The sorting layer consumes `Result` objects. For each tracked object, it accumulates class confidence across frames, waits for a policy trigger, chooses a class and bin, then sends a command through a driver. The same engine can replay a video with no camera or hardware.

## Pipeline

```text
video frame
   -> detect boxes
   -> discard boxes below min_area_fraction
   -> assign or keep track IDs
   -> accumulate per-class confidence votes
   -> wait for min_frames and the selected trigger
   -> choose class and check confidence, agreement, and bin mapping
   -> record decision in its bin or reject_bin
   -> queue command and send it through the driver
```

The CLI always tracks while sorting. `SortingEngine.process(result)` can also assign IDs itself when the incoming detections do not already have track IDs.

## Policy keys and defaults

`SortPolicy()` uses these values. The same complete policy is in [`examples/policy.yaml`](../../examples/policy.yaml); it can be loaded with `SortPolicy.from_yaml("examples/policy.yaml")` or passed to `mira sort --policy examples/policy.yaml`.

| Key | Default | Meaning and validation |
|---|---|---|
| `bins` | `glass: bin_1`, `metal: bin_2`, `paper: bin_3`, `plastic: bin_4`, `trash: bin_5` | Class-to-bin map. Only the five class names are accepted. An omitted class uses `reject_bin`. |
| `reject_bin` | `reject` | Destination used for a rejected or unmapped decision. Must not be empty. |
| `min_confidence` | `0.5` | Minimum mean confidence of the winning class. Range `0` to `1`. |
| `min_agreement` | `0.6` | Minimum winning share of all summed class confidence votes. Range `0` to `1`. |
| `min_frames` | `3` | Minimum observations of an object before a decision can happen. Must be `1` or more. |
| `min_area_fraction` | `0.002` | Ignore a box smaller than this fraction of the full frame area. Range `0` to `1`. |
| `trigger` | `immediate` | One of `immediate`, `line`, or `zone`. |
| `line_axis` | `y` | For a line trigger, `y` is a horizontal line; `x` is a vertical line. |
| `line_position` | `0.5` | Normalized line coordinate from `0` to `1`, measured along `line_axis`. |
| `line_direction` | `any` | For line crossing: `any`, `positive` (coordinate increases), or `negative` (coordinate decreases). |
| `zone` | `[0.25, 0.25, 0.75, 0.75]` | For a zone trigger, rectangle `[x1, y1, x2, y2]` as image fractions. Requires `x1 < x2` and `y1 < y2`. |
| `min_gap_frames` | `0` | Minimum processed frame distance between commands. Must be `0` or more. |
| `max_queue` | `5` | Maximum commands waiting for the gap. Must be `0` or more. |
| `max_age` | `5` | Frames without a detection before a track is forgotten. Must be `0` or more. |

The policy validates unknown keys, class names, ranges, trigger names, axis, direction, and zone geometry. Invalid YAML or values raise `ConfigError`.

## Triggers

The engine first requires `min_frames` observations. It then applies one trigger:

- `immediate`: decide as soon as `min_frames` is reached.
- `line`: decide once the tracked box center crosses the normalized line, in the allowed direction.
- `zone`: decide when the tracked box center is inside the normalized rectangle.

```text
line_axis: y                        line_axis: x
   positive y increases downward       positive x increases rightward

       y=0                                   x=0
   +---------+                           +---------+
   |         |                           |         |
---+-- line -+--- y=0.5              x=0 +---line---+ x=0.5
   |         |                           |         |
   +---------+                           +---------+

zone = [x1, y1, x2, y2]
   +-----------------------+
   |    +-----------+      |
   |    | zone      |      |
   |    +-----------+      |
   +-----------------------+
```

Line and zone coordinates are fractions of frame width or height, not pixels. Line crossing uses the center between consecutive observations; the first observation cannot count as a crossing.

## How a decision is made

For each observation, the engine adds that detection's confidence to the vote total for its class. If the same track has detections labelled `glass` with confidence `0.7` and `plastic` with confidence `0.2`, its current totals are `glass: 0.7`, `plastic: 0.2`.

When the trigger fires:

1. The class with the largest summed confidence is the winner.
2. `confidence` is the winning class's summed confidence divided by the number of observations labelled with that class. It must be at least `min_confidence`.
3. `agreement` is the winning class's summed confidence divided by the sum for all classes. It must be at least `min_agreement`.
4. The winning class must have an entry in `bins`.

The engine checks rejects in this order: `low confidence`, `classes disagree`, then `no bin for class`. A rejected decision uses `reject_bin` and is still recorded. If a driver is configured, the engine sends the reject-bin command like any other command.

## Replay a video

```console
python scripts/make_conveyor_demo.py conveyor.mp4
mira sort conveyor.mp4 --policy examples/policy.yaml --driver simulated --stride 8 --log sort.jsonl --report sort-report.json
```

One run processed 46 sampled frames, made 9 decisions, and sent 9 simulated commands. Three decisions went to `bin_2`; six went to `reject` for `low confidence`. This is an example run, not a performance score. See [the demo guide](demo.md) for its input and limits.

The Python equivalent is:

```python
from mira import Detector
from mira.sorting import SimulatedDriver, SortingEngine, SortPolicy

detector = Detector("exp019")
engine = SortingEngine(SortPolicy(), SimulatedDriver())
for result in detector.stream("conveyor.mp4", stride=8, track=True, keep_image=False):
    engine.process(result)
stats = engine.finish()
print(stats.to_dict())
```

Call `finish()` once after the stream ends. It flushes waiting commands, closes the driver, and sets the final `undecided_tracks` count.

## Logs and reports

`--log FILE` writes JSON Lines. Each line is one event:

- `decision` includes `track_id`, `frame_index`, winning `class_name`, `bin`, `confidence`, `agreement`, `frames_seen`, `rejected`, and `reason`.
- `command` includes `ok`, `detail`, `duration_ms`, and the command fields.
- `dropped` includes the command fields and the drop reason.

`--report FILE` writes one JSON object containing `model`, the full `policy`, `driver`, and the engine stats: `frames`, `decisions`, `per_bin`, `per_class`, `rejected_reasons`, `commands_sent`, `commands_failed`, `dropped`, and `undecided_tracks`.

`commands_sent` counts attempted sends, including failed sends. `commands_failed` counts unsuccessful results. Driver exceptions are caught and counted as failed commands so the stream can continue.

## Drivers

CLI syntax is passed after `--driver`:

| Driver | Exact `--driver` value | Behavior |
|---|---|---|
| Simulated | `simulated` or `sim` | Default. Records a successful simulated send; no device moves. |
| HTTP | `http:http://127.0.0.1:9000/sort` | Sends one JSON `POST` per command. The URL must use `http://` or `https://`. |
| Serial | `serial:COM3` or `serial:/dev/ttyUSB0:115200` | Writes `SORT <bin>` followed by a newline. Baud defaults to `115200`. Needs `pyserial`. |
| GPIO | `gpio:bin_1=17,bin_2=27` | Pulses the configured Raspberry Pi pins for each matching bin. Needs `gpiozero`. |

For example, the full replay invocation can specify `--driver simulated`; the default is the same. The Raspberry Pi and GPIO driver have not been tested on hardware. Serial and HTTP drivers have also not been evaluated as part of a real sorting setup.

To create a driver that appends each command to a JSONL file:

```python
import json
from pathlib import Path
from mira.sorting import Command, DriverResult

class JsonlDriver:
    name = "jsonl"
    def __init__(self, path: str):
        self.path = Path(path)
    def send(self, command: Command) -> DriverResult:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as log:
            log.write(json.dumps(command.to_dict()) + "\n")
        return DriverResult(True, f"appended {self.path}")
    def close(self) -> None:
        pass
```

Pass it to `SortingEngine(policy, JsonlDriver("commands.jsonl"))`. The complete runnable version is [`examples/custom_driver.py`](../../examples/custom_driver.py).

## Pacing, queue, and limits

When `min_gap_frames` is positive, the engine holds decisions until that many source-frame indexes have passed since the last send. If the waiting queue grows beyond `max_queue`, the oldest waiting commands are dropped and counted. At `finish()`, the remaining queue is flushed without waiting for more frames. Pacing is based on frame indexes, not wall-clock time.

Tracking uses greedy IoU matching and can lose identity when objects overlap, cross, or disappear. The engine only makes one decision per track. It does not control actuator timing, validate a physical bin, or estimate whether a real object was placed correctly. Use a simulated driver until your own device interface, safety behavior, and mechanics have been tested separately.
