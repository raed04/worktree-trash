"""Types the install lines of the README, letter for letter, and those that uninstall it.

python packaging/try_install.py v0.1.0       only on a computer of GitHub: it changes the PATH of the user

While the repo is private, GitHub does not give the files to people. Then the same files come from a small server right here.
"""

import os
import re
import subprocess
import sys
import tempfile

from build import TOP

sys.path.insert(0, os.path.join(TOP, "src"))
sys.path.insert(0, os.path.join(TOP, "tests"))
from releases import Site

WINDOWS = os.name == "nt"
SHELLS = [["powershell", "-NoProfile", "-Command"], ["pwsh", "-NoProfile", "-Command"]] if WINDOWS else [["sh", "-c"]]
APP = (
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\worktree-trash\app\worktree-trash.exe")
    if WINDOWS
    else os.path.expanduser("~/.local/bin/worktree-trash")
)


PUBLIC = "https://github.com/raed04/worktree-trash/releases/latest/download"
files = PUBLIC  # where they really come from


def readme():
    """The install line for this system."""
    with open(os.path.join(TOP, "README.md"), encoding="utf-8") as f:
        text = f.read()
    return re.search(r"^irm .*install\.ps1\b.*$" if WINDOWS else r"^curl .*install\.sh\b.*$", text, re.M)[0]


def uninstall():
    """The line from the table; there | is written as \\|."""
    with open(os.path.join(TOP, "docs", "commands.md"), encoding="utf-8") as f:
        text = f.read()
    windows, end = re.search(r"^\| uninstall \| `(.+?)` \| the same with `(.+?)` \|$", text, re.M).groups()
    return windows if WINDOWS else readme().removesuffix("| sh") + end.replace("\\|", "|")


def is_private():
    said = subprocess.run(["gh", "repo", "view", "--json", "isPrivate"], capture_output=True, text=True, check=True)
    return '"isPrivate":true' in said.stdout


def serve(tag):
    """The files of the private release, from here; and git may read the private repo."""
    global files
    folder = tempfile.mkdtemp()
    subprocess.run(["gh", "release", "download", tag, "--dir", folder], check=True)
    files = os.environ["WORKTREE_TRASH_DOWNLOAD"] = Site(folder).address
    own = f"url.https://x-access-token:{os.environ['GH_TOKEN']}@github.com/raed04/.insteadOf"
    subprocess.run(["git", "config", "--global", own, "https://github.com/raed04/"], check=True)
    print(f"the repo is private: {PUBLIC} is replaced by {files}")


def go(shell, command):
    command = command.replace(PUBLIC, files)
    print(f"\n{shell[0]}> {command}", flush=True)
    subprocess.run([*shell, command], check=True)


def version(program):
    return subprocess.run([program, "--version"], capture_output=True, text=True, check=True).stdout.strip()


def with_uv(tag):
    with open(os.path.join(TOP, "docs", "commands.md"), encoding="utf-8") as f:
        install, update, off = re.search(r"With uv: `(.+?)`.+?`(uv tool upgrade.+?)`\. `(.+?)`", f.read(), re.S).groups()
    go(SHELLS[0], install)
    go(SHELLS[0], update)
    where = subprocess.run(["uv", "tool", "dir", "--bin"], capture_output=True, text=True, check=True).stdout.strip()
    app = os.path.join(where, os.path.basename(APP))
    assert version(app) == "worktree-trash " + tag.removeprefix("v"), version(app)
    go(SHELLS[0], off)
    assert not os.path.lexists(app)


def main(tag):
    if not os.environ.get("GITHUB_ACTIONS"):
        raise SystemExit("this is for a computer of GitHub")
    if is_private():
        serve(tag)
    for shell in SHELLS:
        go(shell, readme())
        go(shell, readme())  # the same line updates it
        assert version(APP) == "worktree-trash " + tag.removeprefix("v"), version(APP)
        go(shell, uninstall())
        assert not os.path.lexists(APP)
    with_uv(tag)
    print("\nall fine")


if __name__ == "__main__":
    main(sys.argv[1])
