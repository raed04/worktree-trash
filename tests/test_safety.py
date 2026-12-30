"""Ways to lose work or break somebody else's folder, tried one by one. Each of these once worked."""

import os
import subprocess
import sys
import unittest
from unittest import mock

import practice
from helpers import Case, who_may_read
from practice import git, link, read, write

from worktree_trash import base, check, clean, remove, restore
from worktree_trash.base import WINDOWS

SLEEP = "print(1,flush=True);import time;time.sleep(600)"


class Looking(Case):
    """run() without removing anything: what would be offered."""

    def look(self, park=None):
        self.b.finish()
        check._seen[0] = 0
        result = clean.run(self.repo, clean.Options(park=park), self.config, pulls=self.b.pulls, dry=True)
        return {os.path.basename(r["path"]): (r["action"], r["reason"]) for r in result.worktrees}


class ProgramInside(Looking):
    USED = ("keep", "a program is using it")

    def start(self, folder, *command):
        self.b._start([*(command or (sys.executable, "-c", SLEEP))], folder)

    def test_seen_while_looking(self):
        top, below = self.b.add("top", True), self.b.add("below", False, pr=None)
        deep, free = self.b.add("deep", True), self.b.add("free", True)
        write(below + "/x/y/z.txt")
        write(deep + "/node_modules/p/i.js")
        self.start(top)
        self.start(below + "/x/y")
        self.start(deep + "/node_modules/p")
        for park in (None, 14):
            found = self.look(park)
            self.assertEqual([found[n] for n in ("top", "below", "deep")], [self.USED] * 3)
            self.assertEqual(found["free"][0], "remove")
        self.b.stop_programs()
        self.assertEqual([self.look(14)[n][0] for n in ("top", "below", "deep", "free")], ["remove", "park", "remove", "remove"])
        self.assertTrue(os.path.exists(free))

    @unittest.skipUnless(WINDOWS, "a 32-bit program keeps its folder in another place")
    def test_32_bit_program(self):
        path = self.b.add("a", True)
        old = os.path.join(os.environ["SYSTEMROOT"], "SysWOW64", "cmd.exe")
        if not os.path.exists(old):
            self.skipTest("no 32-bit programs here")
        write(path + "/coverage/n.md")
        pipe = subprocess.PIPE
        program = subprocess.Popen([old, "/q", "/k", "echo 1"], cwd=path + "/coverage", stdin=pipe, stdout=pipe)
        program.stdout.readline()
        self.b.programs.append(program)
        self.addCleanup(program.stdin.close)
        self.assertEqual(self.look()["a"], self.USED)

    def test_the_question_does_not_get_in_the_way(self):
        """Asking all the time, while others work in the folder: nobody is refused, and nothing changes."""
        path = self.b.add("a", True)
        self.b.finish()
        before = practice.picture(path)
        import threading

        stop = threading.Event()

        def ask():
            while not stop.is_set():
                check.in_use(path)

        asking = threading.Thread(target=ask)
        asking.start()
        try:
            for i in range(100):
                write(f"{path}/n{i}.txt")
                os.rename(f"{path}/n{i}.txt", f"{path}/m{i}.txt")
                os.remove(f"{path}/m{i}.txt")
                os.rename(path, path + "-moved")
                os.rename(path + "-moved", path)
            subprocess.run([sys.executable, "-c", "0"], cwd=path, check=True)
        finally:
            stop.set()
            asking.join()
        self.assertEqual(practice.picture(path), before)

    def test_packages_of_a_running_program_stay(self):
        """A worktree that stays loses its packages only when nobody works in it."""
        path = self.b.add("a", False, pr=None)
        write(path + "/node_modules/p/i.js")
        self.start(path)
        self.b.finish()
        check._seen[0] = 0
        result = clean.run(self.repo, clean.Options(), self.config, pulls=self.b.pulls)
        self.assertEqual(result.emptied, [])
        self.assertTrue(os.path.exists(path + "/node_modules/p/i.js"))


