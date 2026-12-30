"""The copy on another disk, and the way back when the first disk is gone."""

import collections
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from unittest import mock

import practice
from helpers import who_may_read
from practice import git, link, read, write
from test_cli import CommandLine

from worktree_trash import auto, backup, base, cli, restore
from worktree_trash.base import WINDOWS, Problem, key
from worktree_trash.config import Config, read_config

Usage = collections.namedtuple("Usage", "total used free")


class Copying(CommandLine):
    def setUp(self):
        super().setUp()
        self.disk, self.back = os.path.join(self.b.root, "disk"), os.path.join(self.b.root, "back")
        os.makedirs(self.disk)
        self.remote = os.path.join(self.b.root, "remote.git")
        git(self.b.root, "init", "-q", "--bare", "-b", "main", self.remote)
        git(self.repo, "remote", "add", "origin", self.remote)
        git(self.repo, "push", "-q", "-u", "origin", "main")

    def copy(self, **more):
        config = read_config(self.repo)
        config.chats = self.b.chats
        self.report = backup.run(self.repo, self.disk, config, **more)
        self.assertEqual(self.report.problems, [])
        return self.report

    def files(self, folder=None):
        top = folder or self.disk
        files = [os.path.join(d, f) for d, _, fs in os.walk(top) for f in fs]
        return {os.path.relpath(f, top): os.stat(f).st_mtime_ns for f in files}

    def objects(self):
        return {n for n in self.files() if n.endswith(".bundle") or os.sep + "files" + os.sep in n}

    def lose_the_disk(self):
        """Only the remote and the copy are left."""
        self.b.stop_programs()
        base.common.cache_clear()
        practice.remove.wipe(self.repo)
        self.assertFalse(os.path.exists(self.repo))

    def restore(self):
        return backup.restore_to(self.disk, self.back)

    def moved(self, path):
        return self.back + path[len(self.repo) :]

    def unfinished(self):
        """Every kind of thing that exists only here. {worktree: what it looks like}"""
        p = self.b.add("a", False, pr=None)
        write(p + "/s.txt", "staged v1")
        git(p, "add", "s.txt")
        write(p + "/s.txt", "then edited")
        write(p + "/app.txt", "edited")
        os.remove(p + "/keep.txt")
        git(p, "rm", "-q", "a0.txt")
        write(p + "/new dir/ü.md", "untracked")
        write(p + "/.env.local", "KEY=1")
        write(p + "/local/deep/d.sqlite", "rows")
        d = self.b.add("detached", False, pr=None)
        git(d, "checkout", "-q", "--detach")
        git(d, "commit", "-q", "--allow-empty", "-m", "on no branch")
        write(self.repo + "/.env", "MAIN=1")
        write(self.repo + "/app.txt", "edited in the main folder")
        return {x: practice.picture(x) for x in (p, d, self.repo)}

    def same(self, before, path):
        now = practice.picture(self.moved(path))
        for part in now:
            self.assertEqual(now[part], before[path][part], f"{path}: {part}")


