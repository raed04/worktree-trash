"""Clean by itself once a day: a Windows task, or a line in crontab on Mac and Linux."""

import contextlib
import hashlib
import io
import json
import os
import re
import shlex
import subprocess
import sys
import time
import traceback

from worktree_trash.base import WINDOWS, Problem, common, key, notes, own_command, program, read_lines, write_safely

MOST = 100  # worktrees in one automatic run, so a mistake can never take everything at once

TASK = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
<RegistrationInfo><Description>{about}</Description></RegistrationInfo>
<Triggers><CalendarTrigger><StartBoundary>{day}T{at}:00</StartBoundary><Enabled>true</Enabled>
<ScheduleByDay><DaysInterval>1</DaysInterval></ScheduleByDay></CalendarTrigger></Triggers>
<Principals><Principal id="Author"><LogonType>InteractiveToken</LogonType>
<RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
<Settings><MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
<DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries><StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
<StartWhenAvailable>true</StartWhenAvailable><Enabled>true</Enabled>
<ExecutionTimeLimit>PT2H</ExecutionTimeLimit><Priority>7</Priority></Settings>
<Actions Context="Author"><Exec><Command>{command}</Command><Arguments>{arguments}</Arguments></Exec></Actions>
</Task>"""


def task_name(repo):
    name = re.sub(r"[^A-Za-z0-9._-]", "-", os.path.basename(repo))[:40]
    number = hashlib.sha1(key(repo).encode("utf-8", "surrogateescape"), usedforsecurity=False).hexdigest()[:8]
    return f"worktree-trash {name} {number}"


# ---------- the system's timer


def _schtasks(*args):
    exe = os.path.join(os.environ.get("SYSTEMROOT", r"C:\Windows"), "System32", "schtasks.exe")
    return subprocess.run([exe, *args], capture_output=True, encoding="oem", errors="replace")


def _crontab(text=None):
    """The user's crontab, or write it."""
    exe = program("crontab")
    if not exe:
        raise Problem("crontab was not found; run `worktree-trash clean --yes` from any other timer instead")
    if text is None:
        done = subprocess.run([exe, "-l"], capture_output=True, text=True)
        if done.returncode and "no crontab" not in done.stderr.lower():
            raise Problem("cannot read your crontab: " + done.stderr.strip()[:200])
        return "" if done.returncode else done.stdout
    done = subprocess.run([exe, "-"], input=text, capture_output=True, text=True)
    if done.returncode:
        raise Problem("crontab refused the line: " + done.stderr.strip()[:200])
    return text


def is_there(repo):
    if WINDOWS:
        return _schtasks("/Query", "/TN", task_name(repo)).returncode == 0
    return any(line.endswith("# " + task_name(repo)) for line in _crontab().splitlines())


def _remove_line(repo):
    return [line for line in _crontab().splitlines() if not line.endswith("# " + task_name(repo))]


def turn_on(repo, at, args):
    try:
        t = time.strptime(at, "%H:%M")
    except ValueError:
        raise Problem("--at needs a time like 03:30") from None
    command = [*own_command(window=not WINDOWS), "_auto", "--repo", repo, *args]
    if WINDOWS:
        from xml.sax.saxutils import escape  # takes longer to load than all the rest

        if not os.path.exists(command[0]):
            raise Problem(f"{os.path.basename(command[0])} not found next to {sys.executable}")
        today_is_over = (t.tm_hour, t.tm_min) <= time.localtime()[3:5]
        text = TASK.format(
            about=escape(f"Removes finished git worktrees in {repo}. Switch off: worktree-trash auto off"),
            day=time.strftime("%Y-%m-%d", time.localtime(time.time() + 86400 * today_is_over)),
            at=time.strftime("%H:%M", t),
            command=escape(command[0]),
            arguments=escape(subprocess.list2cmdline(command[1:])),
        )
        file = notes(repo, "task.xml")
        os.makedirs(notes(repo), exist_ok=True)
        with open(file, "w", encoding="utf-16") as f:
            f.write(text)
        done = _schtasks("/Create", "/F", "/TN", task_name(repo), "/XML", file)
        os.unlink(file)
        if done.returncode:
            raise Problem("Windows refused the task: " + done.stderr.strip()[:300])
    else:  # cron has a very short PATH, so git and gh would not be found; % means a new line there
        line = shlex.join(["env", "PATH=" + os.environ.get("PATH", os.defpath), *command]).replace("%", r"\%")
        if "\n" in line:
            raise Problem("cron cannot handle a line break in a path")
        line = f"{t.tm_min} {t.tm_hour} * * * {line} >/dev/null 2>&1 # {task_name(repo)}"
        _crontab("\n".join([*_remove_line(repo), line]) + "\n")
    write_safely(notes(repo, "auto.json"), json.dumps({"at": at, "args": args, "since": time.time()}))


