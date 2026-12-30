"""When something is in the way, worktree-trash says so and goes on with the rest, and it never guesses."""

import contextlib
import io
import itertools
import json
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

import practice
from console import Console
from helpers import Case
from practice import git, link, write
from test_menu import Hands

from worktree_trash import check, clean, cli, keep, pulls, remove
from worktree_trash.base import WINDOWS, Problem, key

GITHUB, BITBUCKET, OWN = "https://github.com/me/app.git", "git@bitbucket.org:me/app.git", "git@code.firm.de:me/app.git"
NOT_SIGNED_IN = (4, "To get started with GitHub CLI, please run:  gh auth login")
OTHER_HOST = (1, "none of the git remotes configured for this repository point to a known GitHub host")
OFFLINE = (1, "error connecting to api.github.com")


class InHere(Case):
    """Runs the command line in this process, so parts of it can be replaced."""

    gh = "gh"

    def answer(self, code, err="", out="[]"):
        self.said_by_gh = subprocess.CompletedProcess([], code, out.encode(), err.encode())

    def around(self):
        both = mock.patch.dict(os.environ, {"WORKTREE_TRASH_CHATS": self.b.chats})
        found = mock.patch.object(pulls, "program", lambda name: self.gh if name == "gh" else None)
        asked = mock.patch.object(pulls, "_ask_gh", lambda *_: self.said_by_gh)
        later = mock.patch("worktree_trash.remove.drop_in_background")
        return both, found, asked, later

    def say(self, *args, answer="yes"):
        out, err, on = io.StringIO(), io.StringIO(), contextlib.ExitStack()
        with on:
            for patch in self.around():
                on.enter_context(patch)
            on.enter_context(mock.patch("builtins.input", return_value=answer))
            on.enter_context(contextlib.redirect_stdout(out))
            on.enter_context(contextlib.redirect_stderr(err))
            code = cli.main([*args, *(() if args[0] == "_auto" or "--scan" in args else ("--repo", self.repo))])
            if args[0] == "_auto":
                return code, out.getvalue(), err.getvalue()
        return code, out.getvalue(), err.getvalue()

    def menu(self, *keys, scan=None):
        hands, on, here = Hands(*keys), contextlib.ExitStack(), os.getcwd()
        os.chdir(self.repo)
        try:
            with on:
                for patch in self.around():
                    on.enter_context(patch)
                on.enter_context(contextlib.redirect_stdout(io.StringIO()))
                cli.do_menu(hands, scan)
        finally:
            os.chdir(here)
        self.assertEqual(hands.keys, [])
        self.screens = hands.screens
        return hands.screens[-1]

    def remote(self, url, name="origin"):
        git(self.repo, "config", f"remote.{name}.url", url)


