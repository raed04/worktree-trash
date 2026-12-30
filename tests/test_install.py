"""The install scripts, for real, against a made-up release on 127.0.0.1. Nothing outside a temporary folder is changed,
except that Windows gets a registry key of our own for a moment, in place of the one with the real PATH."""

import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import practice
from helpers import Case
from practice import read, write
from releases import TOP, Site, clean_env, run_ps1, run_sh

from worktree_trash import auto
from worktree_trash.base import WINDOWS

sys.path.insert(0, os.path.join(TOP, "packaging"))
import build
import notes
import start

PROGRAM = """
using System;
class P { static int Main(string[] words) {
  string here = AppDomain.CurrentDomain.BaseDirectory;
  if (words.Length > 0 && words[0] == "wait") { Console.WriteLine("on"); Console.In.ReadLine(); return 0; }
  string version = System.IO.File.ReadAllText(here + "version.txt");
  if (version == "broken") return 7;
  Console.WriteLine("worktree-trash " + version); return 0; } }
"""


class ByHand(unittest.TestCase):
    def test_try_install_starts_without_help_from_here(self):
        """GitHub starts it alone, without the search path that tests/run.py sets."""
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "GITHUB_ACTIONS")}
        script = os.path.join(TOP, "packaging", "try_install.py")
        said = subprocess.run([sys.executable, script, "v0"], env=env, capture_output=True, text=True).stderr
        self.assertEqual(said.strip(), "this is for a computer of GitHub")


class ThisComputerDoesNotAnswer(unittest.TestCase):
    """Now and then Windows drops all connections to itself for some seconds. That says nothing about the script."""

    def runs(self, codes, reached):
        """How often the script ran, and how it ended, when these are the exit codes and what each look at the server says."""
        done = [subprocess.CompletedProcess([], code, "", "") for code in codes]
        answers = iter(reached)
        with (
            mock.patch("releases.subprocess.run", side_effect=done) as run,
            mock.patch("releases.answers", side_effect=lambda _: next(answers, True)),
            mock.patch("releases.time.sleep"),
        ):
            end = run_ps1("powershell", {"SITE": "http://127.0.0.1:1"}).returncode
        return run.call_count, end

    def test_again_when_it_did_not_answer(self):
        self.assertEqual(self.runs([1, 0], [False, False, True]), (2, 0))

    def test_a_fault_of_the_script_stays_one(self):
        self.assertEqual(self.runs([1, 0], []), (1, 1))

    def test_not_for_ever(self):
        self.assertEqual(self.runs([1, 1, 1, 1], [False, True] * 9), (3, 1))


class Install(unittest.TestCase):
    """What both scripts share: a release folder, a web server and a home folder with a space in its name."""

    def setUp(self):
        top = tempfile.TemporaryDirectory(prefix="worktree-trash install ", ignore_cleanup_errors=True)
        self.addCleanup(top.cleanup)
        self.top = os.path.realpath(top.name)
        self.site_folder, self.home, self.bin = (os.path.join(self.top, n) for n in ("site", "home", "bin"))
        for folder in (self.site_folder, self.home, self.bin):
            os.makedirs(folder)
        for name in ("install.ps1", "install.sh"):
            shutil.copy(os.path.join(TOP, name), self.site_folder)
        self.site = Site(self.site_folder)
        self.addCleanup(self.site.close)

    def release(self, version):
        folder = os.path.join(self.top, "made", version)
        self.fill(folder, version)
        write(folder + "/_internal/library", version)
        build.pack(folder, os.path.join(self.site_folder, build.file_name()))
        build.write_sums(self.site_folder)

    def damage(self):
        with open(os.path.join(self.site_folder, build.file_name()), "r+b") as f:
            f.seek(200)
            f.write(b"!!!!")

    def good(self, done):
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def bad(self, done, words):
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertIn(words, " ".join((done.stdout + done.stderr).split()))


