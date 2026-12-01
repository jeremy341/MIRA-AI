# CLI entry point for MIRA, registers and dispatches all subcommands.

import sys

from mira.version import __version__
from mira.pipeline.registry import get_commands

from . import detect as detect_module  # noqa: F401
from . import collect as collect_module  # noqa: F401
from . import bench as bench_module  # noqa: F401
from . import sort as sort_module  # noqa: F401
from . import train  # noqa: F401
from . import inference  # noqa: F401
from . import data as data_module  # noqa: F401
from . import system  # noqa: F401
from . import generate  # noqa: F401
from . import dashboard as dashboard_module  # noqa: F401
from . import wizard  # noqa: F401

__all__ = ["main"]


def main():
    import argparse

    from mira.exceptions import MiraError
    from mira.logger import get_logger

    from ._help import format_help, unknown_command_message

    logger = get_logger(__name__)

    registered_commands = get_commands()
    first = sys.argv[1] if len(sys.argv) > 1 else ""
    if first and not first.startswith("-") and first not in registered_commands:
        print(unknown_command_message(first, registered_commands), file=sys.stderr)
        sys.exit(2)

    parser = argparse.ArgumentParser(prog="mira", usage="mira <command> [options]")
    parser.format_help = lambda: format_help(registered_commands)
    parser.add_argument("--version", action="version", version=f"MIRA {__version__}")
    # prog is set here because argparse would otherwise build each subcommand's name from the root usage line.
    subparsers = parser.add_subparsers(dest="command", metavar="<command>", prog="mira")

    for name, entry in registered_commands.items():
        sub = subparsers.add_parser(name, help=entry.help_text, description=entry.help_text)
        if entry.add_args:
            entry.add_args(sub)

    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        return

    try:
        registered_commands[args.command].fn(args)
    except MiraError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print("\nInterrupted by user.", file=sys.stderr)
        sys.exit(130)
    except EOFError:
        print("Error: this command asks questions and needs a terminal where you can answer them.", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        logger.exception("Unexpected error in command '%s': %s", args.command, e)
        print(f"\nUnexpected error: {e}", file=sys.stderr)
        print("Try running 'mira doctor --deep' to diagnose common issues.", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
