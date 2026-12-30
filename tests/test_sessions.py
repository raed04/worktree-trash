"""Sessions that are open in the Claude desktop app, though nobody typed in them for weeks."""

import json
import os
import unittest
from unittest import mock

import practice
from helpers import Case
from practice import git, read, write

from worktree_trash import restore, sessions
from worktree_trash.base import WINDOWS, Problem
from worktree_trash.config import read_config

OPEN = "a session in the Claude app is open"


class OpenSession(Case):
    def test_a_quiet_one_keeps_its_worktree(self):
        a, b, c = (self.b.add(x, True) for x in "abc")
        self.b.session(a, field="worktreePath")
        self.b.session(b, isArchived=True)
        self.clean()
        self.assertEqual([os.path.exists(p) for p in (a, b, c)], [True, False, False])
        self.assertEqual(self.reason(a), OPEN)

    def test_also_when_it_would_be_put_away(self):
        a, b = self.b.add("a", False, pr=None), self.b.add("b", False, pr=None)
        self.b.session(a)
        self.clean(park=14)
        self.assertEqual([os.path.exists(p) for p in (a, b)], [True, False])
        self.assertEqual(self.reason(a), OPEN)

    def test_every_way_a_session_can_name_it(self):
        a, b, c, d, e = (self.b.add(x, True) for x in "abcde")
        self.b.session(os.path.join(a, "apps", "web"))
        self.b.session(self.repo, b, field="shellFolders")
        self.b.session(enteredWorktree={"path": c}, cwd=self.repo)
        self.b.session(d.upper() if WINDOWS else d + "/", field="originCwd")
        self.clean()
        self.assertEqual([os.path.exists(p) for p in (a, b, c, d, e)], [True, True, True, True, False])

    def test_one_in_the_main_folder_holds_nothing(self):
        a = self.b.add("a", True)
        self.b.session(self.repo)
        self.b.session(a + "-2")
        self.b.session(None, cwd="/home/me/elsewhere", worktreePath=None, shellFolders=None, enteredWorktree=None)
        self.clean()
        self.assertFalse(os.path.exists(a))

    def test_when_the_list_cannot_be_read_all_stay(self):
        a = self.b.add("a", True)
        write(a + "/node_modules/p/i.js")
        write(self.b.session(self.repo), '{"cwd": ')
        with mock.patch.object(sessions.time, "sleep"):
            self.clean()
        self.assertTrue(os.path.exists(a + "/node_modules/p/i.js"))
        self.assertIn("problem: cannot read the sessions of the Claude app: ", self.reason(a))

    def test_when_the_app_writes_it_in_a_new_way_all_stay(self):
        a = self.b.add("a", True)
        self.b.session(place=a)
        self.clean()
        self.assertTrue(os.path.exists(a))
        self.assertIn("problem: cannot read the sessions of the Claude app: ", self.reason(a))

    def test_a_folder_that_is_not_there(self):
        a = self.b.add("a", True)
        self.config.sessions = os.path.join(self.b.root, "typo")
        self.clean()
        self.assertIn("no such folder", self.reason(a))

    def test_it_can_be_turned_off(self):
        a = self.b.add("a", True)
        self.b.session(a)
        self.config.sessions = ""
        self.clean()
        self.assertFalse(os.path.exists(a))

    def test_its_packages_stay_too(self):
        a, b = (self.b.add(x, False, pr=None) for x in "ab")
        for p in (a, b):
            write(p + "/node_modules/p/i.js")
        self.b.session(a)
        self.clean()
        self.assertEqual([os.path.exists(p + "/node_modules") for p in (a, b)], [True, False])

    def test_a_session_that_changes_is_read_again(self):
        a = self.b.add("a", True)
        file = self.b.session(a)
        self.clean()
        self.assertTrue(os.path.exists(a))
        write(file, json.dumps({"cwd": a, "isArchived": True, "title": "done"}))
        self.clean()
        self.assertFalse(os.path.exists(a))


class WhereTheAppIs(unittest.TestCase):
    def test_it_is_found_by_itself(self):
        b = practice.Practice()
        self.addCleanup(b.close)
        for app in ("Claude", "Claude-3p", "Other"):
            write(os.path.join(b.root, app, "claude-code-sessions", "x", "y", "local_1.json"), json.dumps({"cwd": b.root}))
        with mock.patch.object(sessions, "homes", return_value=[b.root, os.path.join(b.root, "none")]):
            found = sessions.folders("auto")
        self.assertEqual([os.path.basename(os.path.dirname(f)) for f in found], ["Claude", "Claude-3p"])

    def test_nobody_has_the_app(self):
        with mock.patch.object(sessions, "homes", return_value=[os.path.join(os.path.dirname(__file__), "none")]):
            self.assertEqual(sessions.open_folders("auto"), set())

    def test_the_setting(self):
        b = practice.Practice()
        self.addCleanup(b.close)
        write(b.repo + "/worktree-trash.toml", 'sessions = "~/here"\n')
        with mock.patch.dict(os.environ):
            del os.environ["WORKTREE_TRASH_SESSIONS"]
            self.assertEqual(read_config(b.repo).sessions, os.path.expanduser("~/here"))
            os.unlink(b.repo + "/worktree-trash.toml")
            self.assertEqual(read_config(b.repo).sessions, "auto")
        self.assertEqual(read_config(b.repo).sessions, "")

    @unittest.skipUnless(WINDOWS, "Windows signs in to a computer that a path names")
    def test_a_shared_setting_cannot_name_another_computer(self):
        b = practice.Practice()
        self.addCleanup(b.close)
        write(b.repo + "/worktree-trash.toml", "sessions = '\\\\there\\x'\n")
        git(b.repo, "add", ".")
        with mock.patch.dict(os.environ):
            del os.environ["WORKTREE_TRASH_SESSIONS"]
            with self.assertRaisesRegex(Problem, "another computer"):
                read_config(b.repo)


