"""Original EXP-020.01 fine-tuning recipe with explicit local input and output roots."""

from contextlib import ExitStack
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from zipfile import ZipFile, is_zipfile
import argparse
import hashlib
import json
from importlib.metadata import PackageNotFoundError, version


def sha(data):
    return hashlib.sha256(data).hexdigest()


ARM = "01"
MANIFEST_NAME = "exp020-01-manifest.json"
MANIFEST_SHA = "c9c99e650ecf111acc097219142380a094696e6f483fb5d972fc81abf213a88e"
STARTER_SHA = "39ca5c14d9d769b8e41170ee66543fa2f33c68d31624d0f0550ea2070ef4b53b"
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("input", type=Path, help="Local root with the archived 01 inputs and pinned source dataset")
parser.add_argument("output", type=Path, help="New run output directory")
args = parser.parse_args()
mount = args.input.resolve(strict=True)
emit = args.output.resolve()
emit.mkdir(exist_ok=False)
found = [p for p in mount.rglob(MANIFEST_NAME) if sha(p.read_bytes()) == MANIFEST_SHA]
assert len(found) == 1, "Expected exactly one pinned experiment manifest"
package = found[0].parent
manifest = json.loads(found[0].read_text())
starter = package / "starter.pt"
assert sha(starter.read_bytes()) == STARTER_SHA
assert manifest["arm"] == ARM and len(manifest["train"]) == 1000 and len(manifest["val"]) == 200
try:
    installed = version("ultralytics")
except PackageNotFoundError:
    installed = None
if installed != "8.4.222":
    raise SystemExit("Install ultralytics==8.4.222 in an isolated training environment first.")
from ultralytics import YOLO
import torch

assert torch.cuda.is_available() and "T4" in torch.cuda.get_device_name(0), "Require one Kaggle T4"
marker = "TACO+TrashNet+Roboflow/"
first = manifest["train"][0]["image"]
dirs = [x for x in mount.rglob(marker.rstrip("/")) if (x / first).is_file()]
with TemporaryDirectory(prefix="mira-020-") as tmp, ExitStack() as stack:
    root = Path(tmp)
    if len(dirs) == 1:
        fetch = lambda name: (dirs[0] / name).read_bytes()
    elif not dirs:
        matches = []
        for p in mount.rglob("*.zip"):
            if not is_zipfile(p):
                continue
            with ZipFile(p) as z:
                if marker + first in z.namelist():
                    matches.append(p)
        assert len(matches) == 1, "Unrecognized or ambiguous raw source"
        raw = stack.enter_context(ZipFile(matches[0]))
        fetch = lambda name: raw.read(marker + name)
    else:
        raise RuntimeError("Ambiguous historical image source")
    family_seen = set()
    hashes_seen = set()
    for split in ("train", "val"):
        for sub in ("images", "labels"):
            (root / sub / split).mkdir(parents=True)
        for i, row in enumerate(manifest[split]):
            name = row["image"]
            path = PurePosixPath(name)
            assert not path.is_absolute() and ".." not in path.parts
            assert row["family"] not in family_seen and row["image_sha256"] not in hashes_seen
            family_seen.add(row["family"])
            hashes_seen.add(row["image_sha256"])
            filename = f"{i:05d}_{path.name}"
            img = fetch(name)
            lbl = (package / ARM / "labels" / split / Path(filename).with_suffix(".txt")).read_bytes()
            assert sha(img) == row["image_sha256"] and sha(lbl) == row["label_sha256"], name
            (root / "images" / split / filename).write_bytes(img)
            (root / "labels" / split / Path(filename).with_suffix(".txt")).write_bytes(lbl)
    config = root / "dataset.yaml"
    config.write_text(
        json.dumps(
            {
                "path": str(root),
                "train": "images/train",
                "val": "images/val",
                "names": ["glass", "metal", "paper", "plastic", "trash"],
            }
        )
    )
    model = YOLO(str(starter))
    baseline = model.val(
        data=str(config), imgsz=640, batch=32, device=0, workers=4, project=str(root), name="baseline", plots=False
    )
    (emit / "epoch-zero-baseline.json").write_text(
        json.dumps({"box_map50": float(baseline.box.map50), "box_map50_95": float(baseline.box.map)}, indent=2)
    )
    options = dict(
        data=str(config),
        project=str(emit),
        name="train",
        device=0,
        epochs=12,
        optimizer="AdamW",
        lr0=0.00003,
        imgsz=640,
        batch=32,
        seed=2201,
        deterministic=True,
        workers=4,
        patience=0,
        warmup_epochs=0.0,
        warmup_bias_lr=0.00003,
        mosaic=0.0,
        mixup=0.0,
        copy_paste=0.0,
        plots=False,
        exist_ok=False,
    )
    (emit / "run-settings.json").write_text(json.dumps(options, indent=2))
    YOLO(str(starter)).train(**options)
    files = ["train/results.csv", "train/weights/best.pt", "train/weights/last.pt"]
    out = {x: {"sha256": sha((emit / x).read_bytes()), "bytes": (emit / x).stat().st_size} for x in files}
    (emit / "run-receipt.json").write_text(
        json.dumps(
            {
                "arm": ARM,
                "starter_sha256": STARTER_SHA,
                "manifest_sha256": MANIFEST_SHA,
                "GPU": torch.cuda.get_device_name(0),
                "epochs": 12,
                "files": out,
            },
            indent=2,
        )
    )
