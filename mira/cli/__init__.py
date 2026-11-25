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

    logger = get_logger(__name__)

    parser = argparse.ArgumentParser(
        description="MIRA CLI - Machine Intelligence for Recycling Automation",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"MIRA {__version__}")
    subparsers = parser.add_subparsers(dest="command", help="Available subcommands")

    registered_commands = get_commands()
    for name, entry in registered_commands.items():
        sub = subparsers.add_parser(name, help=entry.help_text)
        if entry.add_args:
            entry.add_args(sub)

    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        return

    if args.command in registered_commands:
        try:
            registered_commands[args.command].fn(args)
        except MiraError as e:
            logger.error(str(e))
            print(f"\nError: {e}")
            sys.exit(1)
        except KeyboardInterrupt:
            print("\nInterrupted by user.")
            sys.exit(130)
        except Exception as e:
            logger.exception("Unexpected error in command '%s': %s", args.command, e)
            print(f"\nUnexpected error: {e}")
            print("Try running 'mira doctor' to diagnose common issues.")
            sys.exit(1)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