class OnlyHere(Looking):
    def stays(self, name, reason):
        for park in (None, 14):
            action, why = self.look(park)[name]
            self.assertEqual(action, "keep", (park, why))
            self.assertIn(reason, why)

    def test_commits_left_behind_on_no_branch(self):
        """Work on no branch, then back to a finished commit: only this worktree's own log still knows the work."""
        path = self.b.add("a", True)
        git(path, "checkout", "-q", "--detach")
        write(path + "/more.txt", "work")
        git(path, "add", "-A")
        git(path, "commit", "-qm", "work on no branch")
        lost = self.head(path)
        git(path, "checkout", "-q", "b/a")
        self.stays("a", "commits on no branch: " + lost[:10])
        git(self.repo, "branch", "found", lost)
        self.assertEqual(self.look()["a"][0], "remove")

    def test_an_old_commit_that_was_only_visited(self):
        path = self.b.add("a", True, commits=2)
        git(path, "checkout", "-q", "HEAD~1")
        git(path, "checkout", "-q", "b/a")
        self.assertEqual(self.look()["a"][0], "remove")

    def test_repo_inside_that_git_calls_a_submodule(self):
        """`git add` of a folder with a repo in it keeps one number; its commits exist only in that folder."""
        path = self.b.add("a", True)
        inner = path + "/lib"
        os.makedirs(inner)
        git(inner, "init", "-q")
        write(inner + "/s.py", "code")
        git(inner, "add", ".")
        git(inner, "commit", "-qm", "only here")
        git(path, "add", "lib")
        git(path, "commit", "-qm", "with lib")
        self.b.pulls[-1]["headRefOid"] = self.head(path)
        self.assertEqual(git(path, "status", "--porcelain"), "")
        self.stays("a", "has submodules")

    def test_private_file_in_a_package_folder(self):
        write(self.b.add("a", True) + "/node_modules/.env", "KEY=1")
        self.stays("a", "ignored file only here: node_modules/.env")
        self.clean(park=14)
        self.assertEqual(self.result.emptied, [])
        self.assertEqual(read(self.b.cases["a"]["path"] + "/node_modules/.env"), "KEY=1")

    def test_source_code_in_a_python_environment(self):
        write(self.repo + "/.git/info/exclude", ".venv/\n")
        write(self.b.add("a", True) + "/.venv/src/tool/tool.py", "my changes")  # pip install -e git+https://...
        self.stays("a", "ignored file only here: .venv/src")
        write(self.b.add("b", True) + "/.venv/lib/x.py")
        self.assertEqual(self.look()["b"][0], "remove")

    def test_a_file_with_the_name_of_a_package_folder(self):
        write(self.repo + "/.git/info/exclude", "venv\n")
        write(self.b.add("a", True) + "/venv", "a note")
        self.stays("a", "ignored file only here: venv")

    def test_refs_of_its_own(self):
        path = self.b.add("a", True)
        git(path, "update-ref", "refs/worktree/mine", self.commit(self.head(path), "kept here"))
        self.stays("a", "has refs of its own")

    def test_stopped_in_a_row_of_picks(self):
        path = self.b.add("a", True)
        write(git(path, "rev-parse", "--absolute-git-dir") + "/sequencer/todo", "pick 1")
        self.stays("a", "unfinished git operation")

    def test_a_file_monitor_that_lies(self):
        """core.fsmonitor names a program that tells git what changed. We do not ask it."""
        path = self.b.add("a", True)
        hook = self.b.root.replace("\\", "/") + "/monitor.sh"
        write(hook, "#!/bin/sh\nprintf 'token\\0'\n")
        os.chmod(hook, 0o755)
        git(self.repo, "config", "core.fsmonitor", hook)
        git(path, "status")
        git(path, "status")
        write(path + "/app.txt", "an edit it does not mention")
        self.assertEqual(git(path, "status", "--porcelain"), "")
        self.assertEqual(self.look()["a"][0], "keep")


