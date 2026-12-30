"""The program as people and scripts use it: started from outside, with real arguments."""

import json
import os
import subprocess
import sys
import time
import tomllib

import practice
from helpers import Case
from practice import git, link, read, write

from worktree_trash import __version__
from worktree_trash.base import WINDOWS


class CommandLine(Case):
    def cli(self, *args, answer="", cwd=None, prs=True):
        """(exit code, stdout, stderr)"""
        if prs and args[0] in ("report", "clean"):
            self.b.finish()
            args = [*args, "--prs", self.b.pulls_file]
        env = {**practice.ENV, "WORKTREE_TRASH_CHATS": self.b.chats}
        done = subprocess.run(
            [sys.executable, "-m", "worktree_trash", *args],
            cwd=cwd or self.repo,
            env=env,
            input=answer,
            capture_output=True,
            encoding="utf-8",
        )
        return done.returncode, done.stdout, done.stderr

    def json(self, *args, **more):
        code, out, _ = self.cli(*args, "--json", **more)
        return code, json.loads(out)


class Commands(CommandLine):
    def test_report_changes_nothing(self):
        path, other = self.b.add("a", True), self.b.add("b", False, pr=None)
        self.b.finish()
        before = sorted(os.listdir(self.repo + "/.git")), git(self.repo, "for-each-ref"), practice.picture(path)
        for args in (["report"], ["report", "--branches"], ["clean", "--dry-run"], ["report", "--park", "9"]):
            code, out, err = self.cli(*args)
            self.assertEqual((code, err), (0, ""), args)
            self.assertIn("nothing was changed", out)
        self.assertIn("commits not proven merged", self.cli("report")[1])
        code, data = self.json("report", "--branches")
        self.assertEqual((code, data["version"], data["command"], data["errors"]), (0, 1, "report", []))
        rows = {os.path.basename(r["path"]): r for r in data["repos"][0]["worktrees"]}
        self.assertEqual(rows["a"]["action"], "remove")
        self.assertEqual((rows["b"]["action"], rows["b"]["done"], rows["b"]["branch"]), ("keep", False, "b/b"))
        self.assertTrue(os.path.samefile(rows["b"]["path"], other))
        after = sorted(os.listdir(self.repo + "/.git")), git(self.repo, "for-each-ref"), practice.picture(path)
        self.assertEqual(after, before)

    def test_question_must_be_answered_with_yes(self):
        path = self.b.add("a", True)
        for answer in ("", "\n", "y\n", "no\n"):
            code, out, _ = self.cli("clean", answer=answer)
            self.assertEqual(code, 3, answer)
            self.assertIn("nothing was changed", out)
            self.assertTrue(os.path.isdir(path))
        self.assertEqual(self.cli("clean", "--wait", answer="yes\n")[0], 0)
        self.assertFalse(os.path.exists(path))
        self.assertEqual(self.cli("clean")[0], 0)  # nothing left to ask about

    def test_whole_round_from_a_worktree(self):
        """Clean, list, restore and forget with JSON, started inside another worktree."""
        path, here = self.b.add("a", True), self.b.add("here", False, pr=None)
        write(path + "/node_modules/x/i.js")
        code, data = self.json("clean", "--yes", "--wait", cwd=here)
        self.assertEqual((code, data["command"]), (0, "clean"))
        self.assertEqual([r["done"] for r in data["repos"][0]["worktrees"]], [True, False])
        code, data = self.json("list", cwd=here)
        self.assertEqual([(r["kind"], r["name"], r["branch"]) for r in data["saved"]], [("finished", "a", "b/a")])
        code, data = self.json("restore", "a", cwd=here)
        self.assertEqual((code, data["kind"], data["not_installed"]), (0, "worktree", ["node_modules"]))
        self.assertTrue(os.path.isdir(path))
        self.assertEqual(self.cli("clean", "--yes", "--wait")[0], 0)
        self.assertEqual(self.json("forget", "a", "--yes")[1]["forgotten"], [path])
        self.assertEqual(self.json("list")[1]["saved"], [])
        self.assertEqual(git(self.repo, "for-each-ref", "refs/worktree-trash"), "")

    def test_background_delete(self):
        path = self.b.add("a", True)
        for i in range(300):
            write(f"{path}/node_modules/m{i}/i.js")
        self.assertEqual(self.cli("clean", "--yes")[0], 0)
        self.assertFalse(os.path.exists(path))
        away = self.repo + "/.git/worktree-trash/away"
        end = time.time() + 30
        while os.listdir(away) and time.time() < end:
            time.sleep(0.1)
        self.assertEqual(os.listdir(away), [])

    def test_branches(self):
        self.branch("done")
        self.branch("open", pr="OPEN")
        self.b.age_branches()
        self.assertEqual(self.cli("clean", "--yes", "--wait")[0], 0)
        self.assertIn("done", self.branch_names())  # only on request
        self.assertEqual(self.cli("clean", "--yes", "--wait", "--branches")[0], 0)
        self.assertEqual(self.branch_names(), {"main", "open"})
        code, out, _ = self.cli("restore", "done")
        self.assertEqual((code, out), (0, "restored branch done\n"))
        self.assertIn("done", self.branch_names())

    def test_mistakes(self):
        """Every mistake: an exit code of its own, one clear line, no traceback."""
        self.b.add("a", True)
        write(self.b.root + "/bad.json", "{")
        write(self.b.root + "/bad.toml", "days = 3\n")
        outside = os.path.join(self.b.root, "empty")
        os.makedirs(outside)
        wrong = {
            ("nonsense",): 2,
            ("report", "--park", "-1"): 2,
            ("report", "--park", "x"): 2,
            ("restore",): 2,
            ("restore", "nobody"): 1,
            ("forget",): 1,
            ("forget", "nobody"): 1,
            ("forget", "--older-than", "3", "a"): 1,
            ("clean", "--json"): 1,
            ("report", "--config", self.b.root + "/bad.toml"): 1,
            ("report", "--config", self.b.root + "/none.toml"): 1,
            ("report", "--prs", self.b.root + "/bad.json"): 1,
            ("report", "--repo", outside): 1,
            ("report", "--repo", self.b.root + "/none"): 1,
            ("report", "--scan", outside): 1,
            ("auto", "on", "--yes", "--at", "25:00"): 1,
        }
        for args, code in wrong.items():
            got, _, err = self.cli(*args, prs="--prs" not in args)
            self.assertEqual(got, code, (args, err))
            self.assertNotIn("Traceback", err)
            self.assertTrue(err.strip(), args)
        code, data = self.json("restore", "nobody")
        self.assertEqual((code, data["version"]), (1, 1))
        self.assertIn("nobody", data["error"])
        self.assertIsNone(self.reads_task())

    def reads_task(self):
        return read(self.repo + "/.git/worktree-trash/auto.json")

    def test_exit_code_when_something_stayed(self):
        path = self.b.add("a", True, pr="MERGED")
        self.b.add("b", True)
        self.b.finish()
        git(self.repo, "config", "extensions.worktreeConfig", "true")
        os.remove(self.repo + f"/.git/worktrees/{os.path.basename(path)}/index")
        write(self.repo + f"/.git/worktrees/{os.path.basename(path)}/index", "broken")
        code, data = self.json("clean", "--yes", "--wait", "--no-prs", prs=False)
        self.assertEqual(code, 0)  # without pull requests neither is finished, so nothing was tried
        for name in os.listdir(self.repo + "/.git/worktrees"):
            os.utime(self.repo + f"/.git/worktrees/{name}/index", (practice.OLD, practice.OLD))
        code, data = self.json("clean", "--yes", "--wait")
        rows = {os.path.basename(r["path"]): r for r in data["repos"][0]["worktrees"]}
        self.assertEqual(code, 4)
        self.assertTrue(rows["a"]["reason"].startswith("problem: "))
        self.assertTrue(rows["b"]["done"])
        self.assertTrue(os.path.isdir(path))

    def test_only_one_at_a_time(self):
        from worktree_trash.base import alone

        path = self.b.add("a", True)
        with alone(self.repo):
            code, _, err = self.cli("clean", "--yes")
            self.assertEqual(self.cli("report")[0], 0)  # looking is always possible
        self.assertEqual(code, 1)
        self.assertIn("another", err.lower())
        self.assertTrue(os.path.isdir(path))
        self.assertEqual(self.cli("clean", "--yes", "--wait")[0], 0)

    def test_many_repos(self):
        self.b.add("a", True)
        second = os.path.join(self.b.root, "deep", "er", "two")
        git(self.b.root, "init", "-q", "-b", "main", second)
        git(second, "commit", "-q", "--allow-empty", "-m", "base")
        git(second, "worktree", "add", "-q", "--detach", second + "-tree")
        broken = os.path.join(self.b.root, "broken")
        git(self.b.root, "init", "-q", "-b", "main", broken)
        write(broken + "/worktree-trash.toml", "nonsense = 1")
        code, data = self.json("report", "--scan", self.b.root, cwd=self.b.root)
        self.assertEqual(code, 1)
        self.assertEqual([os.path.basename(r["repo"]) for r in data["repos"]], ["two", "repo"])
        self.assertEqual([os.path.basename(e["repo"]) for e in data["errors"]], ["broken"])
        code, data = self.json("clean", "--yes", "--wait", "--scan", self.repo, "--scan", self.b.root + "/deep")
        self.assertEqual(code, 0)
        self.assertEqual(len(data["repos"]), 2)
        self.assertFalse(os.path.exists(self.b.cases["a"]["path"]))

    def test_odd_names(self):
        for i, name in enumerate(["sp ace", "-dash", "100%", "quo'te", "am&p", "ünï", "do$llar", "a;b", "(x)", "[y]"]):
            self.b.add(name, True, branch=f"odd{i}")
        self.assertEqual(self.cli("clean", "--yes", "--wait")[0], 0)
        for i, (name, c) in enumerate(self.b.cases.items()):
            self.assertFalse(os.path.exists(c["path"]), name)
            args = ["restore", f"odd{i}"] if name.startswith("-") else ["restore", name]
            code, _, err = self.cli(*args)
            self.assertEqual((code, err), (0, ""), name)
            self.assertEqual(git(c["path"], "rev-parse", "HEAD"), c["head"])
            self.assertEqual(git(c["path"], "status", "--porcelain"), "")

    def test_help_and_version(self):
        self.assertEqual(self.cli("--version")[1].strip(), "worktree-trash " + __version__)
        with open(os.path.join(os.path.dirname(__file__), "..", "pyproject.toml"), "rb") as f:
            self.assertEqual(tomllib.load(f)["project"]["version"], __version__)
        for command in ("report", "clean", "list", "restore", "forget", "auto", "completion"):
            code, out, _ = self.cli(command, "--help", prs=False)
            self.assertEqual(code, 0)
            self.assertIn("exit codes", out)
        code, out, _ = self.cli("--repo", prs=False)
        self.assertEqual(code, 2)

    def test_planted_programs_are_not_started(self):
        """A repo can hold a git.exe or a module of its own; neither may run."""
        self.b.add("a", True)
        for name in ("git.bat", "git.cmd", "gh.bat", "gh.cmd", "git", "gh"):
            write(f"{self.repo}/{name}", "@echo off\necho x > planted.txt\n" if "." in name else "#!/bin/sh\ntouch planted.txt\n")
            os.chmod(f"{self.repo}/{name}", 0o755)
        self.assertEqual(self.cli("report")[0], 0)
        self.cli("report", prs=False)
        self.assertFalse(os.path.exists(self.repo + "/planted.txt"))


