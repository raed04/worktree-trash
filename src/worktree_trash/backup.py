"""Copy to another disk what would be lost if this disk died, and make a repo from such a copy again.

One copy is a folder with
  commits/*.bundle  git bundles: every local commit that the remote's main branch does not have
  files/            unsaved and private files and .git/worktree-trash/saved, each once, under a name made from its contents
  index.json        which commit belongs to which branch or worktree, and which file goes where

A run adds what is new, checks what it wrote, then puts a new index.json in place in one step, and only after that deletes
what the new one no longer needs. So a run that is cut off leaves the last good copy as it was. Nothing is written into
the repo or its worktrees: git's extra objects go to a temporary repo that only borrows from the real one.
"""

import concurrent.futures as cf
import contextlib
import dataclasses
import errno
import fnmatch
import functools
import glob
import hashlib
import itertools
import json
import os
import platform
import re
import shutil
import sys
import tempfile
import threading
import time

from worktree_trash import check, keep
from worktree_trash.base import (
    WINDOWS,
    Problem,
    all_worktrees,
    behind_link,
    below,
    common,
    git,
    inside,
    is_commit,
    is_link,
    is_shared,
    key,
    long,
    main_folder,
    notes,
    plain,
    read_lines,
    run_git,
    shown,
)
from worktree_trash.config import read_config
from worktree_trash.pulls import main_branches
from worktree_trash.remove import ME, drop_link, insist, wipe
from worktree_trash.restore import check_record, make_link

SPARE = 5 * 1024**3  # stop before the other disk has less than this
MANY = 30  # after so many bundles, one new one for all
SMALL = 8 * 1024**2
FIXED = {**ME, "GIT_AUTHOR_DATE": "1700000000 +0000", "GIT_COMMITTER_DATE": "1700000000 +0000"}  # same files, same commit
OUTSIDE = ".worktrees"  # where a restored repo has the worktrees that were not inside the old one
SETTINGS = r"^(remote\..*\.(url|pushurl|fetch)|branch\..*\.(remote|merge|rebase|description))$"  # none can start a program
NOT_COPIED = "NOT COPIED, so its worktree stays:"
PLAIN = "Private files such as .env are in the copy as plain files."


@dataclasses.dataclass
class Report:
    repo: str
    copy: str
    dry_run: bool = False
    commits: int = 0  # new in this run ...
    files: int = 0
    bytes: int = 0
    total_bytes: int = 0  # ... and all that the copy holds
    worktrees: int = 0
    warnings: list = dataclasses.field(default_factory=list)
    problems: list = dataclasses.field(default_factory=list)  # what could not be read ...
    not_copied: list = dataclasses.field(default_factory=list)  # ... the worktrees it belongs to ...
    others: list = dataclasses.field(default_factory=list)  # ... and those of the problems that belong to none
    seconds: float = 0.0

    def problem(self, text, tree=""):
        """tree: the worktree that is not completely in the copy because of it."""
        self.problems.append(text)
        if tree:
            self.not_copied += [] if tree in self.not_copied else [tree]
        else:
            self.others.append(text)


def show_size(n):
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit not in ("bytes", "KB") else f"{n:.0f} {unit}"
        n /= 1024


# ---------- the other disk


def _disk(path):
    """Something that is the same for two folders on one real disk, or None."""
    with contextlib.suppress(OSError):
        if WINDOWS:
            from worktree_trash import windows

            return windows.disk_number(path)
        n = os.stat(path).st_dev
        part = os.path.realpath(f"/sys/dev/block/{os.major(n)}:{os.minor(n)}")
        if os.path.exists(part):
            return os.path.dirname(part) if os.path.exists(os.path.join(part, "partition")) else part
    return None


def same_disk(a, b):
    return os.stat(a).st_dev == os.stat(b).st_dev or (_disk(a) is not None and _disk(a) == _disk(b))


def place_of(repo, folder):
    """The copy of this repo in FOLDER. The computer's name is in it: two of them may share one synced folder."""
    name = re.sub(r"[^A-Za-z0-9._-]", "-", os.path.basename(repo))[:40]
    text = f"{platform.node()}\n{key(repo)}".encode("utf-8", "surrogateescape")
    return os.path.join(folder, f"{name}-{hashlib.sha256(text).hexdigest()[:8]}")


def _check_folder(repo, trees, folder):
    if not os.path.isdir(folder):
        raise Problem(f"no such folder: {folder}. Make it first; if it is on another disk, is that disk connected?")
    real = os.path.realpath(folder)
    for top in {repo, common(repo), *(t["worktree"] for t in trees)}:
        if inside(real, os.path.realpath(top)):
            raise Problem(f"{folder} is inside {top}: a copy there would be lost together with it")


@contextlib.contextmanager
def _alone(top):
    with open(long(os.path.join(top, "lock")), "a+") as f:
        try:
            if WINDOWS:
                import msvcrt

                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            if e.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise Problem("another worktree-trash is writing this copy") from None
            # else: a network disk that has no locks
        yield


def _hash(path, also=None):
    """sha256 of a file. also: a second one to feed the same bytes to."""
    found = hashlib.sha256()
    with open(long(path), "rb") as f:
        while part := f.read(1024**2):
            found.update(part)
            if also:
                also(part)
    return found.hexdigest()


def _write(path, parts):
    """On the disk when this returns."""
    with open(long(path), "wb") as f:
        for part in parts:
            f.write(part)
        f.flush()
        os.fsync(f.fileno())


