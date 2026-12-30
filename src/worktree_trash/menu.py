"""What the menu knows and shows. Nothing here knows about the keyboard, the screen or git, so tests can use it directly.

A key goes into Menu.press(). When the user decided something, Menu.todo says what: ("remove", rows), ("park", rows),
("back", rows), ("open", rows), ("details", [row]), ("rescan", []) or ("quit", []).
"""

import collections
import dataclasses
import time
import unicodedata

ORDERS = ("name", "size", "last used", "project")
SORTED = ("sorted by name", "sorted by size, the largest first", "sorted by last use, the oldest first", "sorted by project")
KEYS = [
    ("up, down", "move (also j and k, page up, page down, home, end)"),
    ("space", "tick or untick"),
    ("a", "tick all, or none"),
    ("v", "tick from the last one you ticked to here"),
    ("enter", "do it with the ticked ones; it asks first"),
    ("left, right", "the other lists (also tab, 1, 2 and 3)"),
    ("i", "all about this one"),
    ("s", "sort by name, size, last used, or project when there are several"),
    ("/", "search in names and reasons; only what is found is then removed"),
    ("f", "show only one reason, again for the next one, escape for all"),
    ("p", "with several projects: only the project of this row, again for all"),
    ("r", "look again"),
    ("q", "quit"),
]


@dataclasses.dataclass(eq=False)
class Row:
    name: str
    kind: str = "worktree"  # worktree, branch, finished, parked or repo
    path: str = ""
    branch: str = ""
    why: str = ""
    used: float | None = None  # seconds since 1970
    size: int | None = None  # None: not known (yet)
    ticked: bool = False
    fixed: str = ""  # why it cannot be ticked
    with_branch: bool = False  # its branch is merged and goes together with it
    repo: str = ""  # the main folder of its project
    project: str = ""  # what that is called here; only when there are several


@dataclasses.dataclass(eq=False)
class Tab:
    name: str
    verb: str  # what todo says
    ask: str  # "Remove"; without it enter does not ask
    promise: str  # what the user should know before saying yes
    rows: list
    empty: str = "nothing here"
    plain: bool = False  # only names: nothing to sort by, and no details
    needs_tick: bool = False  # else enter without a tick means the row the cursor is on
    current: Row | None = None
    last: Row | None = None  # ticked or unticked last, where a range begins
    only: str = ""  # the only reason that is shown


def reason(row):
    """Without what differs from row to row: "open PR: 12" is an open PR."""
    return row.why.split(": ")[0]


def many(rows):
    """2 worktrees and 1 branch, and in how many projects when it is more than one"""
    alone = sum(r.kind == "branch" for r in rows)
    branches = alone + sum(r.with_branch for r in rows)
    parts = [(len(rows) - alone, "worktree", "worktrees"), (branches, "branch", "branches")]
    projects = len({r.project for r in rows})
    said = " and ".join(f"{n} {one if n == 1 else more}" for n, one, more in parts if n)
    return said + (f" in {projects} projects" if projects > 1 else "")


