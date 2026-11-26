"""Measure per-frame inference speed on the current machine."""

from __future__ import annotations

import importlib.metadata
import importlib.util
import json
import math
import platform
import statistics
import sys
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import numpy as np
import psutil

from .detector import Detector
from .model_store import list_models
from .version import __version__

WARNING = "Speed numbers are for this machine and say nothing about accuracy."


def synthetic_test_image() -> np.ndarray:
    """Return a deterministic 640x480 BGR test frame without requiring image files."""
    grid: np.ndarray = np.indices((480, 640), dtype=np.uint16)
    y: np.ndarray = grid[0]
    x: np.ndarray = grid[1]
    image: np.ndarray = np.empty((480, 640, 3), dtype=np.uint8)
    image[:, :, 0] = (x + y) % 256
    image[:, :, 1] = (x * 3 + 29) % 256
    image[:, :, 2] = (y * 5 + 71) % 256
    image[100:380, 80:560] = (114, 114, 114)
    image[150:330, 170:470] = (40, 160, 220)
    return image


def summarize_latencies(latencies_ms: Sequence[float]) -> dict[str, float]:
    """Summarize measured latency values using linear interpolation for p95."""
    if not latencies_ms:
        raise ValueError("At least one latency measurement is required.")
    values = sorted(float(value) for value in latencies_ms)
    mean = statistics.fmean(values)
    p95_position = (len(values) - 1) * 0.95
    lower = math.floor(p95_position)
    upper = math.ceil(p95_position)
    p95 = values[lower] + (values[upper] - values[lower]) * (p95_position - lower)
    return {
        "latency_mean_ms": round(mean, 3),
        "latency_median_ms": round(statistics.median(values), 3),
        "latency_p95_ms": round(p95, 3),
        "latency_min_ms": round(values[0], 3),
        "latency_max_ms": round(values[-1], 3),
        "fps": round(1000.0 / mean, 3) if mean > 0 else 0.0,
    }


def _cpu_model() -> str:
    if sys.platform == "win32":
        try:
            import winreg

            key_path = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path) as key:
                value, _ = winreg.QueryValueEx(key, "ProcessorNameString")
                if value.strip():
                    return value.strip()
        except (ImportError, OSError, ValueError):
            pass
    elif sys.platform == "linux":
        try:
            for line in Path("/proc/cpuinfo").read_text(encoding="utf-8", errors="replace").splitlines():
                key, _, value = line.partition(":")
                if key.strip().lower() in {"model name", "hardware"} and value.strip():
                    return value.strip()
        except OSError:
            pass
    elif sys.platform == "darwin":
        try:
            import subprocess

            result = subprocess.run(
                ["sysctl", "-n", "machdep.cpu.brand_string"],
                capture_output=True,
                text=True,
                timeout=2,
                check=False,
            )
            if result.returncode == 0 and result.stdout.strip():
                return result.stdout.strip()
        except (FileNotFoundError, OSError, subprocess.TimeoutExpired):
            pass
    return platform.processor().strip() or platform.machine() or "unknown"


def _distribution_version(name: str) -> str | None:
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None


def _raspberry_pi() -> bool:
    try:
        from .deploy import _detect_raspberry_pi

        return bool(_detect_raspberry_pi())
    except (ImportError, OSError):
        return False


def _onnx_providers() -> list[str]:
    try:
        import onnxruntime

        return list(onnxruntime.get_available_providers())
    except (ImportError, OSError, RuntimeError, AttributeError):
        return []


def collect_machine_info() -> dict[str, Any]:
    """Gather portable machine and runtime details for a benchmark report."""
    try:
        cpu_count = psutil.cpu_count(logical=True) or 0
        physical_cores = psutil.cpu_count(logical=False)
        total_ram = int(psutil.virtual_memory().total)
    except (OSError, AttributeError, TypeError):
        cpu_count = 0
        physical_cores = None
        try:
            total_ram = int(psutil.virtual_memory().total)
        except (OSError, AttributeError, TypeError):
            total_ram = 0
    return {
        "platform": platform.platform(),
        "python_version": platform.python_version(),
        "cpu_model": _cpu_model(),
        "cpu_count": cpu_count,
        "cpu_physical_cores": physical_cores,
        "total_ram_bytes": total_ram,
        "is_raspberry_pi": _raspberry_pi(),
        "onnxruntime_providers": _onnx_providers(),
        "versions": {
            "mira": __version__,
            "onnxruntime": _distribution_version("onnxruntime"),
            "torch": _distribution_version("torch"),
            "ultralytics": _distribution_version("ultralytics"),
        },
    }


def _backend_for(model: str | Path) -> str:
    return "onnx" if Path(model).suffix.lower() == ".onnx" else "ultralytics"


def _backend_available(backend: str) -> bool:
    module = "onnxruntime" if backend == "onnx" else "ultralytics"
    try:
        return importlib.util.find_spec(module) is not None
    except (ImportError, ValueError):
        return False


def _tflite_runtime_available() -> bool:
    return any(
        importlib.util.find_spec(module) is not None for module in ("ai_edge_litert", "tflite_runtime", "tensorflow")
    )