class Store:
    """The files of one copy. A file is kept once, however many worktrees have it."""

    def __init__(self, top, dry):
        self.top, self.dry, self.count = top, dry, itertools.count()
        self.have, self.hold, self.planned = {}, threading.Lock(), 0
        for shard in self._list("files"):
            for e in self._list(os.path.join("files", shard.name)) if shard.is_dir() else ():
                if re.match("[0-9a-f]{64}-", e.name):
                    self.have[e.name[:64]] = f"files/{shard.name}/{e.name}", e.stat().st_size

    def _list(self, name):
        folder = long(os.path.join(self.top, name))
        return list(os.scandir(folder)) if os.path.isdir(folder) else []

    def path(self, name):
        return os.path.join(self.top, *name.split("/"))

    @contextlib.contextmanager
    def room(self, size):
        """Several files are written at the same time, so count what the others are about to write."""
        where = self.top if os.path.isdir(self.top) else os.path.dirname(self.top)
        with self.hold:
            free = shutil.disk_usage(where).free - self.planned
            if free - size < SPARE:
                raise NoRoom(
                    f"stopped: {where} has {show_size(free)} free, {show_size(size)} more is needed, and "
                    f"{show_size(SPARE)} must stay free. The last good copy is as it was"
                )
            self.planned += size
        try:
            yield
        finally:
            with self.hold:
                self.planned -= size

    def holds(self, name, size):
        return self.have.get(os.path.basename(name)[:64]) == (name, size)

    def add(self, path):
        """Copy one file and read the copy back. Returns (its name here, its size, true if it was new)."""
        size = os.path.getsize(long(path))
        with self.room(size):
            temp = self.path(f"files/{os.getpid()}-{next(self.count)}.part")
            os.makedirs(long(os.path.dirname(temp)), exist_ok=True)
            digest, length = hashlib.sha256(), 0
            with open(long(path), "rb") as f:
                first = f.read(SMALL)
                digest.update(first)
                length = len(first)
                if length == SMALL:  # big: write while reading, so that it is read only once

                    def rest():
                        nonlocal length
                        yield first
                        while part := f.read(1024**2):
                            digest.update(part)
                            length += len(part)
                            yield part

                    _write(temp, rest())
            code = digest.hexdigest()
            with self.hold:
                there = self.have.get(code)
            if there and there[1] == length:
                if os.path.exists(long(temp)):
                    os.unlink(long(temp))
                return (*there, False)
            if length < SMALL:
                _write(temp, [first])
            if _hash(temp) != code:
                os.unlink(long(temp))
                raise Problem(f"the copy of {path} differs from the file: is the other disk all right?")
            tail = re.sub(r"[^A-Za-z0-9._-]", "_", os.path.basename(path))[-60:]
            name = f"files/{code[:2]}/{code}-{tail}"
            os.makedirs(long(os.path.dirname(self.path(name))), exist_ok=True)
            os.replace(long(temp), long(self.path(name)))
            with self.hold:
                self.have[code] = name, length
            return name, length, True

    def clean(self, used, bundles):
        """Delete what the new index does not name. Only files this program made."""
        old = [long(self.path(name)) for name, _ in self.have.values() if name not in used]
        for folder, ours in (("files", r"\d+-\d+\.part"), ("commits", r".+\.(bundle|part|lock)")):
            old += [e.path for e in self._list(folder) if re.fullmatch(ours, e.name) and f"{folder}/{e.name}" not in bundles]
        for path in old:
            with contextlib.suppress(OSError):  # held by a sync program, say: the copy is complete, the next run tries again
                insist(os.unlink, path)


class NoRoom(Problem):
    """Ends the whole run, where another problem costs one file."""


# ---------- what is only here


class Unsaved:
    """What one worktree has that its commit has not."""

    def __init__(self, path, others, generated):
        self.path, self.others, self.generated = path, others, generated
        self.files, self.links, self.deleted, self.hidden, self.said = {}, {}, [], {}, []
        self.folders = []  # empty ones: a clone inside is no repo any more without its empty refs folder
        self.staged = False
        self.seen = {}

    def look(self):
        for line in git(self.path, "ls-files", "-v", "-s", "-z").split("\0"):
            name = line.partition("\t")[2]
            if line[2:9] == "160000 " and os.path.lexists(self.full(name, ".git")):
                if os.path.isdir(self.full(name, ".git")):
                    self.add(name)  # a repo of its own that git knows one number of
                else:
                    self.said.append(f"{os.path.join(self.path, name)} is a submodule: its own commits are not in the copy")
            elif line and (line[0].islower() or line[0] == "S") and os.path.lexists(self.full(name)):
                self.hidden[name] = "skip-worktree" if line[0] in "Ss" else "assume-unchanged"
                self.add(name)
        lines = [x for x in git(self.path, *check.STATUS).split("\0") if x]
        for line in lines:
            kind, name = line[:2], line[3:].rstrip("/")
            self.staged = self.staged or kind[0] not in " ?!"
            if kind == "!!" and (packs := set(name.split("/")) & check.PACKAGES):
                parts = name.split("/")
                pack = "/".join(parts[: min(map(parts.index, packs)) + 1])
                own = "" if pack in self.seen else "." if is_link(self.full(pack)) else check.own_in_package(self.full(pack))
                if own:
                    self.add(pack if own == "." else f"{pack}/{own}")
                self.seen[pack] = True
            elif os.path.lexists(self.full(name)):
                self.add(name, kind == "!!")
            elif kind not in ("??", "!!"):
                self.deleted.append(name)
        return self

    def full(self, *names):
        return long(os.path.join(self.path, *names))

    def through_link(self, name):
        """git on Windows looks through a junction: what is behind it is not ours, the link is."""
        parts = name.split("/")
        for i in range(1, len(parts)):
            up = "/".join(parts[:i])
            if up not in self.links and is_link(self.full(up)):
                self.link(up)
            if up in self.links:
                return True
        return False

    def link(self, name):
        full = self.full(name)
        kind = "junction" if os.path.isjunction(full) else "folder" if os.path.isdir(full) else "file"
        self.links[name] = [plain(os.readlink(full)), kind]

    def add(self, name, ignored=False):
        if self.through_link(name):
            return
        stack = [name]
        while stack:
            name = stack.pop()
            full = self.full(name)
            try:
                if is_link(full):
                    self.link(name)
                elif os.path.isdir(full):
                    if key(os.path.join(self.path, name)) in self.others:
                        continue  # another worktree, which gets its own turn
                    inner = list(os.scandir(full))
                    stack += [f"{name}/{e.name}" for e in inner if not (e.name in check.PACKAGES and e.is_dir())]
                    self.folders += [] if inner else [name]
                elif not (ignored and self.made_again(name)):
                    s = os.stat(full)
                    if os.path.isfile(full):  # not a socket or pipe
                        self.files[name] = s.st_size, s.st_mtime_ns, s.st_mode & 0o7777
            except FileNotFoundError:
                continue  # deleted while we looked
            except OSError as e:
                self.said.append(f"cannot read {os.path.join(self.path, name)}: {e.strerror}")

    def made_again(self, name):
        if any(fnmatch.fnmatch(part, p) for part in name.split("/") for p in check.PRIVATE):
            return False
        return any(fnmatch.fnmatch(name, g) or fnmatch.fnmatch(name, g + "/*") for g in self.generated)


