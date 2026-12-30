# For PyInstaller, started by build.py. One folder with everything, not one file that unpacks itself: see build.py.
import os
import sys

top = os.path.dirname(SPECPATH)
found = Analysis(
    [os.path.join(SPECPATH, "start.py")],
    pathex=[os.path.join(top, "src")],
    excludes=["tkinter", "unittest", "pydoc", "doctest", "ssl", "_ssl"],
)
code = PYZ(found.pure)


def program(name, console):
    about = os.path.join(workpath, "about.txt") if sys.platform == "win32" else None
    return EXE(
        code, found.scripts, [], exclude_binaries=True, name=name, console=console, version=about, upx=False,
        disable_windowed_traceback=not console,
    )


programs = [program("worktree-trash", True)]
if sys.platform == "win32":
    programs.append(program("worktree-trashw", False))  # without a window, for the daily run
COLLECT(*programs, found.binaries, found.datas, name="worktree-trash", upx=False)