@unittest.skipUnless(WINDOWS, "Windows only")
class WindowsPowerShell(Install):
    shell = "powershell"

    @classmethod
    def setUpClass(cls):
        if not shutil.which(cls.shell):
            raise unittest.SkipTest(cls.shell + " is not here")
        folder = tempfile.TemporaryDirectory(prefix="worktree-trash-program-", ignore_cleanup_errors=True)
        cls.addClassCleanup(folder.cleanup)
        cls.program = os.path.join(folder.name, "worktree-trash.exe")
        make = f"Add-Type -TypeDefinition $env:PROGRAM -OutputAssembly '{cls.program}' -OutputType ConsoleApplication"
        env = {**os.environ, "PROGRAM": PROGRAM}
        subprocess.run(["powershell", "-NoProfile", "-Command", make], env=env, check=True, capture_output=True)

    def setUp(self):
        import winreg

        super().setUp()
        self.reg, self.key = winreg, rf"Software\worktree-trash-test-{os.getpid()}-{time.time_ns()}"
        self.addCleanup(self.drop_key)
        self.set_path(r"%USERPROFILE%\bin;C:\Some Thing\;")
        real = self.read_path("Environment")
        self.addCleanup(lambda: self.assertEqual(self.read_path("Environment"), real))  # the real one, untouched
        system = os.path.join(os.environ["SYSTEMROOT"], "System32")
        self.env = {**clean_env(self.site, self.home, self.bin + os.pathsep + system), "WORKTREE_TRASH_TEST_KEY": self.key}
        self.app = os.path.join(self.env["LOCALAPPDATA"], "Programs", "worktree-trash", "app")

    def fill(self, folder, version):
        os.makedirs(folder)
        shutil.copy(self.program, folder)
        write(folder + "/version.txt", version)

    def set_path(self, text):
        with self.reg.CreateKey(self.reg.HKEY_CURRENT_USER, self.key) as key:
            self.reg.SetValueEx(key, "Path", 0, self.reg.REG_EXPAND_SZ, text)

    def read_path(self, key=None):
        try:
            with self.reg.OpenKey(self.reg.HKEY_CURRENT_USER, key or self.key) as k:
                return self.reg.QueryValueEx(k, "Path")
        except FileNotFoundError:
            return None

    def drop_key(self):
        self.reg.DeleteKey(self.reg.HKEY_CURRENT_USER, self.key)

    def go(self, **options):
        return run_ps1(self.shell, self.env, **options)

    def version(self):
        return subprocess.run([self.app + r"\worktree-trash.exe"], capture_output=True, text=True).stdout.strip()

    def left(self):
        return os.listdir(os.path.dirname(self.app))

    def test_install_update_uninstall(self):
        self.release("0.2.0")
        said = self.good(self.go())
        self.assertIn("worktree-trash 0.2.0 is installed in " + self.app, said)
        self.assertIn("worktree-trash demo", said)
        self.assertEqual(self.version(), "worktree-trash 0.2.0")
        both = (rf"%USERPROFILE%\bin;C:\Some Thing\;{self.app}", self.reg.REG_EXPAND_SZ)
        self.assertEqual(self.read_path(), both)

        self.release("0.3.0")
        self.assertNotIn("PATH", self.good(self.go()))
        self.assertEqual(self.version(), "worktree-trash 0.3.0")
        self.assertEqual(read(self.app + "/_internal/library"), "0.3.0")
        self.assertEqual(self.read_path(), both)  # once
        self.assertEqual(self.left(), ["app"])

        self.assertIn("worktree-trash is gone", self.good(self.go(uninstall=True)))
        self.assertFalse(os.path.exists(os.path.dirname(self.app)))
        self.assertEqual(self.read_path(), ("%USERPROFILE%\\bin;C:\\Some Thing\\", self.reg.REG_EXPAND_SZ))
        self.assertIn("worktree-trash is not in", self.good(self.go(uninstall=True)))

    def test_nothing_is_changed_when_something_is_wrong(self):
        self.release("0.2.0")
        self.good(self.go())
        self.release("0.3.0")
        self.damage()
        self.bad(self.go(), "SHA256 differs")
        write(self.site_folder + "/SHA256SUMS", "")
        self.bad(self.go(), "is not in SHA256SUMS")
        self.release("broken")
        self.bad(self.go(), "does not start")
        os.remove(self.site_folder + "/SHA256SUMS")
        self.bad(self.go(), "could not download")
        self.env["WORKTREE_TRASH_DOWNLOAD"] = "http://example.invalid"
        self.bad(self.go(), "must start with https://")
        self.assertEqual(self.version(), "worktree-trash 0.2.0")
        self.assertEqual(self.left(), ["app"])

    def test_while_it_runs(self):
        self.release("0.2.0")
        self.good(self.go())
        with subprocess.Popen(
            [self.app + r"\worktree-trash.exe", "wait"], stdin=subprocess.PIPE, stdout=subprocess.PIPE
        ) as running:
            running.stdout.readline()
            self.release("0.3.0")
            self.bad(self.go(), "worktree-trash is running")
            self.bad(self.go(uninstall=True), "worktree-trash is running")
            running.stdin.close()
        self.assertEqual(self.version(), "worktree-trash 0.2.0")
        self.assertIn(self.app, self.read_path()[0])
        self.good(self.go())
        self.assertEqual(self.version(), "worktree-trash 0.3.0")

    def test_no_internet(self):
        del self.env["WORKTREE_TRASH_DOWNLOAD"]
        before = "function Invoke-WebRequest { throw 'The connection was closed unexpectedly.' }; "
        self.bad(self.go(before=before), "The connection was closed unexpectedly")
        self.bad(self.go(before=before), "Nothing was changed; check your internet connection")
        self.assertFalse(os.path.exists(self.app))