@contextlib.contextmanager
def _scratch(repo):
    """An empty repo that borrows all objects of the real one. What git has to write goes here."""
    top = tempfile.mkdtemp(prefix="worktree-trash-copy-")
    try:
        form = git(repo, "rev-parse", "--show-object-format").strip()
        git(top, "init", "-q", "--bare", "--template=", f"--object-format={form}", top)
        os.makedirs(os.path.join(top, "objects", "info"), exist_ok=True)
        objects = os.path.join(common(repo), "objects")
        with open(os.path.join(top, "objects", "info", "alternates"), "wb") as f:  # not as text: git reads \r as a letter
            f.write(os.fsencode(objects.replace("\\", "/") if WINDOWS else objects) + b"\n")
        if os.path.exists(shallow := os.path.join(common(repo), "shallow")):
            shutil.copy(shallow, os.path.join(top, "shallow"))
        yield top
    finally:
        wipe(top)


def _staged(scratch, own, head, n):
    """A commit with exactly what is staged, or None in the middle of a conflict."""
    mine = os.path.join(scratch, f"index-{n}")
    shutil.copyfile(long(os.path.join(own, "index")), mine)
    for part in glob.glob(glob.escape(own) + "/sharedindex.*"):
        shutil.copy(part, scratch)
    tree = git(scratch, "-c", "core.splitIndex=false", "write-tree", ok=True, env={"GIT_INDEX_FILE": mine})
    if not tree:
        return None
    return git(scratch, "commit-tree", "-p", head, "-m", "staged files", tree.strip(), env=FIXED).strip()


def _refs(repo, mains):
    """(refs whose commits may be nowhere else, {tag: commit} of the other tags, stash entries)"""
    form = "--format=%(refname)%09%(objectname)%09%(*objectname)"
    ours = git(repo, "for-each-ref", form, "refs/heads", "refs/worktree-trash", "refs/notes").splitlines()
    new = git(repo, "for-each-ref", form, *(f"--no-merged={m}" for m in mains), "refs/tags").splitlines()
    refs = {name: oid for name, oid, _ in (line.split("\t") for line in [*ours, *new])}
    tags = {}
    for line in git(repo, "for-each-ref", form, "refs/tags").splitlines():
        name, oid, commit = line.split("\t")
        if name not in refs:
            tags[name] = commit or oid
    stash = git(repo, "reflog", "show", "--format=%H%x09%gs", "refs/stash", "--", ok=True) or ""
    return refs, tags, [line.split("\t", 1) for line in stash.splitlines()]


def _exist(repo, commits):
    """{commit: kind} of those this repo has."""
    said = git(repo, "cat-file", "--batch-check", data="\n".join(commits).encode()) if commits else ""
    return {line.split()[0]: line.split()[1] for line in said.splitlines() if not line.endswith(" missing")}


def _lines(*parts):
    return "".join(p + "\n" for part in parts for p in part).encode()


# ---------- one run


def _entry(found, name, seen):
    size, mtime, mode = found
    return [name, size, mtime, mode, seen]


