"""The menu: its keys, what it draws, and working through it on practice repos."""

import contextlib
import io
import os
import re
import sys
import tempfile
import time
import unittest
from unittest import mock

import practice
from console import Console
from helpers import Case
from practice import git, write

from worktree_trash import browse, check, cli, demo, menu
from worktree_trash.base import WINDOWS
from worktree_trash.terminal import STYLES, Terminal, split_keys


def some(n=5, **more):
    return [menu.Row(f"w{i}", size=i * 1000, used=1e9 - i * 86400, why="finished", **more) for i in range(n)]


def two(go, stay=()):
    return menu.Menu(
        "title",
        [
            menu.Tab("Can go", "remove", "Remove", "Sure.", go, needs_tick=True),
            menu.Tab("Stays", "park", "Put away", "", list(stay)),
        ],
    )


def press(m, *keys):
    for key in keys:
        m.press(key)
    return m


class Keys(unittest.TestCase):
    def test_moving(self):
        m = two(some())
        steps = (("up", 0), ("down", 1), ("j", 2), ("k", 1), ("end", 4), ("down", 4), ("home", 0), ("pagedown", 4), ("pageup", 0))
        for key, at in steps:
            m.press(key, page=10)
            self.assertEqual(m.at(m.rows()), at, key)
        for key, at in (("right", 1), ("right", 0), ("left", 1), ("tab", 0), ("2", 1), ("1", 0), ("3", 0), ("", 0), ("x", 0)):
            m.press(key)
            self.assertEqual((m.at_tab, m.todo, m.mode), (at, None, "list"), key)

    def test_only_yes_removes(self):
        for other in ("n", "enter", "escape", "q", "space", "x"):
            m = press(two(some(ticked=True)), "enter", other)
            self.assertEqual((m.mode, m.todo), ("list", None), other)
        self.assertEqual(press(two(some(ticked=True)), "y").todo, None)
        verb, rows = press(two(some(ticked=True)), "down", "space", "enter", "y").todo
        self.assertEqual((verb, [r.name for r in rows]), ("remove", ["w0", "w2", "w3", "w4"]))

    def test_nothing_ticked(self):
        m = press(two(some(), some()), "enter")
        self.assertEqual(m.mode, "list")
        self.assertIn("nothing is ticked", m.message)
        m = press(m, "2", "down", "enter", "y")  # here enter means the row the cursor is on
        self.assertEqual([r.name for r in m.todo[1]], ["w1"])
        self.assertEqual(press(two([]), "enter", "space", "a", "i", "down", "s").todo, None)

    def test_all_and_none(self):
        m = two([*some(3), menu.Row("no", fixed="locked")])
        for keys, n in (("a", 3), ("a", 0), ("a", 3), ("n", 0)):
            self.assertEqual(len(press(m, keys).ticked()), n)
        press(m, "end", "space")
        self.assertEqual((m.message, len(m.ticked())), ("locked", 0))
        m = two([], [menu.Row("no", fixed="locked")])
        self.assertEqual((press(m, "2", "enter").mode, m.message), ("list", "locked"))

    def test_search_hides_and_protects(self):
        """What the search hides must not be removed, even when it is ticked."""
        m = press(two(some(12, ticked=True)), "/", "w", "1", "enter", "enter", "y")
        self.assertEqual([r.name for r in m.todo[1]], ["w1", "w10", "w11"])
        m = press(two(some(12, ticked=True)), "/", "w", "1", "1", "backspace")
        self.assertEqual(len(m.rows()), 3)
        press(m, "space", "q")
        self.assertEqual((m.query, m.todo, m.rows()), ("w1 q", None, []))
        self.assertEqual(len(press(m, "escape").rows()), 12)
        press(m, "/", "9", "enter", "escape")
        self.assertEqual((m.query, m.todo), ("", None))
        self.assertEqual(press(m, "escape").todo[0], "quit")

    def test_filter_by_reason(self):
        rows = [
            *some(3, ticked=True),
            menu.Row("x", why="open PR: 12"),
            menu.Row("y", why="open PR: 13"),
            menu.Row("z", why="locked", fixed="no"),
        ]
        m = press(two(rows), "f")
        self.assertEqual([r.name for r in m.rows()], ["w0", "w1", "w2"])  # the largest group first
        press(m, "f")
        self.assertEqual([r.name for r in m.rows()], ["x", "y"])
        self.assertIn("only: open PR", "\n".join(menu.words(menu.draw(m, 100, 20))))
        press(m, "enter")
        self.assertIn("nothing is ticked", m.message)  # w0 to w2 are ticked, but cannot be seen
        press(m, "a", "enter", "y")
        self.assertEqual([r.name for r in m.todo[1]], ["x", "y"])
        self.assertEqual(len(press(m, "f", "f").rows()), 6)
        self.assertEqual(len(press(m, "f", "escape").rows()), 6)
        self.assertEqual(press(two(some()), "f").message, "all of them have the same reason")
        self.assertIn("nothing", press(two([]), "f").message)

    def test_tick_a_range(self):
        rows = [*some(8), menu.Row("no", fixed="locked"), menu.Row("last")]
        m = press(two(rows), "down", "space", "down", "down", "down", "v")
        self.assertEqual([r.name for r in m.ticked()], ["w1", "w2", "w3", "w4"])
        press(m, "up", "up", "space", "end", "v")  # the last one was unticked, so the range is too
        self.assertEqual([r.name for r in m.ticked()], ["w1"])
        press(m, "space", "home", "v")
        self.assertEqual(len(m.ticked()), 9)
        self.assertIn("space first", press(two(some()), "v").message)
        m = press(two(some()), "space", "/", "w", "3", "enter", "v")  # the start of the range is hidden
        self.assertEqual((m.ticked(), "space first" in m.message), ([], True))
        self.assertIsNone(press(two([]), "v").todo)

    def test_sort_stays_on_the_row(self):
        m = press(two(some()), "down", "s")
        self.assertEqual([r.name for r in m.rows()], ["w4", "w3", "w2", "w1", "w0"])
        self.assertEqual(m.rows()[m.at(m.rows())].name, "w1")
        press(m, "s")
        self.assertEqual(m.rows()[0].name, "w4")  # the oldest
        press(m, "s")
        self.assertEqual(m.rows()[0].name, "w0")

    def test_help_scrolls_and_closes(self):
        m = press(two(some()), "?", "down", "down", "up")
        self.assertEqual((m.mode, m.scroll), ("text", 1))
        self.assertEqual(press(m, "q").mode, "list")
        self.assertIsNone(m.todo)

    def test_what_terminals_send(self):
        said = split_keys("\x1b[A\x1b[B\x1bOC\x1b[D\x1b[5~\x1b[6~\x1b[H\x1b[1;5C\x1b[Z\x1b \r\t\x7fqé")
        want = "up down right left pageup pagedown home right left escape space enter tab backspace q é"
        self.assertEqual(said, want.split())


