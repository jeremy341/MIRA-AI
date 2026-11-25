# Python API

The public import package is `mira`. `Detector` loads a model once, then accepts image sources and returns `Result` objects.

## Quick start

From a checkout with the package dependencies installed:

```python
from mira import Detector

detector = Detector("exp019")
result = detector("website/static/figures/detect-01.jpg")

print(result.counts())
for detection in result:
    print(detection.class_name, detection.confidence, detection.box)
result.save("annotated.jpg")
```

`Detector` defaults to `mira_exp019`, confidence threshold `0.25`, and IoU threshold `0.45`. Model loading is the slow part, so keep one `Detector` and reuse it for a folder or stream.

## Inputs

`detector(source)` and `detector.predict(source)` accept:

- One image path or `Path`.
- A folder path. It returns one `Result` per image file directly in that folder, sorted by name. It does not recurse into subfolders. Supported suffixes are `.jpg`, `.jpeg`, `.png`, `.bmp`, and `.webp`.
- A NumPy image array or a PIL image. Arrays are interpreted as BGR; grayscale and four-channel arrays are converted to three channels.
- A list or tuple of image paths, arrays, or PIL images. The return value is a list of `Result` objects.

`Detector.stream(source)` accepts a video path, folder path, image path, or camera index such as `0`. It yields one `Result` per processed frame. Supported video suffixes are `.mp4`, `.avi`, `.mov`, `.mkv`, and `.webm`.

```python
for frame in detector.stream("conveyor.mp4", stride=2, max_frames=100, track=True):
    print(frame.frame_index, frame.counts())
```

`stride=2` runs inference on every second source frame. `max_frames` caps yielded results, not source frame count. `keep_image=False` avoids retaining each frame when you only need detections and counts.

## Thresholds and devices

```python
detector = Detector("exp019", conf=0.3, iou=0.45, device="cpu")
result = detector("photo.jpg", conf=0.4)
```

- `conf` is the minimum detection confidence. It defaults to `0.25` and must be between `0` and `1` when set on the constructor.
- `iou` is the box overlap threshold used by the backend and defaults to `0.45`. The constructor requires a value between `0` and `1`.
- `imgsz` optionally sets the inference image size.
- `device` is passed to the backend, for example `"cpu"` or `"cuda"`.
- `auto_pull=True` downloads the named model if it cannot be found locally. Otherwise missing models raise `ModelError` without downloading.

`Detector.stream(..., track=True)` applies the built-in IoU tracker to streamed frames. IDs are matched by box overlap, are class agnostic, and can change after missed frames or object crossings. Tracking is a lightweight conveyor/table tracker, not a general multi-object tracker. The default tracker forgets a track after more than five missed frames.

## `Detection` and `Result`

One detection has these fields:

| Field | Meaning |
|---|---|
| `class_id` | Integer class index from the model. |
| `class_name` | One of `glass`, `metal`, `paper`, `plastic`, or `trash`. |
| `confidence` | Model confidence for this detection. |
| `box` | Pixel coordinates `(x1, y1, x2, y2)` in the input image. |
| `track_id` | Integer track ID when tracking is enabled, otherwise `None`. |

`Detection` also provides `width`, `height`, `center`, `area`, and `with_track()`.

`Result` contains:

| Field | Meaning |
|---|---|
| `detections` | The list of `Detection` objects. |
| `image_shape` | `(height, width)` of the input. |
| `latency_ms` | Time spent in the backend prediction call. |
| `source` | Source path or camera label when available. |
| `frame_index` | Source video/folder frame index, or `None` for a direct image prediction. |
| `model` | Resolved model filename. |
| `image` | Original BGR image when `keep_image=True`. |

Useful methods:

- `counts()` returns counts for all five classes, including zeros.
- `filter(min_confidence=..., classes=[...])` returns a new `Result` with selected detections.
- `to_dict()`, `to_json()`, and `to_csv()` serialize results. CSV has one row per detection.
- `plot()` returns a new annotated BGR image. `save(path)` writes an annotated image and creates its parent folder.

`plot()` and `save()` need the original image. Keep the default `keep_image=True` or pass an image to `plot(image=...)` or `save(path, image=...)`.

## Model names and locations

The checkout bundles `mira_exp014.pt`, `mira_exp018.pt`, and `mira_exp019.pt`. `exp019`, `EXP-019`, `mira_exp019`, and `mira_exp019.pt` are accepted names for the same model. A path to an existing model file also works.

When resolving a name, MIRA searches the project `models/detection` directory, the user directory `~/.mira/models`, then `mira/assets/models/detection`. Set `MIRA_MODELS_DIR` to change the user directory. Existing names in an earlier directory take precedence over matching bundled names.

`mira pull exp019` downloads a published model to the user directory. Pulling is explicit unless `auto_pull=True` or a CLI command receives `--pull`.

## Errors

MIRA's public errors inherit from `MiraError`:

- `ModelError` reports a model that cannot be resolved or loaded. The message includes the available model names when resolution fails.
- `MiraError` reports invalid constructor thresholds, missing or unreadable images, unsupported array shape, invalid stream stride, or a source video/camera that cannot be opened.
- `ConfigError` is used for invalid sorting policies.

Backend-specific errors can also surface when a model runtime fails. Camera indexes are passed to OpenCV; a camera must exist and be accessible for `stream()` to open it.