class Menu:
    def __init__(self, title, tabs, message=""):
        self.title, self.tabs, self.message = title, tabs, message
        self.working = ""  # what still goes on behind the list
        self.at_tab, self.order, self.query = 0, 0, ""
        self.project = ""  # the only project that is shown
        self.mode = "list"  # list, search, confirm or text
        self.text, self.scroll = [], 0
        self.todo = None

    @property
    def tab(self):
        return self.tabs[self.at_tab]

    def rows(self):
        words = self.query.lower().split()
        shown = [r for r in self.tab.rows if self.tab.only in ("", reason(r)) and self.project in ("", r.project)]
        found = [r for r in shown if all(w in f"{r.name} {r.branch} {r.why} {r.project}".lower() for w in words)]
        if ORDERS[self.order] == "size":
            return sorted(found, key=lambda r: -(r.size or 0))
        if ORDERS[self.order] == "last used":
            return sorted(found, key=lambda r: r.used or 0)
        if ORDERS[self.order] == "project":
            return sorted(found, key=lambda r: r.project.lower())
        return found

    def several(self):
        """Rows of more than one project."""
        return any(r.project for t in self.tabs for r in t.rows)

    def at(self, rows):
        return next((i for i, r in enumerate(rows) if r is self.tab.current), 0)

    def ticked(self):
        """Only what the search shows: nothing goes that the user cannot see in the list."""
        return [r for r in self.rows() if r.ticked]

    def chosen(self):
        rows, ticked = self.rows(), self.ticked()
        return ticked if ticked or self.tab.needs_tick or not rows else [rows[self.at(rows)]]

    # ---------- keys

    def press(self, key, page=10):
        if not key:
            return
        if self.mode == "confirm":
            if key in ("y", "Y"):
                self.todo = self.tab.verb, self.chosen()
            self.mode = "list"
        elif self.mode == "search":
            self._search(key, page)
        elif self.mode == "text":
            step = {"up": -1, "k": -1, "down": 1, "j": 1, "pageup": -page, "pagedown": page}.get(key)
            if step is None:
                self.mode = "list"
            else:
                self.scroll = max(0, min(len(self.text) - 1, self.scroll + step))
        else:
            self.message = ""
            if not self._move(key, page):
                self._act(key)

    def _move(self, key, page):
        rows = self.rows()
        last, at = len(rows) - 1, self.at(rows)
        steps = {"up": -1, "k": -1, "down": 1, "j": 1, "pageup": -page, "pagedown": page, "home": -at, "end": last - at}
        if key not in steps:
            return False
        if rows:
            self.tab.current = rows[max(0, min(last, at + steps[key]))]
        return True

    def _search(self, key, page):
        if key == "enter":
            self.mode = "list"
        elif key == "escape":
            self.mode, self.query = "list", ""
        elif key == "backspace":
            self.query = self.query[:-1]
        elif key == "space" or (len(key) == 1 and key.isprintable()):
            self.query += " " if key == "space" else key
        elif key in ("up", "down", "pageup", "pagedown"):
            self._move(key, page)

    def _act(self, key):
        rows, n = self.rows(), len(self.tabs)
        row = rows[self.at(rows)] if rows else None
        if key in ("right", "tab", "left"):
            self.at_tab = (self.at_tab + (-1 if key == "left" else 1)) % n
        elif key in "123456789"[:n]:
            self.at_tab = int(key) - 1
        elif key == "space" and row:
            row.ticked = not row.ticked and not row.fixed
            self.message = row.fixed
            self.tab.last = row
        elif key == "v" and row:
            self._range(rows, row)
        elif key in ("a", "n"):
            free = [r for r in rows if not r.fixed]
            on = key == "a" and not all(r.ticked for r in free)
            for r in free:
                r.ticked = on
        elif key == "enter":
            self._enter()
        elif key in "isfp" and self.tab.plain:
            self.message = "that key does nothing in this list"
        elif key == "i" and row:
            self.todo = "details", [row]
        elif key == "s":
            self.tab.current = row  # stay on it, wherever it goes
            self.order = (self.order + 1) % (len(ORDERS) if self.several() else len(ORDERS) - 1)
            self.message = SORTED[self.order]
        elif key == "/":
            self.mode = "search"
        elif key == "f":
            self._filter()
        elif key == "p":
            self._one_project(row)
        elif key == "?":
            self.show([f"{k:12} {what}" for k, what in KEYS])
        elif key == "r":
            self.todo = "rescan", []
        elif key == "escape" and (self.query or self.tab.only or self.project):
            self.query = self.tab.only = self.project = ""
        elif key in ("q", "escape"):
            self.todo = "quit", []

    def _range(self, rows, row):
        """The same tick as the last one, for all rows from there to here."""
        start = next((i for i, r in enumerate(rows) if r is self.tab.last), None)
        if start is None:
            self.message = "space first, on the row where the range begins; then go to the other end and press v"
            return
        first, last = sorted((start, self.at(rows)))
        on = self.tab.last.ticked
        for r in rows[first : last + 1]:
            r.ticked = on and not r.fixed
        self.tab.last = row

    def _filter(self):
        """All rows, then one reason after the other, the most frequent first."""
        groups = [g for g, _ in collections.Counter(reason(r) for r in self.tab.rows if r.why).most_common()]
        if len(groups) < 2:
            self.message = "all of them have the same reason" if groups else self.tab.empty
            return
        steps = ["", *groups]
        self.tab.only = steps[(steps.index(self.tab.only) + 1) % len(steps)] if self.tab.only in steps else ""

    def _one_project(self, row):
        if self.project:
            self.project, self.tab.current = "", row  # stay on it
        elif row and row.project:
            self.project, self.tab.current = row.project, row
        else:
            self.message = "there is only one project here"

    def _enter(self):
        chosen = self.chosen()
        if not chosen:
            hides = self.query or self.tab.only or self.project
            nothing = "nothing is found, so there is nothing to do; escape shows all" if hides else self.tab.empty
            self.message = "nothing is ticked; space ticks a row" if self.rows() else nothing
        elif chosen[0].fixed:  # only the row under the cursor can be one that cannot be ticked
            self.message = chosen[0].fixed
        elif self.tab.ask:
            self.mode = "confirm"
        else:
            self.todo = self.tab.verb, chosen

    def show(self, lines):
        self.text, self.scroll, self.mode = lines, 0, "text"