class WayBack(Copying):
    def test_all_comes_back_when_the_disk_is_gone(self):
        before = self.unfinished()
        pushed = self.branch("pushed", pr=None)
        git(self.repo, "push", "-q", "origin", "pushed")
        only = self.branch("only-here", pr=None, commits=3)
        git(self.repo, "tag", "-a", "mine", "-m", "a tag", only)
        git(self.repo, "tag", "on-main", "main")
        stashed = self.b.add("stashed", False, pr=None)
        for text in ("one", "two"):
            write(stashed + "/app.txt", text)
            git(stashed, "stash", "push", "-q", "-m", text)
        parked = self.b.add("parked", False, pr=None)
        write(parked + "/.env.local", "KEY=parked")
        write(parked + "/app.txt", "parked edit")
        was_parked = practice.picture(parked)
        outside = self.b.add("outside", False, pr=None, folder="../../../outside")
        write(outside + "/note.txt", "far away")
        self.clean(park=14, only={base.key(parked)})
        self.assertFalse(os.path.exists(parked))
        stash = git(self.repo, "stash", "list")
        untouched = self.files(self.repo)
        self.copy()
        self.assertEqual(self.files(self.repo), untouched, "a copy must not write into the repo")
        self.lose_the_disk()
        practice.remove.wipe(outside)
        back = self.restore()
        self.assertEqual(back.problems, [])
        for path in before:
            if path != self.repo:
                self.same(before, path)
        self.assertEqual(read(self.back + "/.env"), "MAIN=1")
        self.assertEqual(read(self.back + "/app.txt"), "edited in the main folder")
        self.assertEqual(git(self.back, "status", "--porcelain"), "M app.txt")
        for name, commit in {"pushed": pushed, "only-here": only, "mine^{commit}": only}.items():
            self.assertEqual(git(self.back, "rev-parse", name), commit)
        self.assertEqual(git(self.back, "cat-file", "-t", "mine"), "tag")
        self.assertEqual(git(self.back, "rev-parse", "on-main"), git(self.back, "rev-parse", "main"))
        self.assertEqual(git(self.back, "stash", "list"), stash)
        self.assertEqual(read(self.back + "/.worktrees/outside/note.txt"), "far away")
        self.assertEqual(git(self.back, "for-each-ref", "refs/copy"), "")
        self.assertEqual(git(self.back, "fsck", "--connectivity-only", "--no-dangling"), "")
        self.assertEqual(git(self.back, "config", "branch.main.remote"), "origin")
        # and worktree-trash's own kept worktree: the usual command, in the new repo
        self.assertEqual([r["branch"] for r in restore.waiting(self.back)], ["b/parked"])
        restore.restore(self.back, restore.find(self.back, "parked")[1])
        self.assertEqual(practice.picture(self.moved(parked)), was_parked)

    def test_branch_of_the_remote_was_deleted(self):
        """This repo still believes that origin has the branch. The copy must not rely on it."""
        tip = self.branch("squashed", pr=None, commits=2)
        git(self.repo, "push", "-q", "origin", "squashed")
        git(self.remote, "branch", "-D", "squashed")
        git(self.remote, "gc", "-q", "--prune=now")
        self.copy()
        self.lose_the_disk()
        self.restore()
        self.assertEqual(git(self.back, "rev-parse", "squashed"), tip)

    def test_many_small_copies_and_one_big_again(self):
        path = self.b.add("a", False, pr=None)
        with mock.patch.object(backup, "MANY", 4):
            for i in range(7):
                write(path + "/n.txt", str(i))
                git(path, "add", "-A")
                git(path, "commit", "-qm", str(i))
                self.copy()
                self.assertLessEqual(sum(n.endswith(".bundle") for n in self.files()), 4)
        head = self.head(path)
        self.lose_the_disk()
        self.restore()
        self.assertEqual((self.head(self.moved(path)), read(self.moved(path) + "/n.txt")), (head, "6"))

    def test_without_a_remote(self):
        git(self.repo, "remote", "remove", "origin")
        before = self.unfinished()
        self.copy()
        self.lose_the_disk()
        practice.remove.wipe(self.remote)
        self.assertEqual(self.restore().problems, [])
        for path in before:
            if path != self.repo:
                self.same(before, path)
        self.assertEqual(read(self.back + "/.env"), "MAIN=1")

    def test_odd_contents(self):
        """Links, a clone inside, a hidden edit, a folder that became a file, and files in package folders."""
        write(self.repo + "/thing/x.txt")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "thing")
        p = self.b.add("a", False, pr=None)
        shutil.rmtree(p + "/thing")
        write(p + "/thing", "a file now")
        link(p + "/node_modules", self.b.shared + "/node_modules")
        git(p, "update-index", "--skip-worktree", "keep.txt")
        write(p + "/keep.txt", "hidden edit")
        os.makedirs(p + "/local/clone")
        git(p + "/local/clone", "init", "-q")
        write(p + "/local/clone/s.py", "code")
        git(p + "/local/clone", "add", ".")
        git(p + "/local/clone", "commit", "-qm", "x")
        q = self.b.add("b", False, pr=None)
        write(q + "/node_modules/p/i.js", "package")
        write(q + "/node_modules/.env", "KEY=2")
        write(q + "/.next/cache", "cache")
        before = {p: practice.picture(p)}
        clone = self.head(p + "/local/clone")
        self.copy()
        self.lose_the_disk()
        self.assertEqual(self.restore().problems, [])
        self.same(before, p)
        self.assertEqual(self.head(self.moved(p) + "/local/clone"), clone)
        self.assertIn("S keep.txt", git(self.moved(p), "ls-files", "-v"))
        self.assertEqual(read(self.moved(q) + "/node_modules/.env"), "KEY=2")
        self.assertFalse(os.path.exists(self.moved(q) + "/node_modules/p") or os.path.exists(self.moved(q) + "/.next"))
        self.assertTrue(self.b.shared_is_whole())

    @unittest.skipIf(WINDOWS, "git on Windows does not make links")
    def test_nothing_is_written_through_a_link(self):
        write(self.b.root + "/theirs/x.txt", "theirs")
        os.symlink(self.b.root + "/theirs", self.repo + "/two")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "link")
        p = self.b.add("a", False, pr=None)
        os.remove(p + "/two")
        write(p + "/two/x.txt", "mine")
        os.symlink("app.txt", p + "/new-link")
        before = {p: practice.picture(p)}
        self.copy()
        self.lose_the_disk()
        self.restore()
        self.same(before, p)
        self.assertEqual(read(self.b.root + "/theirs/x.txt"), "theirs")

    def test_bare_repo(self):
        bare, tree = os.path.join(self.b.root, "bare.git"), os.path.join(self.b.root, "tree")
        git(self.b.root, "clone", "-q", "--bare", self.remote, bare)
        git(bare, "worktree", "add", "-q", "-b", "mine", tree)
        git(bare, "worktree", "add", "-q", "--detach", bare + "/inner")
        git(tree, "commit", "-q", "--allow-empty", "-m", "only here")
        write(tree + "/.env.local", "KEY=1")
        write(bare + "/inner/app.txt", "edited")
        head = self.head(tree)
        self.assertEqual(backup.run(bare, self.disk, self.config).problems, [])
        practice.remove.wipe(bare)
        practice.remove.wipe(tree)
        self.assertEqual(self.restore().problems, [])
        self.assertEqual(git(self.back, "rev-parse", "--is-bare-repository"), "true")
        self.assertEqual(self.head(self.back + "/.worktrees/tree"), head)
        self.assertEqual(read(self.back + "/.worktrees/tree/.env.local"), "KEY=1")
        self.assertEqual(read(self.back + "/inner/app.txt"), "edited")

    def test_repo_inside_and_submodule(self):
        lib = os.path.join(self.b.root, "lib")
        git(self.b.root, "init", "-q", lib)
        git(lib, "commit", "-q", "--allow-empty", "-m", "lib")
        p, q = self.b.add("a", False, pr=None), self.b.add("b", False, pr=None)
        shutil.copytree(lib, p + "/lib")
        git(p + "/lib", "commit", "-q", "--allow-empty", "-m", "only here")
        git(p, "add", "lib")
        git(p, "commit", "-qm", "with lib")
        git(q, "-c", "protocol.file.allow=always", "submodule", "add", "-q", lib, "sub")
        head = self.head(p + "/lib")
        self.assertRegex(" ".join(self.copy().warnings), "sub is a submodule: its own commits are not in the copy")
        self.lose_the_disk()
        self.assertEqual(self.restore().problems, [])
        self.assertEqual(self.head(self.moved(p) + "/lib"), head)

    def test_hooks_are_not_switched_on(self):
        write(self.repo + "/.git/hooks/post-checkout", "#!/bin/sh\ntouch planted\n")
        os.chmod(self.repo + "/.git/hooks/post-checkout", 0o755)
        write(self.repo + "/.git/info/exclude", "private/\n")
        write(self.repo + "/private/x.txt", "mine")
        self.copy()
        self.lose_the_disk()
        back = self.restore()
        self.assertFalse(os.path.exists(self.back + "/.git/hooks/post-checkout") or os.path.exists(self.back + "/planted"))
        self.assertIn("planted", read(self.back + "/.git/worktree-trash/old/hooks/post-checkout"))
        self.assertIn("not switched on", " ".join(back.notes))
        self.assertEqual((git(self.back, "status", "--porcelain"), read(self.back + "/private/x.txt")), ("", "mine"))

    def test_damage_is_seen(self):
        write(self.b.add("a", False, pr=None) + "/.env.local", "KEY=secret")
        self.copy()
        env = next(n for n in self.objects() if n.endswith("-.env.local"))
        good = read(os.path.join(self.disk, env))
        write(os.path.join(self.disk, env), "KEY=sEcret")
        back = self.restore()
        self.assertRegex(back.problems[0], "damaged")
        practice.remove.wipe(self.back)
        write(os.path.join(self.disk, env), good)
        bundle = os.path.join(self.disk, next(n for n in self.objects() if n.endswith(".bundle")))
        with open(bundle, "rb+") as f:
            f.seek(-30, 2)
            f.write(b"xxxx")
        with self.assertRaisesRegex(Problem, "damaged"):
            backup.check_pack(bundle)
        with self.assertRaisesRegex(Problem, "damaged"):
            self.restore()
        self.assertFalse(os.path.exists(self.back))

    def test_only_into_an_empty_folder(self):
        self.copy()
        write(self.back + "/mine.txt", "mine")
        with self.assertRaisesRegex(Problem, "not an empty folder"):
            self.restore()
        os.remove(self.back + "/mine.txt")
        with mock.patch.object(backup.Back, "bring_notes", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.restore()
        self.assertEqual(os.listdir(self.back), [])
        self.restore()
        self.assertEqual(read(self.back + "/app.txt"), "base\n")

    def test_a_copy_that_was_tampered_with(self):
        write(self.b.add("a", False, pr=None) + "/.env.local", "KEY=1")
        self.copy()
        file = os.path.join(self.report.copy, "index.json")
        good = read(file)
        for name in ("../../evil", ".git/hooks/post-checkout", ".git", "/tmp/evil"):
            index = json.loads(good)
            index["worktrees"][1]["files"] = {name: next(iter(index["worktrees"][1]["files"].values()))}
            write(file, json.dumps(index))
            with self.assertRaisesRegex(Problem, "the copy names a file"):
                self.restore()
            self.assertFalse(os.path.exists(self.back))
        index = json.loads(good)
        index["settings"].append(["core.fsmonitor", "touch planted"])
        write(file, json.dumps(index))
        self.restore()
        self.assertNotIn("fsmonitor", read(self.back + "/.git/config"))


class Again(Copying):
    def test_second_run_adds_only_what_is_new(self):
        self.unfinished()
        first = self.copy()
        self.assertGreater(first.files, 3)
        self.assertGreater(first.commits, 1)
        age(self.repo)
        self.copy()
        before = self.files()
        again = self.copy()
        self.assertEqual((again.files, again.commits, again.bytes), (0, 0, 0))
        after = self.files()
        for times in (before, after):
            times.pop(next(n for n in times if n.endswith("index.json")))
        self.assertEqual(after, before)
        write(self.b.cases["a"]["path"] + "/.env.local", "KEY=2")
        again = self.copy()
        self.assertEqual((again.files, again.commits), (1, 0))
        self.assertEqual(sum(n.endswith("-.env.local") for n in self.objects()), 1)  # the old one is gone now

    def test_unchanged_files_are_not_read_again(self):
        self.unfinished()
        age(self.repo)
        self.copy()
        with mock.patch.object(backup.Store, "add", side_effect=AssertionError("read again")):
            self.copy()

    def test_last_good_copy_survives_a_run_that_fails(self):
        path = self.b.add("a", False, pr=None)
        write(path + "/.env.local", "KEY=old")
        self.copy()
        before = self.files()
        write(path + "/.env.local", "KEY=new")
        git(path, "commit", "-q", "--allow-empty", "-m", "new")
        for place in ("_scratch", "check_pack", "main_branches"):
            with mock.patch.object(backup, place, side_effect=OSError("unplugged")), self.assertRaises(OSError):
                self.copy()
            self.assertLessEqual(before.items(), self.files().items())
        with mock.patch.object(backup.Store, "clean", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.copy()
        self.lose_the_disk()
        self.restore()
        self.assertEqual(read(self.moved(path) + "/.env.local"), "KEY=new")

    def test_missing_piece_is_written_again(self):
        write(self.b.add("a", False, pr=None) + "/.env.local", "KEY=1")
        self.copy()
        want = self.objects()
        for name in want:
            os.remove(os.path.join(self.disk, name))
        self.copy()
        self.assertEqual({os.path.splitext(n)[1] for n in self.objects()}, {os.path.splitext(n)[1] for n in want})
        self.assertEqual(len(self.objects()), len(want))
        self.lose_the_disk()
        self.assertEqual(self.restore().problems, [])

    def test_worktree_on_a_disk_that_is_not_there_now(self):
        path = self.b.add("usb", False, pr=None)
        git(path, "checkout", "-q", "--detach")
        git(path, "commit", "-q", "--allow-empty", "-m", "on the stick")
        write(path + "/.env.local", "KEY=1")
        head = self.head(path)
        self.copy()
        os.rename(path, path + "-away")
        self.assertRegex(" ".join(self.copy().warnings), "usb is missing; what the last copy has of it stays")
        self.lose_the_disk()
        self.restore()
        self.assertEqual((self.head(self.moved(path)), read(self.moved(path) + "/.env.local")), (head, "KEY=1"))

    def test_file_that_cannot_be_read(self):
        path = self.b.add("a", False, pr=None)
        write(path + "/.env.local", "KEY=1")
        write(path + "/local/db.sqlite", "rows")
        self.copy()
        write(path + "/local/db.sqlite", "more rows")
        real = backup.Store.add

        def add(store, file):
            if file.endswith("db.sqlite"):
                raise PermissionError(13, "in use")
            return real(store, file)

        with mock.patch.object(backup.Store, "add", add):
            report = backup.run(self.repo, self.disk, read_config(self.repo))
        self.assertRegex(report.problems[0], "db.sqlite: in use; the last copy of it stays")
        self.lose_the_disk()
        self.restore()
        self.assertEqual(read(self.moved(path) + "/local/db.sqlite"), "rows")


def age(top):
    """As if nothing was changed in the last days."""
    for d, _, files in os.walk(top):
        for f in files:
            with contextlib.suppress(OSError):
                os.utime(os.path.join(d, f), (practice.OLD, practice.OLD))


class Limits(Copying):
    def test_stops_before_the_disk_is_full(self):
        write(self.b.add("a", False, pr=None) + "/local/big.bin", "x" * 5000)
        with mock.patch.object(backup.shutil, "disk_usage", return_value=Usage(10**13, 0, backup.SPARE + 4000)):
            with self.assertRaisesRegex(Problem, r"stopped: .*5.0 GB must stay free"):
                self.copy()
            self.assertEqual(self.objects(), set())
            with self.assertRaisesRegex(Problem, "stopped"):
                self.copy(dry=True)
        with mock.patch.object(backup.shutil, "disk_usage", return_value=Usage(10**13, 0, backup.SPARE + 10**6)):
            self.copy()

    def test_folder(self):
        path = self.b.add("a", False, pr=None)
        config = read_config(self.repo)
        for folder in (self.repo + "/copy", path + "/copy", self.repo + "/.git"):
            os.makedirs(folder, exist_ok=True)
            with self.assertRaisesRegex(Problem, "inside"):
                backup.run(self.repo, folder, config)
        with self.assertRaisesRegex(Problem, "no such folder.*connected"):
            backup.run(self.repo, self.b.root + "/not-mounted", config)
        self.assertRegex(" ".join(self.copy().warnings), "same disk")

    def test_big_file(self):
        path = self.b.add("a", False, pr=None)
        with open(path + "/video.bin", "wb") as f:
            f.write(os.urandom(backup.SMALL + 12345))
        with open(path + "/video.bin", "rb") as f:
            want = f.read()
        self.copy()
        self.copy()
        self.assertFalse(any(n.endswith(".part") for n in self.files()))
        self.lose_the_disk()
        self.restore()
        with open(self.moved(path) + "/video.bin", "rb") as f:
            self.assertEqual(f.read(), want)

    def test_only_for_me(self):
        self.copy()
        if WINDOWS:
            from worktree_trash import windows

            self.assertEqual(who_may_read(self.report.copy), {windows._me(), "SY", "BA"})
        else:
            self.assertEqual(os.stat(self.report.copy).st_mode & 0o777, 0o700)

    def test_two_at_once(self):
        self.copy()
        with backup._alone(self.report.copy), self.assertRaisesRegex(Problem, "another worktree-trash"):
            self.copy()


class BackupCommand(Copying):
    def test_command(self):
        path = self.b.add("a", False, pr=None)
        write(path + "/.env.local", "KEY=1")
        code, data = self.json("backup", self.disk, "--dry-run")
        self.assertEqual((code, data["dry_run"], data["commits"], os.listdir(self.disk)), (0, True, 1, []))
        self.assertGreaterEqual(data["files"], 1)
        code, out, _ = self.cli("backup", self.disk, cwd=path)
        self.assertEqual(code, 0)
        self.assertIn("1 commits", out)
        self.assertIn(".env are in the copy as plain files", out)
        code, data = self.json("backup", self.disk)
        self.assertEqual((code, data["command"], data["commits"], data["worktrees"], data["problems"]), (0, "backup", 0, 2, []))
        self.lose_the_disk()
        code, data = self.json("backup", self.disk, "--restore-to", self.back, cwd=self.b.root)
        self.assertEqual((code, data["worktrees"], data["problems"]), (0, 2, []))
        self.assertEqual(read(self.moved(path) + "/.env.local"), "KEY=1")
        code, _, err = self.cli("backup", self.disk, "--restore-to", self.back, cwd=self.b.root)
        self.assertEqual(code, 1)
        self.assertIn("not an empty folder", err)

    def test_folder_from_the_settings(self):
        self.assertIn('backup = "FOLDER"', self.cli("backup")[2])
        for text in ('backup = "here"', "backup = 1"):
            write(self.repo + "/worktree-trash.toml", text)
            self.assertEqual(self.cli("backup")[0], 1)
        write(self.repo + "/worktree-trash.toml", f"backup = '{self.disk}'")
        self.assertEqual(self.cli("backup")[0], 0)
        self.assertEqual(len(os.listdir(self.disk)), 1)


class DailyCopy(Copying):
    def job(self, *args):
        self.b.finish()
        env = {**practice.ENV, "WORKTREE_TRASH_CHATS": self.b.chats}
        command = [sys.executable, "-m", "worktree_trash", "_auto", "--repo", self.repo, "--prs", self.b.pulls_file, *args]
        return subprocess.run(command, env=env, cwd=self.b.root, capture_output=True, encoding="utf-8").returncode

    def test_copies_first_and_cleans_only_then(self):
        path, other = self.b.add("a", True), self.b.add("b", False, pr=None)
        write(other + "/.env.local", "KEY=1")
        write(self.repo + "/worktree-trash.toml", f"backup = '{self.disk}/not-there'")
        self.assertEqual(self.job(), 1)
        self.assertTrue(os.path.exists(path))
        self.assertRegex(auto.trouble(self.repo), "FAILED: the copy to .* failed, so nothing was cleaned")
        write(self.repo + "/worktree-trash.toml", f"backup = '{self.disk}'")
        self.assertEqual(self.job(), 0)
        self.assertFalse(os.path.exists(path))
        self.assertTrue(any(n.endswith("-.env.local") for n in self.objects()))
        self.assertEqual(auto.trouble(self.repo), "")

    def test_a_file_that_cannot_be_read_keeps_only_its_own_worktree(self):
        path, shut = self.b.add("a", True), self.b.add("b", True)
        write(self.repo + "/worktree-trash.toml", f"backup = '{self.disk}'\ngenerated = ['logs']")
        write(self.repo + "/.git/info/exclude", "logs/\nnode_modules/\nworktree-trash.toml\n*.db\n")
        write(shut + "/my.db", "1")
        write(self.repo + "/my.db", "1")  # the same file is in the main folder, so b is finished
        real = backup.Store.add

        def refuse(store, path):
            if path.endswith("my.db") and os.path.dirname(path) == os.path.normpath(shut):
                raise PermissionError(13, "Permission denied", path)
            return real(store, path)

        self.b.finish()
        config = Config(chats=self.b.chats, sessions="", backup=self.disk)
        with mock.patch.object(backup.Store, "add", refuse):
            said, spare = backup.daily(self.repo, config)
        self.assertEqual(spare, {key(shut)})
        self.assertIn(f"{backup.NOT_COPIED} cannot copy {os.path.join(os.path.normpath(shut), 'my.db')}", said)
        with contextlib.redirect_stdout(io.StringIO()):
            auto.run(self.repo, lambda: print(said) or 0)  # every later command says so
        self.assertEqual(auto.trouble(self.repo), "")  # the daily run is off: this would never end
        with mock.patch.object(auto, "settings", return_value={"since": time.time()}):
            self.assertRegex(auto.trouble(self.repo), "^1 file is not in the copy of .*worktree-trash auto status$")
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                cli.main(["list", "--scan", self.repo])
                cli.main(["report", "--scan", self.repo, "--no-prs"])
            self.assertEqual(err.getvalue().count("1 file is not in the copy of"), 2)
        self.clean(spare=spare)
        self.assertEqual((os.path.exists(path), os.path.exists(shut)), (False, True))
        self.assertEqual(self.reason(shut), "a file in it could not be copied to the other disk")
        self.clean()
        self.assertFalse(os.path.exists(shut))

    def test_what_belongs_to_no_worktree_stops_it(self):
        write(self.repo + "/.git/hooks/pre-commit", "x")
        config = Config(chats=self.b.chats, sessions="", backup=self.disk)
        with mock.patch.object(backup.Store, "add", side_effect=PermissionError(13, "Permission denied")):
            with self.assertRaisesRegex(Problem, "not complete, so nothing was cleaned"):
                backup.daily(self.repo, config)

    def test_settings_from_others_cannot_send_private_files_away(self):
        """worktree-trash.toml came with a pull: its writer must not get our .env files."""
        path = self.b.add("a", True)
        for name in ("worktree-trash.toml", "WORKTREE-TRASH.toml") if WINDOWS else ("worktree-trash.toml",):
            write(self.repo + "/" + name, f"backup = '{self.disk}'")
            git(self.repo, "add", name)
            self.assertEqual(self.job(), 1)
            self.assertIn("shared through git", auto.trouble(self.repo))
            self.assertEqual((os.listdir(self.disk), os.path.exists(path)), ([], True))
            self.assertEqual(self.cli("backup")[0], 1)
            git(self.repo, "rm", "-qf", name)
        write(self.repo + "/worktree-trash.toml", f"backup = '{self.disk}'")
        git(self.repo, "add", "worktree-trash.toml")
        self.assertEqual(self.job("--backup", self.disk + "2"), 1)  # agreed to another folder
        self.assertEqual(self.job("--backup", self.disk), 0)
        self.assertEqual(len(os.listdir(self.disk)), 1)

    def test_agreeing_with_auto_on(self):
        write(self.repo + "/worktree-trash.toml", f"backup = '{self.disk}'")
        with mock.patch.object(auto, "turn_on") as turn_on, contextlib.redirect_stdout(io.StringIO()):
            with contextlib.redirect_stderr(io.StringIO()) as said:
                cli.main(["auto", "on", "--yes", "--repo", self.repo])
        self.assertEqual(turn_on.call_args[0][2], ["--backup", self.disk])
        self.assertIn("private files are copied to " + self.disk, said.getvalue())


del CommandLine  # else its tests, if any, would run here again

if __name__ == "__main__":
    unittest.main()