class Stayed(InHere):
    """`clean` names each one that was in the list the user said yes to, but is still there."""

    def refuse(self, name, why):
        real = remove.take

        def take(repo, tree, park, config):
            if os.path.basename(tree["worktree"]) == name:
                raise Problem(why)
            return real(repo, tree, park, config)

        return mock.patch.object(remove, "take", take)

    def two(self):
        a, b = self.b.add("a", True, pr=None, commits=0), self.b.add("b", True, pr=None, commits=0)
        self.b.finish()
        return a, b

    def test_a_program_is_using_it(self):
        a, b = self.two()
        with self.refuse("a", remove.IN_USE):
            code, out, _ = self.say("clean", "--yes", "--wait", "--no-prs")
        self.assertEqual((code, os.path.exists(a), os.path.exists(b)), (0, True, False))
        self.assertIn(f"  stayed: {os.path.normpath(a)} - a program is using it\n", out)
        self.assertNotIn(os.path.normpath(b), out)
        self.assertIn("Bring one back", out)

    def test_a_real_problem(self):
        a, _ = self.two()
        with self.refuse("a", "the saved copy differs: x"):
            code, out, _ = self.say("clean", "--yes", "--wait", "--no-prs")
        self.assertEqual(code, 4)
        self.assertEqual(out.count("stayed:"), 1)
        self.assertIn(f"  stayed: {os.path.normpath(a)} - the saved copy differs: x\n", out)

    def test_the_one_it_lends_to_could_not_go(self):
        host, guest = self.b.add("host", True, pr=None, commits=0), self.b.add("guest", True, pr=None, commits=0)
        write(host + "/node_modules/a/i.js")
        link(guest + "/node_modules", host + "/node_modules")
        self.b.finish()
        with self.refuse("guest", remove.IN_USE):
            code, out, _ = self.say("clean", "--yes", "--wait", "--no-prs")
        self.assertEqual(code, 0)
        self.assertIn(f"  stayed: {os.path.normpath(host)} - {clean.LENDS}\n", out)
        self.assertIn(f"  stayed: {os.path.normpath(guest)} - {remove.IN_USE}\n", out)
        self.assertNotIn("Bring one back", out)  # there is none

    def test_used_between_the_question_and_the_yes(self):
        """It was in the list on the screen, but the second look finds something new in it."""
        a, b = self.two()

        def answer(_):
            write(a + "/idea.md", "written while the question was open")
            os.utime(a, (practice.OLD, practice.OLD))
            return "yes"

        with mock.patch.object(cli, "ask", lambda question: answer(question) == "yes"):
            code, out, _ = self.say("clean", "--wait", "--no-prs")
        self.assertEqual((code, os.path.exists(a), os.path.exists(b)), (0, True, False))
        self.assertIn(f"  stayed: {os.path.normpath(a)} - uncommitted: idea.md\n", out)

    def test_what_was_never_in_the_list_is_not_named(self):
        self.two()
        self.b.add("c", False, pr=None)
        self.b.finish()
        self.assertNotIn("stayed:", self.say("clean", "--yes", "--wait", "--no-prs")[1])

    @unittest.skipUnless(WINDOWS, "elsewhere an open file does not stop its folder from moving")
    def test_a_file_that_is_really_open(self):
        a, _ = self.two()
        self.b.hold = a + "/node_modules/held.js"
        write(self.b.hold)
        self.b.finish()
        code, out, _ = self.say("clean", "--yes", "--wait", "--no-prs")
        self.assertEqual(code, 0)
        self.assertIn(f"  stayed: {os.path.normpath(a)} - a program is using it\n", out)


