"""All tests, every class in its own process, side by side.   python tests/run.py [part of a name ...]

--coverage also counts which lines ran, and fails below the share in pyproject.toml. It needs coverage:
uv run --no-project --with coverage python tests/run.py --coverage
"""

import concurrent.futures as cf
import glob
import os
import subprocess
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SOURCE = os.path.join(os.path.dirname(HERE), "src")
LIMIT = int(os.environ.get("WORKTREE_TRASH_TEST_LIMIT") or 900)  # seconds for one group: one that hangs says where, and ends
START = f"import faulthandler as f, sys, unittest; f.dump_traceback_later({LIMIT}, exit=True); unittest.main(None, argv=sys.argv)"
SPLIT = {
    "EveryCase",
    "Commands",
    "Daily",
    "Completion",
    "Text",
    "WindowsPowerShell",
    "PowerShell7",
}  # slow classes: one process per test


def names():
    for suite in unittest.defaultTestLoader.discover(HERE):
        for case in suite:
            tests = list(case) if isinstance(case, unittest.TestSuite) else [case]
            for t in tests:
                kind = type(t)
                yield t.id() if kind.__name__ in SPLIT else f"{kind.__module__}.{kind.__qualname__}"


def go(name):
    start = time.time()
    extra = [os.environ["PYTHONPATH"]] if "COVERAGE_PROCESS_START" in os.environ else []
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([SOURCE, HERE, *extra]), "PYTHONUTF8": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    try:
        done = subprocess.run([sys.executable, "-c", START, name], cwd=HERE, env=env, capture_output=True, timeout=LIMIT + 20)
    except subprocess.TimeoutExpired as e:
        said = ((e.stdout or b"") + (e.stderr or b"")).decode("utf-8", "replace")
        return name, 1, f"{said}\nstopped: not ready after {LIMIT} s", time.time() - start
    said = (done.stdout + done.stderr).decode("utf-8", "replace").strip()
    return name, done.returncode, said, time.time() - start


def count_lines():
    """Every Python started from here on, also a worktree-trash that a test starts, loads cover/sitecustomize.py first and
    writes a file of its own. Returns what puts those together."""
    top = os.path.dirname(HERE)
    config, data = os.path.join(top, "pyproject.toml"), os.path.join(top, ".coverage")
    for old in glob.glob(glob.escape(data) + "*"):
        os.unlink(old)
    env = {**os.environ, "COVERAGE_FILE": data}
    os.environ.update(COVERAGE_PROCESS_START=config, COVERAGE_FILE=data, COVERAGE_CORE="sysmon")
    os.environ["PYTHONPATH"] = os.path.join(HERE, "cover")

    def report():
        for words in (["combine", "--quiet"], ["report"]):
            code = subprocess.run([sys.executable, "-m", "coverage", *words, "--rcfile", config], cwd=top, env=env).returncode
        return code

    return report


def main():
    report = count_lines() if "--coverage" in sys.argv else None
    sys.argv = [a for a in sys.argv if a != "--coverage"]
    sys.stdout.reconfigure(encoding="utf-8")
    sys.path[:0] = [SOURCE, HERE]
    sys.dont_write_bytecode = True
    wanted = [n for n in dict.fromkeys(names()) if not sys.argv[1:] or any(w in n for w in sys.argv[1:])]
    failed = count = 0
    with cf.ThreadPoolExecutor(max(2, (os.cpu_count() or 4) - 2)) as pool:
        for name, code, said, secs in pool.map(go, wanted):
            last = said.splitlines()[-1] if said else ""
            count += int(next((line.split()[1] for line in said.splitlines() if line.startswith("Ran ")), 0))
            print(f"{'ok    ' if not code else 'FAILED'} {name}  {secs:.0f} s  {last if 'skipped' in last else ''}", flush=True)
            if code:
                failed += 1
                print(said[-6000:])
    print(f"\n{count} tests in {len(wanted)} groups, {failed} groups failed", flush=True)
    too_low = report() if report else 0
    return bool(failed or too_low) or not count


if __name__ == "__main__":
    sys.exit(main())