class Borrowing(Case):
    def pair(self):
        """guest uses the packages of host; both are finished, but guest cannot go."""
        host, guest = self.b.add("host", True), self.b.add("guest", True)
        write(host + "/node_modules/a/i.js", "pkg")
        link(guest + "/node_modules", host + "/node_modules")
        return host, guest

    def refuse(self, *names):
        real = remove.take

        def take(repo, tree, park, config):
            if os.path.basename(tree["worktree"]) in names:
                raise remove.Problem(remove.IN_USE)
            return real(repo, tree, park, config)

        return mock.patch.object(remove, "take", take)

    def test_both_go(self):
        host, guest = self.pair()
        self.clean()
        self.assertEqual([r["done"] for r in self.result.worktrees], [True, True])
        self.assertFalse(os.path.exists(host) or os.path.exists(guest))

    def test_borrower_that_could_not_go_keeps_its_packages(self):
        host, guest = self.pair()
        with self.refuse("guest"):
            self.clean()
        self.assertEqual(read(guest + "/node_modules/a/i.js"), "pkg")
        self.assertEqual(self.reason(host), clean.LENDS)

    def test_packages_are_not_emptied_under_it(self):
        _host, guest = self.pair()
        with self.refuse("guest", "host"):
            self.clean()
        self.assertEqual(self.result.emptied, [])
        self.assertEqual(read(guest + "/node_modules/a/i.js"), "pkg")

    def test_chain_and_ring(self):
        paths = {n: self.b.add(n, True) for n in "abcd"}
        for a, b in ("ab", "bc", "dd"):
            write(paths[b] + "/node_modules/i.js", b)
            link(paths[a] + "/dist", paths[b] + "/node_modules")
        write(paths["a"] + "/node_modules/i.js")
        link(paths["c"] + "/dist", paths["a"] + "/node_modules")  # a uses b, b uses c, c uses a
        self.clean()
        self.assertEqual({n: os.path.exists(p) for n, p in paths.items()}, dict.fromkeys("abcd", False))

    def test_link_inside_a_package_folder(self):
        """npm link and workspaces put the link one step down, in node_modules."""
        host, guest = self.b.add("host", True), self.b.add("guest", False, pr=None)
        write(host + "/dist/i.js", "pkg")
        link(guest + "/node_modules/tool", host + "/dist")
        link(guest + "/node_modules/@me/tool", host + "/dist")
        self.b.fresh = {"guest"}
        self.clean()
        self.assertEqual(self.reason(host), clean.LENDS)
        self.assertEqual(read(guest + "/node_modules/@me/tool/i.js"), "pkg")


class ComingBack(Case):
    park = 14

    def swap(self, before, after):
        """before(folder) is committed in the main folder; after(folder) is what the user made of it in the worktree."""
        before(self.repo)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "before")
        path = self.b.add("a", False, pr=None)
        after(path)
        was = practice.picture(path)
        self.clean()
        self.assertFalse(os.path.exists(path), self.result.worktrees)
        self.bring_back("a")
        self.assertEqual(practice.picture(path), was)

    def own_settings(self):
        """As the Claude app makes a worktree: a hooks folder that is only in the main folder, and an empty mark."""
        write(self.repo + "/.husky/_/pre-commit", "#!/bin/sh\nexit 1\n")
        os.chmod(self.repo + "/.husky/_/pre-commit", 0o755)
        write(self.repo + "/.husky/_/.gitignore", "*")
        git(self.repo, "config", "core.hooksPath", ".husky/_")
        git(self.repo, "config", "extensions.worktreeConfig", "true")
        path = self.b.add("a", False, pr=None)
        git(path, "config", "--worktree", "core.hooksPath", self.repo + "/.husky/_")
        write(git(path, "rev-parse", "--absolute-git-dir") + "/claude-desktop-worktree", "")
        return path

    def commit_is_checked(self, path):
        write(path + "/bad.txt")
        git(path, "add", "bad.txt")
        env = practice.ENV
        return subprocess.run(["git", "commit", "-qm", "bad"], cwd=path, capture_output=True, env=env).returncode != 0

    def test_settings_of_its_own(self):
        """Without them the checks before a commit would be off, and nobody would notice."""
        path = self.own_settings()
        own = git(path, "rev-parse", "--absolute-git-dir")
        was = read(own + "/config.worktree")
        self.clean()
        self.assertFalse(os.path.exists(path))
        self.assertEqual(self.bring_back("a")["notes"], [])
        self.assertEqual(read(own + "/config.worktree"), was)
        self.assertTrue(os.path.exists(own + "/claude-desktop-worktree"))
        self.assertTrue(self.commit_is_checked(path))

    def test_older_list_without_these_settings(self):
        path = self.own_settings()
        self.clean()
        older = {k: v for k, v in restore.waiting(self.repo)[0].items() if k != "own"}
        said = restore.restore(self.repo, older)["notes"]
        self.assertEqual(len(said), 1)
        self.assertIn("git hooks do not run", said[0])
        git(path, "config", "--worktree", "core.hooksPath", self.repo + "/.husky/_")
        self.assertTrue(self.commit_is_checked(path))

    def test_settings_nobody_can_have_written(self):
        self.own_settings()
        self.clean()
        record = restore.waiting(self.repo)[0]
        for bad in ("x", {"HEAD": "x"}, {"../config": "x"}, {"config.worktree": 1}):
            with self.assertRaises(base.Problem):
                restore.check_record({**record, "own": bad})

    def test_folder_became_a_file(self):
        def after(p):
            practice.shutil.rmtree(p + "/thing")
            write(p + "/thing", "a file now")

        self.swap(lambda p: write(p + "/thing/deep/x.txt"), after)

    def test_file_became_a_folder(self):
        def after(p):
            os.remove(p + "/thing")
            write(p + "/thing/x.txt", "in a folder now")

        self.swap(lambda p: write(p + "/thing"), after)

    @unittest.skipIf(WINDOWS, "git on Windows does not make links")
    def test_link_became_a_file_or_folder(self):
        """The old commit has a link to a place outside; what was saved must not be written through it."""
        write(self.b.root + "/outside.txt", "theirs")
        write(self.b.root + "/outside/x.txt", "theirs")

        def before(p):
            os.symlink(self.b.root + "/outside.txt", p + "/one")
            os.symlink(self.b.root + "/outside", p + "/two")

        def after(p):
            os.remove(p + "/one")
            os.remove(p + "/two")
            write(p + "/one", "mine")
            write(p + "/two/x.txt", "mine")

        self.swap(before, after)
        self.assertEqual((read(self.b.root + "/outside.txt"), read(self.b.root + "/outside/x.txt")), ("theirs", "theirs"))

    def test_forget_stays_inside_its_folder(self):
        self.b.add("a", False, pr=None)
        self.clean()
        log = self.repo + "/.git/worktree-trash/log.jsonl"
        record = restore.waiting(self.repo)[0]
        restore.forget(self.repo, [{**record, "saved": ".."}])
        self.assertTrue(os.path.exists(log))