class NoList(InHere):
    """GitHub's list of pull requests cannot be read."""

    def setUp(self):
        super().setUp()
        self.answer(*NOT_SIGNED_IN)
        self.merged = self.b.add("in-main", True, pr=None, commits=0)
        self.open = self.b.add("open-work", False, pr=None)
        self.b.finish()

    def test_menu_opens_and_says_what_to_do(self):
        self.remote(GITHUB)
        for gh, said, do in (
            ("gh", NOT_SIGNED_IN, "gh auth login"),
            ("gh", OTHER_HOST, "gh auth login"),  # signed in, but somewhere else
            (None, NOT_SIGNED_IN, "cli.github.com"),
            ("gh", OFFLINE, "error connecting"),
        ):
            self.gh = gh
            self.answer(*said)
            line = next(x for x in self.menu("", "q").splitlines() if "main branch counts" in x)
            self.assertIn(do, line[:79], "must be readable on a screen of 80")
            self.assertRegex(self.screens[-1], r"Can go \(1\).*Stays \(1\)")
            self.assertRegex(self.screens[-1], r"in-main .*finished and merged")

    def test_menu_says_it_again_after_looking_again(self):
        self.remote(GITHUB)
        self.assertIn("main branch counts", self.menu("down", "r", "", "q"))
        self.assertIn("looked again", self.menu(lambda: self.answer(0), "r", "", "q"))

    def test_menu_removes_only_what_is_in_main(self):
        self.remote(GITHUB)
        self.menu("enter", "y", "", "q")
        self.assertEqual((os.path.exists(self.merged), os.path.exists(self.open)), (False, True))

    def test_menu_puts_nothing_away(self):
        """It could be work of an open pull request, and nobody could say so."""
        self.remote(GITHUB)
        self.assertIn("cannot be put away", self.menu("2", "space", "", "enter", "", "q"))
        self.assertTrue(os.path.exists(self.open))

    def test_menu_puts_nothing_away_when_gh_fails_later(self):
        self.remote(GITHUB)
        self.answer(0)
        last = self.menu("2", lambda: self.answer(*NOT_SIGNED_IN), "enter", "y", "", "q")
        self.assertIn("not done: gh could not read", last)
        self.assertTrue(os.path.exists(self.open))
        self.answer(0)
        last = self.menu(lambda: self.answer(*NOT_SIGNED_IN), "enter", "y", "", "q")
        self.assertIn("not done: gh could not read", last)
        self.assertTrue(os.path.exists(self.merged))

    def test_menu_with_several_projects(self):
        self.remote(GITHUB)
        b = practice.Practice(os.path.join(self.b.root, "other"))
        self.addCleanup(b.close)
        said = self.menu("", "q", scan=[self.b.root])
        self.assertIn("1 of 2 projects", said)
        self.assertIn("gh auth login", said)

    def test_command_line_stops_for_github(self):
        for url in (GITHUB, "git@github-work:me/app.git", "https://firm.ghe.com/me/app", "git@github.firm.com:me/app.git"):
            self.remote(url)
            for gh, said in (("gh", NOT_SIGNED_IN), ("gh", OTHER_HOST), (None, NOT_SIGNED_IN), ("gh", OFFLINE)):
                self.gh = gh
                self.answer(*said)
                for args in (("report",), ("clean", "--yes"), ("report", "--park", "1")):
                    with self.assertRaisesRegex(Problem, "--no-prs", msg=(url, gh, said, args)):
                        self.say(*args)
        self.assertTrue(os.path.exists(self.merged))

    def test_command_line_goes_on_elsewhere(self):
        for url in (BITBUCKET, OWN, "https://bitbucket.org/me/me.github.io.git", "D:/repos/app.git", "/srv/github.com/app"):
            self.remote(url)
            for gh in ("gh", None):
                self.gh = gh
                code, out, _ = self.say("report")
                self.assertEqual(code, 0, url)
                self.assertIn("only work that is in the main branch counts as finished", out)
                self.assertIn("1 of 2 worktrees can go", out)

    def test_elsewhere_and_github(self):
        self.remote(BITBUCKET)
        self.remote(GITHUB, "mirror")
        with self.assertRaisesRegex(Problem, "--no-prs"):
            self.say("report")

    def test_a_server_that_may_be_github_stops_a_run_that_parks(self):
        """gh knows no server at all, so nobody can say what is open on this one."""
        self.remote(OWN)
        for args in (("report", "--park", "1"), ("clean", "--yes", "--park", "1"), ("auto", "on")):
            with self.assertRaisesRegex(Problem, "gh auth login"):
                self.say(*args)
        for args in ((), ("--park", "1")):
            self.assertEqual(self.say("_auto", "--repo", self.repo, *args)[0], 1)
        self.assertTrue(os.path.exists(self.merged) and os.path.exists(self.open))

    def test_the_daily_run_stops_for_github(self):
        self.remote(GITHUB)
        for args in ((), ("--park", "1")):
            code, out, _ = self.say("_auto", "--repo", self.repo, *args)
            self.assertEqual(code, 1)
            self.assertIn("gh auth login", out)
        self.assertTrue(os.path.exists(self.merged) and os.path.exists(self.open))

    def test_a_server_gh_knows_must_answer(self):
        self.remote(OWN)
        self.answer(1, "HTTP 401: Bad credentials\nTry authenticating with:  gh auth login")
        with self.assertRaisesRegex(Problem, "401"):
            self.say("report")

    def test_no_run_that_parks_may_go_on_without_the_list(self):
        """Whoever asks for it: the engine itself refuses."""
        self.remote(GITHUB)
        on = contextlib.ExitStack()
        with on:
            for patch in self.around():
                on.enter_context(patch)
            with self.assertRaises(Problem):
                clean.run(self.repo, clean.Options(park=1, go_on=True), self.config, dry=True)


