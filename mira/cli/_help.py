# The grouped top-level help screen and the "did you mean" message.

from __future__ import annotations

import difflib
from collections.abc import Mapping
from typing import Any

# Order here is the order on screen. A registered command that is in no group is listed under "Other".
GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Detect and sort", ("detect", "live", "sort", "pull", "models", "bench")),
    ("Teach it your own waste", ("collect", "check-data", "finetune", "evaluate")),
    ("Train and compare models", ("train", "wizard", "export", "eval-yolo", "benchmark", "experiments", "generate")),
    ("Datasets", ("datasets", "merge", "validate")),
    ("Setup and dashboard", ("doctor", "config", "dashboard")),
)
# Still work, but are no longer advertised.
HIDDEN = frozenset({"download"})

EXAMPLES: tuple[tuple[str, str], ...] = (
    ("mira detect photo.jpg --save out", "find waste in a photo and save the annotated copy"),
    ("mira detect 0 --show", "watch a live camera (press q to stop)"),
    ("mira doctor", "check that this machine is ready"),
)


def format_help(commands: Mapping[str, Any]) -> str:
    lines = [
        "usage: mira <command> [options]",
        "",
        "MIRA finds and sorts recyclable waste: glass, metal, paper, plastic and trash.",
    ]
    grouped = {name for _title, names in GROUPS for name in names}
    other = tuple(name for name in commands if name not in grouped and name not in HIDDEN)
    width = max((len(name) for name in commands), default=0) + 2
    for title, names in (*GROUPS, ("Other", other)):
        present = [name for name in names if name in commands]
        if present:
            lines += ["", f"{title}:"]
            lines += [f"  {name:<{width}}{commands[name].help_text}" for name in present]
    example_width = max(len(command) for command, _ in EXAMPLES) + 2
    lines += ["", "Examples:"]
    lines += [f"  {command:<{example_width}}{meaning}" for command, meaning in EXAMPLES]
    lines += [
        "",
        "Options:",
        "  -h, --help   show this help message and exit",
        "  --version    show the version and exit",
        "",
        "Run `mira <command> --help` for the options of one command.",
    ]
    return "\n".join(lines) + "\n"


def unknown_command_message(name: str, commands: Mapping[str, Any]) -> str:
    visible = [command for command in commands if command not in HIDDEN]
    close = difflib.get_close_matches(name.lower(), visible, n=3, cutoff=0.6)
    lines = [f"mira: unknown command '{name}'."]
    if close:
        lines.append("Did you mean " + " or ".join(f"'{match}'" for match in close) + "?")
    lines.append("Run `mira --help` to see all commands.")
    return "\n".join(lines)
