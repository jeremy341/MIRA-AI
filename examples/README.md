# Runnable examples

These scripts run from the repository root with Python 3.11 or 3.12 and the model bundled in the source tree. They use
the sample photos under `website/static/figures`; no camera, hardware, model download, or network access is needed.

Set `PYTHONPATH=.` before running them so Python imports the checkout's `mira` package. The scripts create output in
the system temporary directory by default. Set `MIRA_EXAMPLE_OUTPUT_DIR` to choose another directory.

```powershell
$env:PYTHONPATH = "."
python examples/detect_image.py
python examples/detect_folder_to_csv.py
python examples/stream_video.py
python examples/sort_replay.py
python examples/custom_driver.py
```

- `detect_image.py` detects one photo and saves an annotated copy.
- `detect_folder_to_csv.py` runs the eight sample photos and writes one CSV row per detection. Pass `--output detections.csv` to choose the file.
- `stream_video.py` makes a small local conveyor video when no video path is supplied, then streams it with tracking enabled.
- `sort_replay.py` builds a simulated sorting engine and feeds it video results. Pass a video path to replay another file.
- `custom_driver.py` sends a decision for one photo to `AppendFileDriver`, which appends a JSON command to a file. This is an example driver, not a hardware interface.
- `policy.yaml` contains every sorting policy key with the current default value and a short comment.

The optional subprocess smoke tests run each Python example with real inference and can take a few minutes:

```powershell
$env:MIRA_RUN_EXAMPLES = "1"
python -m pytest tests/test_examples.py -q
```
