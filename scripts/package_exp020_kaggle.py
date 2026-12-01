"""Create a private Kaggle notebook bundle locally; never authenticate, upload, or run it."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath
from zipfile import ZIP_STORED, ZipFile

ROOT = Path(__file__).resolve().parent.parent
OWNER = re.compile(r"[a-z0-9][a-z0-9_-]{0,79}")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,79}")
FILES = (
    "scripts/run_exp020.py",
    "scripts/build_balanced_dataset.py",
    "experiments/exp020_yolo11n_roboflow_dominant.yaml",
)

DATASET_ARCHIVE = "exp020-dataset.zip"
DATASET_METADATA = ("dataset.yaml", "manifest.jsonl", "audit.json")

SETUP = r"""
import hashlib
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

work = Path('/kaggle/working')
code_root = work / 'mira-exp020-code'
for relative, content in SOURCE_FILES.items():
    target = code_root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding='utf-8')

# Kaggle mounts attached resources; a selected dataset is never inferred from another slug.
owner, slug = DATASET_REF.split('/')
mounts = (Path('/kaggle/input/datasets') / owner / slug, Path('/kaggle/input') / slug)
choices = sorted({p.resolve() for p in mounts if p.is_dir()})
if len(choices) != 1:
    raise RuntimeError(f'Attach the exact Kaggle dataset {DATASET_REF!r}; checked: {mounts}')
dataset_root = choices[0] / DATASET_SUBDIR
if not dataset_root.is_dir():
    raise RuntimeError(f'Prepared folder not found: {dataset_root}')
archive = dataset_root / DATASET_ARCHIVE
if archive.is_file() and (dataset_root / 'dataset.yaml').is_file():
    raise RuntimeError('Attach either the prepared folder or the single ZIP, not both.')
if archive.is_file():
    import tempfile
    dataset_root = Path(tempfile.mkdtemp(prefix='exp020-prepared-', dir=work))
    with ZipFile(archive) as data:
        seen = set()
        members = data.infolist()
        if len(members) > 200_000 or sum(x.file_size for x in members) > 80 * 1024**3:
            raise RuntimeError('Input archive exceeds the safe staging limits.')
        for item in members:
            name = item.filename
            image = re.fullmatch(r'images/(train|val|test)/[A-Za-z0-9_-]+[.](jpg|jpeg|png|webp|bmp|tiff|tif)', name)
            label = re.fullmatch(r'labels/(train|val|test)/[A-Za-z0-9_-]+[.]txt', name)
            if ((name not in DATASET_METADATA and not (image or label)) or name in seen
                    or item.is_dir() or stat.S_ISLNK(item.external_attr >> 16)):
                raise RuntimeError(f'Invalid entry in prepared archive: {name!r}')
            seen.add(name)
        if not set(DATASET_METADATA).issubset(seen):
            raise RuntimeError('Prepared archive is missing its manifest, audit or dataset YAML.')
        for item in members:
            output = dataset_root / item.filename
            output.parent.mkdir(parents=True, exist_ok=True)
            with data.open(item) as src, output.open('xb') as dst:
                shutil.copyfileobj(src, dst)

manifest = dataset_root / 'manifest.jsonl'
if EXPECTED_MANIFEST_SHA:
    with manifest.open('rb') as src:
        if hashlib.file_digest(src, 'sha256').hexdigest() != EXPECTED_MANIFEST_SHA:
            raise RuntimeError('Attached data do not match the prepared manifest used to package this run.')

def run(*args):
    subprocess.run([sys.executable, str(code_root / 'scripts/run_exp020.py'), *args], check=True,
                   cwd=code_root)
"""

TRAIN = """
# This cell launches training. Use Save Version / Run All only when ready to spend GPU quota.
run('--train', '--prepared', str(dataset_root), '--runs-dir', '/kaggle/working/runs',
    '--device', '0')
