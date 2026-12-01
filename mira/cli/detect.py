# CLI commands that run a model on your own files: `mira detect` and `mira pull`.

from __future__ import annotations

import json
import sys
from pathlib import Path

from mira.exceptions import MiraError
from mira.pipeline.registry import register_command


def _add_detect_args(parser):
    parser.add_argument("source", help="An image, a folder of images, a video file, or a camera number such as 0.")
    parser.add_argument("--model", default="exp019", help="Model name or path (default: exp019). See `mira models`.")
    parser.add_argument("--conf", type=float, default=0.25, help="Minimum confidence, 0 to 1 (default: 0.25).")
    parser.add_argument("--iou", type=float, default=0.45, help="Overlap above which boxes merge (default: 0.45).")
    parser.add_argument("--device", default=None, help="Device, for example cpu or cuda.")
    parser.add_argument("--stride", type=int, default=1, help="Run on every Nth frame of a video or camera.")
    parser.add_argument("--max-frames", type=int, default=None, help="Stop after this many processed frames.")
    parser.add_argument("--track", action="store_true", help="Give each object an id that stays the same over frames.")
    parser.add_argument("--save", metavar="DIR", help="Write annotated images (or an annotated video) to this folder.")
    parser.add_argument(
        "--json", metavar="FILE", dest="json_path", help="Write the detections as JSON ('-' for stdout)."
    )
    parser.add_argument("--csv", metavar="FILE", dest="csv_path", help="Write the detections as CSV ('-' for stdout).")
    parser.add_argument("--show", action="store_true", help="Show a live window (press q to stop).")
    parser.add_argument("--pull", action="store_true", help="Download the model first if it is not on this machine.")


def _summary(result) -> str:
    found = {name: n for name, n in result.counts().items() if n}
    detail = ", ".join(f"{name} {n}" for name, n in found.items()) or "nothing found"
    label = Path(result.source).name if result.source else "frame"
    from mira.detector import IMAGE_SUFFIXES

    is_image = bool(result.source) and Path(result.source).suffix.lower() in IMAGE_SUFFIXES
    where = label if is_image or result.frame_index is None else f"{label} frame {result.frame_index}"
    return f"{where}: {len(result)} object{'s' if len(result) != 1 else ''} ({detail}), {result.latency_ms:.0f} ms"


@register_command("detect", "Run a model on an image, folder, video or camera", add_args=_add_detect_args)
def cmd_detect(args):
    from mira.detector import IMAGE_SUFFIXES, VIDEO_SUFFIXES, Detector, check_source
    from mira.results import CSV_FIELDS

    if args.json_path == "-" and args.csv_path == "-":
        raise MiraError("Use '-' for only one of --json and --csv.")
    out = sys.stderr if "-" in (args.json_path, args.csv_path) else sys.stdout
    check_source(args.source)

    detector = Detector(args.model, conf=args.conf, iou=args.iou, device=args.device, auto_pull=args.pull)
    print(f"Model {detector.model_name} ({type(detector._backend).__name__}), confidence {args.conf}", file=out)

    source = args.source
    is_video = str(source).isdigit() or Path(source).suffix.lower() in VIDEO_SUFFIXES
    save_dir = Path(args.save) if args.save else None
    writer = None
    collected: list[dict] = []
    csv_lines: list[str] = []
    totals: dict[str, int] = {}
    processed = 0

    try:
        for result in detector.stream(
            source,
            stride=args.stride,
            max_frames=args.max_frames,
            track=args.track,
            keep_image=bool(save_dir or args.show),
        ):
            processed += 1
            for name, n in result.counts().items():
                totals[name] = totals.get(name, 0) + n
            if args.json_path:
                collected.append(result.to_dict())
            if args.csv_path:
                csv_lines.append(result.to_csv(header=False))
            if not is_video or processed % 30 == 1:
                print(_summary(result), file=out)

            if save_dir is not None and result.image is not None:
                save_dir.mkdir(parents=True, exist_ok=True)
                annotated = result.plot()
                if is_video:
                    import cv2

                    if writer is None:
                        stem = "camera" if str(source).isdigit() else Path(source).stem
                        height, width = annotated.shape[:2]
                        writer = cv2.VideoWriter(
                            str(save_dir / f"{stem}_mira.mp4"), cv2.VideoWriter_fourcc(*"mp4v"), 25.0, (width, height)
                        )
                    writer.write(annotated)
                else:
                    import cv2

                    stem = Path(result.source).stem if result.source else f"frame{processed}"
                    cv2.imwrite(str(save_dir / f"{stem}_mira.jpg"), annotated)
            if args.show and result.image is not None:
                import cv2

                cv2.imshow("MIRA", result.plot())
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
    finally:
        if writer is not None:
            writer.release()
        if args.show:
            import cv2

            cv2.destroyAllWindows()

    if processed == 0:
        raise MiraError(f"No images or frames found in {source}. Images: {', '.join(IMAGE_SUFFIXES)}.")

    detail = ", ".join(f"{name} {n}" for name, n in totals.items() if n) or "nothing found"
    found = sum(totals.values())
    print(
        f"Done: {processed} frame{'s' if processed != 1 else ''}, {found} object{'s' if found != 1 else ''} ({detail}).",
        file=out,
    )
    if save_dir is not None:
        print(f"Annotated output in {save_dir}", file=out)

    if args.json_path:
        payload = json.dumps({"model": detector.model_name, "totals": totals, "results": collected}, indent=2)
        if args.json_path == "-":
            print(payload)
        else:
            Path(args.json_path).write_text(payload, encoding="utf-8")
            print(f"Wrote {args.json_path}", file=out)
    if args.csv_path:
        text = ",".join(CSV_FIELDS) + "\n" + "".join(csv_lines)
        if args.csv_path == "-":
            sys.stdout.write(text)
        else:
            Path(args.csv_path).write_text(text, encoding="utf-8")
            print(f"Wrote {args.csv_path}", file=out)


def _add_pull_args(parser):
    parser.add_argument("model", nargs="+", help="Published model names, for example exp019 or mira_exp019.onnx.")
    parser.add_argument("--force", action="store_true", help="Download again even if the file exists.")


@register_command("pull", "Download a published model from Hugging Face", add_args=_add_pull_args)
def cmd_pull(args):
    from mira.model_store import pull, user_models_dir

    for name in args.model:
        last = [0]

        def progress(done: int, total: int | None, _last=last, _name=name) -> None:
            if total and done - _last[0] >= 1024 * 1024:
                _last[0] = done
                print(f"  {_name}: {done / 1024 / 1024:.1f} of {total / 1024 / 1024:.1f} MB", end="\r", flush=True)

        path = pull(name, force=args.force, progress=progress)
        print(f"{name}: {path}" + " " * 20)
    print(f"Models are kept in {user_models_dir()}")
