"""Care for the folder .git/worktree-trash: only its owner may read the saved files, and its log stays readable."""

import contextlib
import os

from worktree_trash.base import LOCK, WINDOWS, long, notes

if WINDOWS:
    from worktree_trash import windows


def only_me(folder):
    """Let only this user read a folder and all in it. False when the disk cannot do that (FAT, some networks)."""
    try:
        if WINDOWS:
            windows.only_me(folder)
            return True
        if os.stat(folder).st_mode & 0o777 != 0o700:
            os.chmod(folder, 0o700)
        return os.stat(folder).st_mode & 0o77 == 0
    except OSError:
        return False


def mend_log(repo):
    """A power cut can leave half a line without an end. Close it, or the next line would be lost with it."""
    file = long(notes(repo, "log.jsonl"))
    if not os.path.exists(file) or not os.path.getsize(file):
        return
    with LOCK, open(file, "rb+") as f:
        f.seek(-1, os.SEEK_END)
        if f.read(1) != b"\n":
            f.write(b"\n")
            f.flush()
            os.fsync(f.fileno())


def prepare(repo):
    """Before each run that changes something, also in repos where an older worktree-trash made the folder.

    Returns what the user should know when others may read the saved files, else "".
    """
    mend_log(repo)
    saved = notes(repo, "saved")
    os.makedirs(saved, mode=0o700, exist_ok=True)
    if only_me(saved):
        with contextlib.suppress(FileNotFoundError):
            os.unlink(notes(repo, "readable"))
        return ""
    return (
        f"other users of this computer may be able to read the private files worktree-trash keeps in {saved}: "
        "this disk has no rights that keep them out. `worktree-trash forget` deletes what you do not need any more"
    )


def first_time(repo):
    """True once, until the folder was private again: nobody wants to read the same warning after every run."""
    with contextlib.suppress(FileExistsError), open(notes(repo, "readable"), "x"):
        return True
    return False
