"""A real terminal without a window, to press real keys in. Windows: a hidden console. Mac and Linux: a pty."""

import contextlib
import os
import signal
import subprocess
import sys
import time

WINDOWS = os.name == "nt"
# name: (Windows' number of the key, what a Mac or Linux terminal sends)
SPECIAL = {"up": (0x26, "\x1b[A"), "down": (0x28, "\x1b[B"), "right": (0x27, "\x1b[C"), "left": (0x25, "\x1b[D")}
SPECIAL |= {"home": (0x24, "\x1b[H"), "end": (0x23, "\x1b[F"), "pageup": (0x21, "\x1b[5~"), "pagedown": (0x22, "\x1b[6~")}


def _keep_together(process):
    """Puts a program that was started asleep into a job, wakes it, and returns the job. Windows ends everything in a
    job when its last handle closes, so also when this test is killed. Without it only cmd would end, not its program."""
    import ctypes
    from ctypes import wintypes

    api, inner = ctypes.WinDLL("kernel32", use_last_error=True), ctypes.WinDLL("ntdll")
    api.CreateJobObjectW.restype = wintypes.HANDLE
    limits = (ctypes.c_uint32 * 36)()  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION; the flags are its fifth number
    limits[4] = 0x2000  # end all when the job closes
    job, handle = wintypes.HANDLE(api.CreateJobObjectW(None, None)), wintypes.HANDLE(int(process._handle))
    fine = api.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
    if not fine or not api.AssignProcessToJobObject(job, handle) or inner.NtResumeProcess(handle):
        process.kill()
        raise ctypes.WinError(ctypes.get_last_error())
    return lambda: api.CloseHandle(job)


class Console:
    """Starts a command in a terminal of 110 x 30. text() is what a person would see (Windows) or all that was sent."""

    def __init__(self, command, cwd, env):
        if WINDOWS:
            command = [sys.executable, "-P", __file__, "start", *command]
            asleep = subprocess.CREATE_NO_WINDOW | 4
            self.process = subprocess.Popen(command, cwd=cwd, env=env, creationflags=asleep)
            self.end_all = _keep_together(self.process)
            return
        import fcntl
        import pty
        import struct
        import termios

        self.sent, (self.master, slave) = b"", pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 30, 110, 0, 0))
        self.process = subprocess.Popen(
            command, cwd=cwd, env={**env, "TERM": "xterm"}, stdin=slave, stdout=slave, stderr=slave, start_new_session=True
        )
        os.close(slave)
        self.end_all = lambda: os.killpg(self.process.pid, signal.SIGKILL)

    def _helper(self, what, keys=""):
        """Only one console can be ours at a time, so another process joins the hidden one."""
        done = subprocess.run(
            [sys.executable, __file__, str(self.process.pid), what, keys], capture_output=True, encoding="utf-8", timeout=20
        )
        return done.stdout if not done.returncode else ""

    def press(self, keys):
        if WINDOWS:
            self._helper("press", keys)
        else:
            os.write(self.master, keys.encode())

    def tap(self, name):
        """A key without a letter, such as an arrow."""
        if WINDOWS:
            self._helper("tap", name)
        else:
            self.press(SPECIAL[name][1])

    def text(self):
        if WINDOWS:
            return self._helper("read")
        import select

        while select.select([self.master], [], [], 0.05)[0]:
            try:
                more = os.read(self.master, 65536)
            except OSError:
                break  # the program has ended: Linux
            if not more:
                break  # the same: Mac
            self.sent += more
        return self.sent.decode("utf-8", "replace")

    def wait_for(self, words, seconds=120):
        end = time.time() + seconds
        while words not in (text := self.text()) and time.time() < end:
            time.sleep(0.1)
        if words in text:
            return text
        raise AssertionError(f"never showed {words!r}, but:\n{text}")

    def ended(self, seconds=60):
        """Its exit code. A Mac lets a program end only when somebody has read all it wrote, so go on reading."""
        end = time.time() + seconds
        while self.process.poll() is None and time.time() < end:
            if not WINDOWS:
                self.text()
            time.sleep(0.05)
        return self.process.poll()

    def close(self):
        """Ends the program and all it started, whatever happened. A second time does nothing."""
        end, self.end_all = self.end_all, None
        if not end:
            return
        with contextlib.suppress(ProcessLookupError, PermissionError):  # all have ended by themselves
            end()
        if not WINDOWS:
            os.close(self.master)  # first: a Mac keeps a program that was killed until its last output is gone
        self.process.wait()


def begin(command):
    """In the new console: the program gets its keyboard and its screen, both to read and to write, as a person's has."""
    keys, screen = os.open("CONIN$", os.O_RDWR), os.open("CONOUT$", os.O_RDWR)
    return subprocess.run(command, stdin=keys, stdout=screen, stderr=screen).returncode


def join(pid, what, keys):
    import ctypes
    from ctypes import wintypes

    class Key(ctypes.Structure):
        _fields_ = [("down", wintypes.BOOL), ("repeat", wintypes.WORD), ("code", wintypes.WORD), ("scan", wintypes.WORD)]
        _fields_ += [("char", wintypes.WCHAR), ("control", wintypes.DWORD)]

    class Event(ctypes.Structure):
        _fields_ = [("kind", wintypes.WORD), ("key", Key)]

    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.CreateFileW.restype = wintypes.HANDLE
    api.FreeConsole()
    if not api.AttachConsole(pid):
        return 1
    done = wintypes.DWORD()
    if what in ("press", "tap"):
        there = wintypes.HANDLE(api.CreateFileW("CONIN$", 0xC0000000, 3, None, 3, 0, None))
        pressed = [(0, c, 0) for c in keys] if what == "press" else [(SPECIAL[keys][0], "\0", 0x100)]
        for code, c, control in pressed:
            for down in (True, False):
                event = Event(1, Key(down, 1, code, 0, c, control))
                api.WriteConsoleInputW(there, ctypes.byref(event), 1, ctypes.byref(done))
        return 0

    class Info(ctypes.Structure):
        _fields_ = [("size", wintypes._COORD), ("at", wintypes._COORD), ("look", wintypes.WORD), ("window", wintypes.SMALL_RECT)]
        _fields_ += [("most", wintypes._COORD)]

    there, info = wintypes.HANDLE(api.CreateFileW("CONOUT$", 0xC0000000, 3, None, 3, 0, None)), Info()
    api.GetConsoleScreenBufferInfo(there, ctypes.byref(info))
    lines, line = [], ctypes.create_unicode_buffer(info.size.X + 1)
    for y in range(info.window.Top, info.window.Bottom + 1):
        api.ReadConsoleOutputCharacterW(there, line, info.size.X, wintypes._COORD(0, y), ctypes.byref(done))
        lines.append(line[: done.value].rstrip())
    sys.stdout.buffer.write("\n".join(lines).encode())
    return 0


if __name__ == "__main__":
    sys.exit(begin(sys.argv[2:]) if sys.argv[1] == "start" else join(int(sys.argv[1]), sys.argv[2], sys.argv[3]))