def turn_off(repo):
    """True if it was on."""
    there = is_there(repo)
    if there and WINDOWS:
        done = _schtasks("/Delete", "/F", "/TN", task_name(repo))
        if done.returncode:
            raise Problem("Windows kept the task: " + done.stderr.strip()[:300])
    elif there:
        _crontab("".join(line + "\n" for line in _remove_line(repo)))
    with contextlib.suppress(FileNotFoundError):
        os.unlink(notes(repo, "auto.json"))
    return there


# ---------- what happened


def _note(repo, record):
    os.makedirs(notes(repo), exist_ok=True)
    with open(notes(repo, "auto.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


def runs(repo):
    """One entry per run, newest last; a run that was killed has no code."""
    out = []
    for r in read_lines(notes(repo, "auto.jsonl")):
        if "start" in r:
            out.append(r)
        elif out and "code" in r:
            out[-1].update(r)
    return out


def settings(repo):
    file = notes(repo, "auto.json")
    if not os.path.exists(file):
        return None
    with open(file, encoding="utf-8") as f:
        return json.load(f)


def when(seconds):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(seconds))


def trouble(repo):
    """What the user must hear about, or "". Every command shows it, because nobody watches a job at night."""
    if not os.path.isdir(os.path.join(common(repo), "worktree-trash")):
        return ""
    on, all_runs = settings(repo), runs(repo)
    last = all_runs[-1] if all_runs else None
    if last and "code" not in last and time.time() - last["start"] > 7200:
        return f"the automatic run of {when(last['start'])} did not finish; the next run puts right what it left"
    if last and last.get("code"):
        said = last["text"].strip().splitlines() or ["no message"]
        return f"the automatic run of {when(last['start'])} FAILED: {said[-1]}"
    if on and time.time() - max(on["since"], last["start"] if last else 0) > 3 * 86400:
        return "automatic cleaning is on but has not run for 3 days"
    from worktree_trash.backup import NOT_COPIED

    if on and last and (missing := last.get("text", "").count(NOT_COPIED)):
        what = f"{missing} files are" if missing > 1 else "1 file is"
        look = "To see which: worktree-trash auto status"
        return f"{what} not in the copy of {when(last['start'])}, because nobody can read it. {look}"
    return ""


def run(repo, job):
    """One run without anybody watching: all it says, also a crash, is kept for `worktree-trash auto status`."""
    if sys.stdout is None:  # started without a window: every git would open its own, so work in a hidden child
        nothing, hidden = subprocess.DEVNULL, 0x08000000 if WINDOWS else 0
        command = [*own_command(), *sys.argv[1:]]
        done = subprocess.run(command, creationflags=hidden, stdin=nothing, stdout=nothing, stderr=nothing)
        return done.returncode
    _note(repo, {"start": time.time()})
    out, code = io.StringIO(), 0
    try:
        with contextlib.redirect_stdout(out):
            code = job() or 0
    except (RuntimeError, OSError) as e:
        code = 1
        out.write(f"\n{e}")
    except Exception as e:
        code = 1
        out.write(f"\n{traceback.format_exc()[-1500:]}\n{type(e).__name__}: {e}")
    _note(repo, {"end": time.time(), "code": code, "text": out.getvalue()[-4000:]})
    print(out.getvalue())
    return code
