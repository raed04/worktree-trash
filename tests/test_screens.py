"""What people read: the lists of report, clean and list, several projects in one menu, colours, and the waiting line."""

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import practice
from console import Console
from helpers import Case
from practice import git, write
from test_menu import Hands, press, some, two

from worktree_trash import browse, cli, facts, lines, menu, saved
from worktree_trash.terminal import STYLES
from worktree_trash.waiting import Waiting, show_left


class Facts(unittest.TestCase):
    def test_short_names(self):
        def names(*paths):
            return list(facts.short_names([os.path.normpath(p) for p in paths]).values())

        self.assertEqual(names("/a/x/twin", "/a/y/twin", "/a/other"), ["x/twin", "y/twin", "other"])
        self.assertEqual(names("/one/x/t", "/two/x/t", "/z/t"), ["one/x/t", "two/x/t", "z/t"])
        self.assertEqual(names("/t", "/a/t", "/t"), ["/t", "a/t"])  # the same path twice is one path
        self.assertEqual(names(), [])

    def test_size(self):
        with tempfile.TemporaryDirectory() as top:
            write(top + "/a/one", "x" * 1000)
            write(top + "/a/b/two", "x" * 500)
            write(top + "-other/big", "x" * 9000)
            self.addCleanup(practice.remove.wipe, top + "-other")
            practice.link(top + "/a/link", top + "-other")
            self.assertEqual(facts.folder_size(top), 1500)
            self.assertIsNone(facts.folder_size(top, lambda: True))
            self.assertEqual(facts.folder_size(top + "/none"), 0)

    def test_measuring_stops_in_time_and_rests(self):
        with tempfile.TemporaryDirectory() as top:
            for i in range(3):
                write(f"{top}/{i}/f", "x" * 10)
            paths, seen = [f"{top}/{i}" for i in range(3)], []
            found = facts.measure(paths, time.monotonic() + 30, lambda n, of: seen.append((n, of)))
            self.assertEqual((list(found.values()), seen), ([10] * 3, [(0, 3), (1, 3), (2, 3)]))
            self.assertEqual(set(facts.measure(paths, time.monotonic() - 1).values()), {None})
            real = os.scandir

            def slow(path):
                time.sleep(0.05)
                return real(path)

            with (
                mock.patch("worktree_trash.facts.os.scandir", slow),
                mock.patch("worktree_trash.facts.time.sleep", wraps=time.sleep) as sleep,
            ):
                facts.folder_size(paths[0])
            self.assertGreaterEqual(max(c.args[0] for c in sleep.call_args_list), 0.05)  # as long as it worked


class WhileWaiting(unittest.TestCase):
    def test_left(self):
        said = {2: "a few seconds left", 22: "about 20 s left", 60: "about 60 s left", 200: "about 3 minutes left"}
        self.assertEqual({k: show_left(k) for k in said}, said)

    def test_says_something_at_once_and_goes_on(self):
        said, clock = [], [100.0]
        with mock.patch("worktree_trash.waiting.time.monotonic", lambda: clock[0]):
            with Waiting("app", lambda text, part: said.append((text, part))) as w:
                self.assertEqual(said[0], ("app ...", None))
                clock[0] += 3
                n, end = len(said), time.time() + 20
                while len(said) < n + 2 and time.time() < end:
                    time.sleep(0.05)
                self.assertEqual(said[-1], ("app ... 3 s", None))
                w.progress(10, 4 * 40)
                clock[0] += 10
                self.assertEqual(w.now(), ("app: checked 10 of 40 worktrees, about 30 s left", 0.25))
                w.progress(3 * 5 + 40, 4 * 40)
                self.assertEqual(w.now(), ("app: read 5 of 40 folders", 0.125))
                w.progress(4 * 40, 4 * 40)
                self.assertIn("almost ready", w.now()[0])
        self.assertFalse(w.thread.is_alive())  # so nothing is written after it ended

    def test_silent_without_a_terminal(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), cli.waiting("app") as w:
            w.progress(1, 8)
        self.assertEqual(err.getvalue(), "")

    def test_line_is_wiped(self):
        class Tty(io.StringIO):
            def isatty(self):
                return True

        with contextlib.redirect_stderr(Tty()) as err, cli.waiting("a long name") as w:
            w.say("b")
            w._show()
        shown = err.getvalue().split("\r")
        self.assertEqual(shown[1], "a long name ...")
        self.assertEqual(len(shown[2]), len(shown[1]))  # the shorter text covers the longer one
        self.assertEqual((shown[-2].strip(), shown[-1]), ("", ""))


