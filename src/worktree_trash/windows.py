"""What only Windows can answer: is a folder in use, who may read it, which disk is it on. Imported on Windows only."""

import contextlib
import ctypes
import functools
from ctypes import wintypes as w

from worktree_trash.base import long

_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_rights = ctypes.WinDLL("advapi32", use_last_error=True)
_inner = ctypes.WinDLL("ntdll")
_NONE = ctypes.c_void_p(-1).value
IN_USE = 32  # ERROR_SHARING_VIOLATION


class _Program(ctypes.Structure):  # PROCESSENTRY32W
    _fields_ = (
        ("size", w.DWORD),
        ("usage", w.DWORD),
        ("pid", w.DWORD),
        ("heap", ctypes.c_size_t),
        ("module", w.DWORD),
        ("threads", w.DWORD),
        ("parent", w.DWORD),
        ("priority", w.LONG),
        ("flags", w.DWORD),
        ("name", w.WCHAR * 260),
    )


class _Event(ctypes.Structure):  # INPUT_RECORD with a KEY_EVENT_RECORD; other events are as large
    _fields_ = (
        ("kind", w.WORD),
        ("down", w.BOOL),
        ("repeat", w.WORD),
        ("code", w.WORD),
        ("scan", w.WORD),
        ("char", w.WCHAR),
        ("control", w.DWORD),
    )


def _set(function, result, *arguments):
    function.restype, function.argtypes = result, arguments


_ptr = ctypes.c_void_p
_set(_kernel.CreateFileW, _ptr, w.LPCWSTR, w.DWORD, w.DWORD, _ptr, w.DWORD, w.DWORD, _ptr)
_set(_kernel.CloseHandle, w.BOOL, _ptr)
_set(_kernel.LocalFree, _ptr, _ptr)
_set(_kernel.OpenProcess, _ptr, w.DWORD, w.BOOL, w.DWORD)
_set(_kernel.GetCurrentProcess, _ptr)
_set(_kernel.ReadProcessMemory, w.BOOL, _ptr, _ptr, _ptr, ctypes.c_size_t, _ptr)
_set(_kernel.CreateToolhelp32Snapshot, _ptr, w.DWORD, w.DWORD)
_set(_kernel.Process32FirstW, w.BOOL, _ptr, _ptr)
_set(_kernel.Process32NextW, w.BOOL, _ptr, _ptr)
_set(_kernel.DeviceIoControl, w.BOOL, _ptr, w.DWORD, _ptr, w.DWORD, _ptr, w.DWORD, _ptr, _ptr)
_set(_kernel.GetVolumePathNameW, w.BOOL, w.LPCWSTR, _ptr, w.DWORD)
_set(_kernel.GetNumberOfConsoleInputEvents, w.BOOL, _ptr, _ptr)
_set(_kernel.ReadConsoleInputW, w.BOOL, _ptr, _ptr, w.DWORD, _ptr)
_set(_inner.NtQueryInformationProcess, w.LONG, _ptr, ctypes.c_int, _ptr, w.ULONG, _ptr)
_set(_rights.OpenProcessToken, w.BOOL, _ptr, w.DWORD, _ptr)
_set(_rights.GetTokenInformation, w.BOOL, _ptr, ctypes.c_int, _ptr, w.DWORD, _ptr)
_set(_rights.ConvertSidToStringSidW, w.BOOL, _ptr, _ptr)
_set(_rights.ConvertStringSecurityDescriptorToSecurityDescriptorW, w.BOOL, w.LPCWSTR, w.DWORD, _ptr, _ptr)
_set(_rights.ConvertSecurityDescriptorToStringSecurityDescriptorW, w.BOOL, _ptr, w.DWORD, w.DWORD, _ptr, _ptr)
_set(_rights.GetSecurityDescriptorDacl, w.BOOL, _ptr, _ptr, _ptr, _ptr)
_set(_rights.GetNamedSecurityInfoW, w.DWORD, w.LPCWSTR, ctypes.c_int, w.DWORD, _ptr, _ptr, _ptr, _ptr, _ptr)
_set(_rights.SetNamedSecurityInfoW, w.DWORD, w.LPCWSTR, ctypes.c_int, w.DWORD, _ptr, _ptr, _ptr, _ptr)


# ---------- the keyboard

KEYS = {0x21: "pageup", 0x22: "pagedown", 0x23: "end", 0x24: "home", 0x25: "left", 0x26: "up", 0x27: "right", 0x28: "down"}


@functools.cache
def _keyboard():
    return _kernel.CreateFileW("CONIN$", 0xC0000000, 3, None, 3, 0, None)


def keys():
    """What was pressed since the last time: letters, and names for the keys that have none. Does not wait.

    Not getwch: that gives an arrow as two letters, of which the first is also a real one, and one cannot tell them apart.
    """
    count, out = w.DWORD(), []
    if not _kernel.GetNumberOfConsoleInputEvents(_keyboard(), ctypes.byref(count)) or not count.value:
        return out
    events = (_Event * count.value)()
    if not _kernel.ReadConsoleInputW(_keyboard(), events, count, ctypes.byref(count)):
        return out
    for e in events[: count.value]:
        typed = e.code == 0x12 and not e.down and e.char != "\0"  # Alt and a number: the letter comes when Alt goes up
        if e.kind == 1 and (e.down or typed):
            out += [e.char if e.char != "\0" else KEYS.get(e.code, "")] * max(1, e.repeat)
    return [k for k in out if k]


# ---------- is it in use