class Run:
    def __init__(self, repo, folder, config, dry=False, show=None):
        self.repo, self.config, self.dry, self.show = repo, config, dry, show or (lambda text: None)
        self.top_tree, *self.trees = all_worktrees(repo)
        self.paths = {key(t["worktree"]) for t in [self.top_tree, *self.trees]}
        _check_folder(repo, [self.top_tree, *self.trees], folder)
        self.copy = place_of(repo, folder)
        self.report = Report(repo, self.copy, dry)
        self.old = self.read_old()
        if same_disk(folder, common(repo)):
            self.report.warnings.append(
                f"{folder} is on the same disk as the repo. If that disk dies both are gone, "
                "unless the folder is synced elsewhere"
            )

    def read_old(self):
        if not os.path.exists(os.path.join(self.copy, "index.json")):
            return {"bundles": [], "worktrees": [], "notes": {}, "git": {}}
        return read_index(self.copy)

    def go(self):
        start = time.time()
        if self.dry:
            self.work()
        else:
            os.makedirs(self.copy, mode=0o700, exist_ok=True)
            if not keep.only_me(self.copy):
                self.report.warnings.append(f"this disk cannot keep others out: everybody who can open {self.copy} can read it")
            with _alone(self.copy):
                self.old = self.read_old()
                self.work()
        self.report.seconds = round(time.time() - start, 1)
        return self.report

    def work(self):
        self.store, self.jobs, self.now = Store(self.copy, self.dry), [], time.time_ns()
        with _scratch(self.repo) as scratch:
            worktrees = self.look(scratch)
            self.copy_files()  # worktrees first: if one is removed meanwhile, worktree-trash's own notes, read next, have it
            own, gitfiles = self.own_notes(), self.git_files()
            self.copy_files()
            index = self.commits(scratch, worktrees)
        index |= {"notes": own, "git": gitfiles, "places": self.places(worktrees)}
        sets = [*(w["files"] for w in worktrees), own, gitfiles]
        used = {e[0]: e[1] for files in sets for e in files.values()}
        self.report.total_bytes = sum(used.values()) + sum(b["size"] for b in index["bundles"])
        if self.dry:
            return
        text = json.dumps(index)
        temp = os.path.join(self.copy, "index.json.part")
        _write(temp, [text.encode()])
        with open(temp, encoding="utf-8") as f:
            if json.load(f) != json.loads(text):
                raise Problem("the list of the copy differs from what was written: is the other disk all right?")
        insist(lambda p: os.replace(p, os.path.join(self.copy, "index.json")), temp)
        self.store.clean(used, {b["name"] for b in index["bundles"]})

    # ---------- files

    def look(self, scratch):
        """[what is known about each worktree, the main folder first]. The files still to copy go into self.jobs."""
        trees = [self.top_tree, *self.trees]
        paths = {key(t["worktree"]) for t in trees}
        before = {key(w["path"]): w for w in self.old["worktrees"]}
        done = itertools.count(1)

        def one(n, tree):
            path = os.path.normpath(tree["worktree"])
            old = before.get(key(path))
            head = "" if set(tree.get("HEAD", "0")) == {"0"} else tree["HEAD"]
            new = {"path": path, "head": head, "branch": tree.get("branch", ""), "index": "", "deleted": [], "links": {}}
            new |= {"hidden": {}, "files": {}, "folders": [], "bare": "bare" in tree}
            if "bare" in tree:
                return new
            if not os.path.isdir(path):  # perhaps on a disk that is not connected now
                self.report.warnings.append(f"{path} is missing" + ("; what the last copy has of it stays" if old else ""))
                return old or new
            try:
                own, shared = (common(self.repo),) * 2 if n == 0 else check.git_folders(path)
                if not os.path.samefile(shared, common(self.repo)):
                    return None  # the repo was copied by hand; that worktree belongs to the first one
                found = Unsaved(path, paths - {key(path)}, self.config.generated).look()
                if found.staged and head:
                    new["index"] = _staged(scratch, own, head, n) or ""
                    if not new["index"]:
                        self.report.warnings.append(
                            f"{path} is in an unfinished merge: its files are copied, the merge itself is not"
                        )
            except (OSError, ValueError, RuntimeError) as e:
                self.report.problem(f"{path}: {e}", path)
                return old or new
            self.report.warnings += [s for s in found.said if "submodule" in s]
            for said in found.said:
                if "submodule" not in said:
                    self.report.problem(said, path)
            new |= {"deleted": found.deleted, "links": found.links, "hidden": found.hidden, "folders": found.folders}
            self.plan(new["files"], found.files, path, (old or {}).get("files", {}))
            self.show(f"looking: {next(done)} of {len(trees)} worktrees")
            return new

        with cf.ThreadPoolExecutor(check.WORKERS) as pool:
            out = [w for w in pool.map(one, range(len(trees)), trees) if w]
        self.report.worktrees = len(out)
        return out

    def plan(self, entries, found, top, old):
        """Take over what did not change since the last copy; the rest must be copied."""
        jobs = []
        for name, facts in found.items():
            was = old.get(name)
            same = was and (was[1], was[2]) == facts[:2] and self.store.holds(was[0], was[1])
            if same and was[2] < was[4] - 2 * 10**9:  # changed within two seconds of being copied: look again
                entries[name] = _entry(facts, was[0], was[4])
            else:
                jobs.append((entries, name, top, facts, was))
        self.jobs.extend(jobs)

    def copy_files(self):
        jobs, self.jobs = self.jobs, []
        size, done = sum(j[3][0] for j in jobs), [0]
        if size:
            with self.store.room(size):
                pass  # better to stop now than after an hour
        hold, stop = threading.Lock(), threading.Event()

        def one(job):
            entries, name, top, facts, was = job
            path = os.path.join(top, name)
            if stop.is_set():
                return
            try:
                if self.dry:
                    entries[name], new, length = _entry(facts, path, self.now), True, facts[0]
                else:
                    for _ in range(3):
                        s = os.stat(long(path))
                        facts = s.st_size, s.st_mtime_ns, s.st_mode & 0o7777
                        seen = time.time_ns()
                        stored, length, new = self.store.add(path)
                        s = os.stat(long(path))
                        if (length, s.st_mtime_ns) == facts[:2]:
                            break  # else somebody wrote in it meanwhile
                    entries[name] = [stored, length, facts[1], facts[2], seen]
            except FileNotFoundError as e:
                if os.path.lexists(long(path)):
                    stop.set()
                    raise Problem(f"cannot write the copy: {e}") from e
                if not os.path.isdir(top):
                    with hold:
                        self.report.warnings.append(f"{path} went away while it was being copied")
                    if was:
                        entries[name] = was
                return  # else: deleted since we looked
            except NoRoom:
                stop.set()
                raise
            except OSError as e:
                if e.errno in (errno.ENOSPC, errno.EROFS, errno.EIO) or not os.path.isdir(self.copy):
                    stop.set()
                    raise Problem(f"cannot write the copy: {e}") from e
                with hold:
                    kept = "; the last copy of it stays" if was else ""
                    tree = top if key(top) in self.paths else ""
                    self.report.problem(f"cannot copy {path}: {e.strerror}{kept}", tree)
                if was:
                    entries[name] = was
                return
            with hold:
                self.report.files += new
                self.report.bytes += length if new else 0
                done[0] += facts[0]
                self.show(f"copying files: {show_size(done[0])} of {show_size(size)}")

        with cf.ThreadPoolExecutor(4) as pool:
            list(pool.map(one, jobs))

    def tree(self, top, wanted, old, only=None):
        """Files below a folder that is not a worktree. only: go into these folders alone."""
        found, entries = {}, {}
        if not os.path.isdir(long(top)):
            return entries
        for d, folders, names in os.walk(long(top), onerror=check._fail):
            if only and key(d) == key(long(top)):
                folders[:] = [f for f in folders if f in only]
            for f in names:
                full = os.path.join(d, f)
                name = os.path.relpath(full, long(top)).replace(os.sep, "/")
                if wanted(name) and not is_link(full):
                    s = os.stat(full)
                    found[name] = s.st_size, s.st_mtime_ns, s.st_mode & 0o7777
        self.plan(entries, found, top, old)
        return entries

    def own_notes(self):
        return self.tree(notes(self.repo), lambda n: n == "log.jsonl" or n.startswith("saved/"), self.old["notes"], ("saved",))

    def git_files(self):
        """Settings, hooks and the private ignore list: git does not send these anywhere."""
        ours = re.compile(r"config|info/exclude|hooks/(?!.*\.sample$).*")
        return self.tree(common(self.repo), lambda n: bool(ours.fullmatch(n)), self.old["git"], ("hooks", "info"))

    def places(self, worktrees):
        """{old path: where it goes below the new main folder}, also for the ones worktree-trash removed and still keeps."""
        out, taken = {}, set()
        paths = [w["path"] for w in worktrees] + [r["path"] for r in read_lines(notes(self.repo, "log.jsonl")) if "path" in r]
        for path in dict.fromkeys(map(os.path.normpath, paths)):
            if inside(path, self.repo):
                place = os.path.relpath(path, self.repo).replace(os.sep, "/")
            else:
                name = first = f"{OUTSIDE}/{os.path.basename(path)}"
                for n in itertools.count(2):
                    if name.lower() not in taken:
                        break
                    name = f"{first}-{n}"
                place = name
            taken.add(place.lower())
            out[path] = place
        return out

    # ---------- commits

    def commits(self, scratch, worktrees):
        """Writes a bundle with the commits no earlier one has. Returns the first part of the index."""
        self.show("looking for commits that are only here")
        try:
            names = [r for r in main_branches(self.repo, self.config.main).values() if r.startswith("refs/remotes/")]
        except Problem:
            names = []
        mains = [git(self.repo, "rev-parse", n + "^{commit}").strip() for n in names]
        # Only the remote's main branch counts as safe there. Other branches are often deleted once they are merged, and
        # this repo would not notice.
        refs, tags, stash = _refs(self.repo, mains)
        wanted = {*refs.values(), *(oid for oid, _ in stash), *(w[f] for w in worktrees for f in ("head", "index") if w[f])}
        kinds = _exist(scratch, wanted)
        lost = wanted - set(kinds)  # of a worktree that is missing now, and forgotten by git meanwhile
        wanted = {c for c in wanted if kinds.get(c) in ("commit", "tag")}
        bundles = list(self.old["bundles"])
        if not all(self.bundle_is_there(b) for b in bundles):
            bundles = []
            self.report.warnings.append("commits were missing or damaged in the last copy, so all are written again")
            for c in lost:
                self.report.problem(f"commit {c} was only in the damaged part of the copy")
        elif len(bundles) >= MANY and not lost:
            bundles = []  # start again with one bundle for all; the old ones go when it is finished
        known = _exist(scratch, {t for b in bundles for t in b["tips"]})
        have = [*mains, *known]
        fresh = set(self.rev_list(scratch, wanted, have))
        tips = sorted(c for c in wanted if c in fresh or (kinds[c] == "tag" and c not in known))
        if tips:
            self.report.commits = len(fresh)
            size = int(self.rev_list(scratch, tips, have, "--objects", "--disk-usage")[0])
            if self.dry:
                bundles.append({"name": "", "size": size, "sha256": "", "tips": tips})
                self.report.bytes += size
            else:
                self.show(f"writing {len(fresh)} commits, {show_size(size)}")
                bundles.append(self.bundle(scratch, tips, have, size))
        heads = {}
        for name in {r.split("/")[2] for r in names}:
            heads[name] = (git(self.repo, "symbolic-ref", "-q", f"refs/remotes/{name}/HEAD", ok=True) or "").strip()
        return {
            "version": 1,
            "repo": self.repo,
            "computer": platform.node(),
            "at": time.time(),
            "form": git(self.repo, "rev-parse", "--show-object-format").strip(),
            "settings": self.settings(),
            "remote_heads": heads,
            "refs": {n: oid for n, oid in refs.items() if oid in wanted},
            "tags": tags,
            "stash": stash,
            "bundles": bundles,
            "worktrees": worktrees,
        }

    def settings(self):
        said = git(self.repo, "config", "--local", "-z", "--get-regexp", r"^(remote|branch)\.", ok=True) or ""
        pairs = [entry.partition("\n")[::2] for entry in said.split("\0") if entry]
        return [[name, value] for name, value in pairs if re.match(SETTINGS, name, re.DOTALL)]

    def bundle_is_there(self, b):
        path = long(self.store.path(b["name"]))
        return os.path.isfile(path) and os.path.getsize(path) == b["size"]

    @staticmethod
    def rev_list(scratch, wanted, have, *options):
        data = _lines(wanted, ("^" + h for h in have))
        return git(scratch, "rev-list", *options, "--stdin", data=data, env={"GIT_NO_LAZY_FETCH": "1"}).split()

    def bundle(self, scratch, tips, have, size):
        with self.store.room(size):
            made = [f"create refs/copy/{t} {t}" for t in tips] + [f"create refs/have/{h} {h}" for h in dict.fromkeys(have)]
            git(scratch, "update-ref", "--stdin", data=_lines(made))
            name = f"commits/{time.strftime('%Y%m%d-%H%M%S')}-{tips[0][:10]}.bundle"
            temp, path = self.store.path(name + ".part"), self.store.path(name)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            data = _lines((f"refs/copy/{t}" for t in tips), ("^" + h for h in have))
            git(scratch, "bundle", "create", "-q", temp, "--stdin", data=data, env={"GIT_NO_LAZY_FETCH": "1"})
            with open(temp, "rb+") as f:
                os.fsync(f.fileno())
            git(scratch, "bundle", "verify", "-q", temp)
            code = check_pack(temp)
            os.replace(temp, path)
        size = os.path.getsize(path)
        self.report.bytes += size
        return {"name": name, "size": size, "sha256": code, "tips": tips}


