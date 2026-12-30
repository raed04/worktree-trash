"""How worktree-trash starts itself again: from Python, and as the ready-made program."""

import contextlib
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from practice import write

from worktree_trash import auto, remove
from worktree_trash.base import WINDOWS, own_command


class OwnCommand(unittest.TestCase):
    def setUp(self):
        top = tempfile.TemporaryDirectory(prefix="worktree-trash own ")  # with a space, as in C:\Users\Anna Smith
        self.addCleanup(top.cleanup)
        self.top = os.path.realpath(top.name)

    def program(self, *names):
        """The files of a ready-made program, and Python made to believe that it runs from the first one."""
        for name in names:
            write(os.path.join(self.top, name))
        return self.runs_as(os.path.normpath(os.path.join(self.top, names[0])), frozen=True)

    @contextlib.contextmanager
    def runs_as(self, exe, frozen=False):
        with mock.patch.object(sys, "executable", exe), mock.patch.object(sys, "frozen", frozen, create=True):
            yield

    def test_with_python(self):
        self.assertEqual(own_command(), [sys.executable, "-P", "-m", "worktree_trash"])
        done = subprocess.run([*own_command(), "--version"], capture_output=True, text=True)
        self.assertTrue(done.stdout.startswith("worktree-trash "), done)

    @unittest.skipUnless(WINDOWS, "Windows only")
    def test_with_python_without_a_window(self):
        folder = os.path.dirname(sys.executable)
        quiet = [os.path.join(folder, "pythonw.exe"), "-P", "-m", "worktree_trash"]
        self.assertEqual(own_command(window=False), quiet)
        with self.runs_as(quiet[0]):  # the timer started pythonw: its helper is python again
            self.assertEqual(own_command()[0], os.path.join(folder, "python.exe"))

    @unittest.skipUnless(WINDOWS, "Windows only")
    def test_ready_made_on_windows(self):
        app = os.path.join(self.top, "app")
        with self.program("app/worktree-trash.exe", "app/worktree-trashw.exe"):
            self.assertEqual(own_command(), [os.path.join(app, "worktree-trash.exe")])
            self.assertEqual(own_command(window=False), [os.path.join(app, "worktree-trashw.exe")])
        with self.runs_as(os.path.join(app, "worktree-trashw.exe"), frozen=True):
            self.assertEqual(own_command(), [os.path.join(app, "worktree-trash.exe")])

    @unittest.skipIf(WINDOWS, "not on Windows")
    def test_ready_made_elsewhere(self):
        """An update puts the new version into a new folder: the timer must not point at the folder of the old one."""
        with self.program("versions/0.2.0-1/worktree-trash"):
            self.assertEqual(own_command(), [os.path.join(self.top, "versions/0.2.0-1/worktree-trash")])
            os.symlink("versions/0.2.0-1", self.top + "/current")
            self.assertEqual(own_command(), [self.top + "/current/worktree-trash"])
            write(self.top + "/versions/0.3.0-1/worktree-trash", "new")
            os.unlink(self.top + "/current")
            os.symlink("versions/0.3.0-1", self.top + "/current")
            self.assertEqual(own_command(), [self.top + "/current/worktree-trash"])

    def test_the_helper_without_a_window_gets_the_same_words(self):
        """Under the Windows timer there is no window, so the work is done by a hidden second process."""
        with (
            mock.patch.object(sys, "stdout", None),
            mock.patch.object(sys, "argv", ["worktree-trash", "_auto", "--repo", "C:/a b/c"]),
            mock.patch.object(auto.subprocess, "run", return_value=mock.Mock(returncode=4)) as run,
        ):
            self.assertEqual(auto.run("C:/a b/c", None), 4)
        self.assertEqual(run.call_args.args[0], [*own_command(), "_auto", "--repo", "C:/a b/c"])

    def test_background_freeing_uses_it(self):
        with (
            self.program("app/worktree-trash.exe" if WINDOWS else "app/worktree-trash"),
            mock.patch.object(remove.subprocess, "Popen") as start,
        ):
            remove.drop_in_background(self.top)
            self.assertEqual(start.call_args.args[0], [sys.executable, "_drop", "--repo", self.top])


if __name__ == "__main__":
    unittest.main()