# ---------- how it looks


def wide(char):
    """How many cells of the screen a character takes."""
    if unicodedata.category(char) in ("Cf", "Me", "Mn"):
        return 0
    return 2 if unicodedata.east_asian_width(char) in "WF" else 1


def cells(text):
    return len(text) if text.isascii() else sum(map(wide, text))


def fit(text, width, right=False):
    """Exactly `width` cells: cut, or filled with spaces. Characters that could confuse the terminal become "?"."""
    if not text.isprintable():
        text = "".join(c if c.isprintable() else "?" for c in text)
    if cells(text) > width:
        out, used = "", 0
        for c in text:
            if used + wide(c) > width - 1:
                break
            out, used = out + c, used + wide(c)
        text = out + "…" if width > 0 else ""
    space = " " * (width - cells(text))
    return space + text if right else text + space


def wrap(text, width):
    """A long line as several, so a path can be read to its end."""
    out = [""]
    for c in text:
        if cells(out[-1]) + wide(c) > width and out[-1]:
            out.append("")
        out[-1] += c
    return out


def show_size(n):
    if n is None:
        return "…"
    for unit in ("B", "KB", "MB"):
        if n < 999.5:
            return f"{n:.0f} {unit}"
        n /= 1000
    return f"{n:.1f} GB" if n < 1000 else f"{n / 1000:.1f} TB"