class FolderIsThereAgain(Case):
    """The app makes the worktree of a session again when somebody goes on with it. The saved work belongs into it."""

    park = 14

    def put_away(self):
        p = self.path = self.b.add("a", False, pr=None)
        write(p + "/app.txt", "my edit\n")
        write(p + "/notes.md", "my notes")
        write(p + "/staged.txt", "staged")
        git(p, "add", "staged.txt")
        os.remove(p + "/keep.txt")
        write(p + "/.env.local", "KEY=mine")
        self.before = self.state()
        self.clean()
        self.assertFalse(os.path.exists(p))
        git(self.repo, "worktree", "add", "-q", p, "b/a")

    def state(self):
        files = {}
        for name in ("app.txt", "notes.md", "staged.txt", "keep.txt", ".env.local"):
            full = os.path.join(self.path, name)
            files[name] = "a folder" if os.path.isdir(full) else read(full)
        status, branch = git(self.path, "status", "--porcelain", "--ignored"), git(self.path, "branch", "--show-current")
        return files, status, self.head(self.path), branch

    def test_all_comes_back_into_it(self):
        self.put_away()
        self.bring_back("a")
        self.assertEqual(self.state(), self.before)
        self.assertEqual(restore.waiting(self.repo), [])

    def test_the_same_private_file_is_there_already(self):
        self.put_away()
        write(self.path + "/.env.local", "KEY=mine")
        write(self.path + "/node_modules/p/i.js", "new")
        self.bring_back("a")
        self.assertEqual(self.state()[0], self.before[0])
        self.assertEqual(read(self.path + "/node_modules/p/i.js"), "new")

    def test_new_work_in_it_is_never_written_over(self):
        for name, text in ((".env.local", "KEY=other"), ("app.txt", "newer edit\n"), ("notes.md/deeper.txt", "new")):
            with self.subTest(name):
                self.setUp()
                self.put_away()
                write(f"{self.path}/{name}", text)
                now = self.state()
                with self.assertRaisesRegex(Problem, "has work of its own: " + name.replace(".", r"\.")):
                    self.bring_back("a")
                self.assertEqual((self.state(), read(f"{self.path}/{name}")), (now, text))
                self.assertEqual(len(restore.waiting(self.repo)), 1)

    def test_new_files_beside_the_saved_ones_stay(self):
        self.put_away()
        write(self.path + "/extra.txt", "new")
        write(self.path + "/local/data.csv", "new")
        self.bring_back("a")
        self.assertEqual(self.state()[0], self.before[0])
        self.assertEqual([read(f"{self.path}/{f}") for f in ("extra.txt", "local/data.csv")], ["new", "new"])

    def test_on_another_branch(self):
        self.put_away()
        git(self.path, "checkout", "-q", "-b", "session-2")
        self.assertEqual(self.bring_back("a")["notes"], ["it was made again on session-2 and stays there"])
        self.assertEqual(self.state()[:3], self.before[:3])

    def test_in_the_middle_of_a_merge(self):
        self.put_away()
        write(os.path.join(git(self.path, "rev-parse", "--absolute-git-dir"), "MERGE_HEAD"), self.head(self.path) + "\n")
        with self.assertRaisesRegex(Problem, "unfinished git operation"):
            self.bring_back("a")

    def test_new_commits_in_it(self):
        self.put_away()
        git(self.path, "commit", "-q", "--allow-empty", "-m", "went on")
        now = self.state()
        with self.assertRaisesRegex(Problem, "another commit"):
            self.bring_back("a")
        self.assertEqual(self.state(), now)

    def test_it_can_be_tried_again(self):
        self.put_away()
        real, calls = restore.copy, []

        def copy(a, b):
            calls.append(a)
            if len(calls) == 3:
                raise OSError("disk full")
            real(a, b)

        with mock.patch.object(restore, "copy", copy), self.assertRaises(OSError):
            self.bring_back("a")
        self.assertTrue(os.path.isdir(self.path))
        self.bring_back("a")
        self.assertEqual(self.state(), self.before)