def _head_of(path):
    """(length of a bundle's head, the commits it builds on, its hash function)"""
    needs, form = [], "sha1"
    with open(long(path), "rb") as f:
        while (line := f.readline()) not in (b"\n", b""):
            if line.startswith(b"@object-format="):
                form = line.strip().partition(b"=")[2].decode()
            elif found := re.match(rb"-([0-9a-f]{40,64})\b", line):
                needs.append(found[1].decode())
        return f.tell(), needs, form


def check_pack(path):
    """Read a bundle back from the disk: its pack ends with a hash of itself. Returns the sha256 of the file."""
    start, _, form = _head_of(path)
    size = hashlib.new(form).digest_size
    end = os.path.getsize(long(path)) - size
    pack, at, tail = hashlib.new(form), 0, b""

    def feed(part):
        nonlocal at, tail
        pack.update(part[max(0, start - at) : max(0, end - at)])
        tail = (tail + part)[-size:]
        at += len(part)

    code = _hash(path, feed)
    if pack.digest() != tail:
        raise Problem(f"{path} is damaged: is the other disk all right?")
    return code


def run(repo, folder, config, dry=False, show=None):
    """Copy, or with dry only say what would be copied."""
    return Run(repo, os.path.abspath(folder), config, dry, show).go()


# ---------- the setting `backup` in worktree-trash.toml


def from_settings(repo, config, file=None, agreed=None):
    """The folder the settings name, or "".

    worktree-trash.toml often comes from others, through git. Such a file must not be able to send private files to a place its
    writer chose: then the user has to agree to the folder once, with `worktree-trash auto on`.
    """
    if not config.backup:
        return ""
    if not os.path.isabs(config.backup):
        raise Problem(f'backup = "{config.backup}" in the settings must be a full path')
    file = os.path.abspath(file) if file else os.path.join(repo, "worktree-trash.toml")
    if agreed != config.backup and is_shared(repo, file):
        raise Problem(
            f"{os.path.basename(file)} is shared through git and names {config.backup} for copies of your private files. "
            "To agree run: worktree-trash auto on (for one copy now: worktree-trash backup FOLDER)"
        )
    return config.backup


