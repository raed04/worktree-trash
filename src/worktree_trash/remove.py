"""Take a worktree away without losing anything.

The order is what makes it safe: move the folder aside in one step, look again, save, write the log line, and
only then delete. When anything goes wrong before the log line is on disk, the folder is moved back and what was
saved until then is deleted.
"""

import concurrent.futures as cf
import contextlib
import filecmp
import glob
import json
import os
import re
import shutil
import stat
import subprocess
import time

from worktree_trash import check, partial
from worktree_trash.base import (
    LOCK,
    WINDOWS,
    Problem,
    add_log,
    common,
    git,
    is_link,
    key,
    long,
    new_id,
    notes,
    own_command,
    plain,
    read_log,
    write_safely,
)

IN_USE = "a program is using it"
ME = {f"GIT_{a}_{b}": "worktree-trash" for a in ("AUTHOR", "COMMITTER") for b in ("NAME", "EMAIL")}


# ---------- deleting


def insist(action, path):
    """Do it, and try again when Windows or a virus scanner still holds the file."""
    for i in range(6):
        try:
            return action(path)
        except FileNotFoundError:
            return None
        except OSError:
            if i == 5:
                raise
            with contextlib.suppress(OSError):  # a read-only file on Windows, a read-only folder elsewhere
                if WINDOWS:
                    os.chmod(path, stat.S_IWRITE)
                else:
                    folder = os.path.dirname(path)
                    os.chmod(folder, os.stat(folder).st_mode | 0o700)
            time.sleep(0.02 * 4**i if i else 0)


def drop_link(path):
    """Remove a link, never what it points at."""
    is_folder = WINDOWS and (os.path.isjunction(path) or os.path.isdir(path))
    insist(os.rmdir if is_folder else os.unlink, path)


def list_folder(path):
    try:
        return list(os.scandir(path))
    except FileNotFoundError:
        return []
    except PermissionError:
        os.chmod(path, 0o700)
        return list(os.scandir(path))


def wipe(top, threads=16):
    """Delete a folder with many files at once. Links are removed, what they point at is not touched."""
    if not os.path.lexists(long(top)):
        return
    folders, files, stack = [], [], [long(top)]
    while stack:
        folder = stack.pop()
        folders.append(folder)
        for e in list_folder(folder):
            if e.is_symlink() or e.is_junction():
                drop_link(e.path)
            elif e.is_dir(follow_symlinks=False):
                stack.append(e.path)
            else:
                files.append(e.path)
    parts = [files[i : i + 64] for i in range(0, len(files), 64)]
    with cf.ThreadPoolExecutor(threads) as pool:
        list(pool.map(lambda part: [insist(os.unlink, f) for f in part], parts))
    for folder in reversed(folders):
        insist(os.rmdir, folder)


def unlink_all(top):
    """Remove every link inside a folder, never what it points at."""
    stack = [long(top)]
    while stack:
        for e in list_folder(stack.pop()):
            if e.is_symlink() or e.is_junction():
                drop_link(e.path)
            elif e.is_dir(follow_symlinks=False):
                stack.append(e.path)


# ---------- moving aside


def aside(repo, path):
    """Move a folder out of the way in one step. Returns the note that lets sweep() finish or undo it."""
    i, parent = new_id(), os.path.dirname(os.path.abspath(path))
    same_disk = os.stat(long(parent)).st_dev == os.stat(common(repo)).st_dev
    away = notes(repo, "away", i) if same_disk else f"{path}.worktree-trash-{i}"
    note, file = {"id": i, "path": path, "away": away}, notes(repo, "moving", i + ".json")
    os.makedirs(os.path.dirname(away), exist_ok=True)
    write_safely(file, json.dumps(note))
    try:
        os.rename(long(path), long(away))
    except OSError as e:
        os.unlink(file)
        raise Problem(IN_USE) from e
    return note


def saved_as(repo, note):
    return notes(repo, "saved", f"{os.path.basename(note['path'])}-{note['id']}")


def back(repo, note):
    if os.path.lexists(long(note["away"])):
        os.rename(long(note["away"]), long(note["path"]))
    try:
        _drop_half_saved(repo, note)
    except OSError:
        return  # somebody holds a file in it: the note stays, and the next run tries again
    os.unlink(notes(repo, "moving", note["id"] + ".json"))


