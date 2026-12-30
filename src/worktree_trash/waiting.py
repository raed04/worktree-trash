"""Says what goes on while the user waits: at once, then several times a second, with counts and the time left."""

import threading
import time


def show_left(seconds):
    if seconds < 5:
        return "a few seconds left"
    if seconds < 90:
        return f"about {5 * round(seconds / 5)} s left"
    return f"about {round(seconds / 60)} minutes left"


class Waiting:
    """with Waiting("looking", show) as w: show(text, part) is called from another thread. Without show nothing happens.

    part: how much is done, from 0 to 1, or None when nobody knows.
    """

    def __init__(self, what, show, at_once=True):
        self.what, self.more, self.show, self.at_once = what, "", show, at_once
        self.start, self.count, self.over = time.monotonic(), None, threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def __enter__(self):
        if self.show:
            if self.at_once:
                self._show()
            self.thread.start()
        return self

    def __exit__(self, *_):
        self.over.set()
        if self.show:
            self.thread.join()

    def _run(self):
        while not self.over.wait(0.2):
            self._show()

    def _show(self):
        self.show(*self.now())

    # ---------- what goes on

    def say(self, what):
        """Something else begins, and nobody knows how long it takes."""
        self.what, self.more, self.start, self.count = what, "", time.monotonic(), None

    def tell(self, more):
        """How far it is, when nobody knows how much there is."""
        self.more = more

    def step(self, done, n, of, things):
        """step("checked", 3, 40, "worktrees")"""
        if not self.count or self.count[0] != done:
            self.start = time.monotonic()
        self.count = done, n, of, things

    def progress(self, n, of):
        """For clean.run: the first quarter are the checks, the rest is reading the folders."""
        trees = of // 4
        if n < trees:
            self.step("checked", n, trees, "worktrees")
        else:
            self.step("read", (n - trees) // 3, trees, "folders")

    def now(self):
        """(text, part)"""
        spent, count = time.monotonic() - self.start, self.count
        if not count:
            return self.what + (f": {self.more}" if self.more else "") + " ..." + (f" {spent:.0f} s" if spent >= 2 else ""), None
        done, n, of, things = count
        if n >= of:
            return f"{self.what}: {done} all {of} {things}, almost ready ...", 1
        text = f"{self.what}: {done} {n} of {of} {things}"
        return text + (f", {show_left(spent * (of - n) / n)}" if n and spent >= 1 else ""), n / of
