# MIRA 2.0 pipeline: shared contract

Several agents work in parallel in separate git worktrees. **Do not change anything defined here (names, routes, JSON
shapes, file ownership) without saying so in your final report.** If you need a change in a file another area owns,
describe it in the report instead of editing the file.

Base branch: `pipeline-2.0` (local). Create your own branch from it: `git switch -c pipe/<area> pipeline-2.0`.
Do **not** push, open pull requests, publish, or touch `main`. Commit in small steps with clear messages. Leave the
worktree clean when you finish.

## 1. What already exists on `pipeline-2.0`

- The import package is **`mira`** (renamed from `src`; `src` is a deprecated alias, do not use it in new code).
- `mira/detector.py`: `Detector(model, conf=, iou=, imgsz=, device=, auto_pull=)`; `detector(image|folder|list)` returns
  `Result` / `list[Result]`; `detector.detect_frame(frame_bgr)`; `detector.stream(source, stride=, max_frames=, track=)`.
- `mira/results.py`: `Detection(class_id, class_name, confidence, box, track_id)`, `Result(detections, image_shape,
  latency_ms, source, frame_index, model, image)` with `counts()`, `filter()`, `to_dict()`, `to_json()`, `to_csv()`,
  `plot()`, `save()`.
- `mira/backends/`: `onnx.py` (ONNX Runtime, no torch), `yolo.py` (Ultralytics), `create_backend(path)`.
- `mira/model_store.py`: `find_model`, `list_models`, `pull`, `user_models_dir()` (`~/.mira/models`, override
  `MIRA_MODELS_DIR`).
- `mira/tracking.py`: `IouTracker(iou_threshold, max_age, class_aware)`.
- `mira/sorting/`: `SortPolicy` (YAML, validated, `from_yaml`, `to_yaml`, `to_dict`, `from_dict`), `SortingEngine(policy,
  driver, on_event)` with `process(result)`, `finish()`, `.stats`, `.decisions`; drivers `SimulatedDriver`,
  `HttpDriver`, `SerialDriver`, `GpioDriver`, `parse_driver(spec)`.
- CLI: `mira detect`, `mira pull`, `mira sort` (in `mira/cli/detect.py`, `mira/cli/sort.py`).
- Dashboard backend: `mira/dashboard/backend/` (FastAPI, `v1/` API, SQLite). UI source: `mira/dashboard/ui/`
  (Svelte 5 + Vite + TypeScript, pnpm through `corepack pnpm`). See `docs/dashboard-v2/CONTRACT.md` for that part.

## 2. Conventions

- Python 3.11 and 3.12, type hints, line length 120. Interpreter on this machine:
  `C:\Users\jerem\AppData\Local\Programs\Python\Python311\python.exe` (the default `python` is 3.9 and will not work).
- Quality gate, all must pass before you report done:
  `python -m ruff check mira tests src`, `python -m ruff format --check mira tests src` (ruff 0.12.1),
  `python -m pytest tests -q`. CI also runs mypy 1.15 on `mira/` without `mira/dashboard/`
  (`--ignore-missing-imports --follow-imports=skip`), so keep non-dashboard code type clean.
- Tests never need a camera, GPU, hardware or network. Use fakes. Use `tmp_path`.
- No new third-party dependency in `pyproject.toml` unless your task says so (only the packaging agent edits it).
- Texts for people: plain, specific, no marketing tone, **no em dashes or en dashes**.
- JSON is snake_case. Class names are exactly `glass`, `metal`, `paper`, `plastic`, `trash`.
- Local first: nothing phones home. Downloads happen only when the user runs `mira pull` or passes `--pull`.
- `mira/cli/__init__.py` registers commands by import. If you add a command, add exactly one import line there and
  update the order list in `tests/test_cli.py::test_command_registration_order_is_stable` (the coordinator resolves
  merge conflicts in those two files).

## 3. Areas and file ownership

