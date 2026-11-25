from __future__ import annotations

import argparse
import json
import time
from types import SimpleNamespace

import numpy as np


def test_summarize_latencies_uses_mean_median_linear_p95_and_fps():
    from mira.bench import summarize_latencies

    summary = summarize_latencies([1.0, 2.0, 3.0, 4.0])

    assert summary == {
        "latency_mean_ms": 2.5,
        "latency_median_ms": 2.5,
        "latency_p95_ms": 3.85,
        "latency_min_ms": 1.0,
        "latency_max_ms": 4.0,
        "fps": 400.0,
    }


def test_synthetic_test_image_is_repeatable_640_by_480_bgr():
    from mira.bench import synthetic_test_image

    first = synthetic_test_image()
    second = synthetic_test_image()

    assert first.shape == (480, 640, 3)
    assert first.dtype == np.uint8
    assert np.array_equal(first, second)


def test_collect_machine_info_uses_platform_and_psutil_values(monkeypatch):
    from mira import bench

    monkeypatch.setattr(bench.platform, "platform", lambda: "TestOS 1")
    monkeypatch.setattr(bench.platform, "python_version", lambda: "3.11.9")
    monkeypatch.setattr(bench, "_cpu_model", lambda: "Test CPU")
    monkeypatch.setattr(bench, "_raspberry_pi", lambda: True)
    monkeypatch.setattr(bench, "_onnx_providers", lambda: ["CPUExecutionProvider"])
    monkeypatch.setattr(bench.psutil, "cpu_count", lambda logical: 8 if logical else 4)
    monkeypatch.setattr(bench.psutil, "virtual_memory", lambda: SimpleNamespace(total=16 * 1024**3))

    info = bench.collect_machine_info()

    assert info["platform"] == "TestOS 1"
    assert info["python_version"] == "3.11.9"
    assert info["cpu_model"] == "Test CPU"
    assert info["cpu_count"] == 8
    assert info["cpu_physical_cores"] == 4
    assert info["total_ram_bytes"] == 16 * 1024**3
    assert info["is_raspberry_pi"] is True
    assert info["onnxruntime_providers"] == ["CPUExecutionProvider"]


def test_peak_memory_reports_max_rss_growth_from_model_loaded_baseline(monkeypatch):
    from mira import bench

    readings = iter([100 * 1024**2, 102 * 1024**2, 101 * 1024**2, 102 * 1024**2])

    class FakeProcess:
        def memory_info(self):
            return SimpleNamespace(rss=next(readings, 102 * 1024**2))

    monkeypatch.setattr(bench.psutil, "Process", lambda: FakeProcess())

    with bench._PeakMemory(None) as memory:
        time.sleep(0.02)

    assert memory.growth_mb == 2.0


def test_run_benchmark_uses_one_frame_excludes_warmup_and_reports_statistics(monkeypatch):
    from mira import bench

    calls = []
    clock_values = iter([0.0, 0.25, 1.0, 1.001, 2.0, 2.002, 3.0, 3.003])

    class FakeDetector:
        model_name = "fake.pt"
        _backend = SimpleNamespace()

        def __init__(self, model, **kwargs):
            calls.append(("load", model, kwargs))

        def detect_frame(self, frame, **kwargs):
            calls.append(("detect", frame, kwargs))
            return SimpleNamespace(detections=[1, 2])

    monkeypatch.setattr(bench, "Detector", FakeDetector)
    monkeypatch.setattr(bench, "_backend_available", lambda backend: True)
    monkeypatch.setattr(bench, "collect_machine_info", lambda: {"platform": "fake"})

    frame = np.zeros((480, 640, 3), dtype=np.uint8)
    report = bench.run_benchmark(
        ["fake.pt"],
        image=frame,
        warmup=1,
        runs=3,
        conf=0.2,
        imgsz=320,
        clock=lambda: next(clock_values),
        memory_reader=lambda: 100,
    )

    result = report["models"][0]
    assert len([call for call in calls if call[0] == "detect"]) == 4
    assert all(call[1] is frame for call in calls if call[0] == "detect")
    assert result["model_load_ms"] == 250.0
    assert result["latency_mean_ms"] == 2.0
    assert result["latency_median_ms"] == 2.0
    assert result["latency_p95_ms"] == 2.9
    assert result["fps"] == 500.0
    assert result["detections"] == 2


