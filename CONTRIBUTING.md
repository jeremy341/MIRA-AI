# Contributing to MIRA

Small, focused changes are easiest to review. Use Python 3.11 or 3.12. The importable package and application code are under `mira/`; `src/` is a deprecated compatibility alias and should not be used for new imports or code.

## Python quality gate

Run these commands from the repository root with the project development dependencies installed:

```powershell
$env:PYTHONPATH = "."
python -m ruff check mira tests src examples
python -m ruff format --check mira tests src examples
python -m mypy mira/ --ignore-missing-imports --follow-imports=skip --exclude 'mira/dashboard/'
python -m pytest tests -q
```

Add or update tests for behavior changes. Tests use local fixtures and do not need a camera, GPU, or hardware. The examples smoke test is skipped during normal test runs. To run it with bundled weights and photos:

```powershell
$env:PYTHONPATH = "."
$env:MIRA_RUN_EXAMPLES = "1"
python -m pytest tests/test_examples.py -q
```

## Dashboard UI

The Svelte dashboard UI is in `mira/dashboard/ui/`. It uses pnpm through Corepack and Node 22 or newer. From the repository root, install the locked dependencies, run the UI checks and tests, and build the static UI:

```powershell
corepack pnpm --dir mira/dashboard/ui install --frozen-lockfile
corepack pnpm --dir mira/dashboard/ui run test
corepack pnpm --dir mira/dashboard/ui run build
```

The build writes to `mira/dashboard/frontend/dist/`, which FastAPI serves from `mira dashboard`. The generated directory is ignored by Git.

## Data and model files

Dataset files and trained model weights are not committed. See [`docs/DATASET_ORIGINS.md`](docs/DATASET_ORIGINS.md) for dataset sources and licenses. Keep large generated files out of pull requests. When reporting model metrics, name the dataset split and distinguish validation results from camera or sorting evaluation.
