"""Deprecated alias for the `mira` package, kept for one release (removed in 2.1).

MIRA 2.0 renamed the importable package from `src` to `mira`. `import src.config` still works and gives the
same module as `import mira.config`, but it warns. Change the import to `mira`.
"""

from __future__ import annotations

import importlib
import importlib.abc
import importlib.util
import sys
import warnings

import mira

warnings.warn(
    "The 'src' package is now called 'mira'. Change 'import src...' to 'import mira...'. The alias is removed in 2.1.",
    DeprecationWarning,
    stacklevel=2,
)

__path__: list[str] = []  # makes `src` a package, so `src.<module>` goes through the finder below


class _AliasFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, fullname, path=None, target=None):  # type: ignore[override]
        if fullname.startswith("src."):
            return importlib.util.spec_from_loader(fullname, self)
        return None

    def create_module(self, spec):  # type: ignore[override]
        # 2.0 also adds a public mira.detector with a separate result schema.
        module = "mira.detection_common" if spec.name == "src.detector" else "mira." + spec.name[len("src.") :]
        return importlib.import_module(module)

    def exec_module(self, module) -> None:  # type: ignore[override]
        return None


if not any(isinstance(finder, _AliasFinder) for finder in sys.meta_path):
    sys.meta_path.insert(0, _AliasFinder())


def __getattr__(name: str):
    if name == "detector":
        return importlib.import_module("mira.detection_common")
    return getattr(mira, name)
