"""Deleting merged branches and bringing them back."""

import os
import time
import unittest
from unittest import mock

import practice
from helpers import Case
from practice import git, write

from worktree_trash import branches
from worktree_trash.base import Problem
from worktree_trash.base import git as real_git


class BranchCase(Case):
    with_branches = True

    def go(self, days=40, **options):
        self.b.age_branches(days)
        return self.clean(**options)


class Branches(BranchCase):
    def test_merged_goes_and_comes_back_even_after_git_cleaned_up(self):
        t = self.branch("feat/x.y")
        git(self.repo, "config", "branch.feat/x.y.remote", "origin")
        git(self.repo, "config", "branch.feat/x.y.merge", "refs/heads/feat/x.y")
        self.go()
        self.assertEqual(self.branch_names(), {"main"})
        self.assertIsNone(real_git(self.repo, "config", "branch.feat/x.y.remote", ok=True))
        git(self.repo, "reflog", "expire", "--expire=now", "--all")
        git(self.repo, "gc", "-q", "--prune=now")
        branches.restore(self.repo, "feat/x.y")
        self.assertEqual(git(self.repo, "rev-parse", "refs/heads/feat/x.y"), t)
        self.assertEqual(git(self.repo, "config", "branch.feat/x.y.merge"), "refs/heads/feat/x.y")

    def test_not_merged_stays(self):
        self.branch("open", "OPEN")
        self.branch("closed", "CLOSED")
        self.branch("none", None)
        t = self.branch("more")
        git(self.repo, "update-ref", "refs/heads/more", self.commit(t, "after the merge"))
        self.branch("reopened")
        self.b.pull("reopened", "0" * 40, "OPEN")
        self.go()
        self.assertEqual(self.branch_names(), {"main", "open", "closed", "none", "more", "reopened"})

    def test_protected_names_stay(self):
        names = {"develop", "release/1.2", "staging", "mine/keep-1"}
        for n in names:
            self.branch(n)
        self.config.keep_branches = ["mine/keep-*"]
        self.go()
        self.assertEqual(self.branch_names(), {"main", *names})

    def test_used_lately_stays(self):
        self.branch("new")
        self.go(days=1)
        self.assertIn("new", self.branch_names())

    def test_in_use_stays(self):
        write(self.b.add("open-in-worktree", True) + "/app.txt", "unsaved")
        q = self.b.add("rebasing", True)
        write(git(q, "rev-parse", "--absolute-git-dir") + "/rebase-merge/head-name", "refs/heads/b/rebasing\n")
        git(q, "checkout", "-q", "--detach")
        self.branch("base-of-another")
        self.branch("child", None)
        git(self.repo, "config", "branch.child.remote", ".")
        git(self.repo, "config", "branch.child.merge", "refs/heads/base-of-another")
        git(self.repo, "checkout", "-q", "-b", "in-main-folder")
        self.go()
        stay = {"main", "b/open-in-worktree", "b/rebasing", "base-of-another", "child", "in-main-folder"}
        self.assertEqual(self.branch_names(), stay)

    def test_only_when_asked(self):
        self.branch("a")
        self.go(branches=False)
        self.assertIn("a", self.branch_names())


class BranchesTogether(BranchCase):
    def test_worktree_and_its_branch_come_back_together(self):
        p = self.b.add("a", True)
        h = self.head(p)
        git(self.repo, "config", "branch.b/a.remote", "origin")
        git(self.repo, "config", "branch.b/a.merge", "refs/heads/b/a")
        self.go()
        self.assertFalse(os.path.exists(p))
        self.assertEqual(self.branch_names(), {"main"})
        self.bring_back(p)
        now = (self.head(p), git(p, "branch", "--show-current"), git(p, "config", "branch.b/a.remote"))
        self.assertEqual((now, self.gone()), ((h, "b/a", "origin"), set()))

    def test_moved_between_check_and_delete(self):
        new = self.commit(self.branch("busy"), "just now")
        real = branches.add_log

        def add_log(repo, *records):
            git(self.repo, "update-ref", "refs/heads/busy", new)
            real(repo, *records)

        with mock.patch.object(branches, "add_log", add_log):
            self.go()
        self.assertEqual(git(self.repo, "rev-parse", "refs/heads/busy"), new)
        self.assertEqual([r["reason"] for r in self.result.problems], ["problem: changed just now"])

    def test_cut_off_before_the_delete(self):
        self.branch("a")
        with mock.patch.object(branches, "delete", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.go()
        self.assertIn("a", self.branch_names())
        self.assertEqual(self.gone(), set())
        self.go()
        self.assertEqual((self.branch_names(), self.gone()), ({"main"}, {"a"}))

    def test_odd_names_and_a_tag_with_the_same_name(self):
        t = {n: self.branch(n) for n in ("a&b'(1)%PATH%", "עברית/é", "same")}
        git(self.repo, "tag", "same", "main")
        self.go()
        self.assertEqual(self.branch_names(), {"main"})
        for n, commit in t.items():
            branches.restore(self.repo, n)
            self.assertEqual(git(self.repo, "rev-parse", "refs/heads/" + n), commit)
        with self.assertRaises(Problem):
            branches.restore(self.repo, "same")

    def test_deleted_twice_gives_the_newest(self):
        self.branch("a")
        self.go()
        t = self.branch("a", commits=2)
        self.go()
        branches.restore(self.repo, "a")
        self.assertEqual(git(self.repo, "rev-parse", "refs/heads/a"), t)

    def test_empty_or_broken_log(self):
        """git empties old logs. Then the date of the last commit counts, and here that is today."""
        for name, text in (("empty", ""), ("junk", "??\n")):
            self.branch(name)
            write(os.path.join(self.repo, ".git/logs/refs/heads", name), text)
        self.clean()
        self.assertEqual(self.branch_names(), {"main", "empty", "junk"})


class ManyBranches(BranchCase):
    def test_three_thousand(self):
        t = self.branch("first")
        git(self.repo, "pack-refs", "--all")
        file = os.path.join(self.repo, ".git", "packed-refs")
        head, *rows = practice.read(file).splitlines()
        rows = sorted(rows + [f"{t} refs/heads/n{i:04}" for i in range(3000)], key=lambda line: line.split()[-1])
        write(file, "\n".join([head, *rows]) + "\n")
        self.config.quiet_days = 0  # no log of their own, so the commit date counts, and that is today
        start = time.time()
        self.go()
        self.assertEqual(self.branch_names(), {"main"})
        self.assertLess(time.time() - start, 60)


if __name__ == "__main__":
    unittest.main()