def show_age(then, now=None):
    if not then:
        return ""
    seconds = max(0, (time.time() if now is None else now) - then)
    for size, word in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if seconds >= size:
            n = int(seconds // size)
            return f"{n} {word}{'s' if n > 1 else ''}"
    return "now"


def _total(rows):
    known = [r.size for r in rows if r.size is not None]
    waiting = any(r.size is None and r.kind == "worktree" for r in rows)
    return f"{'at least' if waiting else 'about'} {show_size(sum(known))}" if known else ""


def _shown(menu):
    """What hides a part of the list."""
    parts = [f"only: {menu.tab.only}" if menu.tab.only else "", f"found with: {menu.query}" if menu.query else ""]
    parts.insert(0, f"only the project {menu.project}" if menu.project else "")
    return "   " + "   ".join(filter(None, parts)) + " (esc shows all)" if any(parts) else ""


def _list(menu, width, room):
    rows, tab = menu.rows(), menu.tab
    if not rows:
        return [[("  " + ("nothing here" + _shown(menu) if menu.query or tab.only or menu.project else tab.empty), "")]]
    at = menu.at(rows)
    first = max(0, min(at - room // 2, len(rows) - room))
    sizes = width >= 44 and any(r.kind == "worktree" for r in tab.rows)
    ages = width >= 56 and any(r.used for r in tab.rows)
    whys = width >= 72 and any(r.why for r in tab.rows)
    rest = width - 6 - 10 * sizes - 12 * ages
    project = min(max(cells(r.project) for r in tab.rows), max(10, rest // 4)) if width >= 60 and tab.rows[0].project else 0
    rest -= project + 2 if project else 0
    name = min(max(rest * 3 // 5, min(rest - 14, 26)), max(20, *(cells(r.name) for r in tab.rows))) if whys else rest
    out = []
    for i in range(first, min(first + room, len(rows))):
        r = rows[i]
        text = ("> " if i == at else "  ") + (" -  " if r.fixed else "[x] " if r.ticked else "[ ] ") + fit(r.name, name)
        text += fit(show_size(r.size) if r.kind == "worktree" else "", 10, right=True) if sizes else ""
        text += fit(show_age(r.used), 12, right=True) if ages else ""
        text += "  " + fit(r.project, project) if project else ""
        text += "  " + r.why if whys else ""
        out.append([(fit(text, width), "here") if i == at else (text, "")])
    return out


def _head(menu):
    tabs = []
    for i, t in enumerate(menu.tabs):
        here = i == menu.at_tab
        text = f"{i + 1} {t.name} ({len(t.rows)})"
        tabs += [(f"[{text}]" if here else f" {text} ", "tab" if here else ""), (" ", "")]
    return [[(menu.title, "bold")], tabs if len(menu.tabs) > 1 else [], []]


def _hints(menu, width):
    """The keys worth knowing, as many as fit; how to find the others and how to get out always come first."""
    tab = menu.tab
    hints = [
        (3, "up/down move"),
        (5, "space tick" if tab.ask else "a all"),
        (2, f"enter {tab.ask.lower() or 'open'}"),
        (4, "left/right lists" if len(menu.tabs) > 1 else ""),
        (8, "" if tab.plain else "i details"),
        (7, "" if tab.plain else "s sort"),
        (6, "/ search"),
        (9, "" if tab.plain else "f filter"),
        (6, "p project" if menu.several() else ""),
        (1, "? keys"),
        (0, "q quit"),
    ]
    hints = [h for h in hints if h[1]]
    while len(hints) > 2 and sum(len(text) + 3 for _, text in hints) - 3 > width:
        hints.remove(max(hints))
    return "   ".join(text for _, text in hints)


def _foot(menu, width):
    tab, ticked = menu.tab, menu.ticked()
    if menu.mode == "confirm":
        rows = menu.chosen()
        size = _total(rows)
        what = (rows[0].name if len(rows) == 1 else many(rows)) + (f" ({size})" if size else "")
        return [[(f"{tab.ask} {what}?", "ask")], [("y yes   any other key no", "bold"), ("   " + tab.promise, "")]]
    if menu.mode == "search":
        return [[("search: " + menu.query + "_", "ask")], [("enter keep   esc clear   up/down move", "")]]
    if menu.message:
        said = [(menu.message, "bold")]
    else:
        size, found = _total(ticked), _shown(menu)
        said = [((f" {len(ticked)} ticked" + (f", {size} " if size else " ") if ticked else ""), "good"), (found, "bold")]
        if menu.working:
            said.append((("   " if ticked or found else "") + menu.working + " ...", ""))
    return [said, [(_hints(menu, width), "")]]


def draw(menu, width, height):
    """The screen: a list of lines, each a list of (text, style). Never wider or higher than the screen."""
    width, reading = max(1, width - 1), menu.mode == "text"
    if reading:
        head, foot = [[(menu.title, "bold")], []], [[], [("any other key goes back   up/down scroll", "")]]
    else:
        head, foot = _head(menu), [[], *_foot(menu, width)]
    if height < 9:  # hardly any room: the list, and the question if there is one
        head, foot = [], [foot[1]] if height > 2 and (menu.mode == "confirm" or menu.message) else []
    room = max(1, height - len(head) - len(foot))
    if reading:
        body = [[(x, "")] for line in menu.text[menu.scroll :][:room] for x in wrap(line, width)][:room]
    else:
        body = _list(menu, width, room)
    out = []
    for line in [*head, *body, *foot]:
        cut, left = [], width
        for text, style in line:
            text = fit(text, min(left, cells(text)))
            left -= cells(text)
            cut += [(text, style)] if text else []
        out.append(cut)
    return out


def words(lines):
    """The same without colours."""
    return ["".join(text for text, _ in line).rstrip() for line in lines]
