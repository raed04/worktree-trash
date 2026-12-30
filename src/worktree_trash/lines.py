"""The lists that report, clean and list print: one aligned line for each worktree or branch."""

import collections
import dataclasses
import shutil
import sys

from worktree_trash import terminal
from worktree_trash.facts import short_names
from worktree_trash.menu import cells, fit, show_age, show_size

FEW, MANY = 5, 20  # with more than MANY that stay, only FEW are named for each reason
WORDS = {"remove": "finished", "park": "unfinished", "delete": "merged"}


@dataclasses.dataclass
class Paper:
    """What the text is written on: a terminal has a width, a file or pipe has none and gets everything in full."""

    width: int = 0
    colours: bool = False

    def line(self, text="", style=""):
        text = "".join(c if c.isprintable() else "?" for c in text).rstrip()
        print(terminal.coloured(text, style) if self.colours else text)

    def last(self, text, used):
        """The last column: cut at the edge, so a line never breaks in the middle."""
        room = max(8, self.width - used)
        return fit(text, room) if self.width and cells(text) > room else text


def paper():
    if not sys.stdout.isatty():
        return Paper()
    return Paper(max(20, shutil.get_terminal_size().columns - 1), terminal.wants_colours() and terminal.understands())


class Table:
    """Columns that fit all these rows of (name, size, last used, branch, why)."""

    def __init__(self, on, rows, indent, sized):
        self.on, self.indent, self.sized = on, indent, sized
        self.name = min(max(24, (on.width or 100) * 2 // 5), max(4, *(cells(r[0]) for r in rows)))
        branch = max(cells(r[3]) for r in rows)
        if on.width:
            why = min(20, max(cells(r[4]) for r in rows))
            branch = min(branch, max(10, on.width - indent - self.name - 10 * sized - 16 - why))
        self.branch = max(6, branch) if branch else 0

    def head(self):
        self._line("name", "size", "last used", "branch" if self.branch else "", "why", "bold")

    def row(self, name, size, used, branch, why):
        self._line(name, "?" if size is None else show_size(size), show_age(used), branch, why)

    def _line(self, name, size, used, branch, why, style=""):
        text = " " * self.indent + fit(name, max(self.name, cells(name)))
        if cells(name) > self.name:  # a name is never cut: a long one gets a line of its own
            self.on.line(text)
            text = " " * (self.indent + self.name)
        text += fit(size, 10, right=True) if self.sized else ""
        text += fit(used, 12, right=True) + "  " + (fit(branch, self.branch) + "  " if self.branch else "")
        self.on.line(text + self.on.last(why, cells(text)), style)


def _cells(row, why):
    name = row["label"]
    branch = row["branch"] if "path" in row else ""
    return name, row.get("size"), row.get("used"), branch if branch != name else "", why


def _oldest(rows):
    return sorted(rows, key=lambda r: (r.get("used") or 0, r["label"].lower()))


def _groups(rows, everything):
    """[(reason, the rows that are named, how many are not)], the most frequent first, but problems before all others."""
    groups = collections.defaultdict(list)
    for r in rows:
        bad, why = r["reason"].startswith("problem: "), r["reason"].removeprefix("problem: ")
        groups[not bad, ("problem: " if bad else "") + why.partition(": ")[0]].append(r)
    out = []
    for (_, head), found in sorted(groups.items(), key=lambda g: (g[0][0], -len(g[1]), g[0][1])):
        some = not everything and len(rows) > MANY and len(found) > FEW + 1
        out.append((head, _oldest(found)[: FEW if some else None], len(found) - FEW if some else 0))
    return out


def named(rows, everything):
    """Those of them that stay which the list names."""
    return [r for _, some, _ in _groups(rows, everything) for r in some]


def _staying(on, rows, everything, sized):
    """Returns how many are not named."""
    groups = _groups(rows, everything)

    def line(r):
        return _cells(r, r["reason"].removeprefix("problem: ").partition(": ")[2])

    columns = Table(on, [line(r) for r in rows], 4, sized)
    for head, some, left in groups:
        on.line(f"  {head} ({len(some) + left})")
        for r in some:
            columns.row(*line(r))
        if left:
            on.line(f"    ... and {left} more")
    return sum(left for _, _, left in groups)


def total(rows):
    """How much space that is: "about 2 GB", or "at least" when some were not measured."""
    sizes = [r.get("size") for r in rows]
    known = [s for s in sizes if s is not None]
    return f"{'about' if len(known) == len(sizes) else 'at least'} {show_size(sum(known))}" if known else ""


def show_plan(on, result, everything, sized):
    """Returns how many are not named, and how many sizes are missing."""
    on.line()
    on.line(result.repo + (f"  ({result.note})" if result.note else ""), "bold")
    hidden = missing = 0
    for what, rows in (("worktrees", result.worktrees), ("branches", result.branches)):
        if not rows and what == "branches":
            continue
        going, stay = [r for r in rows if r["action"] != "keep"], [r for r in rows if r["action"] == "keep"]
        trees = what == "worktrees"
        free = total(going) if trees and sized else ""
        on.line()
        on.line(f"{len(going)} of {len(rows)} {what} can go" + (f", freeing {free}" if free else ""), "bold")
        if going:
            some = sorted(_oldest(going), key=lambda r: r["action"] != "remove")
            some = some if everything or trees or len(some) <= MANY else some[:FEW]
            some = [_cells(r, WORDS[r["action"]]) for r in some]
            columns = Table(on, some, 2, trees and sized)
            columns.head()
            for r in some:
                columns.row(*r)
            if len(some) < len(going):
                on.line(f"  ... and {len(going) - len(some)} more")
            hidden += len(going) - len(some)
            missing += sum(r.get("size") is None for r in going) if trees and sized else 0
            if any(r["action"] == "park" for r in going):
                on.line("  unfinished: put away with all its work, which comes back with it")
        if stay:
            on.line()
            on.line(f"{len(stay)} {what} stay, because:", "bold")
            hidden += _staying(on, stay, everything, trees and sized)
            missing += sum(r.get("size") is None for r in named(stay, everything)) if trees and sized else 0
    return hidden, missing


def show_would_empty(who, n):
    if n:
        what = "package folder" if n == 1 else "package folders"
        print(f"{who} also empties {n} {what} in worktrees that stay and are not in use; a reinstall fills them again.")
        print("To leave them as they are: --keep-packages")


def show_saved(on, rows, when):
    """What can be brought back. rows: from saved_rows, with a label."""
    if not rows:
        return
    names = [r["label"] for r in rows]
    name = min(max(map(cells, names)), max(24, (on.width or 100) * 2 // 5))
    for r in rows:
        branch = "" if r["kind"] == "branch" or r["branch"] == r["label"] else r["branch"] or "no branch"
        text = f"{when(r['removed_at'])}  {r['kind']:9} {fit(r['label'], max(name, cells(r['label'])))}  "
        on.line(text + on.last(branch, cells(text)))


def label(rows):
    """Gives each row the shortest name that fits no other one."""
    names = short_names(r["path"] for r in rows if "path" in r)
    for r in rows:
        r["label"] = names[r["path"]] if "path" in r else r.get("branch") or r["name"]