def _drop_half_saved(repo, note):
    """What a save that did not end well leaves: nobody would find it, and it may hold private files."""
    if not os.path.lexists(long(note["path"])) or note["id"] in {r.get("id") for r in read_log(repo)}:
        return  # it may be the only copy, or `forget` can find it
    wipe(saved_as(repo, note))
    for end in ("", "-index"):
        git(repo, "update-ref", "-d", f"refs/worktree-trash/{note['id']}{end}", ok=True)


def _moved_by_us(repo, note):
    """Only what aside() can have written: whatever is named here will be deleted."""
    i, away = note["id"], key(os.path.realpath(note["away"]))
    ours = notes(repo, "away", i), f"{note['path']}.worktree-trash-{i}"
    return bool(re.fullmatch(r"[0-9a-z]+", i)) and away in {key(os.path.realpath(p)) for p in ours}


def moving(repo):
    folder, out = notes(repo, "moving"), []
    for name in os.listdir(folder) if os.path.isdir(folder) else ():
        if not name.endswith(".json"):
            continue
        with contextlib.suppress(OSError, ValueError), open(os.path.join(folder, name), encoding="utf-8") as f:
            out.append(json.load(f))
    return [n for n in out if _moved_by_us(repo, n)]


def drop(repo):
    """Delete what was moved aside and logged. Safe in the background and next to anything else."""
    logged = {r.get("id") for r in read_log(repo)}

    def one(note):
        try:
            wipe(note["away"])
        except OSError:
            return  # somebody holds a file in it: it is out of the way, and the next run tries again
        insist(os.unlink, notes(repo, "moving", note["id"] + ".json"))

    with cf.ThreadPoolExecutor(4) as pool:
        list(pool.map(one, [n for n in moving(repo) if n["id"] in logged]))


def sweep(repo):
    """After a run that was cut off: put back what was not logged yet, finish what was."""
    logged = {r.get("id"): r for r in read_log(repo)}
    for half in glob.glob(glob.escape(notes(repo, "moving")) + "/*.json.new"):  # its folder was not moved yet
        insist(os.unlink, half)
    for note in moving(repo):
        if note["id"] not in logged:
            back(repo, note)
        elif "head" in logged[note["id"]] and not os.path.exists(note["path"]):
            git(repo, "worktree", "remove", "--force", note["path"], ok=True)
    drop(repo)


# ---------- saving


def copy(src, dst):
    """Copy a file or folder without packages and links, then compare every byte."""
    pairs, stack = [], [(long(src), long(dst))]
    while stack:
        s, d = stack.pop()
        if is_link(s):
            continue
        if os.path.isdir(s):
            os.makedirs(d, exist_ok=True)
            stack += [(e.path, os.path.join(d, e.name)) for e in os.scandir(s) if not (e.name in check.PACKAGES and e.is_dir())]
        else:
            os.makedirs(os.path.dirname(d), exist_ok=True)
            shutil.copy2(s, d)
            pairs.append((s, d))
    for s, d in pairs:
        if not filecmp.cmp(s, d, shallow=False):
            raise Problem("the saved copy differs: " + plain(s))


def _above(name):
    """The folders a name is in: "a/b/c" gives "a" and "a/b"."""
    parts = name.split("/")
    return ["/".join(parts[:i]) for i in range(1, len(parts))]


def describe_links(at, away, links):
    """[(name, target, kind)] of the links git does not keep itself."""
    if not links:
        return []
    listed = [e.partition("\t") for e in at("ls-files", "-s", "-z").split("\0") if e]
    known = {name for mode, _, name in listed if mode.startswith("120000 ")}
    folders = {up for _, _, name in listed for up in _above(name)}
    out = []
    for link in links:
        name = os.path.relpath(link, away).replace("\\", "/")
        if name in known:
            continue
        if name in folders:
            raise Problem("a link stands where git has a folder: " + name)
        kind = "junction" if os.path.isjunction(long(link)) else "folder" if os.path.isdir(long(link)) else "file"
        if WINDOWS and kind == "file":  # making one again may need admin rights
            raise Problem("has a link to a single file: " + name)
        out.append((name, plain(os.readlink(long(link))), kind))
    return out


