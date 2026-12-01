"""Prepare and run the EXP-020 source-mix comparison without uploading or scheduling jobs."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import shutil
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import yaml
from PIL import Image, ImageOps

if __package__:
    from . import build_balanced_dataset as legacy
else:
    import build_balanced_dataset as legacy

    # Direct script execution adds scripts/ to sys.path. This repository's
    # scripts/profile.py must not shadow the stdlib profile imported by Torch.
    if sys.path and Path(sys.path[0]).resolve() == Path(__file__).resolve().parent:
        del sys.path[0]

ROOT = Path(__file__).resolve().parent.parent
CONFIG = ROOT / "experiments" / "exp020_yolo11n_roboflow_dominant.yaml"
SOURCES = ("roboflow", "taco", "dmedhi", "trashnet")
CLASSES = tuple(legacy.CLASSES)
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff", ".tif"}
SPLITS = ("val", "test", "train")  # All holdouts are protected before selecting train.
TRAIN_KEYS = ("epochs", "imgsz", "optimizer", "lr0", "lrf", "weight_decay", "patience", "seed")


@dataclass(frozen=True)
class Sample:
    source: str
    split: str
    source_id: str
    image: Path
    labels: tuple[str, ...]
    raw_sha256: str
    pixel_sha256: str


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def source_path(root: Path, relative: str) -> Path:
    path = root / Path(relative)
    if Path(relative).is_absolute() or not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Path must remain inside its root: {relative!r}")
    return path


def yaml_dict(path: Path) -> dict:
    value = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected a YAML mapping in {path}")
    return value


def quotas(config: dict) -> dict[str, int]:
    mix = config["source_mix_percent"]
    n = config["train_images"]
    if type(n) is not int or n < 1 or not isinstance(mix, dict) or set(mix) != set(SOURCES):
        raise ValueError("Expected a positive training size and exactly four EXP-020 sources")
    if any(type(p) is not int or p < 1 for p in mix.values()) or sum(mix.values()) != 100:
        raise ValueError("Source percentages must be positive integers adding to 100")
    if any(n * mix[name] % 100 for name in SOURCES):
        raise ValueError("Choose a training size yielding exact integer image quotas for all sources")
    return {name: n * mix[name] // 100 for name in SOURCES}


def normalize_names(value: object) -> tuple:
    if isinstance(value, list):
        return tuple(value)
    if isinstance(value, dict):
        try:
            return (
                tuple(value[index] if index in value else value[str(index)] for index in range(5))
                if len(value) == 5
                else ()
            )
        except KeyError:
            return ()
    return ()


def check_boxes(lines: list[str] | tuple[str, ...], context: str) -> tuple[str, ...]:
    normalized = []
    for number, line in enumerate(lines, 1):
        if not line.strip():
            continue
        fields = line.split()
        try:
            if len(fields) != 5:
                raise ValueError("expected class cx cy w h")
            cls_id, (x, y, w, h) = int(fields[0]), [float(x) for x in fields[1:]]
            if not 0 <= cls_id < len(CLASSES) or not all(math.isfinite(v) and 0 <= v <= 1 for v in (x, y, w, h)):
                raise ValueError("invalid class or normalized coordinates")
            if min(w, h) <= 0 or min(x - w / 2, y - h / 2) < -1e-5 or max(x + w / 2, y + h / 2) > 1.00001:
                raise ValueError("box is empty or outside the image")
        except ValueError as exc:
            raise ValueError(f"{context} line {number}: {exc}") from exc
        normalized.append(f"{cls_id} " + " ".join(fields[1:]))
    return tuple(dict.fromkeys(normalized))


def normalized_records(root: Path) -> list[legacy.Record]:
    records = []
    for name in SOURCES:
        source = root / name
        options = [source / filename for filename in ("dataset.yaml", "data.yaml") if (source / filename).is_file()]
        if len(options) != 1 or normalize_names(yaml_dict(options[0]).get("names")) != CLASSES:
            raise ValueError(
                f"{source} needs exactly one dataset.yaml or data.yaml declaring classes {CLASSES} in order"
            )
        for split in SPLITS:
            images = source / "images" / split
            labels = source / "labels" / split
            if not images.is_dir() and not labels.is_dir() and split == "test":
                continue
            if not images.is_dir() or not labels.is_dir():
                raise FileNotFoundError(f"Missing paired images/{split} and labels/{split} directories in {source}")
            seen_stems: set[str] = set()
            for image in sorted(images.iterdir(), key=lambda p: p.name):
                if not image.is_file() or image.suffix.lower() not in IMAGE_EXTS:
                    continue
                if image.stem.casefold() in seen_stems:
                    raise ValueError(f"Ambiguous label stem: {image}")
                seen_stems.add(image.stem.casefold())
                label = labels / f"{image.stem}.txt"
                if not label.is_file():
                    raise FileNotFoundError(f"Missing {label}; use an empty file only for a verified negative")
                boxes = check_boxes(label.read_text(encoding="utf-8").splitlines(), str(label))
                records.append(legacy.Record(name, split, f"{split}/{image.name}", image, boxes))
    return records


def exact_pixel_digest(path: Path) -> str:
    # Catch files with changed containers or metadata when the decoded RGB pixels are unchanged.
    with Image.open(path) as image:
        if image.width < 10 or image.height < 10:
            raise ValueError(f"YOLO requires images at least 10×10 pixels: {path}")
        if image.format == "JPEG":
            with path.open("rb") as stream:
                stream.seek(-2, 2)
                if stream.read() != b"\xff\xd9":
                    raise ValueError(f"JPEG missing end marker; use an intact source file: {path}")
        pixels = ImageOps.exif_transpose(image).convert("RGB")
        h = hashlib.sha256(f"{pixels.width}x{pixels.height}:RGB\n".encode())
        h.update(pixels.tobytes())
        return h.hexdigest()


def inspect_records(records: list[legacy.Record]) -> tuple[list[Sample], dict]:
    inspected = []
    invalid = Counter()
    for item in sorted(records, key=lambda r: (SPLITS.index(r.split), SOURCES.index(r.source), r.source_id)):
        try:
            labels = check_boxes(item.labels, str(item.image))
            inspected.append(
                Sample(
                    item.source,
                    item.split,
                    item.source_id,
                    item.image,
                    labels,
                    digest(item.image),
                    exact_pixel_digest(item.image),
                )
            )
        except (ValueError, OSError) as exc:
            # Normalized label syntax already failed closed in the loader. Surface bad payloads in the audit.
            invalid[item.source] += 1
            if invalid[item.source] <= 3:
                print(f"Excluded invalid {item.source} input: {exc}", file=sys.stderr)
    return inspected, dict(invalid)


def select(records: list[Sample], config: dict, invalid: dict) -> tuple[dict[str, list[Sample]], dict]:
    expected = quotas(config)
    selected: dict[str, list[Sample]] = {split: [] for split in SPLITS}
    seen_raw: set[str] = set()
    seen_pixels: set[str] = set()
    exclusions = Counter()
    available: dict[str, list[Sample]] = {source: [] for source in SOURCES}

    def keep(sample: Sample) -> bool:
        if sample.raw_sha256 in seen_raw or sample.pixel_sha256 in seen_pixels:
            exclusions[f"{sample.source}/{sample.split}"] += 1
            return False
        seen_raw.add(sample.raw_sha256)
        seen_pixels.add(sample.pixel_sha256)
        return True

    for split in ("val", "test"):
        selected[split] = [sample for sample in records if sample.split == split and keep(sample)]
    # Deterministic cross-source dedup prefers the source most constrained by its quota.
    # Existing validation/test always win, including inputs not represented in any selected training quota.
    by_source = {
        name: [sample for sample in records if sample.split == "train" and sample.source == name] for name in SOURCES
    }
    order = sorted(SOURCES, key=lambda source: (len(by_source[source]) / expected[source], SOURCES.index(source)))
    for source in order:
        candidates = by_source[source]
        random.Random(f"{config['seed']}:{source}").shuffle(candidates)
        # Only claim duplicate content from other sources when this source will use it.
        for sample in candidates:
            if len(available[source]) >= expected[source]:
                break
            if keep(sample):
                available[source].append(sample)
    selected["train"] = [sample for name in SOURCES for sample in available[name]]
    stats = {
        "seed": config["seed"],
        "requested_train_by_source": expected,
        "raw_candidates_by_source_and_split": dict(Counter(f"{c.source}/{c.split}" for c in records)),
        "selected_by_split_and_source": {
            key: dict(Counter(c.source for c in samples)) for key, samples in selected.items()
        },
        "class_box_counts": {
            key: {
                CLASSES[index]: n
                for index, n in sorted(Counter(int(box.split()[0]) for item in samples for box in item.labels).items())
            }
            for key, samples in selected.items()
        },
        "invalid_inputs_excluded": invalid,
        "exact_duplicates_excluded": dict(exclusions),
        "missing_train_by_source": {
            source: expected[source] - len(available[source])
            for source in SOURCES
            if len(available[source]) < expected[source]
        },
        "missing_validation_sources": [
            source for source in SOURCES if all(c.source != source for c in selected["val"])
        ],
    }
    return selected, stats


def checked_mix(stats: dict) -> None:
    problems = []
    for name, missing in stats["missing_train_by_source"].items():
        target = stats["requested_train_by_source"][name]
        problems.append(f"{name}: {target - missing} of {target} unique training images, short by {missing}")
    if stats["missing_validation_sources"]:
        problems.append("missing validation photos from " + ", ".join(stats["missing_validation_sources"]))
    for split in ("train", "val"):
        absent = sorted(set(CLASSES) - set(stats["class_box_counts"][split]))
        if absent:
            problems.append(f"{split} has no boxes for " + ", ".join(absent))
    if problems:
        raise ValueError(
            "EXP-020 requirements not met: "
            + "; ".join(problems)
            + ". Add distinct source data; held-out photos are not moved into train."
        )


def dataset_contents(root: Path | None = None, include_test: bool = False) -> dict:
    return ({"path": str(root)} if root is not None else {}) | {
        "train": "images/train",
        "val": "images/val",
        **({"test": "images/test"} if include_test else {}),
        "nc": len(CLASSES),
        "names": list(CLASSES),
    }


def write_yaml(path: Path, payload: dict) -> None:
    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")


def write_dataset(selected: dict[str, list[Sample]], stats: dict, output: Path) -> None:
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite existing dataset {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".exp020-", dir=output.parent) as temp:
        staging = Path(temp) / "dataset"
        manifest = []
        for split, samples in selected.items():
            if not samples:
                continue
            (staging / "images" / split).mkdir(parents=True)
            (staging / "labels" / split).mkdir(parents=True)
            for index, item in enumerate(samples, 1):
                stem = f"{item.source}_{index:06d}_{item.raw_sha256[:12]}"
                image = staging / "images" / split / (stem + item.image.suffix.lower())
                label = staging / "labels" / split / (stem + ".txt")
                shutil.copyfile(item.image, image)
                if digest(image) != item.raw_sha256:
                    raise ValueError(f"Source changed while copying: {item.image}")
                label.write_bytes(("\n".join(item.labels) + "\n").encode() if item.labels else b"")
                manifest.append(
                    {
                        "source": item.source,
                        "source_id": item.source_id,
                        "split": split,
                        "image": image.relative_to(staging).as_posix(),
                        "label": label.relative_to(staging).as_posix(),
                        "image_sha256": item.raw_sha256,
                        "pixel_sha256": item.pixel_sha256,
                        "label_sha256": digest(label),
                    }
                )
        write_yaml(staging / "dataset.yaml", dataset_contents(include_test=bool(selected["test"])))
        (staging / "manifest.jsonl").write_bytes(
            "".join(json.dumps(x, sort_keys=True) + "\n" for x in manifest).encode()
        )
        (staging / "audit.json").write_text(json.dumps(stats, indent=2) + "\n", encoding="utf-8")
        if output.exists():
            raise FileExistsError(f"Refusing to overwrite existing dataset {output}")
        staging.rename(output)


def prepared(root: Path, config: dict) -> tuple[dict, str]:
    config_yaml = yaml_dict(root / "dataset.yaml")
    data = dataset_contents(include_test="test" in config_yaml)
    if config_yaml != data:
        raise ValueError("Prepared dataset.yaml must use the runner's relative split paths and standard MIRA labels")
    manifest = root / "manifest.jsonl"
    groups: dict[str, Counter] = {name: Counter() for name in SPLITS}
    classes: dict[str, set[int]] = {name: set() for name in SPLITS}
    raw_seen: set[str] = set()
    pixel_seen: set[str] = set()
    paths: set[Path] = set()
    approved = {"train", "val", *({"test"} if "test" in data else set())}
    manifest_sha = digest(manifest)
    for line in manifest.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        split, source = row["split"], row["source"]
        if split not in approved or source not in SOURCES:
            raise ValueError(f"Invalid manifest split/source: {split}/{source}")
        image, label = (source_path(root, row[key]) for key in ("image", "label"))
        if (
            image.parent != root / "images" / split
            or label.parent != root / "labels" / split
            or image.suffix.lower() not in IMAGE_EXTS
            or label.suffix != ".txt"
            or image.stem != label.stem
            or image in paths
            or label in paths
        ):
            raise ValueError(f"Invalid or repeated prepared image/label pair: {image}, {label}")
        image_sha, label_sha = digest(image), digest(label)
        pixels = row["pixel_sha256"]
        if image_sha != row["image_sha256"] or label_sha != row["label_sha256"]:
            raise ValueError(f"Checksum mismatch for prepared {image} or its label")
        if len(pixels) != 64 or any(ch not in "0123456789abcdef" for ch in pixels):
            raise ValueError("Invalid pixel digest in manifest")
        if image_sha in raw_seen or pixels in pixel_seen:
            raise ValueError(f"Duplicate content in prepared manifest: {image}")
        raw_seen.add(image_sha)
        pixel_seen.add(pixels)
        paths.update((image, label))
        groups[split][source] += 1
        boxes = check_boxes(label.read_text(encoding="utf-8").splitlines(), str(label))
        classes[split].update(int(box.split()[0]) for box in boxes)
    for kind in ("images", "labels"):
        # Limit checks to payload files; Ultralytics may leave untracked .cache files next to labels.
        suffixes = IMAGE_EXTS if kind == "images" else {".txt"}
        disk = {p for p in (root / kind).rglob("*") if p.is_file() and p.suffix.lower() in suffixes}
        if disk != {p for p in paths if p.relative_to(root).parts[0] == kind}:
            raise ValueError(f"Unexpected or untracked files under prepared {kind}/")
    if digest(manifest) != manifest_sha:
        raise ValueError("Manifest changed during verification")
    if groups["train"] != Counter(quotas(config)):
        raise ValueError(
            f"Prepared training counts {dict(groups['train'])} do not match EXP-020 quotas {quotas(config)}"
        )
    if set(groups["val"]) != set(SOURCES) or classes["val"] != set(range(5)) or classes["train"] != set(range(5)):
        raise ValueError(
            "Prepared dataset requires validation examples from all four sources and five classes in train and val"
        )
    if "test" in data and not groups["test"]:
        raise ValueError("Prepared dataset declares a test split but has no test images")
    if yaml_dict(root / "audit.json").get("seed") != config["seed"]:
        raise ValueError("Prepared dataset seed does not match the selected configuration")
    print(f"Verified {len(paths) // 2} prepared image/label pairs; manifest SHA-256 {manifest_sha}", flush=True)
    return dataset_contents(root, include_test="test" in data), manifest_sha


def train(args: argparse.Namespace, config: dict, root: Path, data: dict, manifest_sha: str) -> None:
    import torch
    from ultralytics import YOLO
    from ultralytics import __version__ as ultralytics_version
    from ultralytics.utils import torch_utils

    device = "cpu" if args.smoke else str(args.device or config["device"])
    if device == "auto":
        device = "0"
    if device != "cpu" and not torch.cuda.is_available():
        raise ValueError("No CUDA runtime found. Select a Kaggle GPU, or use --smoke for the local CPU wiring test.")
    if args.smoke and (args.weights or args.export not in (None, ["none"])):
        raise ValueError("--smoke uses a scratch architecture and must not export artifacts")
    weights = str(args.weights.resolve()) if args.weights else str(config["model"])
    if args.weights and not args.weights.is_file():
        raise FileNotFoundError(f"Explicit weights not found: {args.weights}")
    settings = {key: config[key] for key in TRAIN_KEYS}
    if args.smoke:
        torch_utils.NUM_THREADS = 2
        torch.set_num_threads(2)
        weights = "yolo11n.yaml"
        settings.update(epochs=1, imgsz=64, patience=1)
    batch = 2 if args.smoke else config["batch_size"]
    exports = args.export or (["none"] if args.smoke else ["onnx"])
    if "none" in exports and len(exports) != 1:
        raise ValueError("--export none cannot be combined with other formats")
    if args.eval_test and "test" not in data:
        raise ValueError("--eval-test requested, but the prepared dataset has no test split")
    run_dir = args.runs_dir.resolve()
    run_dir.mkdir(parents=True, exist_ok=True)
    name = "exp020-smoke" if args.smoke else "exp020"
    # Reserve the experiment output path before any training; do not overwrite an earlier run.
    output = run_dir / name
    output.mkdir(exist_ok=False)
    data_yaml = output / "dataset-resolved.yaml"
    write_yaml(data_yaml, data)
    metadata = {
        "status": "training",
        "mode": "smoke (not an EXP-020 result)" if args.smoke else "exp020",
        "model": weights,
        "device": device,
        "settings": settings | {"batch": batch},
        "dataset_manifest_sha256": manifest_sha,
        "torch": torch.__version__,
        "ultralytics": ultralytics_version,
        "real_camera_evaluated": False,
    }
    result_path = output / "exp020-results.json"

    def save() -> None:
        result_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")

    def metrics_for(model, split: str) -> dict:
        result = model.val(
            data=str(data_yaml),
            split=split,
            imgsz=settings["imgsz"],
            batch=batch,
            device=device,
            workers=0 if args.smoke else args.workers,
            project=str(output),
            name=f"evaluate-{split}",
            plots=False,
        )
        return {
            "map50": float(result.box.map50),
            "map50_95": float(result.box.map),
            "mean_precision": float(result.box.mp),
            "mean_recall": float(result.box.mr),
        }

    save()
    try:
        model = YOLO(weights)
        model.train(
            data=str(data_yaml),
            batch=batch,
            device=device,
            project=str(run_dir),
            name=name,
            exist_ok=True,
            cache=False,
            workers=0 if args.smoke else args.workers,
            amp=device != "cpu",
            plots=False,
            **settings,
        )
        best = Path(model.trainer.best)
        if best != output / "weights" / "best.pt" or not best.is_file():
            raise RuntimeError(f"Training did not produce the expected best checkpoint: {best}")
        metadata["best_sha256"] = digest(best)
        model = YOLO(str(best))
        metadata["validation"] = metrics_for(model, "val")
        if args.eval_test:
            metadata["test"] = metrics_for(model, "test")
        metadata["status"] = "trained and evaluated"
        metadata["exports"] = {}
        save()
        for fmt in exports:
            if fmt == "none":
                continue
            options = {"format": fmt, "imgsz": settings["imgsz"], "device": "cpu"}
            if fmt == "onnx":
                options["simplify"] = False
            if fmt == "tflite":
                calibration = output / "dataset-calibration.yaml"
                # Older exporters default to 'val'. Point both keys to the train set so either implementation is safe.
                write_yaml(
                    calibration,
                    {"path": str(root), "train": data["train"], "val": data["train"], "names": list(CLASSES)},
                )
                options.update(int8=True, data=str(calibration), split="train")
            result = Path(model.export(**options))
            if not result.is_file():
                raise RuntimeError(f"Export {fmt} did not produce an artifact: {result}")
            metadata["exports"][fmt] = {"file": str(result), "sha256": digest(result)}
            save()
        metadata["status"] = "complete"
        save()
    except Exception as exc:
        metadata.update(status="failed", error=str(exc))
        save()
        raise
    print(f"Run completed: {result_path}")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    action = p.add_mutually_exclusive_group(required=True)
    action.add_argument("--preflight", action="store_true", help="Audit source inventory without building or training")
    action.add_argument("--prepare-only", action="store_true", help="Build the dataset without training")
    action.add_argument(
        "--check-prepared", action="store_true", help="Verify an existing prepared dataset without training"
    )
    action.add_argument("--train", action="store_true", help="Explicitly train and evaluate EXP-020")
    p.add_argument("--sources", type=Path, help="Directory of four normalized, pre-split YOLO sources (recommended)")
    p.add_argument("--prepared", type=Path, help="Existing prepared dataset directory; never auto-discovered")
    p.add_argument("--output", type=Path, help="New dataset output path when preparing")
    p.add_argument("--config", type=Path, default=CONFIG)
    p.add_argument("--runs-dir", type=Path, default=ROOT / "runs")
    p.add_argument("--device", help="Use 0 for a Kaggle GPU; cpu must be explicit outside smoke")
    p.add_argument("--weights", type=Path, help="Optional explicit, trusted local YOLO11n starter weights")
    p.add_argument("--workers", type=int, default=2)
    p.add_argument("--smoke", action="store_true", help="One small CPU epoch, scratch weights, no export")
    p.add_argument(
        "--export", action="append", choices=("onnx", "tflite", "none"), help="Default: ONNX (none in smoke)"
    )
    p.add_argument(
        "--eval-test", action="store_true", help="Explicitly evaluate the optional test split after validation"
    )
    args = p.parse_args()
    if args.check_prepared and not args.prepared:
        p.error("--check-prepared requires --prepared")
    if args.prepared and (args.sources or args.output or args.prepare_only or args.preflight):
        p.error("--prepared is only for --train/--check-prepared and cannot be combined with raw inputs or --output")
    if not args.train and (args.device or args.weights or args.smoke or args.export or args.eval_test):
        p.error("Training, test and export options require --train")
    if args.workers < 0:
        p.error("--workers must not be negative")
    try:
        config = yaml_dict(args.config)
        quotas(config)
        if args.prepared:
            output = args.prepared.resolve()
        else:
            output = (args.output or (ROOT / str(config["dataset"])).parent).resolve()
            raw = normalized_records(args.sources.resolve()) if args.sources else legacy.load_all_records()
            if not args.sources and not raw:
                raise ValueError(
                    "No legacy source inputs found. See the runbook or point --sources to normalized YOLO inputs."
                )
            inspected, invalid = inspect_records(raw)
            selected, stats = select(inspected, config, invalid)
            print(json.dumps(stats, indent=2), flush=True)
            checked_mix(stats)
            if args.preflight:
                return 0
            write_dataset(selected, stats, output)
            print(f"Prepared dataset: {output}", flush=True)
            if args.prepare_only:
                return 0

        data, manifest_sha = prepared(output, config)
        if args.train:
            train(args, config, output, data, manifest_sha)
    except (KeyError, TypeError, ValueError, OSError, yaml.YAMLError, ImportError) as exc:
        print(f"EXP-020: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
