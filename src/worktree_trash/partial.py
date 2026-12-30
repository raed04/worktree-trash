"""What a worktree has beside its files: settings of its own, which part it shows, and big files kept by Git LFS."""

import os

from worktree_trash.base import common, git

OWN = "config.worktree", "claude-desktop-worktree"  # settings such as where the git hooks are; the mark of the Claude app


def own_files(gitdir):
    """{name: text} of what git deletes together with a worktree and cannot make again."""
    out = {}
    for name in OWN:
        file = os.path.join(gitdir, name)
        if os.path.isfile(file):
            with open(file, encoding="utf-8", errors="surrogateescape", newline="") as f:
                out[name] = f.read()
    return out


def write_own_files(gitdir, files):
    for name, text in files.items():
        with open(os.path.join(gitdir, name), "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
            f.write(text)


def are_own_files(files):
    """True when own_files() can have written this."""
    return isinstance(files, dict) and all(name in OWN and isinstance(text, str) for name, text in files.items())


def hooks_missing(repo, path):
    """The folder with the git hooks when only the main folder has it, or ""."""
    said = (git(path, "config", "core.hooksPath", ok=True) or "").strip()
    if not said or os.path.isabs(said) or said.startswith("~") or os.path.isdir(os.path.join(path, said)):
        return ""
    there = os.path.join(os.path.dirname(os.path.abspath(common(repo))), said)
    return there.replace("\\", "/") if os.path.isdir(there) else ""


def shown(at):
    """Which part a sparse checkout shows, or None when all of it. at: runs git in the worktree."""

    def on(name):
        return (at("config", "--type=bool", name, ok=True) or "").strip() == "true"

    if not on("core.sparseCheckout"):
        return None
    cone = on("core.sparseCheckoutCone")
    said = at("-c", f"core.sparseCheckoutCone={str(cone).lower()}", "sparse-checkout", "list")
    return {"cone": cone, "lines": said.splitlines()}


def show_again(at, part):
    """Show the same part as before. Git leaves changed files alone, and a fresh worktree has none."""
    if part is None:
        at("sparse-checkout", "disable")
    else:
        names = "".join(line + "\n" for line in part["lines"]).encode("utf-8", "surrogateescape")
        at("sparse-checkout", "set", "--cone" if part["cone"] else "--no-cone", "--stdin", data=names)


def is_part(part):
    """True when shown() can have written this."""
    if part is None:
        return True
    return (
        isinstance(part, dict)
        and isinstance(part.get("cone"), bool)
        and isinstance(part.get("lines"), list)
        and all(isinstance(line, str) and "\n" not in line for line in part["lines"])
    )


def big_file_only_here(repo, path):
    """A Git LFS file that no branch or tag names, or "".

    Git keeps only its address. `git lfs prune` deletes the file itself when it sees no branch, tag or worktree with
    that address, and it does not look at our refs. So such a worktree must stay.
    """
    if not os.path.isdir(os.path.join(common(repo), "lfs")):
        return ""
    names = "-z", "--name-only", "--no-renames", "--diff-filter=d"
    said = git(path, "diff", "--cached", *names, "HEAD")
    said += git(path, "log", "--format=", "-m", *names, "HEAD", "--not", "--branches", "--tags", "--remotes")
    files = [name for name in said.split("\0") if name]
    if not files:
        return ""
    fields = git(path, "check-attr", "-z", "--stdin", "filter", data="\0".join(files).encode("utf-8", "surrogateescape"))
    fields = fields.split("\0")
    return next((name for name, kind in zip(fields[::3], fields[2::3], strict=False) if kind == "lfs"), "")