class Forget(CommandLine):
    def test_forget(self):
        for name in ("old", "new"):
            write(self.b.add(name, False, pr=None) + "/.env.local", "KEY=1")
        self.branch("gone")
        self.b.age_branches()
        self.assertEqual(self.cli("clean", "--yes", "--wait", "--park", "14", "--branches")[0], 0)
        log, saved = self.repo + "/.git/worktree-trash/log.jsonl", self.repo + "/.git/worktree-trash/saved"
        self.assertEqual(len(os.listdir(saved)), 2)
        lines = [json.loads(line) for line in read(log).splitlines()]
        for r in lines:
            if r.get("path", "").endswith("old"):
                r["at"] -= 100 * 86400
        write(log, "".join(json.dumps(r) + "\n" for r in lines))
        self.assertEqual(self.cli("forget", "--older-than", "30", answer="no\n")[0], 3)
        self.assertEqual(len(os.listdir(saved)), 2)
        self.assertEqual(self.cli("forget", "--older-than", "30", answer="yes\n")[0], 0)
        self.assertEqual([n[:3] for n in os.listdir(saved)], ["new"])
        self.assertEqual(self.cli("restore", "old")[0], 1)
        self.assertEqual(self.cli("restore", "new")[0], 0)
        self.assertEqual(read(self.b.cases["new"]["path"] + "/.env.local"), "KEY=1")
        self.assertEqual(self.cli("forget", "--older-than", "0", "--yes")[0], 0)
        self.assertEqual(self.json("list")[1]["saved"], [])
        self.assertEqual(os.listdir(saved), [])  # also what was kept of the one that was brought back

    def test_link_in_saved_files_is_not_followed(self):
        write(self.b.add("a", False, pr=None) + "/.env.local", "KEY=1")
        self.assertEqual(self.cli("clean", "--yes", "--wait", "--park", "14")[0], 0)
        saved = self.repo + "/.git/worktree-trash/saved"
        link(os.path.join(saved, os.listdir(saved)[0], "out"), self.b.shared)
        self.assertEqual(self.cli("forget", "a", "--yes")[0], 0)
        self.assertEqual(os.listdir(saved), [])
        self.assertTrue(self.b.shared_is_whole())


class Private(CommandLine):
    def test_saved_files_are_for_the_owner_only(self):
        if WINDOWS:
            self.skipTest("Windows keeps the rights of the folder above")
        write(self.b.add("a", False, pr=None) + "/.env.local", "KEY=1")
        self.assertEqual(self.cli("clean", "--yes", "--wait", "--park", "14")[0], 0)
        self.assertEqual(os.stat(self.repo + "/.git/worktree-trash/saved").st_mode & 0o777, 0o700)