def odd_line_ends(at):
    """Files git calls unchanged, though it would write them with other line endings than they have now."""
    native = {"true": "crlf", "input": "lf"}.get((at("config", "core.autocrlf", ok=True) or "").strip().lower())
    end = (at("config", "core.eol", ok=True) or "").strip().lower()
    end = native or (end if end in ("lf", "crlf") else "crlf" if WINDOWS else "lf")
    out = []
    for line in filter(None, at("ls-files", "--eol", "-z").split("\0")):
        about, _, name = line.partition("\t")
        kept, here, rules = (part.strip() for part in re.fullmatch(r"i/(\S*)\s+w/(\S*)\s+attr/(.*)", about).groups())
        words = rules.split()
        if "-text" in (kept, here, *words) or here in ("", "none"):
            continue
        fresh = kept
        if kept == "lf" and (native or words):
            fresh = "crlf" if "eol=crlf" in words else "lf" if "eol=lf" in words else end
        if here != fresh:
            out.append(name)
    return out


def staged_tree(at, index):
    """The staged files as one git object. Git writes the index for that; when the rest fails, this must not look like use."""
    was = os.stat(index) if os.path.exists(index) else None
    try:
        return at("write-tree").strip()
    finally:
        if was:
            os.utime(index, ns=(was.st_atime_ns, was.st_mtime_ns))


def save(repo, tree, note, gitdir, park, config):
    """Everything git cannot give back goes into one folder; the rest is written down."""
    away, path, head = note["away"], tree["worktree"], tree["HEAD"]

    def at(*args, **more):
        return git(away, "--git-dir", gitdir, "--work-tree", away, *args, **more)

    lines = [line for line in at(*check.STATUS).split("\0") if line]
    if not park and (why := check.blocking(repo, away, lines, config.generated)):
        raise Problem("changed just now, " + why)
    if at("rev-parse", "HEAD").strip() != head:
        raise Problem("changed just now, new commit")
    links, packs = check.walk(away)
    linked = {os.path.relpath(link, away).replace("\\", "/") for link in links}
    saved, deleted, any_saved = saved_as(repo, note), [], False
    changed = {line[3:] for line in lines}
    ends = [name for name in odd_line_ends(at) if name not in changed]
    for line in [*lines, *("   " + name for name in ends)]:
        kind, name = line[:2], line[3:].rstrip("/")
        src = os.path.join(away, name)
        if linked.intersection(_above(name)):
            continue  # git on Windows looks through a junction; those files are not ours, the link is kept
        if is_link(long(src)):
            if kind not in ("!!", "??"):
                raise Problem("a link git knows was changed: " + name)
        elif not os.path.lexists(long(src)):
            deleted.append(name)
        elif kind == "!!" and set(name.split("/")) & check.PACKAGES:
            continue
        else:
            if not any_saved:
                os.makedirs(notes(repo, "saved"), mode=0o700, exist_ok=True)  # may hold private files
                any_saved = True
            copy(src, os.path.join(saved, name))
    index = ""
    if park and (staged := staged_tree(at, os.path.join(gitdir, "index"))) != at("rev-parse", "HEAD^{tree}").strip():
        index = git(repo, "commit-tree", "-p", head, "-m", "staged files of " + path, staged, env=ME).strip()
        git(repo, "update-ref", f"refs/worktree-trash/{note['id']}-index", index)
    record = {
        "id": note["id"],
        "path": path,
        "head": head,
        "branch": tree.get("branch", "").removeprefix("refs/heads/"),
        "at": time.time(),
        "parked": park,
        "saved": os.path.basename(saved) if any_saved else "",
        "index": index,
        "deleted": deleted,
        "ends": ends,
        "links": describe_links(at, away, links),
        "sparse": partial.shown(at),
        "own": partial.own_files(gitdir),
        "packs": [os.path.relpath(p, away).replace("\\", "/") for p in packs],
    }
    git(repo, "update-ref", f"refs/worktree-trash/{note['id']}", head)  # keeps the commit even if the branch goes
    return record


def take(repo, tree, park, config):
    path = tree["worktree"]
    if check.in_use(path):
        raise Problem(IN_USE)
    gitdir = check.git_folders(path)[0]
    note = aside(repo, path)
    try:
        add_log(repo, save(repo, tree, note, gitdir, park, config))
    except Exception:
        back(repo, note)
        raise
    with LOCK:  # the folder is gone already: this only makes git forget this one worktree
        git(repo, "worktree", "remove", "--force", path)


def drop_in_background(repo):
    """Free the space after the program has ended."""
    subprocess.Popen(
        [*own_command(), "_drop", "--repo", repo],
        cwd=os.path.expanduser("~"),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=0x08000200 if WINDOWS else 0,  # no window, own group: closing the terminal does not stop it
        start_new_session=not WINDOWS,
    )
