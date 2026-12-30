"""Paths, git and the notes kept in .git/worktree-trash. Everything else is built on this file."""

import contextlib
import functools
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

WINDOWS = os.name == "nt"
LONG = "\\\\?\\"  # Windows needs this in front of paths over 260 characters
WORKERS = max(2, min(16, (os.cpu_count() or 4) - 2))
LOCK = threading.Lock()
_count = itertools.count()


class Problem(RuntimeError):
    """Something the user should read. Shown without a traceback."""


# ---------- paths


def long(path):
    folder, name = os.path.split(path)
    if WINDOWS and name.split(".")[0].rstrip().upper() in ("NUL", "CON", "PRN", "AUX"):
        path = os.path.join(os.path.abspath(folder), name)  # abspath would make a file called "nul" the device NUL
    else:
        path = os.path.abspath(path)
    return LONG + path if WINDOWS and not path.startswith("\\\\") else path


def plain(path):
    return path[len(LONG) :] if path.startswith(LONG) else path


def key(path):
    """One spelling for one path, so paths can be compared."""
    return os.path.normcase(os.path.normpath(path))


def inside(path, top):
    return (key(path) + os.sep).startswith(key(top) + os.sep)


def upward(path):
    """A path and everything above it. Quicker than comparing every link with every worktree."""
    while True:
        yield path
        up = os.path.dirname(path)
        if up == path:
            return
        path = up


def is_link(path):
    return os.path.islink(path) or os.path.isjunction(path)


def below(top, name, who="the list"):
    """The full path of a name such as "a/b.txt" in the folder top.

    The name may come from a file that was in other hands: it must stay inside top, and out of git's own folder there,
    because a hook or a setting put into it would start a program.
    """
    parts = name.split("/")
    for part in parts:
        if part in ("", ".", "..") or "\0" in part or (WINDOWS and (set(part) & {"\\", ":"} or not part.rstrip(". "))):
            raise Problem(f"{who} names a file outside its folder: {name}")
    first = re.sub("[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]", "", parts[0])  # some Mac disks do not see these
    if re.fullmatch(r"\.git|git~\d+", first.rstrip(". ").lower()):
        raise Problem(f"{who} names a file of git itself: {name}")
    return os.path.normpath(os.path.join(top, *parts))


def behind_link(top, name):
    """True when a folder on the way from top to the name is a link: what is behind it belongs to somebody else."""
    parts = name.split("/")
    return any(is_link(long(os.path.join(top, *parts[:i]))) for i in range(1, len(parts)))


# ---------- git


@functools.cache
def program(name):
    """Full path of a program from PATH. Never from the current folder: that may be somebody else's repo."""
    if not WINDOWS:
        return shutil.which(name)
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        found = os.path.join(folder.strip('"'), name + ".exe")
        if os.path.isabs(folder.strip('"')) and os.path.isfile(found):
            return found
    return None


def own_command(window=True):
    """What starts worktree-trash again: the rest of the words go behind it. window=False: for the Windows timer, see auto.run."""
    folder = os.path.dirname(sys.executable)
    if getattr(sys, "frozen", False):  # the ready-made program (packaging/): there is no Python to call
        if WINDOWS:
            return [os.path.join(folder, "worktree-trash.exe" if window else "worktree-trashw.exe")]
        # install.sh puts each version into a folder of its own; "current" stays right after an update
        steady = os.path.join(os.path.dirname(os.path.dirname(folder)), "current", os.path.basename(sys.executable))
        return [steady if os.path.isfile(steady) else sys.executable]
    exe = sys.executable
    if not window:
        exe = os.path.join(folder, "pythonw.exe")
    elif os.path.basename(exe).lower() == "pythonw.exe":
        exe = os.path.join(folder, "python.exe")
    return [exe, "-P", "-m", "worktree_trash"]  # -P: never load code from the current folder


# The check may start hundreds of git processes: let everything else on the computer go first.
_calm = {"creationflags": subprocess.BELOW_NORMAL_PRIORITY_CLASS} if WINDOWS else {}