def test_run_benchmark_records_a_model_failure_and_continues(monkeypatch):
    from mira import bench

    seen = []

    class FakeDetector:
        def __init__(self, model, **kwargs):
            if model == "bad.pt":
                raise RuntimeError("bad model")
            self.model_name = model
            self._backend = SimpleNamespace()

        def detect_frame(self, frame, **kwargs):
            seen.append(self.model_name)
            return SimpleNamespace(detections=[])

    ticks = iter(float(index) for index in range(20))
    monkeypatch.setattr(bench, "Detector", FakeDetector)
    monkeypatch.setattr(bench, "_backend_available", lambda backend: True)
    monkeypatch.setattr(bench, "collect_machine_info", lambda: {"platform": "fake"})

    report = bench.run_benchmark(
        ["bad.pt", "good.pt"],
        image=np.zeros((4, 4, 3), dtype=np.uint8),
        warmup=0,
        runs=1,
        clock=lambda: next(ticks),
        memory_reader=lambda: 1,
    )

    assert report["models"][0]["status"] == "failed"
    assert "bad model" in report["models"][0]["error"]
    assert report["models"][1]["status"] == "ok"
    assert seen == ["good.pt"]


def test_default_benchmark_skips_unavailable_backend_with_a_note(monkeypatch, capsys):
    from mira import bench

    monkeypatch.setattr(
        bench,
        "list_models",
        lambda: [
            SimpleNamespace(name="model.pt", path="model.pt"),
            SimpleNamespace(name="model.onnx", path="model.onnx"),
        ],
    )
    monkeypatch.setattr(bench, "_backend_available", lambda backend: backend == "ultralytics")
    monkeypatch.setattr(bench, "collect_machine_info", lambda: {"platform": "fake"})

    class FakeDetector:
        model_name = "model.pt"
        _backend = SimpleNamespace()

        def __init__(self, *_args, **_kwargs):
            pass

        def detect_frame(self, *_args, **_kwargs):
            return SimpleNamespace(detections=[])

    monkeypatch.setattr(bench, "Detector", FakeDetector)
    ticks = iter(float(index) for index in range(10))
    report = bench.run_benchmark(
        image=np.zeros((4, 4, 3), dtype=np.uint8),
        warmup=0,
        runs=1,
        clock=lambda: next(ticks),
        memory_reader=lambda: 1,
    )

    assert [item["name"] for item in report["models"]] == ["model.pt"]
    assert report["skipped_models"] == [{"name": "model.onnx", "backend": "onnx", "reason": "backend not installed"}]
    assert "Skipping model.onnx" in capsys.readouterr().out


def test_benchmark_report_serialization_and_markdown_table(tmp_path):
    from mira.bench import render_markdown, render_table, write_report

    report = {
        "schema_version": 1,
        "warning": "Speed numbers are for this machine and say nothing about accuracy.",
        "machine": {"platform": "Linux test", "python_version": "3.11.0"},
        "models": [
            {
                "name": "mira_exp019.onnx",
                "backend": "onnx",
                "status": "ok",
                "model_load_ms": 10.0,
                "latency_mean_ms": 5.0,
                "latency_median_ms": 4.0,
                "latency_p95_ms": 8.0,
                "latency_min_ms": 2.0,
                "latency_max_ms": 9.0,
                "fps": 200.0,
                "peak_memory_growth_mb": 1.5,
                "detections": 3,
            }
        ],
        "skipped_models": [],
    }
    json_path = tmp_path / "bench.json"
    markdown_path = tmp_path / "bench.md"

    write_report(report, json_path=json_path, markdown_path=markdown_path)

    assert json.loads(json_path.read_text(encoding="utf-8")) == report
    markdown = markdown_path.read_text(encoding="utf-8")
    assert "| Model" in markdown
    assert "Backend" in markdown
    assert "Mean ms" in markdown
    assert "Median" in markdown
    assert "P95" in markdown
    assert "mira_exp019.onnx" in render_markdown(report)
    assert "say nothing about accuracy" in markdown
    assert markdown.endswith("\n") and not markdown.endswith("\n\n")
    console_table = render_table(report)
    assert max(map(len, console_table.splitlines())) <= 100
    assert "8.00" in console_table
    assert "| ...0 |" not in console_table


def test_bench_args_have_requested_defaults_and_repeatable_models():
    from mira.cli.bench import _add_bench_args

    parser = argparse.ArgumentParser()
    _add_bench_args(parser)
    args = parser.parse_args(["--model", "one.pt", "--model", "two.onnx"])

    assert args.model == ["one.pt", "two.onnx"]
    assert args.image is None
    assert args.imgsz == 640
    assert args.warmup == 5
    assert args.runs == 50
    assert args.conf == 0.25
    assert args.json_path is None
    assert args.markdown_path is None


def test_bench_command_is_registered():
    import mira.cli  # noqa: F401

    from mira.pipeline.registry import get_commands

    assert "bench" in get_commands()
