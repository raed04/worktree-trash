"""A copy or a worktree-trash.toml that somebody else has changed may not run anything or touch what is outside the new repo."""

import hashlib
import json
import os
import unittest
from unittest import mock

import practice
from practice import git, read, write
from test_backup import Copying

from worktree_trash import base, keep, remove, restore, saved
from worktree_trash.base import WINDOWS, Problem, notes
from worktree_trash.config import read_config

SHA = "a" * 40


class Tampered(Copying):
    def setUp(self):
        super().setUp()
        self.wt = self.b.add("a", False, pr=None)
        write(self.wt + "/.env.local", "KEY=1")
        self.theirs, self.mark = self.b.root + "/theirs", self.b.root + "/planted"
        write(self.theirs + "/precious.txt", "precious")

    def index(self, change):
        file = os.path.join(self.report.copy, "index.json")
        index = json.loads(read(file))
        change(index)
        write(file, json.dumps(index))

    def plant(self, text):
        """A file in the copy, as whoever changed it would add one. Returns its entry for the index."""
        name = "files/" + hashlib.sha256(text.encode()).hexdigest()
        with open(os.path.join(self.report.copy, *name.split("/")), "wb") as f:
            f.write(text.encode())
        return [name, len(text), 1_700_000_000_000_000_000, 0o644, 0]

    def note(self, **more):
        """One removed worktree in the list of the copy."""
        record = {
            "id": "abc",
            "path": self.repo + "/old",
            "head": git(self.repo, "rev-parse", "HEAD").strip(),
            "branch": "",
            "at": 1,
        }
        record |= {"parked": False, "saved": "", "index": "", "deleted": [], "ends": [], "links": [], "packs": []} | more

        def change(index):
            index["notes"]["log.jsonl"] = self.plant(json.dumps(record) + "\n")
            index["places"].setdefault(record["path"], "old")

        self.index(change)

    def nothing_happened(self):
        self.assertEqual(read(self.theirs + "/precious.txt"), "precious")
        self.assertFalse(os.path.exists(self.mark))

    def refused(self, words="the copy names"):
        with self.assertRaisesRegex(Problem, words):
            self.restore()
        self.assertFalse(os.path.exists(self.back))
        self.nothing_happened()

    def test_name_of_a_remote_is_not_an_option(self):
        self.copy()
        name = f"--upload-pack=echo x > '{self.mark}' ;"
        self.index(
            lambda i: i["settings"].extend([[f"remote.{name}.url", self.remote], [f"remote.{name}.fetch", "+refs/*:refs/x/*"]])
        )
        self.refused()

    def test_names_that_reach_the_folder_of_git(self):
        self.copy()
        names = [".git/hooks/x", "./.git/hooks/x", ".GIT/hooks/x", ".git", "a//b", "a/../b", "/x", ".g\u200cit/hooks/x"]
        if WINDOWS:
            names += [".git. /x", "git~1/hooks/x", "... /x"]
        for name in names:  # every name in a file; the other kinds go through the same check, so one name is enough
            changes = (
                lambda i, n=name: i["worktrees"][1]["files"].update({n: self.plant("x")}),
                lambda i, n=name: i["worktrees"][1]["deleted"].append(n),
                lambda i, n=name: i["worktrees"][1]["folders"].append(n),
                lambda i, n=name: i["worktrees"][1]["links"].update({n: ["app.txt", "file"]}),
            )
            for change in changes if name == names[0] else changes[:1]:
                file = os.path.join(self.report.copy, "index.json")
                good = read(file)
                self.index(change)
                with self.subTest(name=name):
                    self.refused()
                write(file, good)

    @unittest.skipUnless(WINDOWS, "fine names elsewhere")
    def test_names_that_windows_reads_in_another_way(self):
        """A Mac can have a file called "a:b", so the rest still comes back."""
        self.copy()
        names = [".git::$INDEX_ALLOCATION/hooks/x", ".git\\hooks\\x", "..\\..\\theirs\\precious.txt", "C:x", "app.txt:b"]
        for kind, value in (("files", None), ("deleted", None), ("folders", None), ("links", ["app.txt", "file"])):
            file = os.path.join(self.report.copy, "index.json")
            good = read(file)

            def change(index, kind=kind, value=value):
                there = index["worktrees"][1][kind]
                there.extend(names) if isinstance(there, list) else there.update({n: value or self.plant("x") for n in names})

            self.index(change)
            with self.subTest(kind=kind):
                self.assertEqual(len(self.restore().problems), len(names))
                self.assertEqual(read(self.moved(self.wt) + "/.env.local"), "KEY=1")
                self.assertFalse(os.path.exists(self.back + "/.git/hooks/x"))
                self.nothing_happened()
            practice.remove.wipe(self.back)
            base.common.cache_clear()
            write(file, good)

    def test_values_that_are_no_commit_or_branch(self):
        self.copy()
        file = os.path.join(self.report.copy, "index.json")
        good = read(file)
        for change in (
            lambda i: i["worktrees"][1].update(index=f"--index-output={self.theirs}/precious.txt"),
            lambda i: i["worktrees"][1].update(head="--force"),
            lambda i: i["worktrees"][1].update(branch="--force"),
            lambda i: i["worktrees"][1]["hidden"].update({"app.txt": "index-info"}),
            lambda i: i["refs"].update({"refs/heads/x\ndelete refs/heads/main": SHA}),
            lambda i: i["refs"].update({"refs/heads/-x": i["worktrees"][1]["head"]}),
            lambda i: i["tags"].update({"refs/tags/x": "--x"}),
            lambda i: i["stash"].append(["--x", "text"]),
            lambda i: i.update(form="sha1 --template=x"),
        ):
            self.index(change)
            self.refused()
            write(file, good)

    def test_only_the_list_and_the_saved_files_come_back(self):
        self.copy()
        plan = json.dumps({"id": "abc", "path": self.b.root + "/nowhere", "away": self.theirs})
        file = os.path.join(self.report.copy, "index.json")
        good = read(file)
        for name in (
            "moving/abc.json",
            "auto.json",
            "lock",
            "saved",
            "saved/abc",
            "saved/abc/.git/config",
            "saved/../moving/a.json",
        ):
            self.index(lambda i, n=name: i["notes"].update({n: self.plant(plan)}))
            with self.subTest(name=name):
                self.refused()
            write(file, good)

    def test_a_removed_worktree_with_names_outside(self):
        self.copy()
        file = os.path.join(self.report.copy, "index.json")
        good = read(file)
        for bad in (
            {"deleted": ["../../theirs/precious.txt"]},
            {"packs": ["../../theirs/node_modules"]},
            {"links": [["../../planted", "app.txt", "file"]]},
            {"saved": "../../.."},
            {"id": "../abc"},
            {"head": "--force"},
            {"index": "--index-output=x"},
            {"branch": "--force"},
            {"path": self.theirs + "/old"},
            {"deleted": "app.txt"},
        ):
            self.note(**bad)
            if "path" in bad:
                self.index(lambda i: i["places"].update({self.theirs + "/old": "../theirs/old"}))
            with self.subTest(**bad):
                back = self.restore()
                self.assertEqual(restore.waiting(self.back), [])
                self.assertIn("left out", " ".join(back.problems))
                self.nothing_happened()
            practice.remove.wipe(self.back)
            base.common.cache_clear()
            write(file, good)

    def test_an_honest_list_still_comes_back(self):
        self.copy()
        self.note(deleted=["app.txt"])
        self.assertEqual(self.restore().problems, [])
        path = saved.bring_back(self.back, "old", None, install=False)["path"]
        self.assertEqual((os.path.exists(path + "/app.txt"), os.path.exists(path + "/keep.txt")), (False, True))


