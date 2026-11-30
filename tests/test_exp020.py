"""EXP-020 data and CLI regression tests without network or GPU."""

import json
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest
import yaml
from PIL import Image
from PIL.PngImagePlugin import PngInfo

from scripts import run_exp020 as exp


def make_fixture(root: Path) -> tuple[Path, Path]:
    config_path = root / "fixture.yaml"
    config = exp.yaml_dict(exp.CONFIG)
    config["train_images"] = 20
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    source_root = root / "sources"
    count = 0
    for source, train_count in exp.quotas(config).items():
        source_root.joinpath(source).mkdir(parents=True)
        exp.write_yaml(source_root / source / "data.yaml", {"names": list(exp.CLASSES)})
        for split, n in (("train", train_count + 1), ("val", 5), ("test", 1)):
            img_dir = source_root / source / "images" / split
            label_dir = source_root / source / "labels" / split
            img_dir.mkdir(parents=True)
            label_dir.mkdir(parents=True)
            for i in range(n):
                count += 1
                im = Image.new("RGB", (64, 64), (count, count * 13 % 256, 255 - count))
                im.save(img_dir / f"{i}.png")
                (label_dir / f"{i}.txt").write_text(f"{i % 5} 0.5 0.5 0.5 0.5\n", encoding="utf-8")
    return source_root, config_path


def command(*args: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(exp.ROOT / "scripts/run_exp020.py"), *map(str, args)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )


@pytest.fixture
def fixture(tmp_path):
    return make_fixture(tmp_path)


def test_production_quotas():
    assert exp.quotas(exp.yaml_dict(exp.CONFIG)) == {"roboflow": 4200, "taco": 1200, "dmedhi": 300, "trashnet": 300}


def test_cli_holds_back_duplicates_and_rebuilds_identically(fixture, tmp_path):
    source, cfg = fixture
    original = source / "taco/images/val/0.png"
    train_duplicate = source / "roboflow/images/train/0.png"
    meta = PngInfo()
    meta.add_text("fixture", "same decoded pixels, different raw bytes")
    with Image.open(original) as im:
        im.save(train_duplicate, pnginfo=meta)
    assert exp.digest(original) != exp.digest(train_duplicate)
    output = tmp_path / "out"
    output2 = tmp_path / "out2"
    flags = ["--sources", source, "--config", cfg]
    trial = command("--preflight", *flags, "--output", output)
    assert trial.returncode == 0, trial.stderr
    assert not output.exists()
    for path in (output, output2):
        proc = command("--prepare-only", *flags, "--output", path)
        assert proc.returncode == 0, proc.stderr
    assert (output / "manifest.jsonl").read_bytes() == (output2 / "manifest.jsonl").read_bytes()
    records = [json.loads(x) for x in (output / "manifest.jsonl").read_text().splitlines()]
    assert len(records) == 44
    assert Counter(r["source"] for r in records if r["split"] == "train") == exp.quotas(exp.yaml_dict(cfg))
    assert all(r["source"] != "roboflow" or r["source_id"] != "train/0.png" for r in records)
    audit = json.loads((output / "audit.json").read_text())
    assert audit["exact_duplicates_excluded"] == {"roboflow/train": 1}
    verification = command("--check-prepared", "--prepared", output, "--config", cfg)
    assert verification.returncode == 0, verification.stderr
    assert command("--prepare-only", *flags, "--output", output).returncode == 2
    assert len({r["pixel_sha256"] for r in records}) == len(records)


def test_prepare_fails_short_of_quota_without_holdout_fallback(fixture, tmp_path):
    source, cfg = fixture
    for i in (0, 1):
        (source / f"roboflow/images/train/{i}.png").unlink()
    output = tmp_path / "not-created"
    result = command("--prepare-only", "--sources", source, "--output", output, "--config", cfg)
    assert result.returncode == 2
    assert "roboflow: 13 of 14 unique training images, short by 1" in result.stderr
    assert not output.exists()
    assert len(list(source.glob("roboflow/images/val/*"))) == 5


def test_prepared_rejects_tampered_labels_untracked_images_and_download_hook(fixture, tmp_path):
    source, cfg = fixture
    output = tmp_path / "out"
    result = command("--prepare-only", "--sources", source, "--output", output, "--config", cfg)
    assert result.returncode == 0, result.stderr
    args = ("--check-prepared", "--prepared", output, "--config", cfg)
    label = next((output / "labels/train").glob("*.txt"))
    original = label.read_bytes()
    label.write_bytes(original + b"1 0.5 0.5 0.5 0.5\n")
    assert "Checksum mismatch" in command(*args).stderr
    label.write_bytes(original)

    image = next((output / "images/train").glob("*.png"))
    extra = image.with_name("untracked.png")
    shutil.copyfile(image, extra)
    assert "untracked files" in command(*args).stderr
    extra.unlink()

    with (output / "dataset.yaml").open("a", encoding="utf-8") as handle:
        handle.write("download: should-not-run\n")
    assert "must use the runner's relative split paths" in command(*args).stderr


def test_invalid_box_fails_in_normalized_source(fixture, tmp_path):
    source, cfg = fixture
    (source / "taco/labels/train/1.txt").write_text("0 0.9 0.8 0.5 0.5\n")
    output = tmp_path / "out"
    result = command("--prepare-only", "--sources", source, "--output", output, "--config", cfg)
    assert result.returncode == 2 and "outside the image" in result.stderr
    assert not output.exists()


def test_gpu_job_requires_explicit_action():
    result = command()
    assert result.returncode != 0
    assert "required" in result.stderr
