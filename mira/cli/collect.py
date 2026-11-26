"""Collect, inspect, fine-tune and evaluate datasets for MIRA's camera data loop."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from mira.exceptions import DatasetError
from mira.pipeline.registry import register_command


def _add_collect_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("source", help="Camera number, video file or folder of images.")
    parser.add_argument("--out", required=True, metavar="DIR", help="Collected YOLO dataset folder.")
    parser.add_argument("--model", default="exp019", help="Model name or path (default: exp019).")
    parser.add_argument("--conf", type=float, default=0.25, help="Minimum model detection confidence.")
    parser.add_argument("--label-conf", type=float, default=0.25, help="Minimum confidence to write a YOLO pre-label.")
    parser.add_argument("--every", type=int, default=1, help="Select every Nth source frame (default: 1).")
    parser.add_argument(
        "--uncertain-range",
        type=float,
        nargs=2,
        metavar=("LOW", "HIGH"),
        default=(0.25, 0.6),
        help="Confidence interval that always queues a frame for review (default: 0.25 0.6).",
    )
    parser.add_argument("--min-diff", type=float, default=0.05, help="Minimum normalized frame difference to save.")
    parser.add_argument("--max-frames", type=int, default=None, help="Stop after this many processed frames.")
    parser.add_argument("--jpeg-quality", type=int, default=95, help="Saved JPEG quality, from 1 to 100.")
    parser.add_argument("--pull", action="store_true", help="Download the model if it is missing.")
    parser.add_argument("--overwrite", action="store_true", help="Replace prior frame files and collection manifests.")


@register_command(
    "collect", "Collect and pre-label frames from a camera, video or image folder", add_args=_add_collect_args
)
def cmd_collect(args: argparse.Namespace) -> None:
    from mira.collect import collect
    from mira.detector import check_source

    check_source(args.source)
    report = collect(
        args.source,
        args.out,
        model=args.model,
        conf=args.conf,
        label_conf=args.label_conf,
        every=args.every,
        uncertain_range=tuple(args.uncertain_range),
        min_diff=args.min_diff,
        max_frames=args.max_frames,
        jpeg_quality=args.jpeg_quality,
        pull=args.pull,
        overwrite=args.overwrite,
    )
    print(
        f"Collected {report.saved_frames} of {report.processed_frames} frames in {report.output_dir}; "
        f"{report.uncertain_frames} queued for review, {report.skipped_duplicates} near-duplicates skipped."
    )


def _add_check_data_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("data", metavar="DIR", help="Collected or corrected dataset folder.")


@register_command("check-data", "Validate a collected or corrected YOLO dataset", add_args=_add_check_data_args)
def cmd_check_data(args: argparse.Namespace) -> None:
    from mira.collect import check_data

    report = check_data(args.data)
    print(
        f"Images: {report.total_images} total, {report.labeled_images} with boxes, {report.background_images} background"
    )
    print("Class balance (boxes):")
    for class_name, count in report.class_counts.items():
        print(f"  {class_name}: {count}")
    for error in report.errors:
        print(f"ERROR: {error}")
    print(report.verdict)
    if not report.is_valid:
        raise DatasetError("Dataset validation failed.")


def _add_finetune_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--data", required=True, metavar="DIR", help="Collected or corrected dataset folder.")
    parser.add_argument("--model", default="exp019", help="Published .pt model to fine-tune (default: exp019).")
    parser.add_argument("--epochs", type=int, default=40)
    parser.add_argument("--imgsz", type=int, default=640)
    parser.add_argument("--batch", type=int, default=16)
    parser.add_argument("--val-fraction", type=float, default=0.2)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--name", default="my_bin", help="Name used for the custom model files.")
    parser.add_argument("--device", default=None, help="Training device, for example cpu or cuda.")
    parser.add_argument("--force", action="store_true", help="Allow training with fewer than 20 labeled images.")


@register_command("finetune", "Fine-tune a MIRA model on a collected dataset", add_args=_add_finetune_args)
def cmd_finetune(args: argparse.Namespace) -> None:
    from mira.finetune import finetune_dataset

    result = finetune_dataset(
        args.data,
        model=args.model,
        epochs=args.epochs,
        imgsz=args.imgsz,
        batch=args.batch,
        val_fraction=args.val_fraction,
        seed=args.seed,
        name=args.name,
        device=args.device,
        force=args.force,
    )
    print(f"Fine-tuned model: {result.model_path}")
    print(f"ONNX model: {result.onnx_path}")
    print(f"Report: {result.report_path}")


def _add_evaluate_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--data", required=True, metavar="DIR", help="Held-out dataset folder.")
    parser.add_argument("--model", required=True, help="Model name or path to evaluate.")
    parser.add_argument("--json", metavar="FILE", help="Also write per-class metrics to this JSON file.")


@register_command("evaluate", "Evaluate a MIRA model on held-out images and labels", add_args=_add_evaluate_args)
def cmd_evaluate(args: argparse.Namespace) -> None:
    from mira.collect import check_data, evaluate_on_folder
    from mira.detector import Detector

    data_dir = Path(args.data)
    report = check_data(data_dir)
    if not report.is_valid:
        raise DatasetError("Invalid evaluation dataset:\n" + "\n".join(report.errors))
    detector = Detector(args.model)
    metrics = evaluate_on_folder(detector, data_dir / "images", data_dir / "labels")
    print(f"Evaluation on {report.total_images} images with {detector.model_name}:")
    print("| Class | Precision | Recall | F1 | AP50 |")
    print("|---|---:|---:|---:|---:|")
    for class_name, values in metrics.items():
        print(
            f"| {class_name} | {values['precision']:.1%} | {values['recall']:.1%} "
            f"| {values['f1']:.1%} | {values['ap50']:.1%} |"
        )
    if args.json:
        output = Path(args.json)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(metrics, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"Wrote {output}")
