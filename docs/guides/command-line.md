# Command line

Install the package from this checkout, then run the `mira` entry point from a shell. The source checkout currently registers these 19 commands:

```text
detect, pull, sort, train, export, eval-yolo, live, download, merge, datasets, validate, doctor, config, models, experiments, benchmark, generate, dashboard, wizard
```

The examples and output excerpts below were run against this checkout with Python 3.11. Output paths and inference latency vary by machine. `mira --help` and each command's `--help` show the full options.

## Detect

Run an image, folder, video, or camera source. The default model is `exp019`; confidence defaults to `0.25` and IoU to `0.45`.

```console
mira detect website/static/figures/detect-01.jpg
```

Output from one run:

```text
Model mira_exp019.pt (UltralyticsBackend), confidence 0.25
detect-01.jpg: 1 object (glass 1), 2777 ms
Done: 1 frame, 1 objects (glass 1).
```

For a folder, add `--csv detections.csv` or `--json detections.json`. Use `--save annotated` to write annotated images or a video into that directory. `--track` adds IDs in a stream. `--stride 2` processes every second video or camera frame. `--max-frames 100` stops after 100 processed frames. `--show` opens a window and requires a display.

The folder command was also run against the eight bundled website photos:

```console
mira detect website/static/figures --csv detections.csv
```

Its summary was `Done: 8 frames, 7 objects (glass 2, metal 1, paper 2, plastic 1, trash 1).` The CSV contains one row per detection, with frame index, class, confidence, box coordinates, and optional track ID.

## Pull a model

`mira pull` downloads published model files from Hugging Face into `~/.mira/models`. It does not download unless called. `MIRA_MODELS_DIR` changes the destination.

```console
mira pull exp019
```

With `MIRA_MODELS_DIR` set to `examples/pulled-models`, the command downloaded the 5.2 MB model and ended with:

```text
exp019: examples\pulled-models\mira_exp019.pt
Models are kept in examples\pulled-models
```

The path changes on your machine. Names such as `exp019` resolve to `mira_exp019.pt`; a supported model extension can be included to request a published `.pt`, `.onnx`, or `.tflite` file.

## Sort a video

`mira sort` runs detection, tracking, policy decisions, and a driver on each processed frame. It uses the simulated driver by default, so it moves nothing.

```console
python scripts/make_conveyor_demo.py conveyor.mp4
mira sort conveyor.mp4 --policy examples/policy.yaml --driver simulated --stride 8 --log sort.jsonl --report sort-report.json
```

One run printed these final lines:

```text
Frames processed: 46
Objects decided:  9 (rejected: 6)
  bin_2      3
  reject     6
  rejected: low confidence x6
Commands sent:    9 (failed: 0, dropped: 0)
The driver is simulated: nothing was moved. Counts show what would have been sorted.
Wrote sort-report.json
```

This output is from the generated sample video and the default values in `examples/policy.yaml`. Read [Sorting](sorting.md) and [Demo](demo.md) for what these counts mean.

Print the current default policy without opening a source:

```console
mira sort --print-policy
```

This printed `trigger: immediate`, `min_frames: 3`, `min_confidence: 0.5`, and `min_agreement: 0.6` in the current checkout. `mira sort --help` lists the source, policy, driver, pacing, log, report, annotated-video, show, and pull options.

## Other registered commands

Every command below was probed in this checkout. For commands that need training data, a model artifact, camera, interactive input, or a long-running server, the example is its actual `--help` invocation, and the output excerpt is the first usage line. For read-only commands, the example ran the command itself.

| Command | Example invocation | Output observed |
|---|---|---|
| `train` | `mira train --help` | `usage: mira train [-h] [--config CONFIG] [--model MODEL] [--dataset DATASET]` |
| `export` | `mira export --help` | `usage: mira export [-h] --model MODEL [--formats FORMATS [FORMATS ...]]` |
| `eval-yolo` | `mira eval-yolo --help` | `usage: mira eval-yolo [-h] [--model [MODEL]] [--data DATA]` |
| `live` | `mira live --help` | `usage: mira live [-h] [--model [MODEL]] [--camera CAMERA]` |
| `download` | `mira download --list` | `No model download is required.` |
| `merge` | `mira merge --help` | `usage: mira merge [-h] --sources SOURCES [SOURCES ...] --output OUTPUT` |
| `datasets` | `mira datasets` | Header: `Key                      Name                             Format       Exists`; the five registered source folders were absent in this checkout. |
| `validate` | `mira validate --help` | `usage: mira validate [-h] --dataset DATASET` |
| `doctor` | `mira doctor` | Local output ended with `Status: HEALTHY`; it also reported no dataset sources available. |
| `config` | `mira config --validate` | `mira.yaml is valid`; classes were `glass, metal, paper, plastic, trash`. |
| `models` | `mira models` | Listed bundled EXP-018, EXP-019, and EXP-014 `.pt` models. |
| `experiments` | `mira experiments` | Listed `exp009_yolov8n_int8.yaml`, `exp014_yolo11n_multidataset.yaml`, and `exp020_yolo11n_roboflow_dominant.yaml`. |
| `benchmark` | `mira benchmark --help` | `usage: mira benchmark [-h] --models MODELS [MODELS ...] [--dataset DATASET]` |
| `generate` | `mira generate --help` | `usage: mira generate [-h] {kaggle,colab,docker} ...` |
| `dashboard` | `mira dashboard --help` | `usage: mira dashboard [-h] [--host HOST] [--port PORT]` |
| `wizard` | `mira wizard --help` | `usage: mira wizard [-h] [--auto-start]` |

The command list comes from `mira --help`. `mira dashboard` binds to `127.0.0.1:8000` by default. `mira live` opens a camera workflow, but real-camera evaluation has not been done.