class Drawing(unittest.TestCase):
    def test_never_bigger_than_the_screen(self):
        for n in (0, 1, 7, 300):
            for width, height in ((80, 24), (20, 6), (200, 50), (10, 3), (1, 1), (45, 9), (60, 12)):
                for keys in ((), ("enter",), ("?",), ("/", "w"), ("end",), ("down",) * 4):
                    m = press(two(some(n, ticked=True, fixed="")), *keys)
                    m.title = "a long title " * 9
                    lines = menu.words(menu.draw(m, width, height))
                    self.assertLessEqual(max(map(menu.cells, lines), default=0), max(1, width - 1), (n, width, height, keys))
                    self.assertLessEqual(len(lines), height, (n, width, height, keys))
                    if n and width > 1 and keys not in (("?",),):
                        self.assertEqual(sum(line.startswith(">") for line in lines), 1, (n, width, height, keys))

    def test_question_is_always_seen(self):
        for height in (3, 6, 9, 24):
            m = press(two(some(40, ticked=True)), "enter")
            self.assertIn("Remove 40 worktrees", "\n".join(menu.words(menu.draw(m, 100, height))))

    def test_how_to_find_the_keys_and_the_way_out_is_always_seen(self):
        for width in (20, 40, 60, 80, 100, 200):
            last = menu.words(menu.draw(two(some(3)), width, 24))[-1]
            self.assertIn("? keys   q quit", last)
        for key in ("up/down", "space", "enter remove", "left/right", "i details", "s sort", "/ search", "f filter"):
            self.assertIn(key, last)

    def test_what_a_row_says(self):
        rows = [menu.Row("fix", size=2_340_000, why="finished"), menu.Row("later", why="open PR"), menu.Row("b", "branch")]
        text = menu.words(menu.draw(two(rows), 100, 20))
        self.assertRegex(text[3], r"^> \[ \] fix +2 MB  finished$")
        self.assertRegex(text[4], r"later +…  open PR$")
        self.assertRegex(text[5], r"b$")

    def test_wide_and_strange_names(self):
        for name in ("修正" * 30, "עברית-عربي", "e\u0301" * 50, "a\x1b[2Jb\nc", "x\u202ey"):
            line = menu.fit(name, 20)
            self.assertEqual(menu.cells(line), 20)
            self.assertFalse(re.search("[\x1b\n\u202e]", line))

    def test_numbers(self):
        sizes = {0: "0 B", 999: "999 B", 1500: "2 KB", 999_700: "1 MB", 2_500_000_000: "2.5 GB", 3e12: "3.0 TB", None: "…"}
        self.assertEqual({k: menu.show_size(k) for k in sizes}, sizes)
        ages = {30: "now", 60: "1 minute", 7200: "2 hours", 86400: "1 day", 40 * 86400: "40 days", -5: "now"}
        self.assertEqual({k: menu.show_age(1e9 - k, 1e9) for k in ages}, ages)

    def test_colours_can_be_switched_off(self):
        for env, there in (({"NO_COLOR": "1"}, False), ({"NO_COLOR": "", "TERM": "xterm"}, True), ({"TERM": "dumb"}, False)):
            out = io.StringIO()
            with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out):
                Terminal().paint([[("hi", "good")]])
            self.assertEqual(f"\x1b[{STYLES['good']}mhi" in out.getvalue(), there, env)