class _PeakMemory:
    """Sample process RSS while inference runs and track growth above the loaded-model baseline."""

    def __init__(self, memory_reader: Callable[[], int] | None):
        if memory_reader is None:
            process = psutil.Process()
            self.memory_reader = lambda: int(process.memory_info().rss)
        else:
            self.memory_reader = memory_reader
        self.baseline: int | None = self._read()
        self.peak = self.baseline
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._sample, name="mira-bench-memory", daemon=True)

    def _read(self) -> int | None:
        try:
            return int(self.memory_reader())
        except Exception:
            return None

    def _sample(self) -> None:
        while not self._stop.wait(0.005):
            current = self._read()
            if current is not None and (self.peak is None or current > self.peak):
                self.peak = current

    def __enter__(self) -> _PeakMemory:
        self._thread.start()
        return self

    def __exit__(self, _exc_type, _exc_value, _traceback) -> None:
        self._stop.set()
        self._thread.join(timeout=0.1)
        current = self._read()
        if current is not None and (self.peak is None or current > self.peak):
            self.peak = current

    @property
    def growth_mb(self) -> float | None:
        if self.baseline is None or self.peak is None:
            return None
        return round(max(0, self.peak - self.baseline) / (1024 * 1024), 3)


def _model_specs(model_names: Sequence[str | Path] | None) -> list[tuple[str, str | Path]]:
    if model_names is not None:
        return [(Path(model).name if Path(model).is_file() else str(model), model) for model in model_names]
    return [(model.name, model.path) for model in list_models()]


def run_benchmark(
    model_names: Sequence[str | Path] | None = None,
    *,
    image: np.ndarray | None = None,
    imgsz: int = 640,
    warmup: int = 5,
    runs: int = 50,
    conf: float = 0.25,
    clock: Callable[[], float] | None = None,
    memory_reader: Callable[[], int] | None = None,
) -> dict[str, Any]:
    """Benchmark models on one prepared frame; each model failure is retained in the report."""
    if warmup < 0:
        raise ValueError("warmup must be zero or greater.")
    if runs < 1:
        raise ValueError("runs must be one or greater.")
    if imgsz < 1:
        raise ValueError("imgsz must be one or greater.")
    if not 0.0 <= conf <= 1.0:
        raise ValueError("conf must be between 0 and 1.")

    timer = clock or time.perf_counter
    frame = synthetic_test_image() if image is None else image
    report: dict[str, Any] = {
        "schema_version": 1,
        "warning": WARNING,
        "machine": collect_machine_info(),
        "models": [],
        "skipped_models": [],
        "options": {"imgsz": imgsz, "warmup": warmup, "runs": runs, "conf": conf},
    }

    for name, model in _model_specs(model_names):
        backend = _backend_for(model)
        backend_missing = not _backend_available(backend)
        tflite_missing = Path(model).suffix.lower() == ".tflite" and not _tflite_runtime_available()
        if backend_missing or tflite_missing:
            reason = "TFLite runtime not installed" if tflite_missing else "backend not installed"
            skipped = {"name": name, "backend": backend, "reason": reason}
            report["skipped_models"].append(skipped)
            print(f"Skipping {name}: {reason}.")
            continue

        result: dict[str, Any] = {"name": name, "backend": backend, "status": "failed"}
        try:
            load_started = timer()
            detector = Detector(model, conf=conf, imgsz=imgsz)
            model_load_ms = (timer() - load_started) * 1000.0
            latencies: list[float] = []
            final_detections = 0
            with _PeakMemory(memory_reader) as memory:
                for _ in range(warmup):
                    detector.detect_frame(frame, conf=conf, keep_image=False)
                for _ in range(runs):
                    started = timer()
                    detection_result = detector.detect_frame(frame, conf=conf, keep_image=False)
                    latencies.append((timer() - started) * 1000.0)
                    final_detections = len(detection_result.detections)
            result.update(summarize_latencies(latencies))
            result.update(
                {
                    "status": "ok",
                    "model_load_ms": round(model_load_ms, 3),
                    "peak_memory_growth_mb": memory.growth_mb,
                    "detections": final_detections,
                }
            )
        except Exception as exc:
            result["error"] = f"{type(exc).__name__}: {exc}"
            print(f"Failed {name}: {result['error']}")
        report["models"].append(result)
    return report


def _machine_lines(machine: dict[str, Any]) -> list[str]:
    versions = machine.get("versions", {})
    providers = ", ".join(machine.get("onnxruntime_providers", [])) or "not installed"
    physical = machine.get("cpu_physical_cores")
    logical = machine.get("cpu_count", 0)
    cores = f"{physical} physical, {logical} logical" if physical else f"{logical} logical"
    ram_bytes = int(machine.get("total_ram_bytes") or 0)
    ram = f"{ram_bytes / (1024**3):.2f} GiB" if ram_bytes else "unknown"
    version_line = ", ".join(f"{key} {value or 'not installed'}" for key, value in versions.items())
    return [
        f"Platform: {machine.get('platform', 'unknown')}",
        f"Python: {machine.get('python_version', 'unknown')}",
        f"CPU: {machine.get('cpu_model', 'unknown')} ({cores})",
        f"Total RAM: {ram}",
        f"Raspberry Pi: {'yes' if machine.get('is_raspberry_pi') else 'no'}",
        f"ONNX Runtime providers: {providers}",
        f"Versions: {version_line}",
    ]