def daily(repo, config, file=None, agreed=None):
    """The copy before the daily cleaning. Returns (lines for the log, the worktrees that must stay).

    One file that cannot be read keeps its worktree, not all of them: else a single one would end the cleaning for good.
    """
    folder = from_settings(repo, config, file, agreed)
    if not folder:
        return "", set()
    try:
        report = run(repo, folder, config)
    except (Problem, OSError) as e:
        raise Problem(f"the copy to {folder} failed, so nothing was cleaned: {e}") from e
    if report.others:
        raise Problem(f"the copy to {folder} is not complete, so nothing was cleaned: {'; '.join(report.others)[:500]}")
    lines = [*("  note: " + w for w in report.warnings), *(f"  {NOT_COPIED} " + p for p in report.problems)]
    return "\n".join([in_words(report), *lines]), {key(p) for p in report.not_copied}


# ---------- the way back


def read_index(copy_folder):
    file = os.path.join(copy_folder, "index.json")
    try:
        with open(file, encoding="utf-8") as f:
            index = json.load(f)
    except (OSError, ValueError) as e:
        raise Problem(f"cannot read {file}: {e}") from None
    if not isinstance(index, dict) or index.get("version") != 1:
        raise Problem(f"{file} was made by a newer worktree-trash")
    return index


def find_copy(folder):
    if os.path.isfile(os.path.join(folder, "index.json")):
        return folder
    inner = [e.path for e in os.scandir(folder)] if os.path.isdir(folder) else []
    found = [p for p in inner if os.path.isfile(os.path.join(p, "index.json"))]
    if len(found) == 1:
        return found[0]
    if not found:
        raise Problem("no copy found in " + folder)
    raise Problem(f"{folder} has {len(found)} copies; name one of them: " + ", ".join(sorted(found)))


def _spelled(path):
    """One spelling, also for a Windows path read on Linux."""
    path = path.replace("\\", "/").rstrip("/")
    return path.lower() if re.match("[A-Za-z]:", path) else path


_safe = functools.partial(below, who="the copy")  # it may have been in other hands: nothing may land elsewhere


def _checked(index):
    """What goes to git as a word of its own must not be read as an option, nor bring a second line."""
    trees = index["worktrees"]
    commits = [*index["refs"].values(), *index["tags"].values(), *(c for c, _ in index["stash"])]
    commits += [c for b in index["bundles"] for c in b["tips"]] + [w[k] for w in trees for k in ("head", "index") if w[k]]
    names = [*index["refs"], *index["tags"], *(w["branch"] for w in trees if w["branch"])]
    remotes = [name for name, _ in index["settings"] if name.startswith("remote.-")]
    bad = [c for c in commits if not is_commit(c)] + remotes
    bad += [n for n in names if not re.fullmatch(r"refs/[^\x00-\x20\x7f]+", n) or "/-" in n]
    bad += [f for w in trees for f in w["hidden"].values() if f not in ("skip-worktree", "assume-unchanged")]
    bad += [index["form"]] if index["form"] not in ("sha1", "sha256") else []
    if bad:
        raise Problem(f"the copy names something that is no commit, branch or remote: {str(bad[0])[:80]!r}")
    return index


