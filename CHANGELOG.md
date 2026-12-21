# Changelog

All notable changes to MIRA are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- A public Python API: `from mira import Detector`. `Detector("exp019")("photo.jpg")` returns a `Result` with
  boxes, classes and confidences, per-class counts, `to_json()`, `to_csv()`, `plot()` and `save()`. It also reads
  folders, video files and cameras (`Detector.stream`), with optional object tracking.
- An ONNX Runtime backend that runs exported models with numpy and OpenCV only (no PyTorch), next to the
  Ultralytics backend. On the bundled EXP-019 export it gives the same boxes and confidences as Ultralytics and runs
  faster on a CPU.
- `mira detect <image|folder|video|camera>` with `--save`, `--json`, `--csv`, `--track`, `--stride` and `--show`.
- `mira pull <model>` downloads a published model from Hugging Face into `~/.mira/models`.
- A sorting engine (`mira.sorting`) and `mira sort`: it tracks objects, decides one bin per object by confidence
  weighted vote, rejects uncertain objects with a logged reason, paces commands to the actuator and counts what it
  could not send. Triggers: immediately, when an object crosses a line, or when it is inside a zone. Replay a video
  without any hardware to see what would have been sorted. Drivers: simulated, HTTP, serial and Raspberry Pi GPIO.
- A dependency-free IoU tracker (`mira.IouTracker`).

### Changed
- **Breaking:** the importable package is now `mira` (it was `src`). `import src...` still works for one release
  and warns; it is removed in 2.1. The `mira` command is unchanged.

## [2.0.0rc2] (release candidate)

### Added
- Bundled selectable `mira_exp020.pt` (the selected EXP-020.01 checkpoint).
  Material-presence micro-F1: 86.34% on the 805-photo Phase B replay.
  Use the Torch extra for inference. Existing defaults and EXP-019 ONNX are unchanged.

### Changed
- EXP-018 PyTorch weights are download-only in RC2 (`mira pull exp018`); the
  checkpoint remains available for comparisons.

## [2.0.0rc1] (release candidate)

### Changed
- Benchmark CLI and dashboard require an explicit dataset split. Add
  `--split train|val|test` to CLI invocations and select the matching split
  in the dashboard. API callers must supply `split` when creating a
  benchmark run. A missing split or label file now fails; training data
  is never substituted for validation or test data.
- First-party CLI, dashboard and benchmark inference share the same
  Ultralytics detector path. Still images do not update the camera tracker.

### Fixed
- Third-party model inference supports non-max suppression in both the
  older and newer Ultralytics module locations.

## [1.1.0] - 2026-11-25

### Added
- Dashboard v2: a new interface (Svelte, light theme) with Detect, Sessions,
  Models, Analytics and Settings. The old dashboard remains at `/legacy`.
- Sessions: start, name and stop a run, review it, and replay its timeline.
- Export: session detections as CSV or JSON, and a one-page HTML report.
- Model compare and benchmark: run two models on the same image, or run
  `mira benchmark` from the dashboard.
- Video and batch input: import images, a folder or a video as background jobs
  with progress and cancel.
- Hardware history (processor, memory, temperature) and a sorting-arm
  placeholder API with an event log. No robot is connected; commands are
  simulated.
- New MIRA logo.
- `lap` is now a declared dependency, so object tracking works offline.

### Changed
- Package metadata: added PyPI classifiers, Documentation, Issues, Changelog and
  Hugging Face project links, and removed a placeholder author email.
- The dashboard backend is split into smaller modules and keeps its data in a
  local SQLite database.

### Fixed
- CI is green again: Ruff, formatting and mypy errors are resolved, and tests no
  longer depend on the local-only `scripts/run_exp020.py`.
- `camera_service` raised `NameError` in `get_statistics` because `defaultdict`
  was not imported.

## [1.0.3] - 2026-10-27

### Changed
- The package homepage now points to the project portfolio.

## [1.0.2] - 2026-08-24

### Added
- The EXP-014, EXP-018 and EXP-019 detector weights ship inside the PyPI package,
  so no model download is needed after installation.

## [1.0.1] - 2026-08-21

### Changed
- Prepared the PyPI release: packaging, CLI entry point and dashboard assets.

## [1.0.0] - 2026-08-19

### Added
- First public release: YOLO11n waste detection for glass, metal, paper, plastic
  and trash, the `mira` CLI, a local dashboard, and dataset, training and
  evaluation tooling.

[Unreleased]: https://github.com/jeremy341/MIRA-AI/compare/v1.1.0...HEAD
[1.1.0]: https://github.com/jeremy341/MIRA-AI/compare/v1.0.3...v1.1.0
[1.0.3]: https://github.com/jeremy341/MIRA-AI/compare/v1.0.2...v1.0.3
[1.0.2]: https://github.com/jeremy341/MIRA-AI/releases/tag/v1.0.2
[1.0.1]: https://github.com/jeremy341/MIRA-AI/releases/tag/v1.0.1
[1.0.0]: https://github.com/jeremy341/MIRA-AI/releases/tag/v1.0.0