class PowerShell7(WindowsPowerShell):
    shell = "pwsh"


@unittest.skipUnless(WINDOWS and os.environ.get("WORKTREE_TRASH_REAL_TIMER"), "needs WORKTREE_TRASH_REAL_TIMER=1, on Windows")
class UninstallWithTimer(Case):
    """Real tasks in the Task Scheduler: only those of the program that goes are taken out."""

    def test_only_its_own(self):
        w = WindowsPowerShell("test_no_internet")
        w.setUpClass()
        self.addCleanup(w.doClassCleanups)
        w.setUp()
        self.addCleanup(w.doCleanups)
        w.release("0.2.0")
        w.good(w.go())
        write(w.app + "/worktree-trashw.exe")
        second = practice.Practice()
        self.addCleanup(second.close)
        for repo in (self.repo, second.repo):
            self.addCleanup(auto.turn_off, repo)
        with mock.patch.multiple(sys, executable=w.app + r"\worktree-trash.exe", frozen=True, create=True):
            auto.turn_on(self.repo, "03:33", [])
        auto.turn_on(second.repo, "03:33", [])
        self.assertIn("Switched off the daily run", w.good(w.go(uninstall=True)))
        self.assertFalse(auto.is_there(self.repo))
        self.assertTrue(auto.is_there(second.repo))