@contextlib.contextmanager
def closed(folder):
    """A folder this user really has no right to list."""
    me = os.environ.get("USERNAME", "")
    if WINDOWS:
        subprocess.run(["icacls", folder, "/deny", f"{me}:(RD)"], check=True, capture_output=True)
    else:
        os.chmod(folder, 0)
    try:
        yield
    finally:
        if WINDOWS:
            subprocess.run(["icacls", folder, "/remove:d", me], check=True, capture_output=True)
        else:
            os.chmod(folder, 0o755)


class Unreadable(InHere):
    def setUp(self):
        super().setUp()
        self.done = [self.b.add(n, True, pr=None, commits=0) for n in ("one", "two")]
        self.odd = self.b.add("odd", True, pr=None, commits=0)
        self.shut = self.odd + "/local/of-docker"
        write(self.shut + "/x")
        write(self.b.add("other", False, pr=None) + "/node_modules/a/i.js")
        self.b.finish()

    def shutting(self, *folders):
        """Those folders cannot be read, everything else can."""
        real, bad = check._entries, {key(f) for f in folders or (self.shut,)}

        def entries(folder):
            if key(check.plain(folder)) in bad:
                raise PermissionError(13, "Permission denied")
            return real(folder)

        return mock.patch.object(check, "_entries", entries)

    def whys(self, result):
        return {os.path.basename(r["path"]): (r["action"], r["reason"]) for r in result.worktrees}

    def look(self, dry=True, **options):
        return clean.run(self.repo, clean.Options(**options), self.config, pulls=[], dry=dry)

    def test_only_that_one_has_the_problem_and_nothing_goes(self):
        """odd may borrow packages from any other one: so none may go while nobody can see."""
        for dry in (True, False):
            with self.shutting():
                result = self.look(dry)
            whys = self.whys(result)
            self.assertRegex(whys["odd"][1], r"^problem: cannot read .*of-docker: Permission denied$")
            for name in ("one", "two"):
                self.assertEqual(whys[name][0], "keep")
                self.assertRegex(whys[name][1], r"^cannot tell if its packages are used: cannot read .*of-docker$")
            self.assertEqual(whys["other"], ("keep", "commits not proven merged"))
            self.assertEqual(result.emptied, [])  # odd may borrow these too
        self.assertTrue(all(map(os.path.exists, [*self.done, self.odd, self.b.cases["other"]["path"] + "/node_modules"])))
        self.assertEqual([r["done"] for r in self.look(False).worktrees].count(True), 2)  # odd has a file of its own

    def test_main_folder(self):
        write(self.repo + "/shut/x")
        with self.shutting(self.repo + "/shut"):
            whys = self.whys(self.look(False))
            code = self.say("clean", "--yes", "--no-prs")[0]
        self.assertRegex(whys["one"][1], r"^cannot tell if its packages are used: cannot read .*shut$")
        self.assertEqual(code, 4)
        self.assertTrue(all(map(os.path.exists, self.done)))

    def test_inside_a_package_folder(self):
        write(self.odd + "/node_modules/@me/x")
        with self.shutting(self.odd + "/node_modules/@me"):
            self.assertEqual({w[0] for w in self.whys(self.look()).values()}, {"keep"})

    def test_what_is_said(self):
        with self.shutting():
            code, out, _ = self.say("report", "--no-prs")
            self.assertEqual(code, 0)
            self.assertIn("0 of 4 worktrees can go", out)
            self.assertIn("cannot tell if its packages are used (2)", out)
            code, out, _ = self.say("clean", "--yes", "--no-prs")
        self.assertEqual(code, 4)
        for path in (*self.done, self.odd):
            self.assertIn(f"stayed: {os.path.normpath(path)} - cannot ", out)

    def test_the_daily_run_is_not_silent(self):
        """Else nothing would be cleaned any more, and nobody would hear of it."""
        with self.shutting():
            code, out, _ = self.say("_auto", "--repo", self.repo, "--no-prs")
        self.assertEqual(code, 1)
        self.assertRegex(out.strip().splitlines()[-1], "cannot read .*of-docker")

    def test_in_the_menu(self):
        with self.shutting():
            last = self.menu(self.wait, "", "2", "", "q")
            self.assertRegex(last, r"one .*cannot tell if its packages")
            self.menu("enter", "y", "", "q")
        self.assertTrue(all(map(os.path.exists, self.done)))

    def wait(self):
        from worktree_trash import browse

        for t in browse.threading.enumerate():
            if isinstance(t, browse.Borrowers):
                t.join(20)

    @unittest.skipIf(not WINDOWS and os.geteuid() == 0, "root may read everything")
    def test_a_folder_that_is_really_closed(self):
        with closed(self.shut):
            code, out, _ = self.say("report", "--no-prs")
            self.assertEqual(code, 0)
            self.assertRegex(out, r"problem: cannot read|cannot read")
            self.assertIn("0 of 4 worktrees can go", out)
            self.say("clean", "--yes", "--no-prs")
        self.assertTrue(all(map(os.path.exists, self.done)))


