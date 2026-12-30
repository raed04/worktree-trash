"""Look at worktrees and decide what may go. Nothing in this file changes anything."""

import concurrent.futures as cf
import errno
import filecmp
import fnmatch
import functools
import os
import re
import subprocess
import threading
import time

from worktree_trash import partial, sessions
from worktree_trash.base import (
    LOCK,
    WINDOWS,
    WORKERS,
    Problem,
    chat_folder,
    common,
    git,
    inside,
    is_link,
    key,
    long,
    plain,
    program,
    upward,
)

if WINDOWS:
    from worktree_trash import windows

# Made again by a tool. The first group is never saved; the second is, because people keep reports there.
PACKAGES = {"node_modules", ".next", ".stryker-tmp", ".turbo", "__pycache__", ".pytest_cache", ".venv", "venv"}
REBUILT = PACKAGES | {"dist", "build", "coverage"}
PRIVATE = (".env", ".env.local", ".env.*.local", ".env.production")
OPEN = "a session in the Claude app is open"
BUSY = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_LOG", "rebase-merge", "rebase-apply", "sequencer")
CONFLICT = {"DD", "AU", "UD", "UA", "DU", "AA", "UU"}
BRIEF = {errno.EMFILE, errno.ENFILE, errno.EAGAIN, errno.EINTR, errno.ENOMEM}
BRIEF_WINDOWS = {8, 14, 1450, 1453, 1455}  # not enough memory, system resources, quota or paging file
# fsmonitor off: it would start a program for every worktree we look at, and we would have to believe what it says.
LIST = ("--porcelain", "-z", "--no-renames", "--untracked-files=all", "--ignored=matching")
STATUS = ("-c", "core.fsmonitor=false", "status", *LIST)


def _entries(folder):
    """Read a folder; when the computer is short of something for a moment, wait and ask again."""
    for wait in (0.1, 0.5, 2, 5, 0):
        try:
            return list(os.scandir(folder))
        except OSError as e:
            if not wait or (e.errno not in BRIEF and getattr(e, "winerror", 0) not in BRIEF_WINDOWS):
                raise
            time.sleep(wait)


def walk(top, others=(), stop=None):
    """Links and package folders in a worktree, without going into packages, links or other worktrees."""
    links, packs, stack = [], [], [long(top)]
    while stack and not (stop and stop.is_set()):
        folder = stack.pop()
        try:
            entries = _entries(folder)
        except FileNotFoundError:
            continue  # deleted while we looked
        except OSError as e:  # a link in there may point at something we would delete, so do not guess
            raise Problem(f"cannot read {plain(folder)}: {e.strerror}") from None
        for e in entries:
            if e.is_symlink() or e.is_junction():
                links.append(plain(e.path))
            elif not e.is_dir(follow_symlinks=False) or e.name == ".git" or key(plain(e.path)) in others:
                continue
            elif e.name in PACKAGES:
                packs.append(plain(e.path))
            else:
                stack.append(e.path)
    return links, packs


# ---------- who is using it


def recent(path, days):
    return time.time() - os.path.getmtime(path) < days * 86400


def used_recently(path, gitdir, days):
    """The top folder or git's own files changed lately."""
    marks = [path, *(os.path.join(gitdir, f) for f in ("HEAD", "index", os.path.join("logs", "HEAD")))]
    return any(os.path.exists(m) and recent(m, days) for m in marks)


def chat_recent(chats, path, days):
    folder = os.path.join(chats, chat_folder(path))
    return os.path.isdir(folder) and any(recent(e.path, days) for e in os.scandir(folder))


_seen = [0.0, set()]


def _linux_folders():
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/stat", "rb") as f:
                name, _, rest = f.read().partition(b"(")[2].rpartition(b")")
            if name != b"git" or int(rest.split()[1]) != os.getpid():  # our own git processes do not count
                yield os.readlink(f"/proc/{pid}/cwd")
        except (OSError, ValueError, IndexError):
            continue  # ended just now, or belongs to somebody else