class Hands:
    """Stands in for the terminal: presses the keys, keeps the screens. A function among the keys is called."""

    def __init__(self, *keys):
        self.keys, self.screens = list(keys), []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def away(self):
        return contextlib.nullcontext()

    def size(self):
        return 120, 30

    def paint(self, lines):
        self.screens.append("\n".join(menu.words(lines)))

    def key(self, wait=0):
        while True:
            key = self.keys.pop(0)
            if not callable(key):
                return key
            key()


class Work(Case):
    def menu(self, *keys):
        self.b.finish()
        prs, out, here = ([{**p} for p in self.b.pulls], ""), io.StringIO(), os.getcwd()
        self.hands = Hands(*keys)
        os.chdir(self.repo)
        try:
            with (
                mock.patch("worktree_trash.clean.read_pulls", return_value=prs),
                mock.patch.dict(os.environ, {"WORKTREE_TRASH_CHATS": self.b.chats}),
                mock.patch("worktree_trash.remove.drop_in_background"),
                contextlib.redirect_stdout(out),
            ):
                self.assertEqual(cli.do_menu(self.hands), 0)
        finally:
            os.chdir(here)
        self.assertEqual(self.hands.keys, [])
        return out.getvalue()

    def there(self, *paths):
        return [os.path.exists(p) for p in paths]

    def test_remove_and_bring_back(self):
        a, b, c = self.b.add("a", True), self.b.add("b", True), self.b.add("c", False, pr=None)
        self.branch("done")
        self.b.age_branches()
        before = practice.picture(a)
        for keys in (["q"], ["enter", "n", "q"], ["enter", "escape", "escape"], ["2", "3", "i", "q"]):
            self.assertEqual(self.menu(*keys), "")
            self.assertEqual(self.there(a, b, c), [True] * 3)
        said = self.menu("down", "space", "enter", "y", "q")  # untick b; the list is a, b, done
        self.assertTrue(any("Remove 1 worktree and 2 branches" in s for s in self.hands.screens))
        self.assertEqual(self.there(a, b, c), [False, True, True])
        self.assertEqual(self.branch_names(), {"main", "b/b", "b/c"})  # b/a went with its worktree, b/b is still used
        self.assertIn("1 worktree and 2 branches removed", said)
        said = self.menu(
            "3",
            "/",
            "b/a",
            "",
            "escape",
            "/",
            "finished",
            "enter",
            "a",
            "enter",
            "y",
            lambda: self.assertTrue(os.path.exists(a)),
            "q",
        )
        self.assertIn("a brought back", said)
        self.assertEqual(practice.picture(a), before)
        self.menu("3", "enter", "y", "q")
        self.assertEqual(self.branch_names(), {"main", "b/a", "b/b", "b/c", "done"})

    def test_all_in_one_visit(self):
        a = self.b.add("a", True)
        head = self.head(a)

        def gone():
            self.assertEqual(self.there(a), [False])
            self.assertIn("removed", self.hands.screens[-1])

        self.menu("enter", "y", "", gone, "3", "enter", "y", "", "2", "", "r", "", "q")
        self.assertEqual(self.head(a), head)
        self.assertIn("just brought back", "\n".join(self.hands.screens))

    def test_put_unfinished_work_away(self):
        c, d = self.b.add("c", False, pr=None), self.b.add("d", False, pr=None)
        write(c + "/idea.md", "not saved in git")
        git(self.repo, "worktree", "lock", d)
        before = practice.picture(c)
        self.menu("2", "down", "enter", "", "up", "space", "enter", "", "y", "", "q")
        self.assertEqual(self.there(c, d), [False, True])
        self.assertTrue(any("cannot be put away: locked" in s for s in self.hands.screens))
        self.assertTrue(any("Put away c" in s and "All unsaved work is kept" in s for s in self.hands.screens))
        self.menu("3", "enter", "y", "q")
        self.assertEqual(practice.picture(c), before)

    def test_work_in_use_is_not_put_away(self):
        c = self.b.add("c", False, pr="OPEN")
        self.b.fresh = {"c"}
        self.menu("2", "enter", "y", "", "q")
        self.assertEqual(self.there(c), [True])
        self.assertIn("used in the last 3 days", self.hands.screens[-1])

    def test_changed_while_the_menu_was_open(self):
        """Somebody works on in a worktree that is ticked already: it is looked at again and stays."""
        a, b = self.b.add("a", True), self.b.add("b", True)
        self.menu(lambda: write(a + "/new.md", "written meanwhile"), "enter", "y", "", "2", "", "q")
        self.assertEqual(self.there(a, b), [True, False])
        self.assertRegex(self.hands.screens[-1], r"a +.*(uncommitted: new.md|used in the last 3 days)")

    def test_sizes_and_details(self):
        a = self.b.add("a", True)
        write(a + "/node_modules/p/big.js", "x" * 3_000_000)
        write(a + "/note.md", "mine")
        self.menu("2", lambda: self.wait_for_sizes(), "", "i", "", "q", "q")
        self.assertRegex(self.hands.screens[-1], r"a +3 MB +40 days  uncommitted: note.md")
        page = next(s for s in self.hands.screens if "last commits" in s)
        for text in (a, "b/a", "1 files are not committed", "note.md", "3 MB"):
            self.assertIn(os.path.normpath(text) if text == a else text, page)

    def wait_for_sizes(self):
        for t in browse.threading.enumerate():
            if isinstance(t, browse.Sizes):
                t.join(20)

    def host_and_guest(self):
        host, guest = self.b.add("host", True), self.b.add("guest", False, pr=None)
        write(host + "/node_modules/a/i.js", "pkg")
        practice.link(guest + "/node_modules", host + "/node_modules")
        return host, guest

    def wait_for_borrowers(self):
        for t in browse.threading.enumerate():
            if isinstance(t, browse.Borrowers):
                t.join(20)

    def test_lent_packages_are_found_while_the_menu_is_open(self):
        """The list is there at once; the slow search for links goes on behind it."""
        host, _ = self.host_and_guest()
        go, real = browse.threading.Event(), check.walk

        def slow(*args, **more):
            go.wait(20)
            return real(*args, **more)

        def still_listed():
            self.assertIn("still looking for worktrees that lend their packages", self.hands.screens[-1])
            self.assertRegex(self.hands.screens[-1], r"host +.*finished and merged")
            go.set()
            self.wait_for_borrowers()

        with mock.patch("worktree_trash.check.walk", side_effect=slow):
            self.menu(still_listed, "", "2", "", "q")
        self.assertRegex(self.hands.screens[-1], r"host +.*another worktree uses its packages")
        self.assertNotIn("still looking", self.hands.screens[-1])
        self.assertEqual(self.there(host), [True])

    def test_lent_packages_stay_though_the_search_was_not_done(self):
        _host, guest = self.host_and_guest()
        with mock.patch.object(browse.Borrowers, "run"):
            self.menu("enter", "y", "", "2", "", "q")
        self.assertEqual(practice.read(guest + "/node_modules/a/i.js"), "pkg")
        self.assertRegex(self.hands.screens[-1], r"host +.*another worktree uses its packages")

    def test_nothing_there(self):
        self.menu("", "3", "", "enter", "q")
        self.assertTrue(any("Nothing is finished" in s for s in self.hands.screens))
        self.assertIn("There is nothing to bring back", self.hands.screens[-1])


