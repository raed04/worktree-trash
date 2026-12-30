"""Worktrees that do not hold everything git knows: a sparse checkout, and big files kept by Git LFS."""

import os
import shutil
import subprocess
import unittest

import practice
from helpers import Case
from practice import git, read, write

from worktree_trash import restore
from worktree_trash.base import Problem


def chosen(path):
    """The folders or patterns git was told to show, or None when it shows all."""
    on = subprocess.run(["git", "config", "core.sparseCheckout"], cwd=path, capture_output=True, text=True).stdout.strip()
    return git(path, "sparse-checkout", "list").splitlines() if on == "true" else None


def seen(path):
    """A main folder: everything but git's own files, which name the worktrees."""
    now = practice.picture(path)
    now["files"] = {k: v for k, v in now["files"].items() if not k.startswith(".git" + os.sep)}
    return now, chosen(path)


class Sparse(Case):
    park = 14

    def setUp(self):
        super().setUp()
        for name in ("a/1.txt", "a/2.txt", "b/1.txt", "b/2.txt", "c d/ü.txt"):
            write(f"{self.repo}/{name}", name)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "folders")
        git(self.repo, "update-ref", "refs/remotes/origin/main", "main")

    def round(self, path):
        """Put away and bring back: every file, the index and the choice must be the same."""
        before, choice, main = practice.picture(path), chosen(path), seen(self.repo)
        self.clean()
        self.assertFalse(os.path.exists(path), str(self.result))
        self.assertEqual(self.bring_back("w")["notes"], [])
        self.assertEqual(chosen(path), choice)
        self.assertEqual(practice.picture(path), before)
        self.assertEqual(seen(self.repo), main)

    def test_finished_one(self):
        p = self.b.add("w", True)
        git(p, "sparse-checkout", "set", "a")
        self.assertFalse(os.path.exists(p + "/b"))
        self.round(p)

    def test_unfinished_one_with_all_kinds_of_work(self):
        p = self.b.add("w", False, pr=None)
        git(p, "sparse-checkout", "set", "a", "c d")
        write(p + "/a/1.txt", "edited")
        os.remove(p + "/a/2.txt")
        write(p + "/a/staged.txt", "v1")
        git(p, "add", "a/staged.txt")
        write(p + "/a/staged.txt", "v2")
        write(p + "/new.txt", "new")
        write(p + "/.env.local", "KEY=1")
        self.round(p)

    def test_patterns(self):
        p = self.b.add("w", False, pr=None)
        git(p, "sparse-checkout", "set", "--no-cone", "/a/", "!/a/2.txt", "/c d/")
        self.assertFalse(os.path.exists(p + "/a/2.txt"))
        self.round(p)

    def test_own_file_outside_the_chosen_folders(self):
        p = self.b.add("w", False, pr=None)
        git(p, "sparse-checkout", "set", "a")
        write(p + "/b/1.txt", "mine")
        self.round(p)

    def test_all_shown_though_the_main_folder_shows_a_part(self):
        git(self.repo, "sparse-checkout", "set", "a")
        p = self.b.add("w", False, pr=None)
        git(p, "sparse-checkout", "disable")
        self.assertTrue(os.path.exists(p + "/b/1.txt"))
        self.round(p)

    def test_another_part_than_the_main_folder(self):
        git(self.repo, "sparse-checkout", "set", "a")
        p = self.b.add("w", False, pr=None)
        git(p, "sparse-checkout", "set", "b")
        self.round(p)

    def test_same_part_as_the_main_folder_with_staged_work(self):
        git(self.repo, "sparse-checkout", "set", "a")
        p = self.b.add("w", False, pr=None)
        git(p, "sparse-checkout", "set", "a")
        write(p + "/a/staged.txt", "v1")
        git(p, "add", "a/staged.txt")
        self.round(p)

    def test_a_hidden_edit_still_stays(self):
        p = self.b.add("w", False, pr=None)
        git(p, "sparse-checkout", "set", "a")
        git(p, "update-index", "--assume-unchanged", "a/1.txt")
        write(p + "/a/1.txt", "hidden")
        self.clean()
        self.assertEqual(self.reason(p), "git told to ignore edits: a/1.txt")

    def test_an_older_list_and_a_changed_one(self):
        p = self.b.add("w", False, pr=None)
        git(p, "sparse-checkout", "set", "a")
        self.clean()
        record = restore.waiting(self.repo)[0]
        for bad in ("a", {"cone": True, "lines": "a"}, {"cone": True, "lines": [1]}, {"lines": []}):
            with self.assertRaises(Problem):
                restore.check_record({**record, "sparse": bad})
        older = {k: v for k, v in record.items() if k != "sparse"}
        restore.restore(self.repo, older)
        self.assertEqual(read(p + "/b/1.txt"), "b/1.txt")


@unittest.skipUnless(shutil.which("git-lfs"), "needs Git LFS")
class BigFiles(Case):
    park = 14

    def setUp(self):
        super().setUp()
        git(self.repo, "lfs", "install", "--local")
        write(self.repo + "/.gitattributes", "*.bin filter=lfs diff=lfs merge=lfs -text\n")
        write(self.repo + "/old.bin", "old " * 500)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "big")
        git(self.repo, "update-ref", "refs/remotes/origin/main", "main")

    def commit_big(self, p):
        write(p + "/own.bin", "own " * 500)
        git(p, "add", ".")
        git(p, "commit", "-qm", "own")

    def test_on_a_branch(self):
        p = self.b.add("w", False, pr=None)
        self.commit_big(p)
        write(p + "/old.bin", "changed " * 500)
        write(p + "/new.bin", "new " * 500)
        before = practice.picture(p)
        self.clean()
        self.assertFalse(os.path.exists(p))
        self.bring_back("w")
        self.assertEqual(practice.picture(p), before)

    def test_on_no_branch(self):
        """`git lfs prune` deletes big files that only a commit without a branch names; it never looks at our refs."""
        p = self.b.add("w", False, pr=None)
        git(p, "checkout", "-q", "--detach")
        self.commit_big(p)
        self.clean()
        self.assertEqual(self.reason(p), "big file (Git LFS) only here: own.bin")

    def test_staged(self):
        p = self.b.add("w", False, pr=None)
        write(p + "/ü big.bin", "staged " * 500)
        git(p, "add", ".")
        self.clean()
        self.assertEqual(self.reason(p), "big file (Git LFS) only here: ü big.bin")

    def test_small_files_do_not_matter(self):
        p = self.b.add("w", False, pr=None)
        git(p, "checkout", "-q", "--detach")
        write(p + "/small.txt", "s")
        git(p, "add", ".")
        git(p, "commit", "-qm", "small")
        write(p + "/staged.txt", "s")
        git(p, "add", ".")
        self.clean()
        self.assertFalse(os.path.exists(p))