def held(folder):
    """True if a program has this very folder open as its working folder, so that it cannot be moved.

    Windows opens a working folder without allowing others to delete it, so asking for the right to delete is refused.
    Nothing is deleted, and because we share everything nobody is refused because of us. About 0.05 ms.
    """
    handle = _kernel.CreateFileW(long(folder), 0x00010000, 7, None, 3, 0x02000000, None)
    if handle == _NONE:
        return ctypes.get_last_error() == IN_USE
    _kernel.CloseHandle(handle)
    return False


def _read(program, address, size):
    room = ctypes.create_string_buffer(size)
    return room.raw if address and _kernel.ReadProcessMemory(program, address, room, size, None) else b""


def _folder_of(pid):
    """The working folder of a program, read from its own notes. "" for programs of other users."""
    program = _kernel.OpenProcess(0x1000 | 0x0010, False, pid) if ctypes.sizeof(_ptr) == 8 else None
    if not program:
        return ""
    try:
        small, basic = ctypes.c_void_p(), (ctypes.c_void_p * 6)()
        if _inner.NtQueryInformationProcess(program, 26, ctypes.byref(small), ctypes.sizeof(small), None):
            return ""
        if small.value:  # a 32-bit program
            notes, where, folder, size = small.value, 0x10, 0x24, 4
        else:
            if _inner.NtQueryInformationProcess(program, 0, basic, ctypes.sizeof(basic), None):
                return ""
            notes, where, folder, size = basic[1], 0x20, 0x38, 8
        start = int.from_bytes(_read(program, (notes or 0) + where, size), "little")
        text = _read(program, start + folder, 2 * size) if start else b""  # its length, then its address
        text = _read(program, int.from_bytes(text[size:], "little"), int.from_bytes(text[:2], "little")) if text else b""
        return text.decode("utf-16-le", "replace").rstrip("\0")
    finally:
        _kernel.CloseHandle(program)


def folders():
    """The working folders of all programs we may ask, also of those further down in a worktree. About 50 ms."""
    out, entry = [], _Program()
    entry.size = ctypes.sizeof(entry)
    listing = _kernel.CreateToolhelp32Snapshot(2, 0)
    if listing == _NONE:
        return out
    try:
        more = _kernel.Process32FirstW(listing, ctypes.byref(entry))
        while more:
            if entry.name.lower() != "lsass.exe":  # keeps passwords; security programs rightly watch who reads it
                out.append(_folder_of(entry.pid))
            more = _kernel.Process32NextW(listing, ctypes.byref(entry))
    finally:
        _kernel.CloseHandle(listing)
    return [f for f in out if f]


# ---------- who may read it


@functools.cache
def _me():
    """The number Windows knows this user by."""
    token, size, text = _ptr(), w.DWORD(), w.LPWSTR()
    if not _rights.OpenProcessToken(_kernel.GetCurrentProcess(), 8, ctypes.byref(token)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        room = ctypes.create_string_buffer(256)
        if not _rights.GetTokenInformation(token, 1, room, 256, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        if not _rights.ConvertSidToStringSidW(_ptr.from_buffer(room).value, ctypes.byref(text)):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            return text.value
        finally:
            _kernel.LocalFree(text)
    finally:
        _kernel.CloseHandle(token)


@contextlib.contextmanager
def _rules(text):
    rules = _ptr()
    if not _rights.ConvertStringSecurityDescriptorToSecurityDescriptorW(text, 1, ctypes.byref(rules), None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        yield rules
    finally:
        _kernel.LocalFree(rules)


def _as_text(rules):
    text = w.LPWSTR()
    if not _rights.ConvertSecurityDescriptorToStringSecurityDescriptorW(rules, 1, 4, ctypes.byref(text), None):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return text.value
    finally:
        _kernel.LocalFree(text)


def who_may_read(path):
    rules = _ptr()
    code = _rights.GetNamedSecurityInfoW(long(path), 1, 4, None, None, None, None, ctypes.byref(rules))
    if code:
        raise ctypes.WinError(code)
    try:
        return _as_text(rules)
    finally:
        _kernel.LocalFree(rules)


def only_me(folder):
    """Only this user, the system and administrators may read the folder and all in it, as for a home folder."""
    with _rules("D:P" + "".join(f"(A;OICI;FA;;;{who})" for who in (_me(), "SY", "BA"))) as rules:

        def aces(text):
            return text.partition("(")[0].count("P"), sorted(text.partition("(")[2].split("("))

        if aces(who_may_read(folder)) == aces(_as_text(rules)):
            return
        there, rights, usual = w.BOOL(), _ptr(), w.BOOL()
        _rights.GetSecurityDescriptorDacl(rules, ctypes.byref(there), ctypes.byref(rights), ctypes.byref(usual))
        code = _rights.SetNamedSecurityInfoW(long(folder), 1, 4 | 0x80000000, None, None, rights, None)
        if code:
            raise ctypes.WinError(code)
        if aces(who_may_read(folder)) != aces(_as_text(rules)):  # a disk without rights may say yes and do nothing
            raise OSError("the disk did not take the rights")


# ---------- which disk


def disk_number(path):
    """The number of the real disk a folder is on: C: and D: can be two parts of one. None if Windows does not say."""
    room = ctypes.create_unicode_buffer(1024)
    if not _kernel.GetVolumePathNameW(path, room, 1024) or room.value.startswith("\\\\"):
        return None
    handle = _kernel.CreateFileW("\\\\.\\" + room.value[:2], 0, 3, None, 3, 0, None)
    if handle == _NONE:
        return None
    try:
        said, size = (w.DWORD * 3)(), w.DWORD()
        fine = _kernel.DeviceIoControl(handle, 0x2D1080, None, 0, said, ctypes.sizeof(said), ctypes.byref(size), None)
        return (said[0], said[1]) if fine else None
    finally:
        _kernel.CloseHandle(handle)
