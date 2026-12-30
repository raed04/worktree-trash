"""Where the ready-made program begins. Used by worktree-trash.spec only; with Python it is worktree_trash/__main__.py."""

import os
import sys


def tidy(environ, own_folder):
    """The program brings libraries of its own. git and gh, which it starts, must not get to see those."""
    was = environ.pop("LD_LIBRARY_PATH_ORIG", None)  # PyInstaller puts the user's own value here, on Linux
    if was is not None:
        environ["LD_LIBRARY_PATH"] = was
    elif environ.get("LD_LIBRARY_PATH") == own_folder:
        del environ["LD_LIBRARY_PATH"]
    environ["PYINSTALLER_RESET_ENVIRONMENT"] = (
        "1"  # worktree-trash started by worktree-trash is a program of its own, not a part of this one
    )
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.kernel32.SetDllDirectoryW(None)


if __name__ == "__main__":
    tidy(os.environ, getattr(sys, "_MEIPASS", ""))

    from worktree_trash.cli import start

    start()