@unittest.skipIf(WINDOWS, "Mac and Linux only")
class Shell(Install):
    def setUp(self):
        super().setUp()
        if not shutil.which("curl"):
            self.skipTest("curl is not here")
        # A crontab of our own, and no way to the real gh.
        write(self.bin + "/crontab", '#!/bin/sh\ncase $1 in -l) cat "$HOME/table" ;; -) cat >"$HOME/table" ;; esac\n')
        os.chmod(self.bin + "/crontab", 0o755)
        for name in ("curl", "wget", "git", "sha256sum", "shasum", "python3"):
            if real := shutil.which(name):
                os.symlink(real, os.path.join(self.bin, name))
        tools = "/usr/bin:/bin:/usr/sbin:/sbin"
        self.env = {**clean_env(self.site, self.home, f"{self.bin}:{tools}"), "SHELL": "/bin/zsh"}
        self.base = self.home + "/.local/share/worktree-trash"
        self.link = self.home + "/.local/bin/worktree-trash"

    def fill(self, folder, version):
        code = 'echo "worktree-trash $(cat "$(dirname "$(readlink -f "$0")")/_internal/library")"'
        write(folder + "/worktree-trash", "#!/bin/sh\n" + ("exit 7" if version == "broken" else code) + "\n")
        os.chmod(folder + "/worktree-trash", 0o755)

    def go(self, *words):
        return run_sh(self.env, *words)

    def version(self):
        return subprocess.run([self.link], capture_output=True, text=True).stdout.strip()

    def test_install_update_uninstall(self):
        write(self.home + "/.zshrc", "alias x=y")  # its last line has no end
        self.release("0.2.0")
        said = self.good(self.go())
        self.assertIn("worktree-trash 0.2.0 is installed", said)
        self.assertIn("worktree-trash demo", said)
        self.assertEqual(self.version(), "worktree-trash 0.2.0")
        rc = 'alias x=y\nexport PATH="$HOME/.local/bin:$PATH" # added by worktree-trash\n'
        self.assertEqual(read(self.home + "/.zshrc"), rc)
        done = subprocess.run(["sh", "-c", '. "$HOME/.zshrc"; worktree-trash'], env=self.env, capture_output=True, text=True)
        self.assertEqual(done.stdout, "worktree-trash 0.2.0\n")

        first = os.path.realpath(self.link)
        for version in ("0.3.0", "0.4.0"):
            self.release(version)
            self.good(self.go())
            self.assertEqual(self.version(), "worktree-trash " + version)
            self.assertEqual(read(self.home + "/.zshrc"), rc)
            self.assertEqual(os.path.exists(first), version == "0.3.0")  # one that still runs keeps its files for one update
            self.assertEqual(sorted(os.listdir(self.base)), ["current", "versions"])
            self.assertEqual(len(os.listdir(self.base + "/versions")), 2)

        quiet = ">/dev/null 2>&1 # worktree-trash"
        others = f"0 1 * * * echo mine\n1 2 * * * python -m worktree_trash _auto --repo /b {quiet} b {'0' * 8}\n"
        ours = f"3 3 * * * env 'PATH=/x y' '{self.base}/current/worktree-trash' _auto --repo /a {quiet} a {'1' * 8}\n"
        os.symlink(self.home, self.top + "/other way")  # the program itself sees paths without links
        self.env["WORKTREE_TRASH_HOME"] = self.top + "/other way/.local/share/worktree-trash"
        self.good(self.go("--uninstall"))
        self.good(self.go())
        write(self.home + "/table", others + ours)
        self.assertIn("Switched off the daily runs", self.good(self.go("--uninstall")))
        self.assertEqual(read(self.home + "/table"), others)
        self.assertEqual(read(self.home + "/.zshrc"), "alias x=y\n")
        self.assertFalse(os.path.lexists(self.link))
        self.assertFalse(os.path.exists(self.base))
        self.assertIn("worktree-trash is not in", self.good(self.go("--uninstall")))

    def test_the_file_of_each_shell(self):
        self.release("0.2.0")
        mac = platform.system() == "Darwin"
        files = {"/bin/bash": ".profile" if mac else ".bashrc", "/bin/sh": ".profile"}
        files["/usr/bin/fish"] = ".config/fish/conf.d/worktree-trash.fish"
        for shell, file in files.items():
            self.env["SHELL"] = shell
            self.good(self.go())
            self.assertIn("# added by worktree-trash", read(f"{self.home}/{file}"))
            write(self.home + "/.local/bin/other")
            self.assertIn("so it stays on your PATH", self.good(self.go("--uninstall")))
            os.remove(self.home + "/.local/bin/other")
            self.good(self.go("--uninstall"))
            self.assertNotIn("worktree-trash", read(f"{self.home}/{file}") or "")
        self.env["PATH"] += f":{self.home}/.local/bin"  # on PATH already: no file is changed
        self.good(self.go())
        self.assertNotIn("worktree-trash", read(f"{self.home}/.profile"))

    def test_nothing_is_changed_when_something_is_wrong(self):
        self.release("0.2.0")
        self.good(self.go())
        self.release("0.3.0")
        self.damage()
        self.bad(self.go(), "SHA256 differs")
        write(self.site_folder + "/SHA256SUMS", "")
        self.bad(self.go(), "is not in SHA256SUMS")
        self.release("broken")
        self.bad(self.go(), "does not start")
        os.remove(self.site_folder + "/SHA256SUMS")
        self.bad(self.go(), "could not download")
        self.bad(self.go("--wrong"), "the only option")
        self.env["WORKTREE_TRASH_DOWNLOAD"] = "http://example.invalid"
        self.bad(self.go(), "must start with https://")
        self.assertEqual(self.version(), "worktree-trash 0.2.0")
        self.assertEqual(len(os.listdir(self.base + "/versions")), 1)

    def test_half_a_script_does_nothing(self):
        self.release("0.2.0")
        text = read(self.site_folder + "/install.sh")
        for part in (0.3, 0.6, 0.9, 0.995):
            write(self.site_folder + "/install.sh", text[: int(len(text) * part)])
            self.go()
            self.assertEqual(os.listdir(self.home), [])

    def test_one_from_somewhere_else_stays(self):
        self.release("0.2.0")
        write(self.link, "from uv")
        self.bad(self.go(), "another worktree-trash already")
        self.good(self.go("--uninstall"))
        self.assertEqual(read(self.link), "from uv")
        self.assertFalse(os.path.exists(self.base))

    def test_wget(self):
        if not shutil.which("wget"):
            self.skipTest("wget is not here")
        self.release("0.2.0")
        tools = os.path.join(self.top, "few tools")
        os.makedirs(tools)
        for name in [
            "sh",
            "uname",
            "tar",
            "gzip",
            "mkdir",
            "rm",
            "mv",
            "ln",
            "ls",
            "cat",
            "cut",
            "awk",
            "sed",
            "grep",
            "tail",
            "date",
            "dirname",
            "readlink",
            "wget",
            "sha256sum",
        ]:
            os.symlink(shutil.which(name), os.path.join(tools, name))
        self.env["PATH"] = tools
        script = os.path.join(self.site_folder, "install.sh")
        sh = shutil.which("sh")
        self.assertIn("git was not found", self.good(subprocess.run([sh, script], env=self.env, capture_output=True, text=True)))
        self.assertEqual(self.version(), "worktree-trash 0.2.0")

    def test_no_internet(self):
        del self.env["WORKTREE_TRASH_DOWNLOAD"]
        os.remove(self.bin + "/curl")
        real = shutil.which("curl")  # still gets the script itself, from the made-up release
        write(self.bin + "/curl", f'#!/bin/sh\ncase "$*" in *github.com*) printf 000; exit 6 ;; *) exec "{real}" "$@" ;; esac\n')
        os.chmod(self.bin + "/curl", 0o755)
        self.bad(self.go(), "(answer 000). Nothing was changed; check your internet connection")
        self.assertFalse(os.path.lexists(self.link))


