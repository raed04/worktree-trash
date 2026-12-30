"""The keyboard and the screen."""

import contextlib
import os
import re
import shutil
import sys
import time

from worktree_trash.base import WINDOWS

# Readable on dark and on light: either the terminal's own two colours (bold, or swapped), or white on a dark colour
# that is the same everywhere. A colour alone is not: yellow is lost on white, blue on black, and "dim" on both.
STYLES = {"bold": "1", "tab": "1;7", "here": "7", "good": "1;38;5;231;48;5;22", "ask": "1;38;5;231;48;5;88"}
NAMES = {"\r": "enter", "\n": "enter", " ": "space", "\t": "tab", "\x1b": "escape", "\x7f": "backspace", "\x08": "backspace"}
CODES = {"A": "up", "B": "down", "D": "left", "C": "right", "H": "home", "F": "end", "Z": "left"}
TILDES = {"1": "home", "4": "end", "5": "pageup", "6": "pagedown", "7": "home", "8": "end"}


def split_keys(text):
    """What a Mac or Linux terminal sends, as names of keys."""
    out = []
    for code in re.findall(r"\x1b[\[O][0-9;]*[A-Za-z~]|[\s\S]", text):
        if len(code) == 1:
            out.append(NAMES.get(code, code))
        else:
            out.append(TILDES.get(code[2:-1], "") if code[-1] == "~" else CODES.get(code[-1], ""))
    return out


def wants_colours():
    return not os.environ.get("NO_COLOR") and os.environ.get("TERM") != "dumb"


def understands():
    """Older Windows consoles need to be told to understand these codes."""
    if not WINDOWS:
        return True
    import ctypes
    from ctypes import wintypes

    api, mode = ctypes.windll.kernel32, wintypes.DWORD()
    api.GetStdHandle.restype = wintypes.HANDLE
    handle = wintypes.HANDLE(api.GetStdHandle(-11))
    return bool(api.GetConsoleMode(handle, ctypes.byref(mode)) and api.SetConsoleMode(handle, mode.value | 4))


def coloured(text, style):
    return f"\x1b[{STYLES[style]}m{text}\x1b[0m" if style in STYLES else text


class Terminal:
    """with Terminal() as t: the other screen of the terminal, so what was there before comes back afterwards."""

    def __init__(self):
        self.colours = wants_colours()
        self.waiting, self.shown, self.before = [], None, None

    def __enter__(self):
        self._open()
        return self

    def __exit__(self, *_):
        self._close()

    def _open(self):
        if WINDOWS:
            understands()
        else:
            import termios
            import tty

            self.before = termios.tcgetattr(sys.stdin.fileno())
            tty.setcbreak(sys.stdin.fileno())
        self.shown = None
        sys.stdout.write("\x1b[?1049h\x1b[?25l")
        sys.stdout.flush()

    def _close(self):
        sys.stdout.write("\x1b[?25h\x1b[?1049l")
        sys.stdout.flush()
        if self.before is not None:
            import termios

            termios.tcsetattr(sys.stdin.fileno(), termios.TCSADRAIN, self.before)

    @contextlib.contextmanager
    def away(self):
        """The normal screen for a moment, for programs that print."""
        self._close()
        try:
            yield
        finally:
            self._open()

    def size(self):
        size = shutil.get_terminal_size()
        return size.columns, size.lines

    def key(self, wait=0.3):
        """The next key, or "" when none came in time."""
        if self.waiting:
            return self.waiting.pop(0)
        if WINDOWS:
            self.waiting = self._windows_keys(wait)
            return self.waiting.pop(0) if self.waiting else ""
        import select

        fd = sys.stdin.fileno()
        if not select.select([fd], [], [], wait)[0]:
            return ""
        got = os.read(fd, 256)
        if not got:
            return "q"  # the terminal is gone
        self.waiting = split_keys(got.decode("utf-8", "ignore"))
        return self.waiting.pop(0) if self.waiting else ""

    @staticmethod
    def _windows_keys(wait):
        from worktree_trash import windows

        end = time.monotonic() + wait
        while not (keys := windows.keys()):
            if time.monotonic() > end:
                return []
            time.sleep(0.01)
        if "\x03" in keys or "\x04" in keys:
            raise KeyboardInterrupt
        return [NAMES.get(k, k) for k in keys]

    def paint(self, lines):
        """Only when something changed, so nothing flickers."""

        def colour(text, style):
            return coloured(text, style) if self.colours else text

        text = "\r\n".join("".join(colour(*part) for part in line) + "\x1b[K" for line in lines) + "\x1b[J"
        if (self.size(), text) != self.shown:
            self.shown = self.size(), text
            sys.stdout.write("\x1b[H" + text)
            sys.stdout.flush()