def _lsof_folders():
    ours = name = False
    said = subprocess.run([program("lsof"), "-w", "-a", "-d", "cwd", "-F", "Rcn"], capture_output=True).stdout
    for line in said.decode("utf-8", "surrogateescape").splitlines():
        if line[:1] == "R":
            ours = line[1:] == str(os.getpid())
        elif line[:1] == "c":
            name = line[1:]
        elif line[:1] == "n" and not (ours and name == "git"):
            yield line[1:]


def program_folders(fresh=False):
    """Folders that running programs are in, and all folders above those."""
    with LOCK:
        if fresh or not _seen[0] or time.monotonic() - _seen[0] > 2:
            if WINDOWS:
                found = windows.folders()
            elif os.path.isdir("/proc/self"):
                found = _linux_folders()
            elif program("lsof"):
                found = _lsof_folders()
            else:
                raise Problem("lsof is needed to see which folders are in use")
            _seen[1] = {up for folder in {key(f) for f in found} for up in upward(folder)}
            _seen[0] = time.monotonic()
        return _seen[1]


def in_use(path):
    """A program works in this folder or in one below it.

    Not seen on Windows: a file that is held open, and a program of another user in a folder further down. Then the
    move itself is refused, later, when the worktree would really go.
    """
    if WINDOWS and windows.held(path):
        return True
    top = key(os.path.realpath(path))
    # On Windows the list may hold a git of our own that has just ended, so ask again.
    return top in program_folders() and (not WINDOWS or top in program_folders(fresh=True))


class Sessions:
    """Asks the list of the Claude desktop app once, and only when somebody wants to know."""

    def __init__(self, said):
        self.said, self.known, self.lock = said, None, threading.Lock()

    def has(self, path):
        with self.lock:
            if self.known is None:
                try:
                    self.known = sessions.open_folders(self.said)
                except Problem as e:
                    self.known = e
        if isinstance(self.known, Problem):
            raise Problem(str(self.known))
        return key(path) in self.known or key(os.path.realpath(path)) in self.known


# ---------- what is in it


def _fail(error):
    raise error


def own_in_package(folder):
    """Something a person put in a package folder, or "". Package folders are never saved. Only quick looks."""
    if is_link(folder):
        return ""
    if not os.path.isdir(folder):
        return "."  # a file with the name of a package folder
    for name in (".env", ".env.local", ".env.production"):
        if os.path.isfile(os.path.join(folder, name)):
            return name
    source = os.path.join(folder, "src")  # where `pip install -e git+https://...` puts code people work on
    return "src" if os.path.basename(folder) in (".venv", "venv") and os.path.isdir(source) and os.listdir(source) else ""


def own_in_packages(path, lines):
    """The same for all package folders that `git status` lists as ignored."""
    seen = set()
    for line in filter(None, lines):
        parts = line[3:].rstrip("/").split("/")
        at = next((i for i, part in enumerate(parts) if part in PACKAGES), None)
        if line[:2] != "!!" or at is None or (pack := "/".join(parts[: at + 1])) in seen:
            continue
        seen.add(pack)
        if found := own_in_package(long(os.path.join(path, pack))):
            return "ignored file only here: " + (pack if found == "." else f"{pack}/{found}")
    return ""


def replaceable(repo, path, name, generated):
    """An ignored file may go if the project makes it again, or the main folder has the same file, byte for byte."""
    top = os.path.join(path, name)
    files = [top]
    if os.path.isdir(long(top)):
        files = [os.path.join(d, f) for d, _, fs in os.walk(long(top), onerror=_fail) for f in fs]
    for f in files:
        rel = os.path.relpath(long(f), long(path)).replace("\\", "/")
        secret = any(fnmatch.fnmatch(part, p) for part in rel.split("/") for p in PRIVATE)
        if not secret and any(fnmatch.fnmatch(rel, g) or fnmatch.fnmatch(rel, g + "/*") for g in generated):
            continue
        twin = long(os.path.join(repo, rel))
        if not os.path.isfile(twin) or not filecmp.cmp(long(f), twin, shallow=False):
            return False
    return True


