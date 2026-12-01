# CLI commands for diagnostics, config display, model listing, and benchmarking.

import importlib
import importlib.metadata
import json
import os
import platform
import shutil
import sys
import tempfile
from importlib.util import find_spec
from pathlib import Path
from typing import Any

from mira.config import DEFAULT_CONF, PROJECT_FOLDER_HINT, ROOT_DIR
from mira.version import __version__
from mira.pipeline.registry import register_command


CORE_DEPENDENCIES = (
    ("cv2", "opencv-python"),
    ("numpy", "numpy"),
    ("psutil", "psutil"),
    ("yaml", "PyYAML"),
    ("PIL", "Pillow"),
    ("onnxruntime", "onnxruntime"),
)
OPTIONAL_EXTRAS = {
    "torch": (
        ("ultralytics", "ultralytics"),
        ("torch", "torch"),
        ("torchvision", "torchvision"),
        ("lap", "lap"),
    ),
    "dashboard": (
        ("fastapi", "fastapi"),
        ("pydantic", "pydantic"),
        ("uvicorn", "uvicorn"),
        ("websockets", "websockets"),
        ("multipart", "python-multipart"),
        ("ultralytics", "ultralytics"),
        ("torch", "torch"),
        ("torchvision", "torchvision"),
        ("lap", "lap"),
    ),
    "train": (
        ("ultralytics", "ultralytics"),
        ("torch", "torch"),
        ("torchvision", "torchvision"),
        ("lap", "lap"),
        ("pyarrow", "pyarrow"),
    ),
    "analysis": (
        ("matplotlib", "matplotlib"),
        ("pandas", "pandas"),
        ("sklearn", "scikit-learn"),
        ("scipy", "scipy"),
    ),
    "tensorflow": (("tensorflow", "tensorflow"),),
}
# Real detector files are megabytes. Anything this small is a placeholder or a broken download.
MIN_MODEL_BYTES = 1024


def _check(status: str, name: str, message: str, *, required: bool = False) -> dict[str, Any]:
    return {"status": status, "name": name, "message": message, "required": required}


def _package_version(distribution: str) -> str | None:
    try:
        return importlib.metadata.version(distribution)
    except importlib.metadata.PackageNotFoundError:
        return None


def _require_installed(module: str) -> None:
    """Raise if `module` is not installed. Looking it up is far faster than importing torch and friends."""
    if find_spec(module) is None:
        raise ModuleNotFoundError(f"No module named {module!r}", name=module)


def _dependency_checks(*, import_module=None, version_for=None, deep: bool = False) -> list[dict[str, Any]]:
    importer = import_module or importlib.import_module
    optional_probe = import_module or (importlib.import_module if deep else _require_installed)
    get_version = version_for or _package_version
    checks = []
    for module, distribution in CORE_DEPENDENCIES:
        try:
            importer(module)
        except Exception as exc:
            checks.append(
                _check("FAIL", distribution, f"missing or cannot import ({type(exc).__name__})", required=True)
            )
        else:
            version = get_version(distribution) or "version unknown"
            checks.append(_check("OK", distribution, f"installed, version {version}", required=True))

    for extra, packages in OPTIONAL_EXTRAS.items():
        missing, broken = [], []
        for module, distribution in packages:
            try:
                optional_probe(module)
            except ModuleNotFoundError:
                missing.append(distribution)
            except Exception as exc:
                broken.append(f"{distribution} ({type(exc).__name__})")
        hint = f'install with pip install "mira-ai[{extra}]"'
        if broken:
            checks.append(
                _check("WARN", f"Optional extra {extra}", f"cannot import {', '.join(broken + missing)}; {hint}")
            )
        elif missing:
            # An extra you did not install is not a problem with this machine.
            checks.append(_check("INFO", f"Optional extra {extra}", f"not installed ({', '.join(missing)}); {hint}"))
        else:
            versions = ", ".join(
                f"{distribution} {get_version(distribution) or 'version unknown'}" for _, distribution in packages
            )
            checks.append(_check("OK", f"Optional extra {extra}", f"installed: {versions}"))

    return checks


