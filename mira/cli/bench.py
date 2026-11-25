"""CLI command for measuring model inference speed on this machine."""

from __future__ import annotations

from pathlib import Path

from mira.exceptions import MiraError
from mira.pipeline.registry import register_command


def _add_bench_args(parser):
    parser.add_argument(
        "--model", action="append", default=None, help="Model name or path; repeat to test more than one."
    )
    parser.add_argument(
        "--image", type=Path, default=None, help="Image to benchmark (default: synthetic 640x480 frame)."
    )
    parser.add_argument("--imgsz", type=int, default=640, help="Model input size (default: 640).")
    parser.add_argument("--warmup", type=int, default=5, help="Unmeasured warmup runs per model (default: 5).")
    parser.add_argument("--runs", type=int, default=50, help="Measured runs per model (default: 50).")
    parser.add_argument("--conf", type=float, default=0.25, help="Detection confidence threshold (default: 0.25).")
    parser.add_argument("--json", dest="json_path", metavar="FILE", help="Write machine-readable results as JSON.")
    parser.add_argument("--markdown", dest="markdown_path", metavar="FILE", help="Write a Markdown report.")


@register_command("bench", "Measure model inference speed on this machine", add_args=_add_bench_args)
def cmd_bench(args):
    import cv2

    from mira.bench import render_text, run_benchmark, synthetic_test_image, write_report

    image = synthetic_test_image()
    if args.image is not None:
        image = cv2.imread(str(args.image))
        if image is None:
            raise MiraError(f"Could not read the image {args.image}.")
    try:
        report = run_benchmark(
            args.model,
            image=image,
            imgsz=args.imgsz,
            warmup=args.warmup,
            runs=args.runs,
            conf=args.conf,
        )
    except ValueError as exc:
        raise MiraError(str(exc)) from None
    print(render_text(report))
    write_report(report, json_path=args.json_path, markdown_path=args.markdown_path)