class KeepPackages(InHere):
    def setUp(self):
        super().setUp()
        self.goes = self.b.add("goes", True, pr=None, commits=0)
        write(self.goes + "/node_modules/a/i.js")
        stays = self.b.add("stays", False, pr=None)
        self.packs = [stays + "/node_modules", stays + "/web/.next"]
        for p in self.packs:
            write(p + "/i.js")
        own = self.b.add("own", False, pr=None)
        write(own + "/node_modules/.env", "K=1")  # somebody's own file: never emptied
        fresh = self.b.add("fresh", False, pr=None)
        write(fresh + "/node_modules/i.js")
        self.b.fresh = {"fresh"}
        self.b.finish()

    def there(self):
        return [os.path.exists(p) for p in self.packs]

    def test_report_says_how_many_clean_empties(self):
        out = self.say("report", "--no-prs")[1]
        self.assertRegex(out, r"(?ms)^clean also empties 2 package folders in worktrees that stay.*--keep-packages")
        said = json.loads(self.say("report", "--no-prs", "--json")[1])["repos"][0]
        self.assertEqual((said["would_empty"], said["emptied"]), (2, []))
        self.assertEqual(self.there(), [True, True])
        out = self.say("clean", "--yes", "--no-prs", "--wait")[1]
        self.assertIn("2 package folders emptied", out)
        self.assertEqual(self.there(), [False, False])
        out = self.say("report", "--no-prs")[1]
        self.assertNotIn("--keep-packages", out)

    def test_count_and_deed_agree(self):
        """Also with a limit, with parking, and when one lends to another."""
        link(self.b.cases["fresh"]["path"] + "/lib", self.packs[1])
        self.b.finish()
        for options in ({}, {"most": 0}, {"park": 14}):
            want = clean.run(self.repo, clean.Options(**options), self.config, pulls=[], dry=True).would_empty
            got = clean.run(self.repo, clean.Options(**options), self.config, pulls=[])
            self.assertEqual(want, len(got.emptied), options)
            self.assertIsNone(got.would_empty)
            for name in ("goes", "stays"):
                if not os.path.exists(self.b.cases[name]["path"]):
                    self.bring_back(name)
                write(self.b.cases[name]["path"] + "/node_modules/i.js")
            self.b.finish()

    def test_the_switch(self):
        code, out, _ = self.say("report", "--no-prs", "--keep-packages")
        self.assertNotIn("package folders in worktrees that stay", out)
        self.assertIn("worktree-trash clean", out)
        self.assertIn("--keep-packages", out.splitlines()[-1])
        said = json.loads(self.say("report", "--no-prs", "--json", "--keep-packages")[1])["repos"][0]
        self.assertEqual(said["would_empty"], 0)
        code, out, _ = self.say("clean", "--no-prs", "--keep-packages", "--wait")
        self.assertEqual((code, self.there(), os.path.exists(self.goes)), (0, [True, True], False))
        self.assertNotIn("lose their packages", out)

    def test_the_setting(self):
        write(self.repo + "/worktree-trash.toml", "keep_packages = true\n")
        self.assertNotIn("package folders in worktrees that stay", self.say("report", "--no-prs")[1])
        self.say("clean", "--no-prs", "--yes", "--wait")
        self.assertEqual((self.there(), os.path.exists(self.goes)), ([True, True], False))
        write(self.repo + "/worktree-trash.toml", "keep_packages = 1\n")
        with self.assertRaisesRegex(Problem, "keep_packages has a wrong value"):
            self.say("report", "--no-prs")

    def test_nothing_finished_but_packages(self):
        """report says clean empties them, so clean must ask about them, and do it after a yes."""
        git(self.repo, "worktree", "lock", self.goes)
        for answer, left in (("no", [True, True]), ("yes", [False, False])):
            code, out, _ = self.say("clean", "--no-prs", "--wait", answer=answer)
            self.assertEqual((code, self.there()), (0 if answer == "yes" else 3, left))
            self.assertIn("clean also empties 2 package folders", out)
        self.assertNotIn("Bring one back", out)
        self.assertIn("nothing to remove", self.say("clean", "--no-prs")[1])

    def test_several_projects(self):
        out = self.say("report", "--no-prs", "--scan", self.b.root)[1]
        self.assertEqual(out.count("clean also empties 2 package folders"), 1)

    def test_daily_run(self):
        with mock.patch("worktree_trash.auto.turn_on") as on:
            out = self.say("auto", "on", "--no-prs")[1]
            self.assertIn("also empties 2 package folders", out)
            self.assertNotIn("--keep-packages", on.call_args.args[2])
            out = self.say("auto", "on", "--no-prs", "--keep-packages")[1]
            self.assertNotIn("also empties", out)
            self.assertIn("--keep-packages", on.call_args.args[2])
        self.assertEqual(self.say("_auto", "--repo", self.repo, "--no-prs", "--keep-packages")[0], 0)
        self.assertEqual((self.there(), os.path.exists(self.goes)), ([True, True], False))
        self.assertEqual(self.say("_auto", "--repo", self.repo, "--no-prs")[0], 0)
        self.assertEqual(self.there(), [False, False])

    def test_the_menu_never_does_it(self):
        self.answer(0)
        self.menu("enter", "y", "", "q")
        self.assertEqual((self.there(), os.path.exists(self.goes)), ([True, True], False))
        self.assertFalse(any("package" in s for s in self.screens))

    def test_a_package_folder_that_cannot_be_looked_into_stays(self):
        with mock.patch.object(check, "own_in_package", side_effect=PermissionError(13, "no")):
            self.assertEqual(clean.run(self.repo, clean.Options(), self.config, pulls=[]).emptied, [])

    def test_a_very_long_list(self):
        """Windows takes at most 32,767 characters in one command."""
        stays = self.b.cases["stays"]["path"]
        for i in range(400):
            os.makedirs(f"{stays}/a-folder-with-a-rather-long-name-to-fill-the-line/and-one-more-of-them-{i}/node_modules")
        write(f"{stays}/a-folder-with-a-rather-long-name-to-fill-the-line/and-one-more-of-them-399/node_modules/kept.js")
        git(stays, "add", "-f", "a-folder-with-a-rather-long-name-to-fill-the-line/and-one-more-of-them-399/node_modules/kept.js")
        self.b.finish()
        result = clean.run(self.repo, clean.Options(), self.config, pulls=[], dry=True)
        self.assertEqual(result.would_empty, 401)


