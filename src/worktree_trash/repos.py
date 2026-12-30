"""Find the repos below a folder."""

import os

from worktree_trash.base import Problem, long, plain
from worktree_trash.check import REBUILT


def find_repos(top, depth=4, seen=None):
    """Main folders of repos, not their worktrees. Does not look inside a repo or a package folder.

    seen: is told now and then how many folders were read and how many repos found.
    """
    if not os.path.isdir(top):
        raise Problem("no such folder: " + top)
    out, stack, n = [], [(long(top), 0)], 0
    while stack:
        folder, level = stack.pop()
        n += 1
        if seen:
            seen(n, len(out))
        if os.path.isdir(os.path.join(folder, ".git")):
            out.append(plain(folder))
            continue
        if os.path.exists(os.path.join(folder, ".git")) or level >= depth:
            continue  # a worktree or submodule: its repo is found by itself
        try:
            entries = list(os.scandir(folder))
        except OSError:
            continue
        for e in entries:
            if e.is_dir(follow_symlinks=False) and not e.is_junction() and e.name not in REBUILT:
                stack.append((e.path, level + 1))
    return sorted(out, key=str.lower)