class PowerCut(Case):
    def test_line_after_a_broken_one_can_be_read(self):
        """A half line without an end would swallow the next one, and with it the way back."""
        self.b.add("a", True)
        log = self.repo + "/.git/worktree-trash/log.jsonl"
        write(log, '{"id": "x", "he')
        self.clean()
        self.assertEqual([r["branch"] for r in restore.waiting(self.repo)], ["b/a"])


class HalfSaved(Case):
    """A save that does not end well leaves nothing behind: nobody would find it, and it may hold private files."""

    park = 14

    def private(self):
        path = self.b.add("a", False, pr=None)
        write(path + "/.env.local", "KEY=1")
        write(path + "/staged.txt", "mine")
        git(path, "add", "staged.txt")
        return path

    def left(self):
        """What worktree-trash keeps now: saved folders, names in git and moves that did not end."""
        folders = [self.repo + "/.git/worktree-trash/" + name for name in ("saved", "moving")]
        refs = git(self.repo, "for-each-ref", "--format=%(refname)", "refs/worktree-trash").split()
        return [name for f in folders if os.path.isdir(f) for name in os.listdir(f)] + refs

    def as_it_was(self, path):
        self.assertEqual((read(path + "/.env.local"), read(path + "/staged.txt")), ("KEY=1", "mine"))
        self.assertIn("A  staged.txt", git(path, "status", "--porcelain"))

    def test_failure_after_the_copy(self):
        path = self.private()
        with mock.patch.object(remove, "add_log", side_effect=OSError("disk full")):
            self.clean()
        self.as_it_was(path)
        self.assertEqual(self.reason(path), "problem: disk full")
        self.assertEqual(self.left(), [])

    def test_failure_is_no_use(self):
        """Or this one would wait 14 more days, though nobody touched it."""
        path = self.private()
        index = git(path, "rev-parse", "--absolute-git-dir") + "/index"
        os.utime(index, (practice.OLD, practice.OLD))
        with mock.patch.object(remove, "add_log", side_effect=OSError("disk full")):
            self.clean()
        self.assertEqual(self.reason(path), "problem: disk full")
        self.assertAlmostEqual(os.path.getmtime(index), practice.OLD, delta=2)
        self.clean()
        self.assertFalse(os.path.exists(path))

    def test_no_room_for_the_note(self):
        """The note says what is moved. The disk is full before it is written."""
        path = self.private()
        with mock.patch.object(base.os, "fsync", side_effect=OSError("disk full")):
            self.clean()
        self.as_it_was(path)
        self.assertEqual(self.left(), [])

    def test_a_note_never_loses_its_old_text(self):
        note = self.repo + "/.git/note.json"
        base.write_safely(note, "old")
        with mock.patch.object(base.os, "fsync", side_effect=OSError("disk full")), self.assertRaises(OSError):
            base.write_safely(note, "new")
        self.assertEqual(read(note), "old")

    def test_power_cut_while_the_note_is_written(self):
        write(self.repo + "/.git/worktree-trash/moving/1.json.new", '{"id":')
        remove.sweep(self.repo)
        self.assertEqual(self.left(), [])

    def test_power_cut_after_the_copy(self):
        path = self.private()
        with mock.patch.object(remove, "add_log", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.clean()
        self.assertEqual(len(self.left()), 4)
        remove.sweep(self.repo)
        self.as_it_was(path)
        self.assertEqual(self.left(), [])

    def test_copy_that_cannot_be_deleted_yet(self):
        """The first reason is told, and the next run tries again."""
        path = self.private()
        with (
            mock.patch.object(remove, "add_log", side_effect=OSError("disk full")),
            mock.patch.object(remove, "wipe", side_effect=OSError("held")),
        ):
            self.clean()
        self.as_it_was(path)
        self.assertEqual(self.reason(path), "problem: disk full")
        remove.sweep(self.repo)
        self.as_it_was(path)
        self.assertEqual(self.left(), [])

    def test_only_copy_is_never_deleted(self):
        """The folder did not come back: then the copy may be all there is."""
        path = self.private()
        with mock.patch.object(remove, "add_log", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.clean()
        away = self.repo + "/.git/worktree-trash/away"
        for name in os.listdir(away):
            remove.wipe(os.path.join(away, name))
        remove.sweep(self.repo)
        self.assertFalse(os.path.exists(path))
        saved = self.repo + "/.git/worktree-trash/saved/"
        self.assertEqual([read(saved + name + "/.env.local") for name in os.listdir(saved)], ["KEY=1"])

    def test_copy_in_the_list_is_never_deleted(self):
        """The line reached the disk and the failure came after it: `forget` can find this copy."""
        path, real = self.private(), remove.add_log

        def add_log(repo, *records):
            real(repo, *records)
            raise OSError("disk full")

        with mock.patch.object(remove, "add_log", add_log):
            self.clean()
        self.as_it_was(path)
        self.assertEqual(len(self.left()), 3)

    def test_conflict_nobody_solved(self):
        """git cannot write down staged files with a conflict in them, so this one is not even moved."""
        path = self.private()
        blob = git(path, "rev-parse", "HEAD:app.txt")
        lines = f"0 {'0' * 40}\tapp.txt\n" + "".join(f"100644 {blob} {n}\tapp.txt\n" for n in (1, 2, 3))
        subprocess.run(["git", "update-index", "--index-info"], cwd=path, input=lines.encode(), check=True)
        with mock.patch.object(remove, "aside", side_effect=AssertionError("it was moved")):
            self.clean()
        self.assertEqual(self.reason(path), "unsolved merge conflict: app.txt")
        self.assertEqual(self.left(), [])


class ForOwnerOnly(Case):
    park = 14

    def test_saved_files_also_of_older_versions(self):
        write(self.repo + "/.git/worktree-trash/saved/old-1/.env", "KEY=1")
        write(self.b.add("a", False, pr=None) + "/.env.local", "KEY=2")
        folder = self.repo + "/.git/worktree-trash/saved"
        if WINDOWS:
            subprocess.run(["icacls", folder, "/grant", "*S-1-1-0:(OI)(CI)R"], check=True, capture_output=True)
        else:
            os.chmod(folder, 0o755)
        self.clean()
        for name in os.listdir(folder):
            for d, _, files in os.walk(os.path.join(folder, name)):
                self.assertTrue(files)
                self.for_me(os.path.join(d, files[0]))
        self.for_me(folder)
        self.bring_back("a")
        self.assertEqual(read(self.b.cases["a"]["path"] + "/.env.local"), "KEY=2")

    def for_me(self, path):
        if not WINDOWS:
            top = self.repo + "/.git/worktree-trash/saved"
            return self.assertEqual(os.stat(top).st_mode & 0o777, 0o700)
        from worktree_trash import windows

        self.assertEqual(who_may_read(path), {windows._me(), "SY", "BA"}, path)
        return None


if __name__ == "__main__":
    unittest.main()
