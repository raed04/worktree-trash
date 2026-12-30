"""Bring worktrees back, and forget the ones nobody wants back."""

import filecmp
import functools
import os
import re
import subprocess

from worktree_trash import branches, check, keep, partial
from worktree_trash.base import (
    WINDOWS,
    Problem,
    add_log,
    behind_link,
    below,
    common,
    git,
    is_commit,
    is_link,
    key,
    long,
    notes,
    read_log,
    upward,
)
from worktree_trash.remove import copy, drop_link, insist, unlink_all, wipe

SAVED = r"[^/\\:]*[^/\\:.]"  # the name of one folder, never ".."
CACHES = {".next", ".turbo", "__pycache__", ".pytest_cache", ".stryker-tmp"}  # nobody misses these
INSTALL = (
    ("package-lock.json", "npm ci --prefer-offline --no-audit --no-fund"),
    ("pnpm-lock.yaml", "pnpm install --frozen-lockfile --prefer-offline"),
    ("yarn.lock", "yarn install --frozen-lockfile"),
)


def waiting(repo):
    """The removed worktrees that can be brought back, oldest first."""
    log = read_log(repo)
    done = {r.get("restored") or r.get("forgotten") for r in log}
    return [r for r in log if "head" in r and r["id"] not in done]


def restored(repo):
    """Worktrees that were brought back, but whose copies are still kept."""
    log = read_log(repo)
    back, forgotten = {r.get("restored") for r in log}, {r.get("forgotten") for r in log}
    return [r for r in log if "head" in r and r["id"] in back - forgotten]


def make_link(path, target, kind):
    if not WINDOWS:
        return os.symlink(target, path)
    if kind != "junction":
        try:
            return os.symlink(target, path, target_is_directory=True)
        except OSError:  # Windows allows this only to some users; a junction works for all
            target = os.path.join(os.path.dirname(path), target)
    import _winapi

    return _winapi.CreateJunction(os.path.normpath(target), path)


def _add_worktree(repo, record):
    """Make the worktree again at the old commit, on its branch when that still fits. Returns a note or ""."""
    path, branch, head = record["path"], record["branch"], record["head"]
    now = (git(repo, "rev-parse", "--verify", "-q", "refs/heads/" + branch, ok=True) or "").strip() if branch else ""
    if branch and (not now or now == head):
        try:
            if now:
                git(repo, "worktree", "add", path, branch)
            else:
                git(repo, "worktree", "add", "-b", branch, path, head)
                branches.give_settings_back(repo, branch)
            return ""
        except Problem:
            pass
    git(repo, "worktree", "add", "--detach", path, head)
    return f"branch {branch} has moved on or is in use, so this is the old commit without a branch" if branch else ""


def _would_harm(path, saved, line, deleted):
    """True when bringing the saved files back would change something new in the worktree. line: from `git status`."""
    name = line[3:].rstrip("/")
    full, twin = long(os.path.join(path, name)), saved and long(os.path.join(saved, name))
    if line[:2] in ("??", "!!"):
        if is_link(full) or not saved:
            return bool(saved) and os.path.lexists(twin)
        files = [os.path.join(d, f) for d, _, fs in os.walk(full) for f in fs] if os.path.isdir(full) else [full]
        for file in files:
            other = os.path.join(long(saved), os.path.relpath(file, long(path)))
            if os.path.isfile(other) and not is_link(file) and filecmp.cmp(file, other, shallow=False):
                continue
            if os.path.lexists(other) or any(os.path.isfile(up) for up in upward(other)):
                return True
        return False
    if not os.path.lexists(full):
        return name not in deleted and not (saved and os.path.lexists(twin))
    return is_link(full) or not (saved and os.path.isfile(twin) and filecmp.cmp(full, twin, shallow=False))