def _check_write_access(directory: Path, target: Path | None = None) -> tuple[bool, str]:
    try:
        directory.mkdir(parents=True, exist_ok=True)
        if target is not None and target.exists() and not os.access(target, os.W_OK):
            return False, f"{target} is not writable"
        with tempfile.NamedTemporaryFile(prefix=".mira-doctor-", dir=directory, delete=True):
            pass
    except (OSError, ValueError) as exc:
        return False, f"{directory} is not writable ({type(exc).__name__})"
    return True, f"{directory} is writable"


def _camera_check(index: int, *, timeout_seconds: float = 2.0) -> dict[str, Any]:
    import threading

    result: dict[str, Any] = {"opened": False, "error": None}

    def open_and_release() -> None:
        capture = None
        try:
            import cv2

            capture = cv2.VideoCapture(index)
            result["opened"] = bool(capture.isOpened())
        except Exception as exc:
            result["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            if capture is not None:
                try:
                    capture.release()
                except Exception:
                    pass

    worker = threading.Thread(target=open_and_release, name="mira-doctor-camera", daemon=True)
    worker.start()
    worker.join(timeout_seconds)
    if worker.is_alive():
        return _check("WARN", f"Camera {index}", f"check timed out after {timeout_seconds:.1f} seconds")
    if result["opened"]:
        return _check("OK", f"Camera {index}", "opened and released")
    detail = result["error"] or "could not be opened"
    return _check("WARN", f"Camera {index}", detail)


def build_doctor_report(camera: int | None = None, deep: bool = False) -> dict[str, Any]:
    """Collect local diagnostics without raising for expected environment problems."""
    from mira.config import config_source, validate_config
    from mira.model_store import list_models

    checks: list[dict[str, Any]] = []
    python_version = platform.python_version()
    supported_python = (3, 11) <= sys.version_info[:2] < (3, 13)
    checks.append(
        _check(
            "OK" if supported_python else "FAIL",
            "Python version",
            f"{python_version} (requires >=3.11,<3.13)",
            required=True,
        )
    )
    checks.append(_check("OK", "Platform", platform.platform()))
    machine: dict[str, Any] = {"python_version": python_version, "platform": platform.platform()}

    try:
        config_errors = validate_config()
    except Exception as exc:
        config_errors = [f"configuration check failed ({type(exc).__name__})"]
    if config_errors:
        checks.append(_check("FAIL", "Configuration", "; ".join(config_errors), required=True))
    else:
        config_file = config_source()
        message = f"{config_file} is valid" if config_file else "no mira.yaml here; using the built-in defaults"
        checks.append(_check("OK", "Configuration", message))

    checks.extend(_dependency_checks(deep=deep))
    try:
        import onnxruntime

        providers = list(onnxruntime.get_available_providers())
    except Exception:
        providers = []
    machine["onnxruntime_providers"] = providers
    checks.append(
        _check("OK" if providers else "WARN", "ONNX Runtime providers", ", ".join(providers) or "not available")
    )

    try:
        from mira.deploy import check_environment, detect_hardware, suggest_model

        hardware = detect_hardware()
        machine["cpu_count"] = hardware.cpu_count
        machine["total_ram_mb"] = hardware.memory_mb
        machine["is_raspberry_pi"] = hardware.is_raspberry_pi
        checks.append(
            _check(
                "OK",
                "Hardware",
                f"{hardware.platform} ({hardware.arch}); {hardware.cpu_count} CPUs; {hardware.memory_mb} MB RAM; "
                f"CUDA {'available ' + hardware.cuda_version if hardware.has_cuda else 'not detected'}; "
                f"suggested model format {suggest_model(hardware)}",
            )
        )
        env_warnings = check_environment()
        if env_warnings:
            checks.extend(_check("WARN", "Environment", warning) for warning in env_warnings)
        else:
            checks.append(_check("OK", "Environment", "existing runtime checks passed"))
    except Exception as exc:
        checks.append(_check("WARN", "Hardware", f"hardware check unavailable ({type(exc).__name__})"))

    models: list[dict[str, Any]] = []
    has_torch_backend = all(find_spec(name) is not None for name in ("torch", "ultralytics"))
    try:
        for model in list_models():
            backend = "onnx" if model.path.suffix.lower() == ".onnx" else "ultralytics"
            record = {
                "name": model.name,
                "size_mb": model.size_mb,
                "location": model.location,
                "backend": backend,
                "path": str(model.path),
            }
            models.append(record)
            detail = f"{model.size_mb:.2f} MB, {model.location}, {backend}"
            status = "OK"
            if model.path.is_file() and model.path.stat().st_size < MIN_MODEL_BYTES:
                status = "WARN"
                detail += f"; only {model.path.stat().st_size} bytes, not a real model: {model.path}"
            elif backend == "ultralytics" and not has_torch_backend:
                status = "INFO"
                detail += '; needs pip install "mira-ai[torch]"'
            checks.append(_check(status, f"Model {model.name}", detail))
        if not models:
            checks.append(_check("WARN", "Detector models", "none found; use mira pull to add a model"))
    except Exception as exc:
        checks.append(_check("WARN", "Detector models", f"model listing failed ({type(exc).__name__})"))

    try:
        from mira.pipeline.models import ModelRegistry

        registry = ModelRegistry()
        legacy_model_count = registry.discover()
        checks.append(
            _check(
                "OK" if legacy_model_count else "INFO",
                "Project model registry",
                f"{legacy_model_count} model(s) discovered"
                if legacy_model_count
                else "no project registry models found",
            )
        )
    except Exception as exc:
        checks.append(_check("WARN", "Project model registry", f"check unavailable ({type(exc).__name__})"))

    try:
        from mira.pipeline.dataset import DatasetRegistry

        datasets = DatasetRegistry()
        dataset_count = datasets.discover()
        available = [source for source in datasets.list_sources() if source["exists"]]
        checks.append(
            _check(
                "OK" if available else "INFO",
                "Datasets",
                f"{len(available)}/{dataset_count} dataset source(s) available"
                if available
                else "no training datasets here (only needed for training)",
            )
        )
        for source in available:
            checks.append(_check("OK", f"Dataset {source['key']}", source["name"]))
    except Exception as exc:
        checks.append(_check("WARN", "Datasets", f"check unavailable ({type(exc).__name__})"))

    mira_dir = Path.home() / ".mira"
    writable, detail = _check_write_access(mira_dir)
    checks.append(_check("OK" if writable else "WARN", "MIRA data directory", detail))
    has_dashboard = all(find_spec(name) is not None for name in ("fastapi", "uvicorn"))
    try:
        from mira.dashboard.backend.v1.storage import default_db_path

        database_path = default_db_path()
        writable, detail = _check_write_access(database_path.parent, target=database_path)
        checks.append(_check("OK" if writable else "WARN", "Dashboard database", f"{database_path}: {detail}"))
        machine["dashboard_database_path"] = str(database_path)
    except Exception as exc:
        status = "WARN" if has_dashboard else "INFO"
        checks.append(_check(status, "Dashboard database", f"path check unavailable ({type(exc).__name__})"))

    try:
        free_bytes = shutil.disk_usage(Path.home()).free
        machine["free_disk_bytes"] = free_bytes
        free_gb = free_bytes / (1024**3)
        checks.append(_check("WARN" if free_gb < 1.0 else "OK", "Free disk space", f"{free_gb:.2f} GiB"))
    except OSError as exc:
        checks.append(_check("WARN", "Free disk space", f"unavailable ({type(exc).__name__})"))

    ui_index = Path(__file__).resolve().parent.parent / "dashboard" / "frontend" / "dist" / "index.html"
    ui_exists = ui_index.is_file()
    ui_status = "OK" if ui_exists else "WARN" if has_dashboard else "INFO"
    checks.append(_check(ui_status, "Dashboard UI build", str(ui_index) if ui_exists else "not built"))
    if camera is not None:
        checks.append(_camera_check(camera))

    required_failures = [check for check in checks if check["status"] == "FAIL" and check["required"]]
    warnings = [check for check in checks if check["status"] == "WARN"]
    verdict = "FAILED" if required_failures else "HEALTHY WITH WARNINGS" if warnings else "HEALTHY"
    return {
        "machine": machine,
        "checks": checks,
        "models": models,
        "verdict": verdict,
        "exit_code": 1 if required_failures else 0,
    }


def _add_doctor_args(parser):
    parser.add_argument("--camera", type=int, default=None, help="Also check whether camera index N opens.")
    parser.add_argument("--deep", action="store_true", help="Import each optional package to test it (slower).")
    parser.add_argument(
        "--json", dest="json_path", metavar="FILE", help="Write machine-readable diagnostics as JSON ('-' for stdout)."
    )


@register_command("doctor", "Check the project environment and configuration", add_args=_add_doctor_args)
def cmd_doctor(args):
    options = {"camera": getattr(args, "camera", None)}
    if getattr(args, "deep", False):
        options["deep"] = True
    report = build_doctor_report(**options)
    json_path = getattr(args, "json_path", None)
    if json_path == "-":
        print(json.dumps(report, indent=2))
    else:
        print(f"MIRA Doctor v{__version__}")
        for check in report["checks"]:
            print(f"[{check['status']}] {check['name']}: {check['message']}")
        print(f"Verdict: {report['verdict']}")
        if json_path:
            try:
                output_path = Path(json_path)
                output_path.parent.mkdir(parents=True, exist_ok=True)
                output_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            except OSError as exc:
                print(f"[WARN] JSON report: could not write {json_path} ({type(exc).__name__})")
    if report["exit_code"]:
        sys.exit(report["exit_code"])


def _add_config_args(parser):
    parser.add_argument(
        "--validate", action="store_true", help="Validate the configuration and check referenced paths."
    )


@register_command("config", "Display current project configuration", add_args=_add_config_args)
def cmd_config(args):
    import json

    from mira.config import (
        DETECTION_DIR,
        MODELS_DIR,
        PROJECT_CONFIG,
        ROOT_DIR,
        config_source,
        get_project_config,
        validate_config,
    )

    if args.validate:
        errors = validate_config()
        if errors:
            print("\n  Configuration errors:")
            for e in errors:
                print(f"    X {e}")
            print()
            sys.exit(1)

        source = config_source()
        print(f"\n  {source} is valid" if source else "\n  No mira.yaml found here. The built-in defaults are valid.")

        class_config = PROJECT_CONFIG.get("classes", {})
        class_names = class_config.get("names", [])
        print(f"  Classes: {', '.join(class_names)}")

        training = PROJECT_CONFIG.get("training", {})
        model = training.get("default_model", "yolo11n.pt")
        epochs = training.get("default_epochs", 120)
        batch = training.get("default_batch_size", 32)
        print(f"  Training: {model}, {epochs} epochs, batch {batch}")

        datasets_dir = ROOT_DIR / "datasets"
        if datasets_dir.exists():
            found = []
            for dataset_dir in datasets_dir.iterdir():
                if not dataset_dir.is_dir():
                    continue
                if dataset_dir.name.startswith(".") or dataset_dir.name == "registry":
                    continue
                found.append(dataset_dir.name)
            if found:
                print(f"  Datasets: {', '.join(found)}")
            else:
                print("  Datasets: none found")
        else:
            print("  Datasets: directory missing")

        if MODELS_DIR.exists():
            pt_count = 0
            tflite_count = 0
            if DETECTION_DIR.exists():
                pt_count = len(list(DETECTION_DIR.glob("*.pt")))
                tflite_count = len(list(DETECTION_DIR.glob("*.tflite")))
            print(f"  Models: {pt_count} .pt, {tflite_count} .tflite")
        else:
            print("  Models: directory missing")

        print()
        return

    cfg = get_project_config()
    print("\n  Current MIRA Configuration (mira.yaml)")
    print(f"  {'=' * 50}")
    print(json.dumps(dict(cfg), indent=4))
    print()


@register_command("models", "List Detector and project model files")
def cmd_models(args):
    from mira.model_store import list_models as list_detector_models
    from mira.pipeline.models import ModelRegistry

    detector_models = list_detector_models()
    print("Detector models (loadable by Detector)")
    print(f"{'Name':<30} {'Size':<12} {'Location':<10} {'Backend'}")
    print("-" * 72)
    if detector_models:
        for model in detector_models:
            backend = "onnx" if model.path.suffix.lower() == ".onnx" else "ultralytics"
            print(f"{model.name:<30} {model.size_mb:.2f} MB{'':<5} {model.location:<10} {backend}")
    else:
        print("No Detector models found.")

    registry = ModelRegistry()
    registry.discover()
    models = registry.list_models()
    print("\nProject model registry")
    if not models:
        print("No model files found.")
        return
    print(f"{'Label':<50} {'Type':<16} {'Size':<10}")
    print("-" * 76)
    for m in models:
        size = m.get("size_mb")
        if isinstance(size, int | float):
            size_str = f"{size:.1f} MB"
        else:
            size_str = ""
        print(f"{m['label']:<50} {m['model_type']:<16} {size_str:<10}")


@register_command("experiments", "List all experiment YAML configs in experiments/")
def cmd_experiments(args):
    exp_dir = ROOT_DIR / "experiments"
    if not exp_dir.exists():
        print(f"No experiments/ directory found in {ROOT_DIR}.")
        print(PROJECT_FOLDER_HINT)
        return
    yaml_files = sorted(exp_dir.glob("*.yaml"))
    if not yaml_files:
        print("No experiment YAML files found.")
        return
    import yaml as _yaml

    print(f"{'File':<50} {'Description'}")
    print("-" * 80)
    for p in yaml_files:
        with open(p, encoding="utf-8") as f:
            try:
                data = _yaml.safe_load(f)
            except _yaml.YAMLError as e:
                print(f"  Warning: Could not parse {p.name}: {e}")
                continue
        experiment_data = data or {}
        desc = experiment_data.get("name", experiment_data.get("model", ""))
        print(f"{p.name:<50} {desc}")


def _add_benchmark_args(parser):
    from mira.pipeline.splits import DATASET_SPLITS

    parser.add_argument("--models", type=str, nargs="+", required=True, help="Model paths to benchmark.")
    parser.add_argument(
        "--dataset", type=str, default=None, help="Dataset YAML or directory for evaluation (optional)."
    )
    parser.add_argument("--split", choices=DATASET_SPLITS, required=True, help="Dataset split to evaluate.")
    parser.add_argument(
        "--conf", type=float, default=DEFAULT_CONF, help=f"Confidence threshold (default: {DEFAULT_CONF})."
    )
    parser.add_argument("--max-images", type=int, default=100, help="Max images to evaluate (default: 100).")
    parser.add_argument("--output", type=str, default=None, help="Output path for benchmark report.")


@register_command("benchmark", "Benchmark multiple models for accuracy and latency", add_args=_add_benchmark_args)
def cmd_benchmark(args):
    from mira.pipeline.benchmark import ModelBenchmark

    from .inference import resolve_detection_data_yaml

    if args.max_images is not None and args.max_images < 1:
        print("Error: --max-images must be >= 1")
        sys.exit(2)
    try:
        dataset = Path(args.dataset).expanduser() if args.dataset is not None else resolve_detection_data_yaml(None)
        bench = ModelBenchmark.from_registry(
            model_names=args.models,
            dataset_path=dataset,
            conf=args.conf,
            max_images=args.max_images,
            split=args.split,
        )
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(2)
    results = bench.run()
    print(ModelBenchmark.comparison_table(results))
    if args.output:
        ModelBenchmark.export(results, args.output)