"""


def ref(value: str) -> str:
    parts = value.split("/")
    if len(parts) != 2 or not OWNER.fullmatch(parts[0]) or not SLUG.fullmatch(parts[1]):
        raise argparse.ArgumentTypeError("Expected a Kaggle owner/slug, lowercase with hyphens.")
    return value


def subdir(value: str) -> str:
    if value == ".":
        return value
    if not all(
        SLUG.fullmatch(token) or re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}", token) for token in value.split("/")
    ):
        raise argparse.ArgumentTypeError("Use a relative attached-data subfolder, without '..'.")
    return value


def cell(value: str, kind: str = "code") -> dict:
    result = {"cell_type": kind, "metadata": {}, "source": value.splitlines(keepends=True)}
    if kind == "code":
        result.update(execution_count=None, outputs=[])
    return result


def export_dataset(prepared: Path, output: Path) -> None:
    # The runner validates file checksums, paths, class order, quotas and overlap.
    subprocess.run(
        [sys.executable, str(ROOT / FILES[0]), "--check-prepared", "--prepared", str(prepared.resolve())],
        cwd=ROOT,
        check=True,
    )
    manifest = prepared / "manifest.jsonl"
    paths = {PurePosixPath(p) for p in DATASET_METADATA}
    for line in manifest.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        paths.update(PurePosixPath(row[k]) for k in ("image", "label"))
    with ZipFile(output, "x", compression=ZIP_STORED, allowZip64=True) as bundle:
        for path in sorted(paths):
            if path.is_absolute() or ".." in path.parts:
                raise ValueError(f"Unsafe manifest path: {path}")
            actual = prepared.joinpath(*path.parts)
            if not actual.is_file() or not actual.resolve().is_relative_to(prepared.resolve()):
                raise ValueError(f"Missing or out-of-root source: {path}")
            bundle.write(actual, path.as_posix())


def package(kernel: str, dataset: str, subfolder: str, output: Path, prepared: Path | None = None) -> None:
    if output.exists():
        raise FileExistsError(f"Choose a new notebook output directory: {output}")
    files = {name: (ROOT / name).read_text(encoding="utf-8") for name in FILES}
    manifest_sha = None
    if prepared is not None:
        with (prepared / "manifest.jsonl").open("rb") as src:
            manifest_sha = hashlib.file_digest(src, "sha256").hexdigest()
    variables = (
        f"DATASET_REF = {dataset!r}\nDATASET_SUBDIR = {subfolder!r}\nSOURCE_FILES = {files!r}\n"
        f"DATASET_ARCHIVE = {DATASET_ARCHIVE!r}\nDATASET_METADATA = {DATASET_METADATA!r}\n"
        f"EXPECTED_MANIFEST_SHA = {manifest_sha!r}\n"
    )
    install = (
        "import subprocess\nimport sys\n"
        "subprocess.run([sys.executable, '-m', 'pip', 'install', "
        "'ultralytics==8.4.222', 'onnx==1.20.1'], check=True)\n"
    )
    book = {
        "cells": [
            cell(
                "# MIRA EXP-020\n\n"
                "Attach the prepared private dataset, select a GPU, and enable internet for "
                "the pinned dependencies and YOLO11n starter weights. "
                "Nothing is uploaded by this notebook. Run the preflight cell first. The last cell starts training.\n",
                "markdown",
            ),
            cell(install),
            cell(variables + SETUP),
            cell("run('--check-prepared', '--prepared', str(dataset_root))\n"),
            cell(TRAIN),
        ],
        "metadata": {
            "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
            "language_info": {"name": "python"},
        },
        "nbformat": 4,
        "nbformat_minor": 2,
    }
    metadata = {
        "id": kernel,
        "title": "MIRA EXP-020 Training",
        "code_file": "exp020.ipynb",
        "language": "python",
        "kernel_type": "notebook",
        "is_private": True,
        "enable_gpu": True,
        "enable_internet": True,
        "dataset_sources": [dataset],
        "competition_sources": [],
        "kernel_sources": [],
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".exp020-notebook-", dir=output.parent) as temp:
        staging = Path(temp) / "kaggle"
        staging.mkdir()
        if prepared is not None:
            upload = staging / "dataset-upload"
            upload.mkdir()
            export_dataset(prepared, upload / DATASET_ARCHIVE)
        for name, value in (("exp020.ipynb", book), ("kernel-metadata.json", metadata)):
            (staging / name).write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
        if output.exists():
            raise FileExistsError(output)
        staging.rename(output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kernel", type=ref, required=True, help="Your Kaggle owner/notebook-slug.")
    parser.add_argument("--dataset", type=ref, required=True, help="Prepared Kaggle dataset owner/slug.")
    parser.add_argument("--dataset-subdir", type=subdir, default=".")
    parser.add_argument("--output", type=Path, default=Path("artifacts/exp020-kaggle"))
    parser.add_argument("--prepared", type=Path, help="Optionally stage a local data ZIP. Nothing is uploaded.")
    args = parser.parse_args()
    package(args.kernel, args.dataset, args.dataset_subdir, args.output, args.prepared)
    print(f"Private notebook files created in {args.output}. No remote action taken.")


if __name__ == "__main__":
    main()
