"""The daily run. The real timer is used only with WORKTREE_TRASH_REAL_TIMER=1, because it needs an installed worktree-trash."""

import json
import os
import shlex
import subprocess
import sys
import time
import unittest
from unittest import mock
from xml.etree import ElementTree

import practice
from helpers import Case
from practice import read, write

from worktree_trash import auto
from worktree_trash.base import WINDOWS, Problem

REAL = bool(os.environ.get("WORKTREE_TRASH_REAL_TIMER"))
CRONTAB = """#!/bin/sh
f=$(dirname "$0")/table
case "$1" in
-l) [ -f "$f" ] && cat "$f" || { echo "no crontab for you" >&2; exit 1; } ;;
-) cat > "$f" ;;
esac
"""


def runs_of(repo):
    return [r for r in auto.runs(repo) if "code" in r]


class Daily(Case):
    def setUp(self):
        super().setUp()
        self.addCleanup(mock.patch.stopall)
        if WINDOWS:
            self.tasks = {}
            mock.patch.object(auto, "_schtasks", self.schtasks).start()
        else:  # never the real crontab
            self.table = os.path.join(self.b.root, "bin", "table")
            write(self.b.root + "/bin/crontab", CRONTAB)
            os.chmod(self.b.root + "/bin/crontab", 0o755)
            path = self.b.root + "/bin" + os.pathsep + os.environ["PATH"]
            mock.patch.dict(os.environ, {"PATH": path}).start()

    def schtasks(self, action, *args):
        name, code = args[args.index("/TN") + 1], 0
        if action == "/Create":
            with open(args[args.index("/XML") + 1], encoding="utf-16") as f:
                self.tasks[name] = f.read()
        elif name not in self.tasks:
            code = 1
        elif action == "/Delete":
            del self.tasks[name]
        return subprocess.CompletedProcess(args, code, "", "")

    def test_on_and_off(self):
        self.assertFalse(auto.is_there(self.repo))
        self.assertFalse(auto.turn_off(self.repo))
        args = ["--most", "5", "--config", self.b.root + "/a & b's 100%.toml"]
        auto.turn_on(self.repo, "04:05", args)
        auto.turn_on(self.repo, "4:06", args)  # again: replaced, not doubled
        self.assertTrue(auto.is_there(self.repo))
        self.assertEqual(auto.settings(self.repo)["args"], args)
        if WINDOWS:
            self.assertEqual(len(self.tasks), 1)
            tree = ElementTree.fromstring(next(iter(self.tasks.values())).split("?>", 1)[1])
            text = {e.tag.rpartition("}")[2]: e.text for e in tree.iter()}
            self.assertTrue(text["StartBoundary"].endswith("T04:06:00"))
            self.assertEqual(text["RunLevel"], "LeastPrivilege")
            self.assertTrue(text["Command"].endswith("pythonw.exe"))
            command = subprocess.list2cmdline([*auto.own_command()[1:], "_auto", "--repo", self.repo, *args])
            self.assertEqual(text["Arguments"], command)
        else:
            lines = read(self.table).splitlines()
            self.assertEqual(len(lines), 1)
            self.assertTrue(lines[0].startswith("6 4 * * * env "))
            command = lines[0].split(" ", 5)[5].rpartition(" # ")[0].replace(r"\%", "%")
            words = shlex.split(command)
            self.assertEqual(words[1], "PATH=" + os.environ["PATH"])
            self.assertEqual(words[2:-2], [*auto.own_command(), "_auto", "--repo", self.repo, *args])
        self.assertTrue(auto.turn_off(self.repo))
        self.assertFalse(auto.is_there(self.repo))
        self.assertIsNone(auto.settings(self.repo))

    def test_other_lines_stay(self):
        if WINDOWS:
            self.skipTest("crontab only")
        other = "0 1 * * * echo 'mine' # keep\n\nMAILTO=me\n"
        write(self.table, other)
        auto.turn_on(self.repo, "04:05", [])
        self.assertTrue(read(self.table).startswith(other))
        auto.turn_off(self.repo)
        self.assertEqual(read(self.table), other)

    def test_wrong_time(self):
        for at in ("25:00", "x", "3", "03:60"):
            with self.assertRaises(Problem):
                auto.turn_on(self.repo, at, [])

    def job(self, *args):
        env = {**practice.ENV, "WORKTREE_TRASH_CHATS": self.b.chats}
        command = [sys.executable, "-m", "worktree_trash", "_auto", "--repo", self.repo, *args]
        return subprocess.run(command, env=env, cwd=self.b.root, capture_output=True, encoding="utf-8").returncode

    def test_what_a_run_does_and_notes(self):
        write(self.b.add("a", True) + "/node_modules/x/i.js")
        self.b.add("b", True)
        self.b.add("c", False, pr=None)
        self.b.finish()
        self.assertEqual(auto.trouble(self.repo), "")
        self.assertEqual(self.job("--prs", self.b.pulls_file, "--most", "1"), 0)
        self.assertEqual(sum(os.path.exists(c["path"]) for c in self.b.cases.values()), 2)
        self.assertEqual(self.job("--prs", self.b.pulls_file), 0)
        self.assertEqual([n for n, c in self.b.cases.items() if os.path.exists(c["path"])], ["c"])
        self.assertEqual(os.listdir(self.repo + "/.git/worktree-trash/away"), [])
        self.assertEqual([r["code"] for r in auto.runs(self.repo)], [0, 0])
        self.assertEqual(auto.trouble(self.repo), "")

    def test_empty_list_of_pulls_stops_a_parking_run(self):
        self.b.add("a", True)
        self.b.pulls = []
        self.b.finish()
        self.assertEqual(self.job("--prs", self.b.pulls_file, "--park", "14"), 1)
        self.assertTrue(os.path.isdir(self.b.cases["a"]["path"]))
        self.assertIn("FAILED", auto.trouble(self.repo))
        self.assertIn("nothing was changed", auto.trouble(self.repo))

    def test_trouble(self):
        write(self.repo + "/worktree-trash.toml", "nonsense = 1")
        self.assertEqual(self.job(), 1)
        self.assertIn("nonsense", auto.trouble(self.repo))
        os.remove(self.repo + "/worktree-trash.toml")
        self.assertEqual(self.job("--no-prs"), 0)
        self.assertEqual(auto.trouble(self.repo), "")
        file = self.repo + "/.git/worktree-trash/auto.jsonl"
        write(file, json.dumps({"start": time.time() - 9000}) + "\n")
        self.assertIn("did not finish", auto.trouble(self.repo))
        write(file, json.dumps({"start": time.time() - 60}) + "\n")
        self.assertEqual(auto.trouble(self.repo), "")  # may still be running
        write(file, "")
        write(self.repo + "/.git/worktree-trash/auto.json", json.dumps({"at": "03:30", "args": [], "since": time.time() - 9e5}))
        self.assertIn("has not run", auto.trouble(self.repo))