| Area | Agent | Owns (may create or edit) |
|---|---|---|
| **packaging** | L1 | `pyproject.toml`, `.github/**`, `MANIFEST.in`, `mira/py.typed`, `scripts/` smoke scripts, `tests/test_packaging*.py` |
| **tracking** | L2 | `mira/tracking.py`, `mira/sorting/engine.py`, `mira/sorting/policy.py`, `tests/test_api.py` (tracker tests), `tests/test_sorting*.py`, `tests/fixtures/conveyor*` helpers |
| **sorting-api** | L3 | `mira/dashboard/backend/v1/routers/sorting.py`, `mira/dashboard/backend/v1/sorting_service.py`, `mira/dashboard/backend/v1/migrations/0060_sorting.sql`, small hooks in `camera_service.py` / `engine/` / `recorder.py` / `v1/__init__.py` / `v1/events.py`, `tests/dashboard_v2/test_sorting*.py` |
| **collect** | L4 | `mira/collect.py`, `mira/finetune.py`, `mira/cli/collect.py`, `tests/test_collect*.py`, `tests/test_finetune*.py` |
| **bench** | L5 | `mira/bench.py`, `mira/cli/bench.py`, the `doctor` command in `mira/cli/system.py`, `tests/test_bench*.py` |
| **guides** | L6 | `README.md`, `docs/guides/**`, `examples/**`, `CONTRIBUTING.md` |
| **ui** | T1 | `mira/dashboard/ui/**` only |

## 4. Sorting API for the dashboard (owned by sorting-api, consumed by ui)

Prefix `/api/v1/sorting`. Errors are `HTTPException` with a human readable `detail` (404 unknown id, 409 wrong state,
422 invalid input).

- `GET /policy` -> the active policy as `SortPolicy.to_dict()` (default policy when none was saved).
- `PUT /policy` body: a policy object (any subset of keys; missing keys keep defaults). Validated with
  `SortPolicy.from_dict`; on invalid input answer `422` with `detail` listing every problem. Saves it (SQLite
  `sorting_policy`, one row) and returns the saved policy. Refused with `409` while live sorting runs.
- `GET /policy/default` -> `SortPolicy().to_dict()`.
- `POST /replay` body `{session_id: str, policy?: object}` -> `200` with
  `{session_id, frames, decisions: [Decision.to_dict()], stats: SortingStats.to_dict(), policy: {...}}`.
  Replays the stored detections of a recorded session through the policy (no model, no camera). Uses the frame size
  stored in the session `config` (`frame_width`, `frame_height`); sessions recorded without it answer `422`
  ("This session has no frame size, so line and zone triggers cannot be replayed"). The recorder and the batch
  runner must start storing `frame_width` and `frame_height` in `config_json`. Detections are grouped by
  `frame_index`; a session without frame indexes is grouped by `ts`.
- `POST /start` body `{driver?: "simulated"}` -> live sorting state. Attaches a `SortingEngine` to the running camera
  stream (`409` if no stream runs or live sorting already runs). Only `simulated` is accepted from the API. A real
  driver can be set by the server operator with the environment variable `MIRA_SORT_DRIVER` (same text as
  `mira sort --driver`), which then replaces the default.
- `POST /stop` -> final state (stats), `409` if not running.
- `GET /status` -> `{running: bool, driver: str, started_at: str|null, policy: {...}, stats: SortingStats.to_dict(),
  recent_decisions: [Decision.to_dict() + {"ts": iso}], bins: {bin_name: count}}` (last 50 decisions).
- `GET /decisions?limit=100&offset=0` -> `{decisions: [...], total}` from SQLite `sort_decisions`
  (`id, ts, session_id NULL, track_id, class_name, bin, confidence, agreement, frames_seen, rejected, reason`).
- Events (EventBus types, delivered on `/ws/v1/events`): `sorting_decision` (data = `Decision.to_dict()` plus
  `ts`) and `sorting_command` (data = the engine `command` event: `ok, detail, duration_ms, bin, class_name,
  track_id, confidence, frame_index`), `sorting_state` (data = `{running, driver}`). Add the three names to
  `EVENT_TYPES` in `mira/dashboard/backend/v1/events.py`.

## 5. Reports

End with a short report: what you built, files you touched, the commands you ran and their results (test counts),
anything you could not do, and proposed changes to this contract. Do not paste long code.
