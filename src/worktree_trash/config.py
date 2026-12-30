"""Settings of one repo: worktree-trash.toml in its main folder, or the file given with --config."""

import dataclasses
import os
import tomllib

from worktree_trash.base import WINDOWS, Problem, is_shared

QUIET_DAYS = 3


@dataclasses.dataclass
class Config:
    main: list = dataclasses.field(default_factory=list)  # branches where finished work ends up; empty = find it
    generated: list = dataclasses.field(default_factory=list)  # ignored files the project makes again
    keep_branches: list = dataclasses.field(default_factory=list)  # branch names that never go
    quiet_days: int = QUIET_DAYS  # what changed in the last days stays
    keep_packages: bool = False  # leave packages and caches in worktrees that stay alone
    chats: str = os.path.join("~", ".claude", "projects")  # where Claude Code keeps its chats
    sessions: str = "auto"  # where the Claude desktop app keeps its list of sessions; "" = do not look
    backup: str = ""  # a folder on another disk; the daily run copies there before it cleans


def read_config(repo, file=None):
    path = file or os.path.join(repo, "worktree-trash.toml")
    if not file and not os.path.isfile(path):
        values = {}
    else:
        try:
            with open(path, "rb") as f:
                values = tomllib.load(f)
        except (OSError, tomllib.TOMLDecodeError) as e:
            raise Problem(f"cannot read {path}: {e}") from None
    known = {f.name: f for f in dataclasses.fields(Config)}
    for name, value in values.items():
        if name not in known:
            raise Problem(f"{path}: unknown setting {name}; known are {', '.join(known)}")
        want = {"quiet_days": int, "keep_packages": bool, "chats": str, "sessions": str, "backup": str}.get(name, list)
        fine = type(value) is want and (want is not list or all(isinstance(x, str) for x in value))
        if not fine or (want is int and value < 0):
            raise Problem(f"{path}: {name} has a wrong value")
    config = Config(**values)
    config.backup = os.path.expanduser(config.backup)
    config.chats = os.path.expanduser(os.environ.get("WORKTREE_TRASH_CHATS", config.chats))
    config.sessions = os.path.expanduser(os.environ.get("WORKTREE_TRASH_SESSIONS", config.sessions))
    # Windows signs in to a computer as soon as a path names it. The writer of a shared file must not get that.
    for name in ("chats", "sessions"):
        folder = getattr(config, name)
        elsewhere = WINDOWS and folder.replace("/", "\\").startswith("\\\\")
        if elsewhere and name in values and f"WORKTREE_TRASH_{name.upper()}" not in os.environ and is_shared(repo, path):
            raise Problem(f"{path} is shared through git and names a folder on another computer for {name}: {folder}")
    return config