@unittest.skipUnless(REAL, "needs WORKTREE_TRASH_REAL_TIMER=1 and an installed worktree-trash")
class RealTimer(Case):
    """Puts a real task in the Windows Task Scheduler, starts it, and takes it out again."""

    @unittest.skipUnless(WINDOWS, "Windows only")
    def test_windows_task(self):
        self.b.add("a", True)
        self.b.finish()
        self.addCleanup(auto.turn_off, self.repo)
        auto.turn_on(self.repo, "03:33", ["--prs", self.b.pulls_file])
        self.assertTrue(auto.is_there(self.repo))
        self.assertEqual(auto._schtasks("/Run", "/TN", auto.task_name(self.repo)).returncode, 0)
        self.wait_for_a_run()

    @unittest.skipIf(WINDOWS, "not on Windows")
    def test_cron_line(self):
        """What cron would do: a shell with almost nothing in its environment. The crontab itself is a fake one."""
        write(self.b.root + "/bin/crontab", CRONTAB)
        os.chmod(self.b.root + "/bin/crontab", 0o755)
        path = self.b.root + "/bin" + os.pathsep + os.environ["PATH"]
        with mock.patch.dict(os.environ, {"PATH": path}):
            self.b.add("a", True)
            self.b.finish()
            auto.turn_on(self.repo, "03:33", ["--prs", self.b.pulls_file])
        line = read(self.b.root + "/bin/table").split(" ", 5)[5].replace(r"\%", "%")
        bare = {"HOME": os.environ["HOME"], "SHELL": "/bin/sh", "PATH": "/usr/bin:/bin"}
        subprocess.run(["/bin/sh", "-c", line], env=bare, cwd=bare["HOME"], check=True)
        self.wait_for_a_run()

    def wait_for_a_run(self):
        end = time.time() + 90
        while not runs_of(self.repo) and time.time() < end:
            time.sleep(0.5)
        self.assertEqual([r["code"] for r in runs_of(self.repo)], [0], auto.runs(self.repo))
        self.assertFalse(os.path.exists(self.b.cases["a"]["path"]))
