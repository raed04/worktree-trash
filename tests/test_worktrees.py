"""Removing worktrees and bringing them back."""

import json
import os
import subprocess
import unittest
from unittest import mock

import practice
from helpers import Case
from practice import git, link, read, write

from worktree_trash import base, check, clean, remove, restore
from worktree_trash.base import WINDOWS, Problem, is_link
from worktree_trash.config import Config


class EveryCase(unittest.TestCase):
    """Every practice worktree: the right ones go, and all that went comes back the same."""

    def go(self, name, park):
        b = practice.Practice()
        self.addCleanup(b.close)
        getattr(b, name)()
        b.finish()
        config = Config(chats=b.chats, generated=["local/cache"])
        before = {n: practice.picture(c["path"]) for n, c in b.cases.items() if n != "file-held-open"}
        result = clean.run(b.repo, clean.Options(park=park), config, pulls=b.pulls)
        self.assertEqual(result.problems, [])
        self.assertTrue(b.shared_is_whole(), "packages of others were deleted")
        went = {n for n, c in b.cases.items() if not os.path.exists(c["path"] + "/.git")}
        right = {n for n, c in b.cases.items() if c["right"]}
        if park is None:
            self.assertEqual(went - right, set(), "wrongly removed")
            self.assertEqual(right - went, set(), "left behind")
        else:
            self.assertEqual(right - went, set(), "left behind")
            self.assertGreater(len(went), len(right))
        b.stop_programs()
        again = {}
        for n in sorted(went, key=lambda n: (len(before[n]["links"]), n)):  # what others borrow from comes back first
            record = restore.find(b.repo, b.cases[n]["path"])[1]
            again[n] = restore.restore(b.repo, record)["packages"]
        for n in before:
            now = practice.picture(b.cases[n]["path"])
            for name, target in list(before[n]["links"].items()):
                # the packages it borrowed were removed too: it gets its own instead of a dead link
                if name not in now["links"] and not os.path.exists(target) and name in again.get(n, ()):
                    del before[n]["links"][name]
            for part in now:
                self.assertEqual(now[part], before[n][part], f"{n}: {part}")


for _set in practice.SETS:
    setattr(EveryCase, f"test_{_set}", lambda self, s=_set: self.go(s, None))
    setattr(EveryCase, f"test_{_set}_parked", lambda self, s=_set: self.go(s, 14))