def _there_again(repo, record, saved):
    """The folder exists: the Claude app makes the worktree of a session again when somebody goes on with it.

    Then the saved work may go into it, but only where nothing new is written over. Returns a note or "".
    """
    path = record["path"]
    try:
        own, shared = check.git_folders(path)
        ours = os.path.samefile(shared, common(repo))
    except (OSError, ValueError):
        ours = False
    if not ours:
        raise Problem(f"{path} exists already; move it away first")
    where = f" The saved work stays in {saved}" if saved else ""
    if git(path, "rev-parse", "HEAD").strip() != record["head"]:
        raise Problem(f"{path} was made again and is at another commit than before: move it away first.{where}")
    if any(os.path.exists(os.path.join(own, f)) for f in check.BUSY):
        raise Problem(f"{path} was made again and has an unfinished git operation: finish it first.{where}")
    for line in filter(None, git(path, *check.STATUS).split("\0")):
        if line[:2] == "!!" and set(line[3:].rstrip("/").split("/")) & check.PACKAGES:
            continue
        if _would_harm(path, saved, line, record["deleted"]):
            raise Problem(f"{path} was made again and has work of its own: {line[3:]}. Move the folder away first.{where}")
    now = (git(path, "symbolic-ref", "-q", "--short", "HEAD", ok=True) or "").strip()
    return "" if now == record["branch"] else f"it was made again on {now or 'no branch'} and stays there"


def clear_way(saved, path):
    """The old commit may have a link or a folder where the user had a file, or the other way round.

    Take it out of the fresh worktree first; above all never write through a link into somebody else's folder.
    """
    if is_link(long(path)):
        drop_link(long(path))
    elif not os.path.lexists(long(path)):
        return
    elif os.path.isdir(long(saved)) != os.path.isdir(long(path)):
        wipe(path) if os.path.isdir(long(path)) else insist(os.unlink, long(path))
    elif os.path.isdir(long(saved)):
        for name in os.listdir(long(saved)):
            clear_way(os.path.join(saved, name), os.path.join(path, name))


def check_record(record):
    """The list may have come back from a copy that was in other hands. Raises Problem when a record leads elsewhere."""
    values = record["head"], record["index"] or record["head"]
    names = [*record["deleted"], *record["packs"], *(name for name, _, _ in record["links"])]
    fine = (
        re.fullmatch(r"[0-9a-z]+", record["id"])
        and all(map(is_commit, values))
        and not record["branch"].startswith("-")
        and (not record["saved"] or re.fullmatch(SAVED, record["saved"]))
        and all(isinstance(record[k], list) for k in ("deleted", "packs", "links"))
        and partial.is_part(record.get("sparse"))
        and partial.are_own_files(record.get("own", {}))
    )
    if not fine:
        raise Problem(f"the list has a record that worktree-trash did not write: {str(record['id'])[:40]}")
    for name in names:
        below(record["path"], name)


