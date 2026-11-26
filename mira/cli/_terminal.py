# Whether a person can answer a keypress prompt.

from __future__ import annotations

import sys


def is_interactive() -> bool:
    """True only when both input and output are a real terminal."""
    try:
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            return False
        if sys.platform == "win32":
            # isatty() is also true for the NUL device on Windows. Only a real console has a console mode.
            import ctypes
            import msvcrt

            mode = ctypes.c_ulong()
            handle = ctypes.c_void_p(msvcrt.get_osfhandle(sys.stdin.fileno()))
            return bool(ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)))
    except (AttributeError, ValueError, OSError):
        return False
    return True