class Finished(Case):
    def test_branch_deleted_later(self):
        p = self.b.add("a", True)
        h = self.head(p)
        self.clean()
        self.assertFalse(os.path.exists(p))
        git(self.repo, "branch", "-D", "b/a")
        self.bring_back("a")
        self.assertEqual((self.head(p), git(p, "branch", "--show-current")), (h, "b/a"))

    def test_branch_moved_later(self):
        p = self.b.add("a", True)
        h = self.head(p)
        self.clean()
        new = self.commit(h, "newer")
        git(self.repo, "update-ref", "refs/heads/b/a", new)
        said = self.bring_back("a")
        self.assertEqual((self.head(p), git(self.repo, "rev-parse", "b/a")), (h, new))
        self.assertIn("moved on", said["notes"][0])

    def test_line_endings_come_back(self):
        """Git calls a file unchanged when only its line endings differ from what it would write itself."""
        for name, setting, attributes, ours in (
            ("a", "false", "* text=auto eol=lf", b"one\r\ntwo\r\n"),
            ("b", "false", "* text=auto eol=lf", b"one\ntwo\r\n"),
            ("c", "false", "* text eol=crlf", b"one\ntwo\n"),
            ("d", "true", "", b"one\ntwo\n"),
            ("e", "input", "", b"one\r\ntwo\r\n"),
        ):
            with self.subTest(name):
                git(self.repo, "config", "core.autocrlf", setting)
                write(os.path.join(self.repo, ".git", "info", "attributes"), attributes + "\n")
                p = self.b.add(name, False)
                with open(p + "/ends.txt", "wb") as f:
                    f.write(b"one\ntwo\n")
                git(p, "add", "ends.txt")
                git(p, "commit", "-qm", "ends")
                git(self.repo, "update-ref", "refs/remotes/origin/main", git(p, "rev-parse", "HEAD"))
                with open(p + "/ends.txt", "wb") as f:
                    f.write(ours)
                git(p, "-c", "core.safecrlf=false", "add", "ends.txt")
                self.b.finish()
                self.assertEqual(git(p, "status", "--porcelain"), "")
                self.clean()
                self.assertFalse(os.path.exists(p))
                saved = [f for _, _, files in os.walk(base.notes(self.repo, "saved")) for f in files]
                self.assertEqual(saved.count("ends.txt"), 1, "only what differs is saved")
                self.bring_back(name)
                with open(p + "/ends.txt", "rb") as f:
                    self.assertEqual(f.read(), ours)
                self.assertEqual(git(p, "status", "--porcelain"), "")
                restore.forget(self.repo, restore.restored(self.repo))

    def test_own_file_in_build_folders_comes_back(self):
        p = self.b.add("a", True)
        write(p + "/coverage/notes.md", "by hand")
        write(p + "/dist/deep/r.txt", "report")
        write(p + "/node_modules/p/dist/i.js")
        self.clean()
        self.assertFalse(os.path.exists(p))
        self.bring_back("a")
        self.assertEqual((read(p + "/coverage/notes.md"), read(p + "/dist/deep/r.txt")), ("by hand", "report"))

    def test_link_comes_back(self):
        p = self.b.add("a", True)
        link(p + "/node_modules", self.b.shared + "/node_modules")
        self.clean()
        self.assertFalse(os.path.exists(p))
        self.assertTrue(self.b.shared_is_whole())
        self.bring_back("a")
        self.assertEqual(read(p + "/node_modules/pkg1/index.js"), "shared")
        self.assertTrue(is_link(p + "/node_modules"))

    def test_packages_others_link_to_stay(self):
        host = self.b.add("host", False)
        write(host + "/node_modules/a/i.js", "pkg")
        guest = self.b.add("guest", False, pr=None)
        link(guest + "/node_modules", host + "/node_modules")
        self.clean()
        self.assertEqual(read(guest + "/node_modules/a/i.js"), "pkg")
        self.assertEqual(self.reason(host), "another worktree uses its packages")

    def test_folders_are_not_read_for_nothing(self):
        """Reading every folder takes the longest by far; a look needs it only if something, or packages, could go."""
        self.b.add("a", False, pr=None)
        self.b.finish()
        with mock.patch("worktree_trash.check.walk") as walk:
            for options in (clean.Options(keep_packages=True), clean.Options(quick=True)):
                clean.run(self.repo, options, self.config, pulls=self.b.pulls, dry=True)
                self.assertEqual(walk.call_count, 0)
        self.b.add("b", True)
        self.b.finish()
        with mock.patch("worktree_trash.check.walk", return_value=([], [])) as walk:
            clean.run(self.repo, clean.Options(), self.config, pulls=self.b.pulls, dry=True)
            self.assertEqual(walk.call_count, 3)

    def test_main_folder_borrows_packages(self):
        host = self.b.add("host", False)
        write(host + "/node_modules/a/i.js", "pkg")
        link(self.repo + "/node_modules", host + "/node_modules")
        self.clean()
        self.assertEqual(read(self.repo + "/node_modules/a/i.js"), "pkg")

    def test_missing_worktree_of_someone_else_is_not_forgotten(self):
        self.b.add("a", True)
        usb = self.b.add("usb", False, pr=None)
        finish = self.b.finish
        self.b.finish = lambda: (finish(), os.rename(usb, usb + "-away"))
        self.clean()
        os.rename(usb + "-away", usb)
        self.assertEqual(git(usb, "branch", "--show-current"), "b/usb")

    def test_packages_emptied_only_where_safe(self):
        p = self.b.add("stays", False, pr=None)
        write(p + "/node_modules/a/i.js")
        write(p + "/app/[id]/node_modules/kept.js")
        git(p, "add", "-f", "app/[id]/node_modules/kept.js")
        write(p + "/venv/not-ignored.txt")
        fresh = self.b.add("fresh", False, pr=None)
        write(fresh + "/node_modules/a/i.js")
        self.b.fresh = {"fresh"}
        self.clean()
        self.assertFalse(os.path.exists(p + "/node_modules"))
        for f in (p + "/app/[id]/node_modules/kept.js", p + "/venv/not-ignored.txt", fresh + "/node_modules/a/i.js"):
            self.assertTrue(os.path.exists(f), f)
        mark = os.path.getmtime(p)
        self.assertLess(mark, practice.OLD + 5, "our own cleaning must not make it look used")

    def test_dry_run_leaves_no_trace(self):
        self.b.add("a", True)
        self.b.finish()

        def everything():
            return sorted((d, f) for d, _, fs in os.walk(self.b.root) for f in fs)

        before = everything()
        result = clean.run(self.repo, clean.Options(branches=True), self.config, pulls=self.b.pulls, dry=True)
        self.assertEqual([r["action"] for r in result.worktrees], ["remove"])
        self.assertEqual(everything(), before)

    def test_at_most(self):
        for i in range(5):
            self.b.add(f"d{i}", True)
        self.assertEqual((self.clean(most=2).later, len(restore.waiting(self.repo))), (3, 2))
        self.clean()
        self.assertEqual(len(restore.waiting(self.repo)), 5)

    def test_forget(self):
        p = self.b.add("a", True)
        write(p + "/coverage/n.md", "private")
        self.b.add("c", True)
        self.clean()
        folder = os.path.join(self.repo, ".git", "worktree-trash", "saved")
        self.assertEqual(len(os.listdir(folder)), 1)
        restore.forget(self.repo, [restore.find(self.repo, "a")[1]])
        self.assertEqual((os.listdir(folder), [r["branch"] for r in restore.waiting(self.repo)]), ([], ["b/c"]))
        self.assertEqual(len(git(self.repo, "for-each-ref", "refs/worktree-trash").splitlines()), 1)


