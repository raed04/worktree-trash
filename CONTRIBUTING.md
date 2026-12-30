# Contributing

No packages are needed, just Python 3.12 or newer and git.

```
python tests/run.py              all tests, side by side; a few minutes
python tests/run.py Races Menu   only the ones with these words in their name
uvx ruff check && uvx ruff format --check
uv run --no-project --with coverage python tests/run.py --coverage     which lines the tests reach; at least 90%
```

Those lines are counted on Linux and without `windows.py`, which only runs on Windows; the tests there do use it.

The tests make small practice repos in your temp folder and delete them afterwards. They never touch your own repos, your
crontab or the Task Scheduler. (`WORKTREE_TRASH_REAL_TIMER=1` also tests the real Windows timer; it needs an installed `worktree-trash`.) The tests of `install.ps1` make
a registry key of their own, `Software\worktree-trash-test-...`, in place of the one with your PATH, and remove it.

## Rules

1. **Never lose work.** When it is not certain that something can go, it stays.
2. A change that decides what may go starts with a case in `tests/practice.py` that says what the right answer is.
3. Every new kind of removal needs a restore test that compares the whole folder.
4. `report` and `--dry-run` write nothing at all.
5. Only the standard library.

## Where things are

| | |
|---|---|
| `check.py` | looks at worktrees and decides. Changes nothing |
| `pulls.py` | which commits are finished |
| `remove.py`, `restore.py` | remove, bring back |
| `branches.py` | the same for branches |
| `clean.py` | one whole run |
| `auto.py` | the daily run |
| `cli.py`, `menu.py`, `completion.py` | what people see |
| `install.ps1`, `install.sh` | the one-line install |
| `packaging/` | the program that needs no Python |

worktree-trash starts itself again to free space and for the daily run. That goes through `own_command` in `base.py`, because the
ready-made program has no Python to call.

## Make the ready-made program

```
uv run --no-project --with pyinstaller python packaging/build.py     for the system you are on, into dist/
python packaging/smoke.py                                            install it into a temp folder and try everything
```

## A new version

1. The version in `pyproject.toml` and `src/worktree_trash/__init__.py`, and the date in `CHANGELOG.md`.
2. Push a tag such as `v0.1.0`. GitHub runs the tests, builds and tries the five programs, and makes the release.
   PyPI is only used when the repo variable `PUBLISH_TO_PYPI` is `true`.