def restore(repo, record):
    """Returns {"path", "packages": still to install, "notes": what the user should know}."""
    check_record(record)
    path, said = record["path"], []
    again = os.path.lexists(path) and (not os.path.isdir(path) or bool(os.listdir(path)))
    saved = notes(repo, "saved", record["saved"]) if record["saved"] else ""
    if saved and not os.path.isdir(saved):
        raise Problem("the saved files are missing: " + saved)
    for name in os.listdir(saved) if saved else ():
        below(path, name)
    try:
        if note := _there_again(repo, record, saved) if again else _add_worktree(repo, record):
            said.append(note)
        at = functools.partial(git, path)
        if record["index"]:
            git(path, "read-tree", record["index"])
            git(path, "update-index", "-q", "--refresh", ok=True)  # or git takes every file for a changed one
        now = partial.shown(at)
        part = now if again else record.get("sparse", now)  # an older log does not know
        if part != now or (part and record["index"]):  # read-tree forgets what was not shown
            partial.show_again(at, part)
        if not again:
            partial.write_own_files(check.git_folders(path)[0], record.get("own", {}))
            if "own" not in record and (hooks := partial.hooks_missing(repo, path)):  # an older log
                said.append(f'git hooks do not run in it yet. In it: git config --worktree core.hooksPath "{hooks}"')
        for name in record["deleted"]:
            if not behind_link(path, name):
                insist(os.unlink, long(os.path.join(path, name)))
        if saved:
            for e in list(os.scandir(saved)):
                clear_way(e.path, os.path.join(path, e.name))
                copy(e.path, os.path.join(path, e.name))
        if ends := record.get("ends"):  # an older log has none. Tell git that these are unchanged: it goes by their size
            names = "\0".join(ends).encode("utf-8", "surrogateescape")
            git(path, "-c", "core.safecrlf=false", "update-index", "-z", "--stdin", data=names, ok=True)
        packs = list(record["packs"])
        for name, target, kind in record["links"]:
            link = os.path.normpath(os.path.join(path, name))
            if os.path.lexists(link) or behind_link(path, name):
                continue
            there = os.path.join(os.path.dirname(link), target)
            if os.path.basename(name) == "node_modules" and not os.path.isdir(there):
                packs.append(name)  # what it borrowed is gone: install its own
                continue
            os.makedirs(os.path.dirname(link), exist_ok=True)
            make_link(link, target, kind)
            if not os.path.exists(link):
                said.append(f"{name} points at {target}, which does not exist")
        git(path, "update-index", "-q", "--refresh", ok=True)
    except BaseException:
        if os.path.isdir(path) and not again:  # what was saved is still saved
            unlink_all(path)
            git(repo, "worktree", "remove", "--force", path, ok=True)
        raise
    keep.mend_log(repo)
    add_log(repo, {"restored": record["id"]})
    missing = [p for p in packs if os.path.basename(p) not in CACHES and not os.path.isdir(os.path.join(path, p))]
    return {"path": path, "packages": missing, "notes": said}


def install(path, packages, say):
    """Reinstall packages exactly as the lockfile says. Returns what could not be brought back."""
    # Windows looks for programs in the current folder first, and a project could have its own npm.bat there
    left, env = [], {**os.environ, "NoDefaultCurrentDirectoryInExePath": "1"}
    for name in sorted(set(packages)):
        folder = os.path.join(path, os.path.dirname(name))
        fits = (c for f, c in INSTALL if os.path.exists(os.path.join(folder, f)))
        command = next(fits, None) if os.path.basename(name) == "node_modules" else None
        if not command:
            left.append(name)
            continue
        say(f"installing {name}: {command}")
        done = subprocess.run(command, cwd=folder, env=env, shell=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE)
        if done.returncode:
            left.append(name)
    return left


def find(repo, name):
    """("worktree", record) or ("branch", record) for a name, a branch or a path."""
    fits = {
        key(r["path"]): r
        for r in waiting(repo)
        if name in (r["id"], os.path.basename(r["path"]), r["branch"]) or key(os.path.abspath(name)) == key(r["path"])
    }
    if len(fits) == 1:
        return "worktree", next(iter(fits.values()))
    if len(fits) > 1:
        raise Problem(f"{len(fits)} saved worktrees match {name}; give the full path: " + ", ".join(sorted(fits)))
    gone = branches.gone(repo)
    if name in gone:
        return "branch", gone[name]
    raise Problem(f"nothing saved is called {name}; see: worktree-trash list")


def forget(repo, records):
    """Delete for good what was kept for a restore. Only on request: there is no way back after this."""
    paths, ids = {key(r["path"]) for r in records if "path" in r}, {r["id"] for r in records}
    older = [r for r in restored(repo) if key(r["path"]) in paths and r["id"] not in ids]
    keep.mend_log(repo)
    for r in [*records, *older]:
        add_log(repo, {"forgotten": r["id"]})
        if r.get("saved") and re.fullmatch(SAVED, r["saved"]):
            wipe(notes(repo, "saved", r["saved"]))
        for ref in (f"refs/worktree-trash/{r['id']}", f"refs/worktree-trash/{r['id']}-index"):
            git(repo, "update-ref", "-d", ref, ok=True)
