"""Every worktree-trash command of README.md and docs/ is really run, each in a made-up project of its own.

Those of the daily run make a real timer for a moment, so they need WORKTREE_TRASH_REAL_TIMER=1, as on GitHub.
"""

import os
import shlex
import subprocess
import sys
import tempfile
import unittest

from console import Console
from practice import write
from test_docs import FILES, commands, options, read

from worktree_trash import demo
from worktree_trash.remove import wipe

REAL = bool(os.environ.get("WORKTREE_TRASH_REAL_TIMER"))
PROGRAM = [sys.executable, "-P", "-m", "worktree_trash"]
NAME = "fix-typo"  # one of the finished ones
WORDS = {"NAME": NAME, "COMMAND": "report", "SHELL": "bash", "DAYS": "14", "HH:MM": "03:30", "12:00": "03:30"}


def found():
    """{command: the file that has it}. A command alone in a sentence, such as `worktree-trash restore`, is not one to type."""
    out, alone = {}, {"restore", "forget"}
    for name in FILES:
        for line in commands(read(name)):
            if line != ["demo"] and not (len(line) == 1 and line[0] in alone):
                out.setdefault(shlex.join(line), name)
    return out


class Typed(unittest.TestCase):
    def setUp(self):
        self.top = os.path.realpath(tempfile.mkdtemp(prefix="worktree-trash-typed-"))
        self.addCleanup(wipe, self.top)
        self.env = {**os.environ, "WORKTREE_TRASH_CHATS": self.top + "/chats"}

    def run_it(self, repo, line, code=0):
        done = subprocess.run([*PROGRAM, *line], cwd=repo, env=self.env, input="yes\n", capture_output=True, encoding="utf-8")
        self.assertEqual(done.returncode, code, f"worktree-trash {shlex.join(line)}\n{done.stdout}{done.stderr}")
        return done.stdout

    def look(self, repo, line, words):
        c = Console([*PROGRAM, *line], repo, self.env)
        self.addCleanup(c.close)
        c.wait_for(words)
        c.press("q")
        self.assertEqual(c.ended(), 0, line)

    def one(self, n, line):
        only_looks = not line or line[0] in ("report", "list", "completion") or line[0][:2] == "--" or line[1:] == ["--help"]
        top = f"{self.top}/{'looks' if only_looks else n}"
        repo, disk, back = f"{top}/demo-project", top + "/disk", top + "/back"
        if not os.path.exists(repo):
            demo.make(top)
            os.makedirs(disk)
            write(repo + "/prs.json", "[]")
        places = {"~/code": top, "FOLDER": top, "/mnt/other": disk, "~/new": back, "EMPTYFOLDER": back, **WORDS}
        line = [places.get(w, w) for w in line]
        if "backup" in line:
            line = [disk if w == top else w for w in line]
            if len(line) == 1:
                write(repo + "/worktree-trash.toml", f"backup = '{disk}'")
        if line[:1] in (["restore"], ["forget"]):
            self.run_it(repo, ["clean", "--yes", "--wait"])
        if "--restore-to" in line:
            self.run_it(repo, ["backup", disk])
        if line[:1] == ["auto"]:
            self.addCleanup(subprocess.run, [*PROGRAM, "auto", "off"], cwd=repo, env=self.env, capture_output=True)
        if not line or line[0] == "--scan":
            return self.look(repo, line, "Can go (4)")
        said = self.run_it(repo, line)
        left = {name for name in demo.FINISHED if os.path.exists(f"{repo}/.claude/worktrees/{name}")}
        want = set(demo.FINISHED)
        if line[0] in ("clean", "restore", "forget") and "--dry-run" not in line:
            want = {NAME} if line[0] == "restore" else set()
        self.assertEqual(left, want, line)
        if line[0] == "report":
            self.assertIn("can go", said)
        if "--restore-to" in line:
            self.assertTrue(os.path.exists(back + "/app.txt"))

    def test_all(self):
        lines = found()
        self.assertGreater(len(lines), 35)
        for n, (text, name) in enumerate(lines.items()):
            line = shlex.split(text)
            if line[:1] == ["auto"] and not REAL:
                continue
            with self.subTest(command="worktree-trash " + text, file=name):
                self.one(n, line)

    def test_next_steps_work(self):
        """What the program itself says to type next, from a folder that is not a repo."""
        demo.make(self.top)
        for line in (["clean", "--scan", ".", "--yes", "--wait"], ["report", "--scan", "."]):
            said = self.run_it(self.top, line)
            hint = next(x for x in said.splitlines()[::-1] if "worktree-trash " in x)
            typed = shlex.split(hint[hint.index("worktree-trash ") :].replace("NAME", NAME), posix=os.name != "nt")
            self.run_it(self.top, typed[1:])
        self.assertTrue(options())


if __name__ == "__main__":
    unittest.main()
