"""Try the built program the way people get it: install it with the install script, use it, update it, uninstall it.

    python packaging/smoke.py       needs dist/ from build.py; uses no Python of the program's own, only for this script

All of it happens in a temporary folder. On Windows there is a real daily task for a moment (it is removed again), on Mac
and Linux the line for cron is run by hand with cron's bare environment.
"""

import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

from build import DIST, TOP, file_name, version, write_sums

sys.path.insert(0, os.path.join(TOP, "src"))
sys.path.insert(0, os.path.join(TOP, "tests"))
from console import Console
from practice import Practice, picture, read, write
from releases import Site, clean_env, run_ps1, run_sh

WINDOWS = os.name == "nt"
CRONTAB = '#!/bin/sh\ncase $1 in -l) cat "$HOME/table" ;; -) cat >"$HOME/table" ;; esac\n'


def check(what, fine, more=""):
    print("ok    " if fine else "FAILED", what, flush=True)
    if not fine:
        raise SystemExit(str(more)[-3000:])


def wait_for(ask, seconds=90):
    end = time.time() + seconds
    while time.time() < end:
        if ask():
            return True
        time.sleep(0.3)
    return False


class Try:
    def __init__(self, top, site):
        self.top, self.home = top, os.path.join(top, "home of Anna")
        tools = os.path.join(top, "bin")
        os.makedirs(self.home)
        self.env = {**clean_env(site, self.home, tools + os.pathsep + os.environ["PATH"]), "SHELL": "/bin/zsh"}
        self.env["WORKTREE_TRASH_CHATS"] = os.path.join(top, "chats")
        if WINDOWS:
            self.env["WORKTREE_TRASH_TEST_KEY"] = rf"Software\worktree-trash-test-{os.getpid()}"
            self.program = os.path.join(self.env["LOCALAPPDATA"], r"Programs\worktree-trash\app\worktree-trash.exe")
        else:
            write(tools + "/crontab", CRONTAB)
            write(self.home + "/table", "")
            os.chmod(tools + "/crontab", 0o755)
            self.program = self.home + "/.local/bin/worktree-trash"

    def install(self, off=False):
        done = run_ps1("powershell", self.env, uninstall=off) if WINDOWS else run_sh(self.env, *["--uninstall"] * off)
        check("uninstall" if off else "install", not done.returncode, done.stdout + done.stderr)
        return done.stdout

    def go(self, *words, code=0):
        done = subprocess.run([self.program, *words], env=self.env, cwd=self.top, capture_output=True, encoding="utf-8")
        check(
            "worktree-trash " + " ".join(w for w in words if not os.path.isabs(w)),
            done.returncode == code,
            done.stdout + done.stderr,
        )
        return json.loads(done.stdout) if "--json" in words else done.stdout

    def by_hand(self, b):
        """Report, clean, restore, and an unfinished worktree put away and brought back."""
        write(b.add("done", True) + "/node_modules/x/i.js")
        write(b.add("my work", False, pr=None, branch="mine") + "/notes.md", "only here")
        b.finish()
        look = ("--json", "--repo", b.repo, "--prs", b.pulls_file)
        paths = {n: c["path"] for n, c in b.cases.items()}
        before = {n: picture(p) for n, p in paths.items()}
        rows = {os.path.basename(r["path"]): r["action"] for r in self.go("report", *look)["repos"][0]["worktrees"]}
        check("the answers are right", rows == {"done": "remove", "my work": "keep"}, rows)
        self.go("clean", "--yes", *look)
        check("only the finished one is gone", [os.path.exists(p) for p in paths.values()] == [False, True])
        away = b.repo + "/.git/worktree-trash/away"
        check("the space is freed in the background", wait_for(lambda: not os.listdir(away)), os.listdir(away))
        self.go("clean", "--yes", "--wait", "--park", "14", *look)
        check("the unfinished one is put away", not os.path.exists(paths["my work"]))
        saved = self.go("list", "--json", "--repo", b.repo)["saved"]
        check("both are on the list", {r["name"] for r in saved} == set(paths), saved)
        for name, path in paths.items():
            self.go("restore", name, "--no-install", "--json", "--repo", b.repo)
            check("it is the same as before", picture(path) == before[name], (before[name], picture(path)))

    def menu(self):
        """The menu of the demo in a real terminal."""
        c = Console([self.program, "demo"], self.top, {**self.env, "COLUMNS": "", "LINES": ""})
        try:
            check("the menu opens", "dark-mode" in c.wait_for("dark-mode"))
            c.press("q")
            check("and closes", c.ended() == 0)
        finally:
            c.close()

    def timer(self, b):
        """The daily run, before and after an update."""
        for name in ("one", "two"):
            b.add(name, True)
        b.finish()
        self.go("auto", "on", "--yes", "--most", "1", "--repo", b.repo, "--prs", b.pulls_file)
        try:
            for left in (1, 0):
                self.start_timer(b.repo)
                notes = b.repo + "/.git/worktree-trash/auto.jsonl"
                ended = wait_for(lambda left=left, notes=notes: (read(notes) or "").count('"code": 0') == 2 - left)
                here = sum(os.path.exists(c["path"]) for c in b.cases.values())
                check(f"the daily run has worked, {left} left", ended and here == left, read(notes))
                if left:
                    self.install()  # an update takes the place of the program the timer points at
        finally:
            self.install(off=True)
        check("the daily run went with the program", not self.is_on(b.repo))

    def is_on(self, repo):
        if WINDOWS:
            from worktree_trash import auto

            return auto.is_there(repo)
        return "_auto" in read(self.home + "/table")

    def start_timer(self, repo):
        if WINDOWS:
            from worktree_trash import auto

            done = auto._schtasks("/Run", "/TN", auto.task_name(repo))
            check("the task starts", not done.returncode, done.stderr)
            return
        line = read(self.home + "/table").strip().split(" ", 5)[5].replace(r"\%", "%")
        bare = {"HOME": self.home, "SHELL": "/bin/sh", "PATH": "/usr/bin:/bin"}
        subprocess.run(["/bin/sh", "-c", line], env=bare, cwd=self.home, check=True)

    def close(self):
        if WINDOWS:
            import winreg

            with contextlib.suppress(FileNotFoundError):
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, self.env["WORKTREE_TRASH_TEST_KEY"])


def main():
    with tempfile.TemporaryDirectory(prefix="worktree-trash smoke ", ignore_cleanup_errors=True) as top:
        top = os.path.realpath(top)
        folder = os.path.join(top, "site")
        os.makedirs(folder)
        for file in (os.path.join(DIST, file_name()), os.path.join(TOP, "install.ps1"), os.path.join(TOP, "install.sh")):
            shutil.copy(file, folder)
        write_sums(folder)
        with contextlib.closing(Site(folder)) as site, contextlib.closing(Try(top, site)) as t:
            check("it says its version", f"worktree-trash {version()} is installed" in t.install())
            check("worktree-trash --version", t.go("--version").strip() == f"worktree-trash {version()}")
            t.menu()
            for part, name in ((t.by_hand, "first repo"), (t.timer, "second repo")):
                with contextlib.closing(Practice(os.path.join(top, name))) as b:
                    part(b)
            check("nothing is left of the program", not os.path.lexists(t.program))
    print("\nall fine")


if __name__ == "__main__":
    main()