class NotPrivate(InHere):
    """The disk cannot keep others out of the saved files."""

    WORDS = "other users of this computer may be able to read"

    def setUp(self):
        super().setUp()
        self.b.add("a", True, pr=None, commits=0)
        self.b.add("b", True, pr=None, commits=0)
        self.b.finish()

    def test_said_once(self):
        with mock.patch.object(keep, "only_me", return_value=False):
            self.assertNotIn(self.WORDS, "".join(self.say("report", "--no-prs")[1:]))  # changes nothing, so it cannot know
            code, out, err = self.say("clean", "--yes", "--wait", "--no-prs", "--most", "1", "--json")
            self.assertIn(self.WORDS, err)
            self.assertIn(os.path.join("worktree-trash", "saved"), err)
            self.assertEqual((code, json.loads(out)["command"]), (0, "clean"))
            self.assertNotIn(self.WORDS, "".join(self.say("clean", "--yes", "--wait", "--no-prs")[1:]))
        self.say("clean", "--yes", "--wait", "--no-prs")  # it is private again ...
        with mock.patch.object(keep, "only_me", return_value=False):
            self.assertIn(self.WORDS, self.say("clean", "--yes", "--wait", "--no-prs")[2])  # ... and then it is not: news

    def test_the_daily_run_does_not_use_it_up(self):
        """Nobody reads what it says at night, so the user still hears it from the next command."""
        with mock.patch.object(keep, "only_me", return_value=False):
            self.assertIn(self.WORDS, self.say("_auto", "--repo", self.repo, "--no-prs", "--most", "1")[1])
            self.assertIn(self.WORDS, self.say("clean", "--yes", "--wait", "--no-prs")[2])

    def test_in_the_menu(self):
        self.answer(0)
        with mock.patch.object(keep, "only_me", return_value=False):
            self.menu("down", "space", "enter", "y", "", "q", "a", "enter", "y", "", "q")
        shown = [self.WORDS in s for s in self.screens]
        self.assertEqual(sum(b and not a for a, b in itertools.pairwise(shown)), 1)

    def test_not_said_when_it_is_private(self):
        self.assertEqual(self.say("clean", "--yes", "--wait", "--no-prs")[2], "")


