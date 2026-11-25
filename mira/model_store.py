"""Finding and fetching MIRA model files.

Search order for a model name: a path that exists, the project `models/detection` folder (when it has models),
the user folder `~/.mira/models` (override with `MIRA_MODELS_DIR`), then the models bundled in the package.
`pull()` downloads one from the Hugging Face repository into the user folder. Nothing is downloaded unless you
call it (or ask for it with `Detector(..., auto_pull=True)`).
"""

from __future__ import annotations

import os
import re
import shutil
import sys
import tempfile
from importlib.util import find_spec
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .config import ASSETS_DIR, DETECTION_DIR
from .exceptions import ModelError

HF_REPO = "Jeremy341/MIRA-AI"
HF_RESOLVE_URL = f"https://huggingface.co/{HF_REPO}/resolve/main/{{file}}"
DEFAULT_MODEL = "mira_exp019"
MODEL_SUFFIXES = (".pt", ".onnx", ".tflite")
# Only files named like the published models can be pulled, so a name can never point somewhere else.
_PUBLISHED_NAME = re.compile(r"^mira_exp\d{3}(_int8(_\d+)?)?\.(pt|onnx|tflite)$")
_TIMEOUT_SECONDS = 60


@dataclass(frozen=True)
class ModelInfo:
    name: str
    path: Path
    size_mb: float
    location: str  # "project", "user" or "bundled"


def user_models_dir() -> Path:
    override = os.environ.get("MIRA_MODELS_DIR")
    return Path(override).expanduser() if override else Path.home() / ".mira" / "models"


def bundled_models_dir() -> Path:
    return ASSETS_DIR / "models" / "detection"


def _search_dirs() -> list[tuple[str, Path]]:
    dirs: list[tuple[str, Path]] = []
    if DETECTION_DIR != bundled_models_dir():
        dirs.append(("project", DETECTION_DIR))
    dirs.append(("user", user_models_dir()))
    dirs.append(("bundled", bundled_models_dir()))
    return dirs


def normalize_name(name: str) -> str:
    """`exp019`, `EXP-019`, `mira_exp019` and `mira_exp019.pt` all name the same model stem."""
    text = name.strip()
    match = re.fullmatch(r"(?i)(?:mira[_-]?)?exp[-_ ]?(\d{3})(.*)", text)
    if match:
        return f"mira_exp{match.group(1)}{match.group(2)}"
    return text


def _has_yolo_backend() -> bool:
    """Return whether both packages required by the Ultralytics backend are importable."""
    for module_name in ("ultralytics", "torch"):
        if module_name in sys.modules:
            if sys.modules[module_name] is None:
                return False
            continue
        try:
            if find_spec(module_name) is None:
                return False
        except (ImportError, ValueError):
            return False
    return True


def list_models() -> list[ModelInfo]:
    """Every model file that `Detector` can find. A name found in an earlier folder hides the same name later on."""
    seen: set[str] = set()
    found: list[ModelInfo] = []
    for location, folder in _search_dirs():
        if not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            if path.is_file() and path.suffix.lower() in MODEL_SUFFIXES and path.name not in seen:
                seen.add(path.name)
                found.append(ModelInfo(path.name, path, round(path.stat().st_size / 1024 / 1024, 2), location))
    return found


def find_model(name: str | Path) -> Path:
    """Resolve a model name or path to a file. Raises `ModelError` with the names that are available."""
    candidate = Path(name)
    if candidate.is_file():
        return candidate
    stem = normalize_name(str(name))
    suffix = Path(stem).suffix.lower()
    if suffix in MODEL_SUFFIXES:
        wanted = [stem]
    else:
        suffixes = MODEL_SUFFIXES if _has_yolo_backend() else (".onnx", ".pt", ".tflite")
        wanted = [stem + model_suffix for model_suffix in suffixes]
    for _location, folder in _search_dirs():
        for file_name in wanted:
            path = folder / file_name
            if path.is_file():
                return path
    available = ", ".join(sorted({m.name for m in list_models()})) or "none"
    raise ModelError(
        f"Model not found: {name}. Available: {available}. Fetch a published model with `mira models pull <name>`."
    )


def pull(
    name: str,
    *,
    destination: Path | None = None,
    force: bool = False,
    progress: Callable[[int, int | None], None] | None = None,
) -> Path:
    """Download a published model into the user folder (or `destination`). Returns the file path."""
    stem = normalize_name(name)
    if Path(stem).suffix.lower() not in MODEL_SUFFIXES:
        stem += ".pt"
    if not _PUBLISHED_NAME.match(stem):
        raise ModelError(f"'{name}' is not the name of a published MIRA model (for example mira_exp019.onnx).")
    folder = destination or user_models_dir()
    target = folder / stem
    if target.is_file() and not force:
        return target
    folder.mkdir(parents=True, exist_ok=True)
    url = HF_RESOLVE_URL.format(file=stem)
    request = urllib.request.Request(url, headers={"User-Agent": "mira-ai"})
    try:
        with urllib.request.urlopen(request, timeout=_TIMEOUT_SECONDS) as response:  # noqa: S310 - fixed https host
            total = int(response.headers.get("Content-Length", 0)) or None
            with tempfile.NamedTemporaryFile(dir=folder, suffix=".part", delete=False) as handle:
                partial = Path(handle.name)
                done = 0
                while chunk := response.read(1024 * 256):
                    handle.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
        if done == 0:
            partial.unlink(missing_ok=True)
            raise ModelError(f"Downloaded an empty file for {stem}.")
        shutil.move(str(partial), target)
    except urllib.error.HTTPError as exc:
        raise ModelError(f"Could not download {stem} (HTTP {exc.code}). Check the name with `mira models`.") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ModelError(f"Could not download {stem}: {exc}") from exc
    return target