class Races(Case):
    def test_edit_between_check_and_removal(self):
        p, real = self.b.add("a", True), check.Checker.look

        def look(self, tree):
            answer = real(self, tree)
            write(p + "/app.txt", "typed just now")
            return answer

        with mock.patch.object(check.Checker, "look", look):
            self.clean()
        self.assertEqual((read(p + "/app.txt"), git(p, "branch", "--show-current")), ("typed just now", "b/a"))
        self.assertIn("changed just now", self.reason(p))

    def test_commit_between_check_and_removal(self):
        p, real = self.b.add("a", True), remove.aside

        def aside(repo, path):
            git(p, "commit", "-q", "--allow-empty", "-m", "just now")
            return real(repo, path)

        with mock.patch.object(remove, "aside", aside):
            self.clean()
        self.assertEqual(git(p, "log", "-1", "--format=%s"), "just now")

    def test_failed_save_puts_it_back(self):
        p = self.b.add("a", True)
        write(p + "/coverage/n.md", "x")
        with mock.patch.object(remove, "save", side_effect=OSError("disk full")):
            self.clean()
        self.assertEqual((read(p + "/coverage/n.md"), git(p, "status", "--porcelain")), ("x", ""))
        self.assertEqual(len(self.result.problems), 1)

    def test_power_cut_after_the_move(self):
        p = self.b.add("a", True)
        with mock.patch.object(remove, "save", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.clean()
        remove.sweep(self.repo)
        self.assertEqual(read(p + "/app.txt"), "base\n")

    def test_power_cut_after_the_log_line(self):
        p = self.b.add("a", True)
        real = remove.git

        def cut(cwd, *args, **more):
            if args[:2] == ("worktree", "remove"):
                raise KeyboardInterrupt
            return real(cwd, *args, **more)

        with mock.patch.object(remove, "git", cut), self.assertRaises(KeyboardInterrupt):
            self.clean()
        self.clean_again()
        self.assertFalse(os.path.exists(p))
        self.assertNotIn("/a", git(self.repo, "worktree", "list"))
        self.bring_back("a")
        self.assertEqual(read(p + "/app.txt"), "base\n")

    def clean_again(self):
        return clean.run(self.repo, clean.Options(), self.config, pulls=self.b.pulls)

    def test_two_in_a_row_same_path(self):
        p = self.b.add("a", True)
        for text in "12":
            write(p + "/coverage/n.md", text)
            self.clean()
            self.assertFalse(os.path.exists(p))
            self.bring_back("a")
            self.assertEqual(read(p + "/coverage/n.md"), text)

    def test_restore_does_not_overwrite(self):
        p = self.b.add("a", True)
        self.clean()
        write(p + "/mine.txt", "new here")
        with self.assertRaises(Problem):
            self.bring_back("a")
        self.assertEqual(read(p + "/mine.txt"), "new here")

    def test_failed_restore_can_be_tried_again(self):
        p = self.b.add("a", True)
        write(p + "/coverage/n.md", "x")
        self.clean()
        with mock.patch.object(restore, "copy", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.bring_back("a")
        self.assertFalse(os.path.exists(p))
        self.bring_back("a")
        self.assertEqual(read(p + "/coverage/n.md"), "x")

    def test_broken_last_log_line(self):
        self.b.add("a", True)
        self.clean()
        with open(os.path.join(self.repo, ".git", "worktree-trash", "log.jsonl"), "a") as f:
            f.write('{"id": "x", "he')
        self.assertEqual(len(restore.waiting(self.repo)), 1)


class CopiedRepo(Case):
    def test_worktrees_of_the_first_copy_are_left_alone(self):
        """A repo folder was copied: the copy still lists the worktrees of the first one."""
        paths = [self.b.add("a", True), self.b.add("b", False, pr=None)]
        for p in paths:
            write(p + "/node_modules/x/i.js")
        self.b.finish()
        copy = os.path.join(self.b.root, "copy")
        practice.shutil.copytree(self.repo, copy)
        before = [sorted(os.listdir(p)) for p in paths]
        for park in (None, 14):
            result = clean.run(copy, clean.Options(park=park), self.config, pulls=self.b.pulls)
            self.assertEqual({r["reason"] for r in result.worktrees}, {"belongs to another copy of the repo"})
            self.assertEqual(result.emptied, [])
        self.assertEqual([sorted(os.listdir(p)) for p in paths], before)


class RefusedStart(Case):
    def test_git_is_started_again(self):
        """Windows sometimes says "access denied" when a program starts; that must not end the whole run."""
        real, calls = subprocess.run, []

        def refuses(*args, **more):
            calls.append(1)
            if len(calls) in (1, 2):
                raise PermissionError(13, "Access is denied")
            return real(*args, **more)

        with mock.patch("subprocess.run", refuses), mock.patch("time.sleep"):
            self.assertEqual(base.git(self.repo, "rev-parse", "--is-inside-work-tree").strip(), "true")
        with mock.patch("subprocess.run", side_effect=PermissionError), mock.patch("time.sleep"):
            self.assertRaises(PermissionError, base.git, self.repo, "status")


class Parked(Case):
    park = 14

    def test_everything_unfinished_comes_back(self):
        p = self.b.add("a", False, pr=None)
        write(p + "/s.txt", "staged v1")
        git(p, "add", "s.txt")
        write(p + "/s.txt", "then edited")
        write(p + "/app.txt", "edited")
        os.remove(p + "/keep.txt")
        git(p, "rm", "-q", "a0.txt")
        write(p + "/new dir/ü.md", "untracked")
        write(p + "/.env.local", "KEY=1")
        write(p + "/local/d.sqlite", "rows")
        write(p + "/node_modules/x/i.js", "pkg")
        write(p + "/.next/cache", "c")
        link(p + "/linked", self.b.shared + "/node_modules")
        before = practice.picture(p)
        self.clean()
        self.assertFalse(os.path.exists(p))
        git(self.repo, "branch", "-D", "b/a")
        git(self.repo, "reflog", "expire", "--expire=now", "--all")
        git(self.repo, "gc", "-q", "--prune=now")
        back = self.bring_back("a")
        self.assertEqual(practice.picture(p), before)
        self.assertEqual(back["packages"], ["node_modules"])
        self.assertEqual(read(p + "/linked/pkg1/index.js"), "shared")

    def test_link_where_git_has_a_folder(self):
        write(self.repo + "/tracked/t.txt", "t")
        git(self.repo, "add", "tracked")
        git(self.repo, "commit", "-qm", "folder")
        p = self.b.add("a", False, pr=None)
        practice.shutil.rmtree(p + "/tracked")
        write(self.b.shared + "/other/t.txt", "t")
        link(p + "/tracked", self.b.shared + "/other")
        before = practice.picture(p)
        rows = self.clean()
        self.assertIn("a link stands where git has a folder", str(rows))
        self.assertEqual(practice.picture(p), before)

    def test_not_parked(self):
        add, made = self.b.add, {}
        made["locked"] = add("locked", False, pr=None)
        git(self.repo, "worktree", "lock", made["locked"])
        made["fresh"] = add("fresh", False, pr=None)
        self.b.fresh = {"fresh"}
        p = made["hidden"] = add("hidden", False, pr=None)
        git(p, "update-index", "--skip-worktree", "keep.txt")
        write(p + "/keep.txt", "hidden")
        p = made["merge"] = add("merge", False, pr=None)
        write(os.path.join(git(p, "rev-parse", "--absolute-git-dir"), "MERGE_HEAD"), self.head(p) + "\n")
        p = made["parent"] = add("parent", False, pr=None)
        child = p + "/.claude/worktrees/child"
        git(self.repo, "worktree", "add", "-q", "-b", "child", child, "main")
        write(child + "/app.txt", "child")
        p = made["conflict"] = add("conflict", False, pr=None)
        blob = git(p, "rev-parse", "HEAD:app.txt")
        lines = "".join(f"100644 {blob} {i}\tapp.txt\n" for i in (1, 2, 3))
        subprocess.run(["git", "update-index", "--index-info"], cwd=p, input=lines.encode(), check=True)
        self.assertIn("UU app.txt", git(p, "status", "--porcelain"))
        self.clean()
        self.assertEqual({n for n, p in made.items() if not os.path.exists(p + "/.git")}, set())
        self.assertEqual(read(child + "/app.txt"), "child")

    def test_own_clone_inside(self):
        p = self.b.add("a", False, pr=None)
        c = p + "/local/clone"
        os.makedirs(c)
        git(c, "init", "-q")
        write(c + "/s.py", "code")
        git(c, "add", ".")
        git(c, "commit", "-qm", "x")
        h = self.head(c)
        self.clean()
        self.assertFalse(os.path.exists(p))
        self.bring_back("a")
        self.assertEqual((self.head(c), read(c + "/s.py")), (h, "code"))


@unittest.skipIf(WINDOWS, "links and rights of Mac and Linux")
class Posix(Case):
    park = 14

    def test_links_of_every_kind(self):
        p = self.b.add("a", False, pr=None)
        os.symlink("app.txt", p + "/tracked")
        git(p, "add", "tracked")
        git(p, "commit", "-qm", "link")
        os.symlink("app.txt", p + "/to-file")
        os.symlink("../nowhere", p + "/broken")
        os.makedirs(p + "/sub")
        os.symlink("../../", p + "/sub/up")
        before = practice.picture(p)
        self.clean()
        self.assertFalse(os.path.exists(p))
        self.bring_back("a")
        self.assertEqual(practice.picture(p), before)

    def test_program_inside_a_subfolder(self):
        p = self.b.add("a", True)
        write(p + "/coverage/n.md")
        self.b.finish()
        self.b._start(["sh", "-c", "echo 1; sleep 60"], p + "/coverage")
        check._seen[0] = 0
        result = clean.run(self.repo, clean.Options(), self.config, pulls=self.b.pulls)
        self.assertEqual(result.worktrees[0]["reason"], "a program is using it")
        self.assertTrue(os.path.exists(p + "/coverage/n.md"))

    def test_read_only_folder_and_private_mode(self):
        p = self.b.add("a", False, pr=None)
        write(p + "/node_modules/ro/i.js")
        os.chmod(p + "/node_modules/ro", 0o555)
        write(p + "/.env.local", "KEY=1")
        os.chmod(p + "/.env.local", 0o600)
        self.clean()
        self.assertFalse(os.path.exists(p))
        self.assertEqual(os.listdir(self.repo + "/.git/worktree-trash/away"), [])
        self.assertEqual(os.stat(self.repo + "/.git/worktree-trash/saved").st_mode & 0o77, 0)
        self.bring_back("a")
        self.assertEqual(os.stat(p + "/.env.local").st_mode & 0o777, 0o600)


class OtherLayouts(Case):
    def test_bare_repo_and_relative_paths(self):
        p = self.b.add("a", True)
        self.b.finish()
        bare, tree = os.path.join(self.b.root, "bare.git"), os.path.join(self.b.root, "tree")
        git(self.b.root, "clone", "-q", "--bare", self.repo, bare)
        git(bare, "worktree", "add", "-q", "--detach", tree, self.head(p))
        own = git(tree, "rev-parse", "--absolute-git-dir")
        os.remove(tree + "/.git")  # hidden on Windows, so it cannot be written over
        write(tree + "/.git", "gitdir: " + os.path.relpath(own, tree).replace("\\", "/") + "\n")
        for f in (tree, own, own + "/HEAD", own + "/index", own + "/logs/HEAD"):
            if os.path.exists(f):
                os.utime(f, (practice.OLD, practice.OLD))
        clean.run(os.path.normpath(bare), clean.Options(), self.config, pulls=self.b.pulls)
        self.assertFalse(os.path.exists(tree))
        restore.restore(bare, restore.find(bare, "tree")[1])
        self.assertEqual(read(tree + "/app.txt"), "base\n")

    def test_note_survives_as_json(self):
        self.b.add("a", True)
        self.clean()
        with open(os.path.join(self.repo, ".git", "worktree-trash", "log.jsonl"), encoding="utf-8") as f:
            self.assertEqual(json.loads(f.readline())["branch"], "b/a")


if __name__ == "__main__":
    unittest.main()
