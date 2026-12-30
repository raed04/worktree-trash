"""Draws the pictures of the docs.   python docs/pictures.py

space.svg: the worktrees of one project, 793, of which 541 were put away. The folders of the 541 held 305 GB.
report.svg and menu.svg: what the program really prints about its demo project. Three things are made up:
the folder is called ~/code/shop, the disk has 84 GB free, and the sizes, as the demo has only 4 MB in each.
The background is part of the picture, so it reads the same on a light and on a dark page.
"""

import collections
import contextlib
import io
import os
import re
import sys
import tempfile
import time
from unittest import mock
from xml.sax.saxutils import escape, quoteattr

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "src"))

from worktree_trash import cli, demo, lines, menu, remove  # noqa: E402

NAME, FREE = "~/code/shop", 84_000_000_000
SIZES = {
    "old-homepage": 2.1,
    "login-page": 1.7,
    "fix-typo": 1.4,
    "dark-mode": 0.9,
    "unsaved-notes": 1.6,
    "half-done-checkout": 1.2,
    "private-key": 2.3,
}
GONE = f"about {sum(list(SIZES.values())[:4]):.1f} GB"  # the first four can go
WIDE, HIGH, EDGE, SIZE = 8.4, 20, 22, 14  # of one letter, of one line, around it all, of the letters
PAPER, INK, STRONG = "#1b1f27", "#d5dbe5", "#ffffff"
SWAPPED = {"here": (INK, PAPER), "tab": (INK, PAPER), "good": ("#0b5d1e", STRONG), "ask": ("#8c1010", STRONG)}
CODE = re.compile(r"\x1b\[([0-9;]*)m([^\x1b]*)\x1b\[0m|([^\x1b]+)")


def draw(name, about, screen):
    """screen: lines of (text, style), as the menu has them."""
    width = max(sum(menu.cells(t) for t, _ in line) for line in screen) * WIDE + 2 * EDGE
    height = len(screen) * HIGH + 2 * EDGE - 6
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.0f} {height}" width="{width:.0f}" height="{height}" '
        f'role="img" aria-label={quoteattr(about)}>',
        f"<title>{escape(about)}</title>",
        f'<rect x=".5" y=".5" width="{width - 1:.0f}" height="{height - 1}" rx="10" fill="{PAPER}" stroke="#6b7585"/>',
        f'<g font-family="ui-monospace,SFMono-Regular,Consolas,Menlo,monospace" font-size="{SIZE}">',
    ]
    for n, line in enumerate(screen):
        x, y = EDGE, EDGE + n * HIGH
        for text, style in line:
            back, ink = SWAPPED.get(style, ("", STRONG if style == "bold" else INK))
            if back:
                out.append(f'<rect x="{x:.1f}" y="{y - 3}" width="{menu.cells(text) * WIDE:.1f}" height="{HIGH}" fill="{back}"/>')
            for found in re.finditer(r"\S+(?: \S+)*", text):  # each column has its own place, whatever letters a reader has
                at, long = x + menu.cells(text[: found.start()]) * WIDE, menu.cells(found[0]) * WIDE
                bold = ' font-weight="bold"' if style in ("bold", "tab", "good", "ask") else ""
                place = f'x="{at:.1f}" y="{y + 12}" textLength="{long:.1f}"'
                out.append(f'<text {place} fill="{ink}"{bold}>{escape(found[0])}</text>')
            x += menu.cells(text) * WIDE
    with open(os.path.join(HERE, name), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join([*out, "</g>", "</svg>", ""]))


def space(freed=305, away=541, stay=252):
    """One bar: what went and what stayed."""
    about = f"{away + stay} worktrees in one project: {away} old ones put away, which freed {freed} GB, and {stay} kept"
    long = 700
    cut = long * away / (away + stay)
    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 196" width="760" height="196" role="img" '
        f'aria-label="{about}">',
        f"<title>{about}</title>",
        '<rect x=".5" y=".5" width="759" height="195" rx="10" fill="#ffffff" stroke="#d0d7de"/>',
        '<g font-family="system-ui,-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif" fill="#1f1f1e">',
        f'<text x="30" y="44" font-size="20" font-weight="600">{away + stay} worktrees in one project</text>',
        f'<rect x="30" y="66" width="{cut - 2:.0f}" height="62" rx="3" fill="#1f6fd0"/>',
        f'<rect x="{30 + cut:.0f}" y="66" width="{long - cut:.0f}" height="62" rx="3" fill="#c9c8c3"/>',
        f'<text x="46" y="106" font-size="26" font-weight="700" fill="#ffffff">{away} put away</text>',
        f'<text x="{42 + cut:.0f}" y="105" font-size="20" font-weight="700">{stay} kept</text>',
        f'<text x="30" y="163" font-size="20"><tspan font-weight="700">{freed} GB freed.</tspan> Each one can come back.</text>',
    ]
    with open(os.path.join(HERE, "space.svg"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join([*out, "</g>", "</svg>", ""]))


def bigger(text):
    """The same text with the made-up sizes, in the same columns."""
    for name, size in SIZES.items():
        text = re.sub(rf"({name} [^\n]*?)  4 MB", rf"\g<1>{size} GB", text)
    return text.replace("about 16 MB", GONE)


def report(repo):
    """What `worktree-trash report` prints in a terminal of 100 letters."""
    said = io.StringIO()
    with mock.patch.object(lines, "paper", lambda: lines.Paper(99, True)), contextlib.redirect_stdout(said):
        cli.main(["report"])
    text = bigger(said.getvalue().replace(repo, NAME).strip("\n"))
    parts = [[(b or c, "bold" if a else "") for a, b, c in CODE.findall(line)] for line in text.split("\n")]
    return [[("$ worktree-trash report", "bold")], [], *parts]


class Screen:
    """Stands in for the terminal: waits until all is measured, goes one row down, keeps the picture and quits."""

    def __init__(self):
        self.keys, self.last, self.end = ["down"], [], time.monotonic() + 60

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def size(self):
        return 100, 13

    def paint(self, screen):
        self.last = screen

    def key(self, wait=0.3):
        text = "\n".join(menu.words(self.last))
        if ("…" in text or "still looking" in text) and time.monotonic() < self.end:
            time.sleep(0.05)
            return ""
        return self.keys.pop(0) if self.keys else "q"


def the_menu(repo):
    screen = Screen()
    disk = collections.namedtuple("disk", "total used free")(0, 0, FREE)
    with mock.patch("shutil.disk_usage", lambda _: disk):
        cli.do_menu(screen)
    return [[(bigger(text.replace(repo, NAME)), style) for text, style in line] for line in screen.last]


def main():
    space()
    os.environ["WORKTREE_TRASH_SESSIONS"] = ""  # not my own chats
    here, top = os.getcwd(), os.path.realpath(tempfile.mkdtemp(prefix="worktree-trash-picture-"))
    try:
        os.chdir(demo.make(top))
        repo = os.getcwd()
        about = "What worktree-trash report prints: 4 of 7 worktrees can go, with size and last use; 3 stay, each with the reason"
        draw("report.svg", about, report(repo))
        about = f"The menu of worktree-trash: the lists Can go, Stays and Bring back; four finished worktrees are ticked, {GONE}"
        draw("menu.svg", about, the_menu(repo))
    finally:
        os.chdir(here)
        remove.wipe(top)


if __name__ == "__main__":
    main()
