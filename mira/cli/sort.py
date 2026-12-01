# `mira sort`: run the sorting loop (detect, track, decide, command) on a camera, a video or a folder of frames.

from __future__ import annotations

import json
from pathlib import Path

from mira.exceptions import ConfigError, MiraError
from mira.pipeline.registry import register_command


def _add_sort_args(parser):
    parser.add_argument("source", nargs="?", help="A video file, a folder of frames, or a camera number such as 0.")
    parser.add_argument("--model", default="exp019", help="Model name or path (default: exp019).")
    parser.add_argument("--conf", type=float, default=0.25, help="Minimum detection confidence (default: 0.25).")
    parser.add_argument("--policy", metavar="FILE", help="Sorting policy YAML. Without it the default policy is used.")
    parser.add_argument(
        "--driver",
        default="simulated",
        help="Where commands go: simulated (default, nothing moves), http:URL, serial:PORT[:BAUD], gpio:bin_1=17,bin_2=27.",
    )
    parser.add_argument("--stride", type=int, default=1, help="Run on every Nth frame.")
    parser.add_argument("--max-frames", type=int, default=None, help="Stop after this many processed frames.")
    parser.add_argument("--log", metavar="FILE", help="Write every decision and command as one JSON line per event.")
    parser.add_argument(
        "--report", metavar="FILE", help="Write the summary (counts per bin, rejects, failures) as JSON."
    )
    parser.add_argument("--save-video", metavar="FILE", help="Write an annotated video that shows each decision.")
    parser.add_argument("--show", action="store_true", help="Show a live window (press q to stop).")
    parser.add_argument("--print-policy", action="store_true", help="Print the default policy as YAML and exit.")
    parser.add_argument("--pull", action="store_true", help="Download the model first if it is not on this machine.")


@register_command("sort", "Run the sorting loop: detect, decide the bin, command the actuator", add_args=_add_sort_args)
def cmd_sort(args):
    from mira.detector import Detector, check_source
    from mira.sorting import SortingEngine, SortPolicy, parse_driver

    if args.print_policy:
        print(SortPolicy().to_yaml(), end="")
        return
    if not args.source:
        raise MiraError("Give a source: a video file, a folder of frames, or a camera number. See `mira sort --help`.")

    policy = SortPolicy.from_yaml(args.policy) if args.policy else SortPolicy()
    try:
        driver = parse_driver(args.driver)
    except (ValueError, RuntimeError) as exc:
        raise ConfigError(str(exc)) from None
    check_source(args.source)
    detector = Detector(args.model, conf=args.conf, auto_pull=args.pull)

    log_file = open(args.log, "w", encoding="utf-8") if args.log else None  # noqa: SIM115 - closed in finally
    banners: dict[int, tuple[str, int]] = {}  # track id -> (text, last frame to show it)

    def on_event(event: dict) -> None:
        if log_file is not None:
            log_file.write(json.dumps(event) + "\n")
        kind = event["type"]
        if kind == "decision":
            mark = "REJECT" if event["rejected"] else "sort"
            note = f" ({event['reason']})" if event["rejected"] else ""
            print(
                f"frame {event['frame_index']}: object {event['track_id']} {event['class_name']} "
                f"{mark} -> {event['bin']}{note}, confidence {event['confidence']:.2f}, seen in {event['frames_seen']} frames"
            )
            banners[event["track_id"]] = (f"-> {event['bin']}", event["frame_index"] + 25)
        elif kind == "command" and not event["ok"]:
            print(f"  command for {event['bin']} FAILED: {event['detail']}")
        elif kind == "dropped":
            print(f"  decision for {event['bin']} DROPPED: {event['reason']}")

    engine = SortingEngine(policy, driver, on_event)
    print(
        f"Model {detector.model_name}, driver {driver.name}, trigger {policy.trigger}, min frames {policy.min_frames}"
    )

    writer = None
    try:
        for result in detector.stream(
            args.source,
            stride=args.stride,
            max_frames=args.max_frames,
            track=True,
            keep_image=bool(args.save_video or args.show),
        ):
            engine.process(result)
            if result.image is not None:
                frame = result.plot()
                _overlay(frame, result, banners)
                if args.save_video:
                    import cv2

                    if writer is None:
                        height, width = frame.shape[:2]
                        Path(args.save_video).parent.mkdir(parents=True, exist_ok=True)
                        writer = cv2.VideoWriter(
                            args.save_video, cv2.VideoWriter_fourcc(*"mp4v"), 25.0, (width, height)
                        )
                    writer.write(frame)
                if args.show:
                    import cv2

                    cv2.imshow("MIRA sort", frame)
                    if cv2.waitKey(1) & 0xFF == ord("q"):
                        break
        stats = engine.finish()
    finally:
        if writer is not None:
            writer.release()
        if args.show:
            import cv2

            cv2.destroyAllWindows()
        if log_file is not None:
            log_file.close()

    if stats.frames == 0:
        raise MiraError(f"No frames found in {args.source}.")
    print()
    print(f"Frames processed: {stats.frames}")
    print(f"Objects decided:  {stats.decisions} (rejected: {sum(stats.rejected_reasons.values())})")
    for bin_name, count in sorted(stats.per_bin.items()):
        print(f"  {bin_name:<10} {count}")
    for reason, count in stats.rejected_reasons.items():
        print(f"  rejected: {reason} x{count}")
    print(f"Commands sent:    {stats.commands_sent} (failed: {stats.commands_failed}, dropped: {stats.dropped})")
    if stats.undecided_tracks:
        print(f"Seen but never decided: {stats.undecided_tracks} (they left before the trigger fired)")
    if driver.name == "simulated":
        print("The driver is simulated: nothing was moved. Counts show what would have been sorted.")
    if args.report:
        payload = {"model": detector.model_name, "policy": policy.to_dict(), "driver": driver.name, **stats.to_dict()}
        Path(args.report).write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"Wrote {args.report}")


def _overlay(frame, result, banners: dict[int, tuple[str, int]]) -> None:
    import cv2

    index = result.frame_index or 0
    for detection in result.detections:
        banner = banners.get(detection.track_id) if detection.track_id is not None else None
        if banner and index <= banner[1]:
            x1, _y1, _x2, y2 = (int(v) for v in detection.box)
            cv2.putText(
                frame,
                banner[0],
                (x1, min(y2 + 18, frame.shape[0] - 4)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (0, 0, 0),
                3,
                cv2.LINE_AA,
            )
            cv2.putText(
                frame,
                banner[0],
                (x1, min(y2 + 18, frame.shape[0] - 4)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.6,
                (255, 255, 255),
                1,
                cv2.LINE_AA,
            )