def render_table(report: dict[str, Any]) -> str:
    widths = (11, 11, 5, 6, 5, 5, 5, 5, 4, 5, 4)
    headers = ("Model", "Backend", "Load", "Mean", "Med", "P95", "Min", "Max", "FPS", "MemMB", "Dets")

    def row(values: Sequence[Any]) -> str:
        cells = []
        for index, (value, width) in enumerate(zip(values, widths, strict=True)):
            text = str(value)
            if len(text) > width:
                text = "..." + text[-(width - 3) :] if index == 0 else text[:width]
            cells.append(text.ljust(width))
        return "| " + " | ".join(cells) + " |"

    def compact_number(value: float, width: int, *, decimals: int = 2) -> str:
        for places in range(decimals, -1, -1):
            formatted = f"{value:.{places}f}"
            if len(formatted) <= width:
                return formatted
        return f"{value:.{max(width - 1, 1)}g}"[:width]

    output = [row(headers), "|-" + "-|-".join("-" * width for width in widths) + "-|"]
    for item in report.get("models", []):
        if item.get("status") != "ok":
            continue
        values = (
            item.get("name", ""),
            item.get("backend", ""),
            compact_number(item["model_load_ms"], widths[2]),
            compact_number(item["latency_mean_ms"], widths[3]),
            compact_number(item["latency_median_ms"], widths[4]),
            compact_number(item["latency_p95_ms"], widths[5]),
            compact_number(item["latency_min_ms"], widths[6]),
            compact_number(item["latency_max_ms"], widths[7]),
            compact_number(item["fps"], widths[8], decimals=1),
            "n/a"
            if item.get("peak_memory_growth_mb") is None
            else compact_number(item["peak_memory_growth_mb"], widths[9], decimals=1),
            str(item.get("detections", 0)),
        )
        output.append(row(values))
    return "\n".join(output)


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# MIRA machine speed benchmark",
        "",
        f"> {report.get('warning', WARNING)}",
        "",
        "## Machine",
        "",
        "| Field | Value |",
        "|---|---|",
    ]
    for field in _machine_lines(report.get("machine", {})):
        label, _, value = field.partition(": ")
        lines.append(f"| {label} | {value} |")
    lines.extend(
        [
            "",
            "## Models",
            "",
            "| Model | Backend | Load ms | Mean ms | Median ms | P95 ms | Min ms | Max ms | FPS | Peak memory growth MB | Detections | Status |",
            "|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
        ]
    )
    for item in report.get("models", []):
        if item.get("status") == "ok":
            values = (
                item.get("name", ""),
                item.get("backend", ""),
                f"{item['model_load_ms']:.3f}",
                f"{item['latency_mean_ms']:.3f}",
                f"{item['latency_median_ms']:.3f}",
                f"{item['latency_p95_ms']:.3f}",
                f"{item['latency_min_ms']:.3f}",
                f"{item['latency_max_ms']:.3f}",
                f"{item['fps']:.3f}",
                "n/a" if item.get("peak_memory_growth_mb") is None else f"{item['peak_memory_growth_mb']:.3f}",
                str(item.get("detections", 0)),
                "OK",
            )
        else:
            values = (item.get("name", ""), item.get("backend", ""), *("n/a" for _ in range(9)), "FAILED")
        cells = [str(value).replace("|", "\\|") for value in values]
        lines.append("| " + " | ".join(cells) + " |")
    if not report.get("models") and not report.get("skipped_models"):
        lines.append("No models found. Use mira pull to add a model.")
    lines.append("")
    for item in report.get("models", []):
        if item.get("status") == "failed":
            lines.append(f"- Failed {item['name']}: {item.get('error', 'unknown error')}")
    for item in report.get("skipped_models", []):
        lines.append(f"- Skipped {item['name']}: {item['reason']}")
    if report.get("models") or report.get("skipped_models"):
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def render_text(report: dict[str, Any]) -> str:
    lines = ["MIRA machine speed benchmark", f"{report.get('warning', WARNING)}", "Machine:"]
    lines.extend(f"  {item}" for item in _machine_lines(report.get("machine", {})))
    lines.extend(
        ["", "Latency values are milliseconds. MemMB is peak RSS growth after model load.", render_table(report)]
    )
    if not report.get("models") and not report.get("skipped_models"):
        lines.insert(-1, "No models found. Use mira pull to add a model.")
    for item in report.get("models", []):
        if item.get("status") == "failed":
            lines.append(f"Failed {item['name']}: {item.get('error', 'unknown error')}")
    return "\n".join(lines)


def write_report(
    report: dict[str, Any], *, json_path: str | Path | None = None, markdown_path: str | Path | None = None
) -> None:
    if json_path is not None:
        path = Path(json_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if markdown_path is not None:
        path = Path(markdown_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_markdown(report), encoding="utf-8")