def blocking(repo, path, lines, generated):
    """The first thing `git status` lists that exists only here, or ""."""
    if why := own_in_packages(path, lines):
        return why
    for line in filter(None, lines):
        kind, name = line[:2], line[3:].rstrip("/")
        parts = name.split("/")
        if kind == "!!" and set(parts) & REBUILT:
            continue
        if kind == "??" and parts[-1] in REBUILT and is_link(os.path.join(path, name)):
            continue  # the pattern "node_modules/" does not match a link
        if kind == "!!" and replaceable(repo, path, name, generated):
            continue
        return ("ignored file only here: " if kind == "!!" else "uncommitted: ") + name
    return ""


def git_folders(path):
    """(this worktree's own git folder, the shared one), read from the files git keeps, without starting git."""
    with open(long(os.path.join(path, ".git")), encoding="utf-8", errors="surrogateescape") as f:
        said = f.read().strip()
    if not said.startswith("gitdir: "):
        raise ValueError
    own = os.path.normpath(os.path.join(path, said[8:]))
    with open(os.path.join(own, "commondir"), encoding="utf-8", errors="surrogateescape") as f:
        return own, os.path.normpath(os.path.join(own, f.read().strip()))


def hidden_edits(path, only_existing):
    """git status is silent about these files, so an edit in them would be lost without a word."""
    hid_by_git = functools.cache(lambda: partial.shown(functools.partial(git, path)) is not None)  # asked only when needed
    for line in git(path, "ls-files", "-v", "-s", "-z").split("\0"):
        name = line.partition("\t")[2]
        if line[2:9] == "160000 " and os.path.lexists(os.path.join(path, name, ".git")):
            return "has submodules"  # a repo of its own inside, whose commits may be nowhere else
        if line and (line[0].islower() or line[0] == "S"):
            there = os.path.exists(os.path.join(path, name))
            if there or not (only_existing or (line[0] == "S" and hid_by_git())):
                return "git told to ignore edits: " + name
    return ""


def left_behind(repo, path, own, finished):
    """A commit made on no branch and then left. Only this worktree's own log knows it, and that log goes with it."""
    file = long(os.path.join(own, "logs", "HEAD"))
    if not os.path.exists(file):
        return ""
    with open(file, encoding="utf-8", errors="surrogateescape") as f:
        left = re.findall(r"\tcheckout: moving from ([0-9a-f]{40,64}) to ", f.read())
    for commit in set(left) - finished.commits:
        if git(repo, "cat-file", "-e", commit, ok=True) is None:
            continue  # gone already
        if git(path, "merge-base", "--is-ancestor", commit, "HEAD", ok=True) is not None:
            continue
        if not git(repo, "for-each-ref", "--count=1", "--contains", commit):
            return "commits on no branch: " + commit[:12]
    return ""


class Checker:
    """Decides about one worktree at a time: "remove", "park" or "keep", and why."""

    def __init__(self, repo, finished, config, park, worktrees):
        self.repo, self.finished, self.config, self.park = repo, finished, config, park
        self.paths = {key(w["worktree"]) for w in worktrees}
        self.sessions = Sessions(config.sessions)
        self.hosts = {up for p in self.paths for up in upward(os.path.dirname(p))}

    def look(self, tree):
        path = tree["worktree"]
        if "locked" in tree:
            return "keep", "locked"
        if not os.path.isdir(path):
            return "keep", "folder missing"
        try:
            own, shared = git_folders(path)
            foreign = not os.path.samefile(shared, common(self.repo))
        except (OSError, ValueError):
            foreign = True
        if foreign:
            return "keep", "belongs to another copy of the repo"
        for f in BUSY:
            if os.path.exists(os.path.join(own, f)):
                return "keep", "unfinished git operation: " + f
        if os.path.isdir(os.path.join(own, "modules")):
            return "keep", "has submodules"
        if any(files for _, _, files in os.walk(os.path.join(own, "refs"))):
            return "keep", "has refs of its own"
        if key(path) in self.hosts:
            return "keep", "another worktree is inside it"
        if in_use(path):
            return "keep", "a program is using it"
        if self.sessions.has(path):
            return "keep", OPEN
        why = self.unfinished(tree, path, own)
        if not why:
            why = left_behind(self.repo, path, own, self.finished)
            return ("keep", why) if why else ("remove", "")
        if self.park is None:
            return "keep", why
        why = self.not_parkable(path, own)
        return ("keep", why) if why else ("park", "")

    def unfinished(self, tree, path, own):
        """Why it is not finished, the quick questions first."""
        days = self.config.quiet_days
        if tree["HEAD"] in self.finished.open_commits:
            return "open PR"
        if why := self.finished.why_not(tree["HEAD"]):
            return why
        if used_recently(path, own, days):
            return f"used in the last {days} days"
        if chat_recent(self.config.chats, path, days):
            return f"chat used in the last {days} days"
        if why := hidden_edits(path, only_existing=True):
            return why
        return blocking(self.repo, path, git(path, *STATUS).split("\0"), self.config.generated)

    def not_parkable(self, path, own):
        """Unfinished work may be saved and put away only if all of it can be given back and nobody uses it."""
        if used_recently(path, own, self.park) or chat_recent(self.config.chats, path, self.park):
            return f"used in the last {self.park} days"
        if why := hidden_edits(path, only_existing=False) or left_behind(self.repo, path, own, self.finished):
            return why
        lines = git(path, *STATUS).split("\0")
        for line in lines:
            if line[:2] in CONFLICT:  # git cannot write down staged files that have one
                return "unsolved merge conflict: " + line[3:]
        if big := partial.big_file_only_here(self.repo, path):
            return "big file (Git LFS) only here: " + big
        return own_in_packages(path, lines)


