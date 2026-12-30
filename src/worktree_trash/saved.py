"""What can be brought back, and bringing it back. Used by the commands and by the menu."""

import os

from worktree_trash import branches, restore
from worktree_trash.base import Problem, alone, key


def saved_rows(repo):
    """The oldest first, branches after worktrees."""
    rows = [
        {
            "kind": "parked" if r["parked"] else "finished",
            "name": os.path.basename(r["path"]),
            "path": os.path.normpath(r["path"]),
            "branch": r["branch"],
            "commit": r["head"],
            "removed_at": int(r["at"]),
            "id": r["id"],
        }
        for r in restore.waiting(repo)
    ]
    for name, r in branches.gone(repo).items():
        at = int(r["at"])
        rows.append({"kind": "branch", "name": name, "branch": name, "commit": r["tip"], "removed_at": at, "id": r["id"]})
    return rows


def _ends_with(path, name):
    """x/twin is the end of /a/x/twin, but not of /a/max/twin."""
    full = os.path.isabs(name) or name[:1] in ("/", os.sep)  # Python 3.13 on Windows no longer calls /x a full path
    return not full and key(path).endswith(os.sep + key(name).strip(os.sep))


def _called(row, name):
    path = row.get("path", "")
    if name in (row["name"], row["branch"], row["id"]):
        return True
    return bool(path) and (key(path) == key(os.path.abspath(name)) or _ends_with(path, name))


def find(repo, name):
    """Like restore.find, and it also knows the short names of the lists, such as x/twin."""
    try:
        return restore.find(repo, name)
    except Problem:
        paths = {key(r["path"]): r["path"] for r in restore.waiting(repo) if _ends_with(r["path"], name)}
        if len(paths) != 1:
            raise
        return restore.find(repo, next(iter(paths.values())))


def which_repo(repos, name, errors):
    """The one project where this name can be brought back. errors: gets those that could not be read."""
    fits = []
    for repo in repos:
        try:
            rows = saved_rows(repo)
        except (Problem, OSError) as e:
            errors.append({"repo": repo, "error": str(e)})
            continue
        if any(_called(r, name) for r in rows):
            fits.append(repo)
    if len(fits) > 1:
        raise Problem(f"{name} is in {len(fits)} projects; say which one with --repo: " + ", ".join(fits))
    if not fits:
        bad = f" ({len(errors)} could not be read: {errors[0]['repo']}: {errors[0]['error']})" if errors else ""
        raise Problem(f"nothing saved is called {name} in {len(repos)} projects{bad}; see: worktree-trash list --scan FOLDER")
    return fits[0]


def bring_back(repo, name, say, install=True):
    """{"kind", "path" or "branch", "notes", "not_installed"}"""
    with alone(repo):
        kind, record = find(repo, name)
        if kind == "branch":
            branches.restore(repo, record["gone_branch"])
            return {"kind": kind, "branch": record["gone_branch"], "notes": [], "not_installed": []}
        back = restore.restore(repo, record)
    left = restore.install(back["path"], back["packages"], say) if install else back["packages"]
    return {"kind": kind, "path": os.path.normpath(back["path"]), "notes": back["notes"], "not_installed": left}
