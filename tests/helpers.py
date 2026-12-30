"""What the test classes share."""

import os
import unittest

import practice

from worktree_trash import branches, clean, restore
from worktree_trash.config import Config


def who_may_read(path):
    """The users in the rights of a Windows folder. Windows writes "LA" for its first administrator, where GitHub runs."""
    from worktree_trash import windows

    who = {a.rstrip(")").split(";")[-1] for a in windows.who_may_read(path).split("(")[1:]}
    return {windows._me() if a == "LA" and windows._me().endswith("-500") else a for a in who}


class Case(unittest.TestCase):
    """One fresh practice repo per test."""

    park = None
    with_branches = False

    def setUp(self):
        self.b = practice.Practice()
        self.addCleanup(self.b.close)
        self.repo = self.b.repo
        self.config = Config(chats=self.b.chats, sessions=self.b.sessions)

    def clean(self, **options):
        self.b.finish()
        options = clean.Options(**{"park": self.park, "branches": self.with_branches, **options})
        self.result = clean.run(self.repo, options, self.config, pulls=self.b.pulls)
        return self.result

    def bring_back(self, name):
        return restore.restore(self.repo, restore.find(self.repo, name)[1])

    def head(self, path):
        return practice.git(path, "rev-parse", "HEAD")

    def reason(self, path):
        return next(r["reason"] for r in self.result.worktrees if os.path.exists(r["path"]) and os.path.samefile(r["path"], path))

    def branch(self, name, pr="MERGED", commits=1, base="main", merge_commit=None):
        """A branch with commits of its own and no worktree."""
        tip = practice.git(self.repo, "rev-parse", "refs/heads/main")
        for i in range(commits):
            tip = self.commit(tip, f"{name} {i}")
        practice.git(self.repo, "branch", name, tip)
        if pr:
            self.b.pull(name, tip, pr, base, merge_commit)
        return tip

    def commit(self, parent, text):
        return practice.git(self.repo, "commit-tree", "-p", parent, "-m", text, parent + "^{tree}")

    def branch_names(self):
        return set(practice.git(self.repo, "for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads").split("\n"))

    def gone(self):
        return set(branches.gone(self.repo))