def _borrowed(pack):
    """Links right inside node_modules: `npm link` and workspaces put them there, one step below for names like @me/x."""
    out, stack = [], [(long(pack), True)]
    while stack:
        folder, first = stack.pop()
        try:
            entries = _entries(folder)
        except FileNotFoundError:
            continue
        except OSError as e:
            raise Problem(f"cannot read {plain(folder)}: {e.strerror}") from None
        for e in entries:
            if e.is_symlink() or e.is_junction():
                target = plain(os.path.join(folder, os.readlink(e.path)))
                if not inside(target, os.path.dirname(pack)):
                    out.append(plain(e.path))
            elif first and e.name.startswith("@") and e.is_dir():
                stack.append((e.path, False))
    return out


def walk_all(top, trees, progress=None, stop=None):
    """{path: (links, packages)} of the main folder and all worktrees, and {path: why} for those that cannot be read.

    This takes the longest: it reads every folder.

    stop: an event that ends it early; what it returns then is not complete.
    """
    paths = {key(t["worktree"]) for t in trees}
    folders = ([] if "bare" in top else [top["worktree"]]) + [t["worktree"] for t in trees]

    shut = {}

    def one(path):
        try:
            links, packs = walk(path, paths - {key(path)}, stop) if os.path.isdir(path) else ([], [])
            for pack in packs:
                if os.path.basename(pack) == "node_modules" and not (stop and stop.is_set()):
                    links = links + _borrowed(pack)
        except (Problem, OSError) as e:
            shut[key(path)] = str(e) if isinstance(e, Problem) else f"cannot read {path}: {e.strerror or e}"
            return [], []
        return links, packs

    with cf.ThreadPoolExecutor(WORKERS) as pool:
        jobs = {key(p): pool.submit(one, p) for p in folders}
        if progress:
            for n, _ in enumerate(cf.as_completed(jobs.values()), 1):
                progress(n, len(jobs))
        return {k: f.result() for k, f in jobs.items()}, shut


def look_at_all(checker, trees, progress=None, only=None):
    """{path: (action, why)} for all worktrees. only: look closely at these alone; the others stay."""

    def look(tree):
        if only is not None and key(tree["worktree"]) not in only:
            return "keep", "not chosen"
        try:
            return checker.look(tree)
        except Exception as e:
            return "keep", f"problem: {e or type(e).__name__}"

    with cf.ThreadPoolExecutor(WORKERS) as lookers:
        looks = {key(t["worktree"]): lookers.submit(look, t) for t in trees}
        if progress:
            for n, _ in enumerate(cf.as_completed(looks.values()), 1):
                progress(n, len(looks))
        return {k: f.result() for k, f in looks.items()}
