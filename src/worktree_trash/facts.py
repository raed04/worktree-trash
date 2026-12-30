"""What people want to know about a folder: a name that fits only this one, when it was last used, how big it is."""

import collections
import contextlib
import os
import time

from worktree_trash import branches, check
from worktree_trash.base import chat_folder, common, git, long

WORK = 0.02  # seconds of reading before a rest


def short_names(paths):
    """{path: its end, as long as it takes to fit no other}. Two folders called twin become x/twin and y/twin."""
    parts = {p: os.path.normpath(p).split(os.sep) for p in paths}
    out, left, n = {}, list(parts), 1
    while left:
        ends = {p: tuple(map(os.path.normcase, parts[p][-n:])) for p in left}
        count = collections.Counter(ends.values())
        for p in left:
            if count[ends[p]] == 1 or n >= len(parts[p]):
                out[p] = "/".join(parts[p][-n:])
        left, n = [p for p in left if p not in out], n + 1
    return {p: out[p] for p in parts}


def last_used(path, chats=""):
    """When git, the top folder or its Claude Code chat last changed, or None."""
    try:
        own, _ = check.git_folders(path)
        marks = [path, *(os.path.join(own, f) for f in ("HEAD", "index", os.path.join("logs", "HEAD")))]
        times = [os.path.getmtime(m) for m in marks if os.path.exists(m)]
    except (OSError, ValueError):
        return None
    if chats:
        with contextlib.suppress(OSError):
            times += [e.stat().st_mtime for e in os.scandir(os.path.join(chats, chat_folder(path)))]
    return max(times)


def branch_times(repo):
    """{branch: when it last changed}"""
    said = git(repo, "for-each-ref", "--format=%(refname:lstrip=2)%09%(committerdate:unix)", "refs/heads")
    rows = (line.split("\t") for line in said.splitlines())
    return {name: branches.last_change(common(repo), name, date) for name, date in rows}


def folder_size(top, ended=lambda: False, hold=None, rest_from=0.0):
    """Bytes in a folder, links not followed; None when ended() said stop.

    It rests as long as it works, so others can use the disk too. rest_from: the time (monotonic) when that begins.
    hold: a lock to keep while a folder is open, because Windows cannot move a folder somebody reads.
    """
    total, stack, worked = 0, [long(top)], 0.0
    while stack:
        if ended():
            return None
        start = time.monotonic()
        with hold or contextlib.nullcontext(), contextlib.suppress(OSError):  # gone, or not ours to read
            with os.scandir(stack.pop()) as entries:
                for e in entries:
                    if e.is_symlink() or e.is_junction():
                        continue
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                    else:
                        total += e.stat(follow_symlinks=False).st_size
        now = time.monotonic()
        worked += now - start
        if worked >= WORK:
            if now >= rest_from:
                time.sleep(min(0.5, worked))
            worked = 0.0
    return total


def measure(paths, end, progress=None):
    """{path: size, or None for those there was no time for}. end: when to stop (monotonic)."""
    out, rest_from = {}, time.monotonic() + 0.5  # a small project needs no rests
    for n, path in enumerate(paths):
        if progress:
            progress(n, len(paths))
        late = time.monotonic() >= end
        out[path] = None if late else folder_size(path, lambda: time.monotonic() >= end, rest_from=rest_from)
    return out