class Elsewhere(unittest.TestCase):
    def go(self, folder, *keys):
        hands, here = Hands(*keys), os.getcwd()
        os.chdir(folder)
        try:
            return next(iter(browse.pick_repos(hands)), None), hands
        finally:
            os.chdir(here)

    def test_choose_a_project(self):
        with tempfile.TemporaryDirectory() as top:
            top = os.path.realpath(top)
            with self.assertRaisesRegex(browse.Problem, "no git repo here"):
                self.go(top)
            for name in ("one", "two"):
                git(top, "init", "-q", os.path.join(top, name))
                found, hands = self.go(top, "", "down", "enter")
                self.assertEqual(os.path.basename(found), name)
            self.assertIn("which project? 2 below", hands.screens[0])
            self.assertIsNone(self.go(top, "i", "r", "q")[0])

    def test_demo(self):
        """The whole made-up project: four are finished, three are not; nothing is left behind."""
        seen = {}

        def look():
            seen["repo"], seen["screen"] = os.getcwd(), hands.screens[-1]

        hands = Hands("", look, "enter", "y", "", "2", "a", "enter", "y", "", "3", "", "q")
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            with mock.patch.dict(os.environ, {"WORKTREE_TRASH_SESSIONS": "/no/such/folder"}):  # somebody's own: not looked at
                cli.do_demo(hands)
                self.assertEqual(os.environ["WORKTREE_TRASH_SESSIONS"], "/no/such/folder")
        self.assertRegex(seen["screen"], r"Can go \(4\).*Stays \(3\).*Bring back \(0\)")
        self.assertRegex(hands.screens[-1], r"Can go \(0\).*Stays \(0\).*Bring back \(7\)")
        self.assertTrue(seen["repo"].endswith("demo-project") and not os.path.exists(os.path.dirname(seen["repo"])))
        self.assertEqual(len(demo.FINISHED), 4)