class Release(unittest.TestCase):
    def test_notes(self):
        changes = "# Changes\n\n## 0.2.0 (2027-01-02)\n\nNew.\n\n- a\n\n## 0.1.0 (never)\n\nOld.\n"
        self.assertEqual(notes.notes("v0.2.0", changes, "0.2.0"), "New.\n\n- a")
        for tag, code in (("v0.2.1", "0.2.0"), ("v0.1.0", "0.1.0"), ("v0.3.0", "0.3.0")):
            with self.assertRaises(SystemExit):
                notes.notes(tag, changes, code)
        self.assertRegex(read(os.path.join(TOP, "CHANGELOG.md")), rf"(?m)^## {build.version()} \(")

    def test_git_does_not_see_the_libraries_of_the_program(self):
        for before, after in (
            ({"LD_LIBRARY_PATH": "/app"}, None),
            ({"LD_LIBRARY_PATH": "/app", "LD_LIBRARY_PATH_ORIG": "/mine"}, "/mine"),
            ({"LD_LIBRARY_PATH": "/mine"}, "/mine"),
        ):
            env = dict(before)
            with mock.patch.object(start.sys, "platform", "linux"):
                start.tidy(env, "/app")
            self.assertEqual(env.get("LD_LIBRARY_PATH"), after)
            self.assertNotIn("LD_LIBRARY_PATH_ORIG", env)


if __name__ == "__main__":
    unittest.main()