class OwnList(Copying):
    """The same names in the list of this repo, whatever put them there."""

    def setUp(self):
        super().setUp()
        self.theirs = self.b.root + "/theirs"
        write(self.theirs + "/precious.txt", "precious")

    def record(self, **more):
        head = git(self.repo, "rev-parse", "HEAD").strip()
        record = {
            "id": "abc",
            "path": self.repo + "/old",
            "head": head,
            "branch": "",
            "at": 1,
            "parked": False,
            "saved": "",
            "index": "",
        }
        return record | {"deleted": [], "ends": [], "links": [], "packs": []} | more

    def test_restore_stays_in_its_folder(self):
        for bad in (
            {"deleted": ["../../theirs/precious.txt"]},
            {"packs": ["../../theirs"]},
            {"links": [["../new", "x", "folder"]]},
        ):
            with self.assertRaisesRegex(Problem, "outside"):
                restore.restore(self.repo, self.record(**bad))
            self.assertEqual((os.path.exists(self.repo + "/old"), os.path.exists(self.repo + "/new")), (False, False))
            self.assertEqual(read(self.theirs + "/precious.txt"), "precious")

    def test_saved_files_cannot_replace_the_link_to_git(self):
        write(notes(self.repo, "saved", "abc", ".git"), "gitdir: " + self.theirs)
        with self.assertRaisesRegex(Problem, "git itself"):
            restore.restore(self.repo, self.record(saved="abc"))

    @unittest.skipIf(WINDOWS, "git on Windows does not make links")
    def test_nothing_is_deleted_behind_a_link_of_the_commit(self):
        os.symlink(self.theirs, self.repo + "/two")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "link")
        restore.restore(self.repo, self.record(deleted=["two/precious.txt"], links=[["two/new", "x", "file"]]))
        self.assertEqual(os.listdir(self.theirs), ["precious.txt"])

    def test_only_folders_that_we_moved_are_deleted(self):
        keep.prepare(self.repo)
        os.makedirs(notes(self.repo, "away"), exist_ok=True)  # Linux finds "away/.." only when "away" is there
        base.add_log(self.repo, self.record(path=self.b.root + "/nowhere"))
        for away in (self.theirs, self.repo, notes(self.repo, "saved"), notes(self.repo, "away", "..", "saved")):
            write(
                notes(self.repo, "moving", "abc.json"), json.dumps({"id": "abc", "path": self.b.root + "/nowhere", "away": away})
            )
            remove.sweep(self.repo)
            self.assertTrue(os.path.exists(away), away)
        self.assertEqual(read(self.theirs + "/precious.txt"), "precious")