class Back:
    """Makes a repo from a copy, in an empty folder."""

    def __init__(self, copy_folder, target, say):
        self.copy, self.target, self.say = copy_folder, target, say
        self.index = _checked(read_index(copy_folder))
        self.notes, self.problems, self.known = [], [], {}
        for path, place in self.index["places"].items():
            with contextlib.suppress(Problem):  # without a safe place its worktree does not come back either
                self.known[_spelled(path)] = place if place == "." or _safe(target, place) else ""

    def git(self, *args, **more):
        return git(self.target, *args, **more)

    def go(self):
        bare = bool(self.index["worktrees"]) and self.index["worktrees"][0].get("bare")
        self.say("checking the copy")
        for b in self.index["bundles"]:
            path = _safe(self.copy, b["name"])
            if not os.path.isfile(path) or _hash(path) != b["sha256"]:
                raise Problem(f"{path} is missing or damaged; without it the commits cannot be brought back")
        os.makedirs(self.target, exist_ok=True)
        self.git("init", "-q", "-b", "worktree-trash-empty", f"--object-format={self.index['form']}", *["--bare"] * bool(bare))
        for name, value in self.index["settings"]:
            if re.match(SETTINGS, name, re.DOTALL):
                self.git("config", "--add", "--", name, value)
        self.bring_commits()
        self.bring_names()
        self.old_settings()
        self.bring_worktrees()
        self.bring_notes()
        self.check()
        return self

    # ---------- commits

    def bring_commits(self):
        remotes = (self.git("remote") or "").split()
        for remote in remotes:
            self.say(f"fetching from {remote}")
            if self.git("fetch", "-q", "--", remote, ok=True, env={"GIT_TERMINAL_PROMPT": "0"}) is None:
                self.notes.append(f"{remote} could not be reached; later: git fetch {remote}")
        for remote, ref in self.index["remote_heads"].items():
            if ref.startswith(f"refs/remotes/{remote}/") and self.git("rev-parse", "-q", "--verify", ref, ok=True):
                self.git("symbolic-ref", f"refs/remotes/{remote}/HEAD", ref)
        for b in self.index["bundles"]:
            path = _safe(self.copy, b["name"])
            needs = _head_of(path)[1]
            for commit in set(needs) - set(_exist(self.target, needs)):
                if not any(self.git("fetch", "-q", "--", r, commit, ok=True) is not None for r in remotes):
                    raise Problem(
                        f"the copy builds on commit {commit[:12]} of the remote, which could not be fetched. If the remote has a "
                        'new address: git config --global url."NEW".insteadOf "OLD", then try again'
                    )
            self.keep_all(needs)
            self.say(f"unpacking {show_size(b['size'])} of commits")
            self.git("bundle", "unbundle", path)
            self.keep_all(b["tips"])

    def keep_all(self, commits):
        """git accepts the next bundle only when what it builds on belongs to something."""
        self.git("update-ref", "--stdin", data=_lines(f"update refs/copy/{c} {c}" for c in commits))

    def bring_names(self):
        self.git("update-ref", "--stdin", data=_lines(f"update {n} {c}" for n, c in self.index["refs"].items()))
        for commit, text in reversed(self.index["stash"]):
            self.git("stash", "store", "-m", text, commit)
        have = set(self.git("for-each-ref", "--format=%(refname)", "refs/tags").splitlines())
        missing = {n: c for n, c in self.index["tags"].items() if n not in have}
        there = _exist(self.target, set(missing.values()))
        self.git("update-ref", "--stdin", data=_lines(f"create {n} {c}" for n, c in missing.items() if c in there))

    # ---------- files

    def fetch(self, entry, path, mode=True):
        """Put one file of the copy in its place. Its name in the copy is the hash it must have."""
        name, _, mtime, rights = entry[:4]
        source, digest = _safe(self.copy, name), hashlib.sha256()
        os.makedirs(long(os.path.dirname(path)), exist_ok=True)
        try:
            with open(long(source), "rb") as f, open(long(path), "wb") as out:
                while part := f.read(1024**2):
                    digest.update(part)
                    out.write(part)
            if digest.hexdigest() != os.path.basename(name)[:64]:
                raise OSError(errno.EIO, "damaged")
        except OSError as e:
            self.problems.append(f"{path}: the file in the copy cannot be read: {e.strerror}")
            return False
        if mode and not WINDOWS:
            os.chmod(path, rights & 0o777)
        os.utime(long(path), ns=(mtime, mtime))
        return True

    def make_room(self, top, name, folder=False):
        """The commit may have a link or a file where the user had a folder. Never write through a link."""
        parts = name.split("/")
        for i in range(1, len(parts) + 1):
            path = long(os.path.join(top, *parts[:i]))
            if is_link(path):
                drop_link(path)
            elif (i < len(parts) or folder) and os.path.isfile(path):
                insist(os.unlink, path)
            elif i == len(parts) and not folder and os.path.isdir(path):
                wipe(path)

    def possible(self, names):
        """A Mac or Linux allows names that Windows does not have. Such a file stays in the copy."""
        for name in names:
            if WINDOWS and set(name) & {":", "\\"}:
                self.problems.append(f"{name}: Windows cannot have this name, so it is in the copy only")
            else:
                yield name

    def fill(self, path, w):
        """What was not committed, on top of a fresh worktree."""
        if w["index"]:
            self.in_tree(path, "read-tree", w["index"])
        for name in self.possible(w["deleted"]):
            full = _safe(path, name)
            if os.path.lexists(long(full)) and not behind_link(path, name):
                if os.path.isdir(long(full)) and not is_link(long(full)):
                    continue  # a file that became a folder
                insist(os.unlink, long(full))
        for name in self.possible(w["files"]):
            full = _safe(path, name)
            self.make_room(path, name)
            self.fetch(w["files"][name], full)
        for name in self.possible(w["folders"]):
            full = _safe(path, name)
            self.make_room(path, name, folder=True)
            os.makedirs(long(full), exist_ok=True)
        for name in self.possible(w["links"]):
            self.bring_link(path, name, *w["links"][name])
        for name, flag in w["hidden"].items():
            self.in_tree(path, "update-index", "--" + flag, "--", name, ok=True)
        self.in_tree(path, "update-index", "-q", "--refresh", ok=True)

    @staticmethod
    def in_tree(path, *args, **more):
        return git(path, *args, **more)

    def bring_link(self, top, name, target, kind):
        path = _safe(top, name)
        target = self.moved(target)
        there = os.path.exists(os.path.join(os.path.dirname(path), target))
        if not there and (os.path.isabs(target) or re.match(r"[A-Za-z]:[\\/]", target)):
            return self.notes.append(f"{path} was a link to {target}, which is not here")
        self.make_room(top, name)
        if os.path.lexists(long(path)):
            insist(os.unlink, long(path))
        os.makedirs(long(os.path.dirname(path)), exist_ok=True)
        try:
            os.symlink(target, path) if kind == "file" else make_link(path, target, kind)
        except OSError as e:
            self.notes.append(f"{path} was a link to {target}, which cannot be made: {e.strerror}")

    def moved(self, old):
        """The new place of an old full path in the repo or one of its worktrees; others stay as they are."""
        parts, up = [], old.replace("\\", "/").rstrip("/")
        while _spelled(up) not in self.known:
            up, _, last = up.rpartition("/")
            if not last or not up:
                return old
            parts.insert(0, last)
        return os.path.normpath(os.path.join(self.target, *self.known[_spelled(up)].split("/"), *parts))

    # ---------- worktrees and notes

    def old_settings(self):
        """The ignore list counts again at once. Settings and hooks can start programs, so they are only put aside."""
        for name, entry in self.index["git"].items():
            if name == "info/exclude":
                self.fetch(entry, os.path.join(common(self.target), "info", "exclude"))
            elif name != "info/sparse-checkout":
                self.fetch(entry, _safe(notes(self.target, "old"), name))
        if self.index["git"]:
            keep.only_me(notes(self.target, "old"))  # addresses of remotes can hold passwords
            self.notes.append(f"the old settings and hooks are in {notes(self.target, 'old')}; they are not switched on")
        if any(p.startswith(OUTSIDE + "/") for p in self.index["places"].values()):
            file = os.path.join(common(self.target), "info", "exclude")
            os.makedirs(os.path.dirname(file), exist_ok=True)
            with open(file, "a", encoding="utf-8", newline="\n") as f:
                f.write(f"\n/{OUTSIDE}/\n")

    def bring_worktrees(self):
        if not self.index["worktrees"]:
            return
        main, *others = self.index["worktrees"]
        if main["branch"]:
            self.git("symbolic-ref", "HEAD", main["branch"])
        elif main["head"]:
            self.git("update-ref", "--no-deref", "HEAD", main["head"])
        if main["head"] and not main.get("bare"):
            self.say("checking out the main folder")
            self.git("reset", "-q", "--hard")
        todo = [(self.target, main)] if not main.get("bare") else []
        for n, w in enumerate(others, 1):
            place = self.index["places"][w["path"]]
            path = _safe(self.target, place)
            if behind_link(self.target, place):
                raise Problem("the copy names a worktree behind a link: " + place)
            self.say(f"worktree {n} of {len(others)}: {os.path.basename(path)}")
            if not w["head"]:
                self.problems.append(f"{w['path']} had no commit yet; its files are in the copy only")
                continue
            branch = w["branch"].removeprefix("refs/heads/")
            now = (self.git("rev-parse", "-q", "--verify", w["branch"], ok=True) or "").strip() if branch else ""
            if now != w["head"] or self.git("worktree", "add", "-q", path, branch, ok=True) is None:
                self.git("worktree", "add", "-q", "--detach", path, w["head"])
                if branch:
                    self.notes.append(f"{path} is on the old commit without a branch: {branch} is in use or has moved on")
            todo.append((path, w))
        for path, w in todo:
            self.fill(path, w)

    def bring_notes(self):
        """worktree-trash's own list of what it removed, with the new paths, so that `worktree-trash restore` works here."""
        for name, entry in self.index["notes"].items():
            path, (top, _, rest) = _safe(notes(self.target), name), name.partition("/")
            if name != "log.jsonl":
                folder, _, file = rest.partition("/")
                if top != "saved" or not folder or not file:  # other notes tell worktree-trash what to delete
                    raise Problem("the copy names a note that is never copied: " + name)
                _safe(notes(self.target), file)  # it goes into a worktree later
            self.fetch(entry, path)
        log = notes(self.target, "log.jsonl")
        if os.path.exists(log):
            lines = [r for r in read_lines(log) if self.sound(r)]
            _write(log, [(json.dumps(r) + "\n").encode() for r in lines])
        keep.prepare(self.target)

    def sound(self, record):
        """Give a line of the list its new path. False when it leads out of the new repo, or is not from worktree_trash."""
        try:
            if "head" in record:
                record["path"] = self.moved(record["path"])
                place = os.path.relpath(record["path"], self.target).replace(os.sep, "/")
                _safe(self.target, place)
                check_record(record)
                if behind_link(self.target, place):
                    raise Problem("behind a link")
            elif "gone_branch" in record:
                branch, fine = record["gone_branch"], re.fullmatch(r"[0-9a-z]+", record["id"]) and is_commit(record["tip"])
                if not fine or branch.startswith("-") or not all(isinstance(x, str) for pair in record["config"] for x in pair):
                    raise Problem("no branch")
        except (Problem, KeyError, TypeError, ValueError, AttributeError) as e:
            self.problems.append(
                f"a removed worktree or branch was left out of the list, it is not as worktree-trash writes it: {e}"
            )
            return False
        return True

    def check(self):
        self.say("checking the new repo")
        now = dict(line.split() for line in self.git("for-each-ref", "--format=%(refname) %(objectname)").splitlines())
        for name, commit in self.index["refs"].items():
            if now.get(name) != commit:
                self.problems.append(f"{name} is not at {commit}")
        done = run_git(self.target, "rev-list", "--objects", "--quiet", "--stdin", data=_lines(self.index["refs"].values()))
        if done.returncode:
            raise Problem("the new repo is not complete: " + done.stderr.decode("utf-8", "replace")[:200])
        gone = [n for n in now if n.startswith("refs/copy/")]
        self.git("update-ref", "--stdin", data=_lines(f"delete {n}" for n in gone))