class ConsoleEnds(unittest.TestCase):
    """The hidden terminal of the tests leaves no program behind."""

    def gone(self, pid):
        if WINDOWS:
            said = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH", "/FO", "CSV"], capture_output=True, text=True)
            return f'"{pid}"' not in said.stdout
        with contextlib.suppress(OSError), open(f"/proc/{pid}/stat") as f:
            if f.read().rpartition(")")[2].split()[0] == "Z":  # ended, only not yet collected
                return True
        try:
            os.kill(pid, 0)  # after the file, which is also missing on a Mac and when the program has just been collected
        except ProcessLookupError:
            return True
        return False

    def test_the_program_and_what_it_started(self):
        inner = "import time; time.sleep(300)"
        code = f"import subprocess, sys, os; p = subprocess.Popen([sys.executable, '-c', {inner!r}]); "
        code += "print('pids', os.getpid(), p.pid, '.', flush=True); p.wait()"
        c = Console([sys.executable, "-c", code], os.getcwd(), dict(os.environ))
        try:
            with self.assertRaises(AssertionError):
                c.wait_for("this never comes", 0)
            words = c.wait_for(" .", 60).split("pids", 1)[1].split()
        finally:
            c.close()
        pids, end = [int(x) for x in words[:2]], time.time() + 10
        while not all(map(self.gone, pids)) and time.time() < end:
            time.sleep(0.1)
        self.assertEqual([self.gone(p) for p in pids], [True, True])
        c.close()  # twice does no harm


if __name__ == "__main__":
    unittest.main()