class Words(unittest.TestCase):
    """What it says when nothing is there."""

    def test_nothing_found(self):
        m = press(two(some()), "/", *"zzz", "enter", "enter")
        self.assertIn("nothing is found", m.message)
        self.assertIn("escape shows all", m.message)
        m = press(two([]), "enter")
        self.assertEqual(m.message, "nothing here")

    def test_a_plain_list_offers_only_what_it_can(self):
        m = menu.Menu("which?", [menu.Tab("Projects", "open", "", "", some(), plain=True)])
        hints = menu.words(menu.draw(m, 200, 30))[-1]
        for word in ("details", "sort", "filter"):
            self.assertNotIn(word, hints)
        for key in "isf":
            press(m, key)
            self.assertEqual((m.message, m.todo), ("that key does nothing in this list", None))


class RealKeys(unittest.TestCase):
    def arrows(self, c):
        """Keys without a letter. Windows sends them in another way, and they once did nothing there."""

        def here():
            return next((i for i, line in enumerate(c.text().splitlines()) if line.startswith("> ")), None)

        first = here()
        for name, row in (("down", 1), ("down", 2), ("up", 1), ("end", 3), ("home", 0), ("pagedown", 3), ("pageup", 0)):
            c.tap(name)
            end = time.time() + 20
            while here() != first + row and time.time() < end:
                time.sleep(0.05)
            self.assertEqual(here(), first + row, name)
        for name, words in (("right", "[2 Stays"), ("left", "[1 Can go")):
            c.tap(name)
            c.wait_for(words)
        c.press("/\u00e0")  # a letter that some keyboards have, and what an arrow key begins with
        c.wait_for("search: \u00e0_")
        c.tap("down")
        c.press("x")
        c.wait_for("search: \u00e0x_")
        c.press("\x1b")
        c.wait_for("? keys")

    def test_demo_in_a_real_terminal(self):
        """The program as a person starts it: real keys, a real screen, and the old screen back at the end."""
        with tempfile.TemporaryDirectory() as folder:
            env = {**os.environ, "TEMP": folder, "TMP": folder, "TMPDIR": folder}
            c = Console([sys.executable, "-P", "-m", "worktree_trash", "demo"], folder, env)
            self.addCleanup(c.close)
            c.wait_for("Can go (4)")
            if WINDOWS:  # text() is the screen as it is now
                self.arrows(c)
            for keys, words in (("\r", "Remove 4 worktrees and 4 branches"), ("y", "Can go (0)"), ("3", "was finished")):
                c.press(keys)
                c.wait_for(words)
            for keys, words in (("/", "search: _"), ("typo", "search: typo_"), ("\r", "found with: typo")):
                c.press(keys)
                c.wait_for(words)
            c.press("\r")
            c.wait_for("Bring back")
            c.press("y")
            c.wait_for("fix-typo is back")
            c.press("q")
            self.assertEqual(c.ended(), 0)
            self.assertEqual(os.listdir(folder), [])