def restore_to(folder, target, say=lambda text: None):
    """Make a repo from the copy in FOLDER. The target must be empty; after a failure it is empty again."""
    source, target = os.path.abspath(find_copy(os.path.abspath(folder))), os.path.abspath(target)
    if os.path.lexists(target) and (not os.path.isdir(target) or os.listdir(target)):
        raise Problem(f"{target} is not an empty folder")
    if inside(os.path.realpath(target), os.path.realpath(source)):
        raise Problem(f"{target} is inside the copy")
    was_there, target = os.path.isdir(target), os.path.realpath(target)
    try:
        return Back(source, target, say).go()
    except BaseException:
        wipe(target)
        if was_there:
            os.makedirs(target, exist_ok=True)
        raise


# ---------- the command


def in_words(r):
    new = f"{r.commits} commits and {r.files} files, {show_size(r.bytes)}, {'would be' if r.dry_run else 'were'} copied"
    new = new if r.commits or r.files else "nothing new to copy"
    new += " at most: files that are the same are copied once" if r.dry_run and r.files else ""
    return f"{r.repo}: {new}; the copy holds {show_size(r.total_bytes)}, {r.worktrees} worktrees, {r.seconds:.0f} s"


def _progress():
    """One line that is written over, only when somebody is watching."""
    if not sys.stderr or not sys.stderr.isatty():
        return None
    last = [0.0]

    def show(text):
        if time.monotonic() - last[0] > 0.1:
            last[0] = time.monotonic()
            print(f"\r\x1b[K{text}"[:120], end="", file=sys.stderr, flush=True)

    return show


def command(a, out):
    """`worktree-trash backup`. Returns the exit code. out: prints one JSON object."""
    if a.restore_to:
        if not a.folder or a.dry_run:
            raise Problem("--restore-to needs the FOLDER with the copy, and cannot be used with --dry-run")
        back = restore_to(a.folder, a.restore_to, lambda text: print(text, "...", file=sys.stderr, flush=True))
        there = len(back.index["worktrees"])
        if a.json:
            said = {"notes": back.notes, "problems": back.problems}
            out({"command": "backup", "restored_to": back.target, "worktrees": there, **said})
        else:
            print(f"{back.index['repo']} is back in {back.target}, {there} worktrees with their unsaved files")
            print("Packages such as node_modules are not in a copy: install them again.")
            for line in [*("note: " + n for n in back.notes), *("PROBLEM: " + p for p in back.problems)]:
                print(shown(line))
        return 4 if back.problems else 0
    repo = main_folder(a.repo)
    config = read_config(repo, a.config)
    folder = a.folder or from_settings(repo, config, a.config)
    if not folder:
        raise Problem('give the folder: worktree-trash backup FOLDER, or write backup = "FOLDER" in worktree-trash.toml')
    show = _progress()
    r = run(repo, folder, config, a.dry_run, show)
    if show:
        print("\r\x1b[K", end="", file=sys.stderr, flush=True)
    if a.json:
        out({"command": "backup", **{k: v for k, v in dataclasses.asdict(r).items() if k != "others"}})
    else:
        print(in_words(r))
        print(f"  folder: {r.copy}")
        print(f"  {PLAIN} Only you can open the folder, but a service that syncs it can read it too.")
        for line in [*("  note: " + w for w in r.warnings), *("  PROBLEM: " + p for p in r.problems)]:
            print(shown(line))
    return 4 if r.problems else 0
