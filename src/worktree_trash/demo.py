"""`worktree-trash demo`: a small made-up project to try everything on. It is deleted afterwards."""

import contextlib
import os
import tempfile
import time

from worktree_trash.base import git
from worktree_trash.remove import wipe

FINISHED = {"old-homepage": 60, "login-page": 41, "fix-typo": 35, "dark-mode": 12}  # name: days ago
UNFINISHED = {
    "unsaved-notes": (20, "notes.md", "an idea I never committed"),
    "private-key": (18, ".env.local", "KEY=only-here"),
    "half-done-checkout": (9, "app.txt", "half of a new checkout"),
}


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def make(top):
    repo = os.path.join(top, "demo-project")
    os.makedirs(repo)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.name", "demo")
    git(repo, "config", "user.email", "demo@localhost")
    _write(f"{repo}/app.txt", "hello\n")
    _write(f"{repo}/.gitignore", "node_modules/\n.env*\n.claude/worktrees/\n")
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "first version")
    for name, days in [*FINISHED.items(), *((n, d) for n, (d, *_) in UNFINISHED.items())]:
        path = os.path.join(repo, ".claude", "worktrees", name)
        then = time.time() - days * 86400
        git(repo, "worktree", "add", "-q", "-b", name, path, "main", env={"GIT_COMMITTER_DATE": f"{then:.0f} +0000"})
        for i in range(8):
            _write(f"{path}/node_modules/package-{i}/index.js", "x" * 500_000)
        if name in UNFINISHED:
            _write(f"{path}/{UNFINISHED[name][1]}", UNFINISHED[name][2])
        own = os.path.join(repo, ".git", "worktrees", name)
        for f in (path, *(os.path.join(own, x) for x in ("HEAD", "index", os.path.join("logs", "HEAD")))):
            os.utime(f, (then, then))
    return repo


@contextlib.contextmanager
def project():
    """Inside the project while it lasts."""
    here, top = os.getcwd(), os.path.realpath(tempfile.mkdtemp(prefix="worktree-trash-demo-"))
    own = os.environ.get("WORKTREE_TRASH_SESSIONS")
    os.environ["WORKTREE_TRASH_SESSIONS"] = ""  # no session can be open in here, and thousands take long to read
    try:
        os.chdir(make(top))
        yield os.getcwd()
    finally:
        os.environ.pop("WORKTREE_TRASH_SESSIONS")
        if own is not None:
            os.environ["WORKTREE_TRASH_SESSIONS"] = own
        os.chdir(here)
        for _ in range(20):  # worktree-trash may still free space in there in the background
            with contextlib.suppress(OSError):
                wipe(top)
            if not os.path.exists(top):
                break
            time.sleep(0.25)