def light(code):
    """How light a colour of the 256 is, as the web's contrast rule counts it (WCAG 2)."""
    n = code - 16
    levels = [0, 95, 135, 175, 215, 255]
    rgb = [levels[n // 36], levels[n // 6 % 6], levels[n % 6]] if code < 232 else [8 + 10 * (code - 232)] * 3
    r, g, b = (v / 255 / 12.92 if v / 255 <= 0.04045 else ((v / 255 + 0.055) / 1.055) ** 2.4 for v in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


class Colours(unittest.TestCase):
    def test_readable_on_light_and_dark(self):
        """Bold and swapped use the terminal's own two colours. Any other colour must bring its own background."""
        for name, code in STYLES.items():
            rest = re.sub(r"(^|;)[17](?=;|$)", "", code).strip(";")
            if not rest:
                continue
            found = re.fullmatch(r"38;5;(\d+);48;5;(\d+)", rest)
            self.assertTrue(found, f"{name} depends on the colours of the terminal: {code}")
            front, back = (light(int(x)) for x in found.groups())
            self.assertGreaterEqual((max(front, back) + 0.05) / (min(front, back) + 0.05), 4.5, name)

    def test_every_style_that_is_used_exists(self):
        used = set()
        for keys in ((), ("enter",), ("/", "w"), ("?",), ("s",), ("2",), ("f",)):
            for line in menu.draw(press(two(some(ticked=True), some(fixed="no")), *keys), 100, 20):
                used |= {style for _, style in line if style}
        self.assertLessEqual(used, set(STYLES))

    def test_signs_besides_colours(self):
        """Without colours the open list, the row and what cannot be ticked can still be told apart."""
        m = press(two(some(2, ticked=True), [menu.Row("no", fixed="locked"), menu.Row("yes")]), "2")
        said = menu.words(menu.draw(m, 100, 20))
        self.assertIn("[2 Stays (2)]", said[1])
        self.assertNotIn("[1", said[1])
        self.assertRegex(said[3], r"^>  -  no")
        self.assertRegex(said[4], r"^  \[ \] yes")


NOW = time.time() - 5


def result(trees, branches=(), note=""):
    r = mock.Mock(repo="/p/app", note=note, worktrees=list(trees), branches=list(branches), would_empty=0)
    lines.label(r.worktrees)
    lines.label(r.branches)
    return r


def tree(path, action="remove", reason="", size=5_000_000, days=40, branch=None):
    name = path.rsplit("/", 1)[-1]
    used = NOW - days * 86400
    row = {"path": os.path.normpath(path), "branch": name if branch is None else branch, "used": used}
    return {**row, "action": action, "reason": reason, "size": size}


class Lists(unittest.TestCase):
    def shown(self, r, width=0, everything=False, sized=True):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.counts = lines.show_plan(lines.Paper(width), r, everything, sized)
        return out.getvalue().splitlines()

    def test_facts_of_each(self):
        twins = [tree("/w/x/twin"), tree("/w/y/twin", days=50, size=2e9)]
        said = self.shown(result([*twins, tree("/w/fix", branch="claude/fix"), tree("/w/k", "keep", "locked")]))
        self.assertIn("3 of 4 worktrees can go, freeing about 2.0 GB", said)
        at = next(i for i, line in enumerate(said) if line.startswith("  name"))
        self.assertEqual(said[at].split(), ["name", "size", "last", "used", "branch", "why"])
        self.assertEqual(said[at + 1].split(), ["y/twin", "2.0", "GB", "50", "days", "twin", "finished"])
        self.assertEqual(said[at + 2].split(), ["fix", "5", "MB", "40", "days", "claude/fix", "finished"])
        self.assertEqual(said[at + 3].split(), ["x/twin", "5", "MB", "40", "days", "twin", "finished"])
        self.assertEqual(len({line.index("finished") for line in said[at + 1 : at + 4]}), 1)
        self.assertIn("  locked (1)", said)
        self.assertRegex(said[-1], r"^    k +5 MB +40 days$")  # its branch is called the same

    def test_grouped_and_not_too_many(self):
        rows = [tree(f"/w/a{i}", "keep", f"uncommitted: f{i}.md", days=i + 4) for i in range(30)]
        rows += [tree("/w/bad", "keep", "problem: cannot read: x"), tree("/w/b", "keep", "open PR")]
        said = self.shown(result(rows))
        self.assertLess(said.index("  problem: cannot read (1)"), said.index("  uncommitted (30)"))
        self.assertRegex(said[said.index("  uncommitted (30)") + 1], r"a29 +5 MB +33 days +f29.md$")  # the longest unused first
        self.assertIn("    ... and 25 more", said)
        self.assertEqual(self.counts, (25, 0))
        said = self.shown(result(rows), everything=True)
        self.assertEqual((self.counts, sum(".md" in line for line in said)), ((0, 0), 30))
        said = self.shown(result(rows[:20]))
        self.assertEqual((self.counts, sum(".md" in line for line in said)), ((0, 0), 20))

    def test_not_measured(self):
        said = self.shown(result([tree("/w/a"), tree("/w/b", size=None)]))
        self.assertIn("2 of 2 worktrees can go, freeing at least 5 MB", said)
        self.assertEqual(self.counts, (0, 1))
        self.assertTrue(any(re.match(r"  b +\? +40 days", line) for line in said))
        said = self.shown(result([tree("/w/a", size=None)]), sized=False)
        self.assertFalse(any("size" in line or "?" in line or "free" in line for line in said))

    def test_fits_80_columns(self):
        long = "a-very-long-name-that-an-ai-tool-made-up-for-this-chat-e95bc6"
        rows = [tree(f"/w/{long}{i}", branch=f"claude/{long}{i}") for i in range(2)]
        rows += [tree("/w/short"), tree("/w/修正" + "字" * 9)]
        rows.append(tree(f"/w/{long}", "keep", "uncommitted: " + "deep/folder/" * 9 + "x", branch="claude/" + long))
        said = self.shown(result(rows), 79)
        self.assertLessEqual(max(map(menu.cells, said)), 79)
        self.assertEqual(sum(long in line for line in said), 3)  # names are never cut
        self.assertEqual(sum("finished" in line for line in said), 4)
        said = self.shown(result(rows))  # into a file: everything in full
        self.assertTrue(any("deep/folder/" * 9 + "x" in line for line in said))

    def test_strange_names_cannot_play_with_the_terminal(self):
        said = "\n".join(self.shown(result([tree("/w/a\x1b[2Jb", "keep", "uncommitted: \x1b]0;x\x07")])))
        self.assertNotRegex(said, "[\x1b\x07]")


class Text(Case):
    """The program from outside."""

    def cli(self, *args, cwd=None, answer=""):
        env = {**practice.ENV, "WORKTREE_TRASH_CHATS": self.b.chats}
        command = [sys.executable, "-m", "worktree_trash", *args]
        done = subprocess.run(command, cwd=cwd or self.repo, env=env, input=answer, capture_output=True, encoding="utf-8")
        return done.returncode, done.stdout, done.stderr

    def ready(self):
        self.b.finish()
        return "--prs", self.b.pulls_file

    def test_report(self):
        for name in ("one", "two"):
            path = self.b.add(name, True, folder=f"{name}/twin")
            write(path + "/node_modules/p/big.js", "x" * 1_000_000)
        write(self.b.add("mine", False) + "/note.md")
        prs = self.ready()
        code, out, err = self.cli("report", *prs)
        self.assertEqual((code, err), (0, ""))
        self.assertRegex(out, r"(?m)^  one/twin +1 MB +40 days  b/one +finished$")
        self.assertRegex(out, r"(?m)^  two/twin +1 MB +40 days  b/two +finished$")
        self.assertIn("2 of 3 worktrees can go, freeing about 2 MB", out)
        self.assertRegex(out, r"uncommitted \(1\)\n    mine +\d+ B +40 days  b/mine  note.md\n")
        self.assertEqual(out.splitlines()[-1].strip().split()[:3], ["worktree-trash", "clean", "--prs"])
        self.assertNotIn("\x1b", out)
        out = self.cli("report", "--sizes", "0", *prs)[1]
        self.assertNotIn("MB", out)
        self.assertEqual(self.cli("report", "--park", "14", "--repo", self.repo, *prs)[1].split("\n")[-2].split()[1], "clean")
        data = json.loads(self.cli("report", "--json", *prs)[1])["repos"][0]
        rows = {r["label"]: r for r in data["worktrees"]}
        self.assertEqual(set(rows), {"one/twin", "two/twin", "mine"})
        self.assertGreater(rows["one/twin"]["size"], 1_000_000)
        self.assertLess(0, rows["mine"]["size"])  # named, so measured; the sum below has only those that go
        self.assertEqual({round((time.time() - r["used"]) / 86400) for r in rows.values()}, {40})
        self.assertEqual((data["size"], data["not_measured"]), (sum(rows[n]["size"] for n in ("one/twin", "two/twin")), 0))
        out = self.cli("clean", "--wait", *prs, answer="yes\n")[1]
        self.assertIn("about 2 MB freed", out)
        out = self.cli("list")[1]
        self.assertRegex(out, r"(?m)finished +one/twin  b/one$")
        self.assertEqual(self.cli("restore", "twin")[0], 1)  # which one?
        self.assertEqual(self.cli("restore", "wo/twin")[0], 1)
        self.assertEqual(self.cli("restore", "two/twin")[0], 0)
        self.assertEqual(os.listdir(self.repo + "/.claude/worktrees/two"), ["twin"])

    def test_what_to_type_next_works(self):
        """The command at the end of each list can be typed as it stands."""
        write(self.b.add("mine", False) + "/note.md")
        for args in (("report",), ("report", "--park", "90"), ("report", "--scan", self.b.root, "--branches")):
            out = self.cli(*args, *self.ready())[1]
            words = [w.strip('"') for w in out.splitlines()[-1].split()]
            self.assertEqual(words[0], "worktree-trash")
            self.assertEqual(self.cli(*words[1:])[0], 0, words)

    def second_project(self, name="other"):
        """One more repo beside the first, with a finished worktree called "same" and one of its own."""
        b = practice.Practice(os.path.join(self.b.root, name))
        self.addCleanup(b.close)
        return b, b.add("same", True, pr=None, commits=0), b.add("own", True, pr=None, commits=0)

    def test_bring_back_from_any_project(self):
        mine = self.b.add("same", True, pr=None, commits=0)
        b, same, own = self.second_project()
        for one in (self.b, b):
            one.finish()
        where = ("--scan", self.b.root)
        code, out, _ = self.cli("clean", "--yes", "--wait", "--no-prs", *where)
        self.assertEqual((code, os.path.exists(mine), os.path.exists(same), os.path.exists(own)), (0, False, False, False))
        code, out, _ = self.cli("list", *where, cwd=self.b.root)
        self.assertEqual(code, 0)
        self.assertIn("3 worktrees and 0 branches in 2 of 2 projects", out)
        self.assertRegex(out, r"finished +own +b/own")
        data = json.loads(self.cli("list", "--json", *where, cwd=self.b.root)[1])
        self.assertEqual(sorted(len(r["saved"]) for r in data["repos"]), [1, 2])
        code, _, err = self.cli("restore", "same", *where, cwd=self.b.root)
        self.assertEqual(code, 1)
        self.assertIn("same is in 2 projects", err)
        self.assertIn(b.repo, err)
        self.assertEqual(self.cli("restore", "own", *where, cwd=self.b.root)[0], 0)
        self.assertEqual(self.cli("restore", mine, *where, cwd=self.b.root)[0], 0)
        self.assertEqual((os.path.exists(mine), os.path.exists(same), os.path.exists(own)), (True, False, True))
        code, _, err = self.cli("restore", "nobody", *where, cwd=self.b.root)
        self.assertEqual((code, "nothing saved is called nobody in 2 projects" in err), (1, True))

    def test_scan_goes_behind_the_command(self):
        self.assertEqual(self.cli("--scan", ".", "report")[0], 2)
        code, _, err = self.cli("--scan", ".")
        self.assertEqual((code, "the menu needs a terminal" in err), (1, True))

    # ---------- several projects in the menu

    def menu(self, *keys, scan=True, cwd=None):
        hands, out, here = Hands(*keys), io.StringIO(), os.getcwd()
        os.chdir(cwd or self.b.root)
        try:
            with (
                mock.patch("worktree_trash.clean.read_pulls", return_value=([], "")),
                mock.patch.dict(os.environ, {"WORKTREE_TRASH_CHATS": self.b.chats}),
                mock.patch("worktree_trash.remove.drop_in_background"),
                contextlib.redirect_stdout(out),
            ):
                cli.do_menu(hands, [self.b.root] if scan else None)
        finally:
            os.chdir(here)
        self.assertEqual(hands.keys, [])
        self.screens = hands.screens
        return out.getvalue()

    def two_projects(self):
        mine = self.b.add("same", True, pr=None, commits=0)
        b, same, own = self.second_project()
        write(b.add("unsaved", False, pr=None, commits=0) + "/idea.md", "only here")
        for one in (self.b, b):
            one.age_branches()
            one.finish()
        return b, mine, same, own

    def there(self, *paths):
        return [os.path.exists(p) for p in paths]

    def test_all_projects_in_one_list(self):
        _b, mine, same, own = self.two_projects()
        before = practice.picture(same)
        said = self.menu("", "enter", "", "y", "", "3", "", "q")
        listed = next(s for s in self.screens if "Can go (3)" in s)
        self.assertRegex(listed, r"worktree-trash   .* free on this disk   2 projects in ")
        self.assertRegex(listed, r"same .*40 days  other/repo ")
        self.assertRegex(listed, r"same .*40 days  [^ ]+/repo +finished")
        self.assertTrue(any("Remove 3 worktrees and 3 branches in 2 projects" in s for s in self.screens))
        self.assertEqual(self.there(mine, same, own), [False] * 3)
        self.assertIn("Bring back (3)", self.screens[-1])
        self.assertIn(f'restore NAME --scan "{self.b.root}"', said)
        self.menu("3", "/", *"other", "enter", "a", "enter", "y", "q")
        self.assertEqual(self.there(mine, same, own), [False, True, True])
        self.assertEqual(practice.picture(same), before)

    def test_put_away_and_back_in_several_projects(self):
        b, mine, _, _ = self.two_projects()
        write(self.b.add("draft", False, pr=None, commits=0) + "/x.md", "also only here")
        self.b.finish()
        paths = self.b.cases["draft"]["path"], b.cases["unsaved"]["path"]
        before = [practice.picture(p) for p in paths]
        self.menu("2", "a", "enter", "", "y", "", "q")
        self.assertTrue(any("Put away 2 worktrees in 2 projects" in s for s in self.screens))
        self.assertEqual(self.there(*paths, mine), [False, False, True])
        self.menu("3", "a", "enter", "y", "q")
        self.assertEqual([practice.picture(p) for p in paths], before)

    def test_only_one_project_is_touched(self):
        """p shows only the project of this row, and what is hidden stays."""
        _, mine, same, own = self.two_projects()
        self.menu("p", "", "enter", "", "y", "", "p", "q")  # the list is own, same, same
        self.assertTrue(any("only the project other/repo" in s for s in self.screens))
        self.assertEqual(self.there(mine, same, own), [True, False, False])

    def test_one_that_is_locked_or_broken_does_not_stop_the_others(self):
        from worktree_trash.base import alone

        b, mine, same, own = self.two_projects()
        broken = os.path.join(self.b.root, "broken")
        git(self.b.root, "init", "-q", "-b", "main", broken)
        write(broken + "/worktree-trash.toml", "nonsense = 1")
        with alone(b.repo):
            self.menu("", "2", "", "1", "enter", "y", "", "q")
        self.assertTrue(any("1 project could not be checked; see the top" in s for s in self.screens))
        self.assertTrue(any(re.search(r"-  broken .*problem: ", s) for s in self.screens))
        self.assertIn("another worktree-trash is running", self.screens[-1])
        self.assertEqual(self.there(mine, same, own), [False, True, True])

    def test_in_a_real_terminal(self):
        _, mine, same, own = self.two_projects()
        env = {**practice.ENV, "WORKTREE_TRASH_CHATS": self.b.chats}
        c = Console([sys.executable, "-P", "-m", "worktree_trash", "--scan", self.b.root], self.b.root, env)
        self.addCleanup(c.close)
        c.wait_for("[1 Can go (3)]")
        some = "2 worktrees and 2 branches"
        for keys, words in (("p", "only the project other/repo"), ("\r", "Remove " + some), ("y", some + " removed")):
            c.press(keys)
            c.wait_for(words)
        c.press("q")
        self.assertEqual(c.ended(), 0)
        self.assertEqual(self.there(mine, same, own), [True, False, False])

    def test_choose_all_or_some(self):
        self.two_projects()
        self.menu("", "a", "enter", "", "q", scan=False)
        self.assertTrue(any("a, then enter" in s for s in self.screens))  # a slow disk shows its progress first
        self.assertIn("2 projects in", self.screens[-1])
        self.assertIn("Can go (3)", self.screens[-1])
        self.menu("enter", "", "q", scan=False)
        self.assertNotIn("projects in", self.screens[-1])


class SeveralInTheMenu(unittest.TestCase):
    def rows(self):
        return [menu.Row(f"w{i}", project="ab"[i % 2], size=i, used=1e9, why="x", ticked=True) for i in range(6)]

    def test_sort_search_and_show_one_project(self):
        m = press(two(self.rows()), "s", "s", "s")
        self.assertEqual("".join(r.project for r in m.rows()), "aaabbb")
        self.assertEqual(m.message, "sorted by project")
        press(m, "s", "home", "p")
        self.assertEqual(([r.name for r in m.rows()], len(m.ticked())), (["w0", "w2", "w4"], 3))
        self.assertEqual(len(press(m, "p").rows()), 6)
        self.assertEqual(len(press(m, "p", "escape").rows()), 6)
        self.assertEqual(len(press(m, "/", "b", "enter").rows()), 3)
        self.assertIn("only one project", press(two(some()), "p").message)
        self.assertEqual(press(two(some()), "s", "s", "s").message, "sorted by name")

    def test_nothing_important_is_cut_at_80_columns(self):
        tab = menu.Tab("Stays", "park", "Put away", "All unsaved work is kept. Each can be brought back.", self.rows())
        said = menu.words(menu.draw(press(menu.Menu("t", [tab]), "enter"), 80, 24))
        self.assertEqual(said[-1], "y yes   any other key no   " + tab.promise)
        m = menu.Menu("t", [tab])
        m.show(["folder    " + "/deep" * 40])
        self.assertIn("/deep" * 40, "".join(menu.words(menu.draw(m, 80, 24))))

    def test_project_is_seen_at_80_columns(self):
        for width in (80, 120):
            said = menu.words(menu.draw(two(self.rows()), width, 24))
            self.assertRegex(said[3], r"^> \[x\] w0 .* a +x$")
            self.assertLess(max(map(len, said)), width)


class FindSaved(unittest.TestCase):
    def test_end_of_a_path(self):
        for name, fits in (("x/twin", True), ("twin", True), ("max/twin", False), ("win", False), ("/x/twin", False)):
            self.assertEqual(saved._ends_with(os.path.normpath("/a/x/twin"), name), fits, name)


class Start(unittest.TestCase):
    def test_slow_parts_are_loaded_late(self):
        """xml and the menu take longer to load than all the rest together."""
        slow = ("xml.sax", "urllib.request", "worktree_trash.browse", "worktree_trash.demo")
        code = f"import sys, worktree_trash.cli; print([m for m in {slow} if m in sys.modules])"
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=os.environ)
        self.assertEqual(done.stdout.strip(), "[]")

    def test_the_menu_says_something_first(self):
        hands = Hands("q")
        with tempfile.TemporaryDirectory() as top, contextlib.suppress(browse.Problem):
            browse.start(hands, [top])
        self.assertIn("starting", hands.screens[0])
