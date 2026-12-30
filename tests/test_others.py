"""Tab completion, settings and finding repos."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import practice
from helpers import Case
from practice import git, link, write

from worktree_trash import cli, completion
from worktree_trash.base import WINDOWS, Problem, long
from worktree_trash.config import read_config
from worktree_trash.repos import find_repos


@unittest.skipUnless(WINDOWS, "names Windows keeps for itself")
class DeviceNames(unittest.TestCase):
    def test_a_file_called_nul_stays_a_file(self):
        for name in ("nul", "NUL", "con.txt", "aux"):
            self.assertEqual(long("C:\\a\\..\\b\\" + name), "\\\\?\\C:\\b\\" + name)
            self.assertEqual(long("\\\\?\\C:\\b\\" + name), "\\\\?\\C:\\b\\" + name)
        self.assertEqual(long("C:\\a\\..\\b\\normal.txt"), "\\\\?\\C:\\b\\normal.txt")


class Completion(Case):
    def test_words(self):
        def saved():
            return ["one", "two words"]

        self.assertIn("restore", completion.words([], saved))
        self.assertEqual(completion.words(["restore"], saved)[:2], ["one", "two words"])
        self.assertNotIn("one", completion.words(["restore", "one"], saved))
        self.assertEqual(completion.words(["auto"], saved)[:3], ["on", "off", "status"])
        self.assertEqual(completion.words(["report", "--repo"], saved), [])
        self.assertNotIn("--json", completion.words(["report", "--json"], saved))

    def test_every_option_is_known(self):
        """The list for completion must not fall behind the program."""
        subs = next(a for a in cli.parser()._actions if a.dest == "command").choices
        self.assertEqual(set(subs), set(completion.COMMANDS))
        for name, p in subs.items():
            real = {o for a in p._actions for o in a.option_strings if o.startswith("--")}
            self.assertEqual(real - {"--help"}, set(completion.OPTIONS[name]) - {"--help"}, name)

    def test_in_the_shells(self):
        """Ask the real shells, with a stand-in for the program that offers three names."""
        folder = tempfile.mkdtemp(prefix="worktree-trash-")
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        fake = 'worktree-trash() { printf "%s\\n" "alpha" "beta one" "alp two"; }\n'
        bash = (
            fake
            + completion.BASH
            + 'COMP_WORDS=(worktree-trash restore al); COMP_CWORD=2; _worktree_trash; printf "%s|" "${COMPREPLY[@]}"'
        )
        zsh = fake + "compdef() { :; }; compadd() { shift; printf '%s|' ${(P)1}; }\n"
        zsh += completion.ZSH + "words=(worktree-trash restore al); CURRENT=3; _worktree_trash"
        fish = 'function worktree-trash; printf "%s\\n" alpha "beta one" "alp two"; end\n' + completion.FISH
        fish += "complete -C 'worktree-trash restore al' | string join '|'"
        ps = "function worktree-trash { 'alpha'; 'beta one'; 'alp two' }\n" + completion.POWERSHELL
        ps += (
            "$l='worktree-trash restore al'; ([System.Management.Automation.CommandCompletion]::CompleteInput($l,$l.Length,$null)"
        )
        ps += ".CompletionMatches.CompletionText) -join '|'"
        want = {"bash": "alpha|alp\\ two|", "zsh": "alpha|beta one|alp two|", "fish": "alp two|alpha", "ps": "alpha|'alp two'"}
        tried = []
        for shell, text, command in (
            ("bash", bash, ["bash", "{}"]),
            ("zsh", zsh, ["zsh", "-f", "{}"]),
            ("fish", fish, ["fish", "--no-config", "{}"]),
            ("ps", ps, ["pwsh", "-NoProfile", "-File", "{}"]),
            ("ps", ps, ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "{}"]),
        ):
            exe = shutil.which(command[0])
            if not exe or "system32\\bash" in exe.lower() or ("windowsapps" in exe.lower() and shell == "bash"):
                continue  # that bash is a different computer
            file = os.path.join(folder, "try.ps1" if shell == "ps" else "try").replace("\\", "/")
            write(file, text)
            args = [exe, *(file if x == "{}" else x for x in command[1:])]
            done = subprocess.run(args, capture_output=True, encoding="utf-8", stdin=subprocess.DEVNULL)
            got = done.stdout.strip().replace("\n", "|") if shell == "fish" else done.stdout.strip()
            self.assertEqual(sorted(got.split("|")), sorted(want[shell].split("|")), (command[0], done.stderr))
            tried.append(command[0])
        print("shells tried:", *tried, file=sys.stderr)
        self.assertTrue(tried)

    def test_names_of_this_repo(self):
        self.b.add("a b", True, branch="ab")
        self.clean()
        env = {**practice.ENV, "WORKTREE_TRASH_CHATS": self.b.chats}
        command = [sys.executable, "-m", "worktree_trash", "_complete", "restore"]
        out = subprocess.run(command, cwd=self.repo, env=env, capture_output=True)
        self.assertEqual((out.returncode, out.stdout.split(b"\n")[0]), (0, b"a b"))


class Settings(Case):
    def test_settings_file(self):
        write(self.repo + "/worktree-trash.toml", 'generated = ["a/*"]\nquiet_days = 9\nmain = ["dev"]\nchats = "~/c"\n')
        config = read_config(self.repo)
        self.assertEqual((config.generated, config.quiet_days, config.main), (["a/*"], 9, ["dev"]))
        self.assertEqual(config.chats, os.path.expanduser("~/c"))
        for text in ("x = 1", "quiet_days = -1", "quiet_days = true", 'main = "dev"', "main = [1]", "main = [", "chats = 1"):
            write(self.repo + "/worktree-trash.toml", text)
            with self.assertRaises(Problem, msg=text):
                read_config(self.repo)

    def test_settings_count(self):
        """quiet_days, generated and keep_branches do what the README says."""
        write(self.b.add("a", True) + "/local/made.txt")
        self.b.add("b", True)
        self.branch("demo-shop")
        self.b.age_branches()
        self.config.quiet_days = 60
        rows = self.clean(branches=True)
        self.assertFalse(any(r["done"] for r in [*rows.worktrees, *rows.branches]))
        self.config.quiet_days = 3
        self.config.keep_branches = ["demo-*"]
        self.clean(branches=True)
        self.assertEqual([os.path.exists(self.b.cases[n]["path"]) for n in "ab"], [True, False])
        self.assertIn("demo-shop", self.branch_names())
        self.config.generated = ["local/*"]
        self.clean()
        self.assertFalse(os.path.exists(self.b.cases["a"]["path"]))


class FindRepos(Case):
    def test_find(self):
        root = self.b.root
        for name in ("Z", "y/x/w", "node_modules/pkg", "1/2/3/4/5"):
            git(root, "init", "-q", os.path.join(root, name))
        git(root, "init", "-q", os.path.join(root, "Z", "inner"))
        self.b.add("tree", True, folder="../../../outside")
        link(root + "/loop", root)
        found = [os.path.relpath(p, root).replace("\\", "/") for p in find_repos(root)]
        self.assertEqual(found, ["repo", "y/x/w", "Z"])
        with self.assertRaises(Problem):
            find_repos(root + "/nowhere")