def run_git(cwd, *args, data=None, env=None):
    exe = program("git")
    if not exe:
        raise Problem("git was not found")
    command = [exe, "--no-optional-locks", "-c", "core.longpaths=true", *args]
    for wait in (0.1, 0.5, 2, 0):
        try:
            return subprocess.run(
                command,
                cwd=cwd,
                input=data,
                stdin=subprocess.DEVNULL if data is None else None,
                capture_output=True,
                env={**os.environ, "LC_ALL": "C", "LANGUAGE": "C", **(env or {})},
                **_calm,
            )
        except PermissionError:  # Windows sometimes refuses a start for a moment; nothing has run yet
            if not wait:
                raise
            time.sleep(wait)


def shown(text):
    """For the screen: a name of a file or branch can hold codes that move the cursor or hide a line."""
    return "".join(c if c.isprintable() or c == "\n" else "?" for c in str(text))


def is_commit(text):
    return isinstance(text, str) and bool(re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", text))


def is_shared(repo, file):
    """True when git keeps this file, so that it may have come from others."""
    file = os.path.abspath(file)
    name = os.path.relpath(file, repo).replace("\\", "/") if inside(file, repo) else ""
    return bool(name and git(repo, "ls-files", "--", ":(icase)" + name, ok=True))


def git(cwd, *args, ok=False, data=None, env=None):
    """What git prints. A failure is an error, or None with ok=True."""
    done = run_git(cwd, *args, data=data, env=env)
    if done.returncode:
        if ok:
            return None
        raise Problem(done.stderr.decode("utf-8", "replace").strip()[:300] or f"git {args[0]} failed")
    return done.stdout.decode("utf-8", "surrogateescape")


def all_worktrees(cwd):
    """Every worktree git knows, the main folder first."""
    out = []
    for block in git(cwd, "worktree", "list", "--porcelain", "-z").split("\0\0"):
        fields = dict(line.partition(" ")[::2] for line in block.split("\0") if line)
        if fields:
            out.append(fields)
    return out


def main_folder(cwd):
    if not os.path.isdir(cwd):
        raise Problem("no such folder: " + cwd)
    return os.path.normpath(all_worktrees(cwd)[0]["worktree"])


@functools.cache
def common(repo):
    """The .git folder all worktrees share."""
    return os.path.normpath(git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").strip())


# ---------- notes


def notes(repo, *names):
    return os.path.join(common(repo), "worktree-trash", *names)


def new_id():
    return f"{int(time.time() * 1000) % 36**5:x}{os.getpid() % 4096:x}{next(_count):x}"


def write_safely(path, text):
    """On disk when this returns, also after a power cut. All of it or nothing: a full disk leaves what was there."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path + ".new", "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(path + ".new", path)
    except OSError:
        with contextlib.suppress(OSError):
            os.unlink(path + ".new")
        raise


def add_log(repo, *records):
    os.makedirs(notes(repo), exist_ok=True)
    with LOCK, open(notes(repo, "log.jsonl"), "a", encoding="utf-8") as f:
        f.write("".join(json.dumps(r) + "\n" for r in records))
        f.flush()
        os.fsync(f.fileno())


def read_lines(path):
    """JSON lines. A last line that a power cut broke is left out."""
    if not os.path.exists(path):
        return []
    out = []
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            with contextlib.suppress(ValueError):
                out.append(json.loads(line))
    return out


def read_log(repo):
    return read_lines(notes(repo, "log.jsonl"))


@contextlib.contextmanager
def alone(repo):
    """One clean or restore at a time. The lock goes away by itself if the program dies."""
    os.makedirs(notes(repo), exist_ok=True)
    with open(notes(repo, "lock"), "a+") as f:
        try:
            if WINDOWS:
                import msvcrt

                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Problem("another worktree-trash is running in this repo") from None
        yield


def chat_folder(path):
    """Claude Code keeps the chats of a folder in ~/.claude/projects/<path, every odd character a dash>."""
    return re.sub(r"[^A-Za-z0-9]", "-", os.path.abspath(path))