class Settings(Copying):
    def test_names_cannot_send_codes_to_the_terminal(self):
        self.assertEqual(base.shown("a\x1b[2Jb\r\x9b1A\u202ec\nü"), "a?[2Jb??1A?c\nü")

    @unittest.skipUnless(WINDOWS, "only Windows signs in by itself")
    def test_shared_settings_cannot_name_a_computer(self):
        for chats in ("\\\\server\\share", "//server/share", "\\/server/share", "\\\\?\\UNC\\server\\share"):
            write(self.repo + "/worktree-trash.toml", f"chats = '{chats}'")
            self.assertEqual(read_config(self.repo).chats, chats)  # my own file: my choice
            git(self.repo, "add", "worktree-trash.toml")
            with self.assertRaisesRegex(Problem, "shared through git"):
                read_config(self.repo)
            git(self.repo, "rm", "-qf", "worktree-trash.toml")

    @unittest.skipUnless(WINDOWS, "Windows looks into the current folder first")
    def test_npm_of_the_project_is_not_started(self):
        folder, tools, mark = self.b.root + "/project", self.b.root + "/tools", self.b.root + "/planted"
        write(folder + "/package-lock.json", "{}")
        write(folder + "/npm.bat", f'@echo x> "{mark}"\n')
        write(tools + "/npm.cmd", "@node\n")
        write(folder + "/node.bat", f'@echo x> "{mark}"\n')
        write(tools + "/node.bat", "@exit /b 0\n")
        with mock.patch.dict(os.environ, PATH=os.path.normpath(tools) + os.pathsep + os.environ["PATH"]):
            os.environ.pop("NoDefaultCurrentDirectoryInExePath", None)
            self.assertEqual(restore.install(folder, ["node_modules"], lambda text: None), [])
        self.assertFalse(os.path.exists(mark))


del Copying

if __name__ == "__main__":
    unittest.main()
