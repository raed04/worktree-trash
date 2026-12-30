"""Which folders belong to sessions that are open in the Claude desktop app, also when nobody typed there for weeks.

The app keeps one small file for each session. We only read them.
"""

import concurrent.futures as cf
import glob
import json
import os
import time

from worktree_trash.base import WINDOWS, Problem, key, upward

APPS = ("Claude", "Claude-Data", "Claude-3p")  # names the app gives its own folder
ONE = ("cwd", "worktreePath", "originCwd")  # what in such a file names a folder; also shellFolders and enteredWorktree
_read = {}  # what we know of a file, as long as it does not change: there can be thousands


def homes():
    if WINDOWS:
        return [os.environ[name] for name in ("APPDATA", "LOCALAPPDATA") if os.environ.get(name)]
    return [os.path.expanduser(p) for p in ("~/Library/Application Support", os.environ.get("XDG_CONFIG_HOME") or "~/.config")]


def folders(said):
    """Where the lists are. said: "auto", a folder, or "" for do not look."""
    if said != "auto":
        if said and not os.path.isdir(said):
            raise Problem(f"cannot read the sessions of the Claude app: no such folder: {said}")
        return [said] if said else []
    found = (os.path.join(home, app, "claude-code-sessions") for home in homes() for app in APPS)
    return [f for f in found if os.path.isdir(f)]


def _load(file):
    for wait in (0.1, 0.5, 0):  # the app may be writing it just now
        try:
            with open(file, encoding="utf-8") as f:
                said = json.load(f)
            if isinstance(said, dict):
                return said
        except FileNotFoundError:
            return None
        except (OSError, ValueError):
            pass
        time.sleep(wait)
    raise Problem(f"cannot read the sessions of the Claude app: {file}")


def _named(said):
    """The folders one session names."""
    entered, shell = said.get("enteredWorktree"), said.get("shellFolders")
    found = [said.get(name) for name in ONE]
    found += [entered.get("path")] if isinstance(entered, dict) else []
    found += shell if isinstance(shell, list) else []
    return {f for f in found if isinstance(f, str) and f}


def _spellings(path):
    """Also where links lead. Not for another computer: Windows would sign in to it."""
    return {key(path)} if path.startswith(("\\\\", "//")) else {key(path), key(os.path.realpath(path))}


def _look(file):
    """(is it open, does it look as we know it, its folders)"""
    try:
        now = os.stat(file)
    except FileNotFoundError:
        return False, True, set()
    stamp = now.st_mtime_ns, now.st_size
    if _read.get(file, (None,))[0] != stamp:
        said = _load(file)
        if said is None or said.get("isArchived") is True:
            _read[file] = stamp, (False, True, set())
        else:
            paths = {s for f in _named(said) for s in _spellings(f)}
            _read[file] = stamp, (True, any(name in said for name in ONE), paths)
    return _read[file][1]


def open_folders(said):
    """Folders of open sessions, and all folders above those. A Problem when we cannot be sure."""
    files = []
    for folder in folders(said):
        files += glob.glob(os.path.join(glob.escape(folder), "**", "local_*.json"), recursive=True)
    with cf.ThreadPoolExecutor(4) as pool:  # most of the time goes into waiting for the disk
        seen = [known for known in pool.map(_look, files) if known[0]]
    if seen and not any(clear for _, clear, _ in seen):
        raise Problem("cannot read the sessions of the Claude app: it writes them in a way this version does not know")
    return {up for _, _, paths in seen for path in paths for up in upward(path)}
