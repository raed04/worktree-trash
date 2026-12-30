"""The command line."""

import argparse
import collections
import contextlib
import json
import os
import shutil
import sys
import time

from worktree_trash import __version__, auto, branches, completion, facts, keep, lines, remove, restore, saved
from worktree_trash.base import Problem, alone, main_folder, shown
from worktree_trash.clean import GO, Options, run
from worktree_trash.config import read_config
from worktree_trash.repos import find_repos
from worktree_trash.saved import bring_back, saved_rows
from worktree_trash.terminal import Terminal
from worktree_trash.waiting import Waiting

ABOUT = """Remove git worktrees and branches nobody needs any more, and bring any of them back.

Finished means: the commit is in a merged pull request or in main, and nothing in the folder exists only there.
Without a command you get a menu. Try it on a made-up project first: `worktree-trash demo`."""
CODES = """exit codes: 0 fine, 1 failed, 2 wrong usage, 3 nobody said yes, 4 done, but something stayed because of a problem"""
FAILED, NOT_CONFIRMED, WITH_PROBLEMS = 1, 3, 4
SIZES = 20  # seconds for measuring, so a huge project cannot keep anybody waiting


def parser():
    top = argparse.ArgumentParser(
        prog="worktree-trash", description=ABOUT, epilog=CODES, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    top.add_argument("--version", action="version", version=f"worktree-trash {__version__}")
    top.add_argument("--scan", action="append", dest="menu_scan", metavar="FOLDER", help="the menu for every repo below FOLDER")
    subs = top.add_subparsers(dest="command", metavar="COMMAND")

    def add(name, about, looking=False):
        p = subs.add_parser(name, help=about, description=about[0].upper() + about[1:] + ".", epilog=CODES)
        p.add_argument("--repo", default=".", metavar="FOLDER", help="the repo (default: the one you are in)")
        p.add_argument("--json", action="store_true", help="one JSON object instead of text")
        if looking:
            p.add_argument("--park", type=_days, metavar="DAYS", help="also put away unfinished ones unused for DAYS days")
            p.add_argument("--branches", action="store_true", help="also merged local branches (never those on GitHub)")
            p.add_argument("--most", type=_days, metavar="N", help="at most N worktrees, the longest unused first")
            p.add_argument("--keep-packages", action="store_true", help="do not empty node_modules and such in those that stay")
            p.add_argument("--config", metavar="FILE", help="settings (default: worktree-trash.toml in the repo)")
            pulls = p.add_mutually_exclusive_group()
            pulls.add_argument("--prs", metavar="FILE", help="pull requests from a file instead of asking gh")
            pulls.add_argument("--no-prs", action="store_true", help="only what is in main counts as finished")
        return p

    def many(p):
        p.add_argument("--scan", action="append", metavar="FOLDER", help="every repo below FOLDER")

    def shown(p):
        p.add_argument("--all", action="store_true", help="name all that stay, not only some for each reason")
        about = f"at most SECONDS for measuring sizes (default {SIZES}; 0: no sizes)"
        p.add_argument("--sizes", type=_days, default=SIZES, metavar="SECONDS", help=about)

    p = add("report", "show what can go, what stays and why; changes nothing", looking=True)
    many(p)
    shown(p)
    p = add("clean", "remove finished worktrees; each can be brought back", looking=True)
    many(p)
    shown(p)
    p.add_argument("--dry-run", action="store_true", help="the same as report")
    p.add_argument("--yes", action="store_true", help="do not ask")
    p.add_argument("--wait", action="store_true", help="free the space before returning, not in the background")
    many(add("list", "show what can be brought back"))
    p = add("restore", "bring one back: commit, branch, unfinished work, private files, links and packages")
    p.add_argument("name", help="worktree, branch or path, as shown by worktree-trash list")
    p.add_argument("--no-install", action="store_true", help="do not reinstall packages")
    many(p)
    p = add("forget", "delete for good what is kept for a restore, private files too")
    p.add_argument("name", nargs="?", help="worktree, branch or path, as shown by worktree-trash list")
    p.add_argument("--older-than", type=_days, metavar="DAYS", help="all that was removed more than DAYS days ago")
    p.add_argument("--yes", action="store_true", help="do not ask")
    p = add("backup", "copy unsaved work, private files and unpushed commits to a folder on another disk")
    p.add_argument("folder", nargs="?", metavar="FOLDER", help="where to (default: backup in worktree-trash.toml)")
    p.add_argument("--dry-run", action="store_true", help="only say what would be copied")
    p.add_argument("--restore-to", metavar="EMPTYFOLDER", help="the way back: make a repo from the copy in FOLDER")
    p.add_argument("--config", metavar="FILE", help="settings (default: worktree-trash.toml in the repo)")
    p = add("auto", "clean by itself once a day", looking=True)
    p.add_argument("what", choices=["on", "off", "status"])
    p.add_argument("--at", default="03:30", metavar="HH:MM", help="time of the daily run (default 03:30)")
    p.add_argument("--yes", action="store_true", help="do not ask")
    subs.add_parser("demo", help="try the menu on a made-up project, deleted afterwards", epilog=CODES)
    p = subs.add_parser("completion", help="print the script for tab completion", epilog=CODES)
    p.add_argument("shell", choices=list(completion.SCRIPTS))
    return top


def hidden_parser(command):
    """For worktree-trash's own use: the daily run, and freeing space in the background."""
    p = argparse.ArgumentParser(prog="worktree-trash " + command)
    p.add_argument("--repo", required=True)
    if command == "_auto":
        p.add_argument("--park", type=_days)
        p.add_argument("--most", type=_days)
        p.add_argument("--branches", action="store_true")
        p.add_argument("--keep-packages", action="store_true")
        p.add_argument("--config")
        p.add_argument("--prs")
        p.add_argument("--no-prs", action="store_true")
        p.add_argument("--backup")  # the folder the user agreed to
    return p


def _days(text):
    n = int(text)
    if n < 0:
        raise argparse.ArgumentTypeError("must be 0 or more")
    return n


# ---------- talking


def say(*words):
    """For people: goes to stderr, so --json stays clean."""
    print(*map(shown, words), file=sys.stderr, flush=True)


def ask(question):
    try:
        return input(question + " Type yes: ").strip().lower() == "yes"
    except EOFError:
        print()
        return False


def waiting(what):
    """What goes on, in one line on stderr that is wiped at the end. Only for a person."""
    if not sys.stderr or not sys.stderr.isatty():
        return Waiting(what, None)
    return Line(what)


class Line(Waiting):
    def __init__(self, what):
        super().__init__(what, self._print)
        self.long = 0

    def _print(self, text, _=None):
        text = lines.fit(text, min(max(self.long, lines.cells(text)), shutil.get_terminal_size().columns - 1))
        self.long = lines.cells(text.rstrip())
        print("\r" + text, end="", file=sys.stderr, flush=True)

    def __exit__(self, *args):
        super().__exit__(*args)
        self._print("")
        print("\r", end="", file=sys.stderr, flush=True)


def show_done(result, most, sizes=None):
    """sizes: {path: bytes} from the look before, when there was one."""
    done = collections.Counter(r["action"] for r in [*result.worktrees, *result.branches] if r["done"])
    free = lines.total([{"size": (sizes or {}).get(r["path"])} for r in result.worktrees if r["done"]])
    said = [
        (done["remove"], "worktree removed", "worktrees removed"),
        (done["park"], "unfinished worktree put away", "unfinished worktrees put away"),
        (len(result.emptied), "package folder emptied", "package folders emptied"),
        (done["delete"], "branch deleted", "branches deleted"),
    ]
    said = [f"{n} {one if n == 1 else more}" for n, one, more in said if n] or ["nothing removed"]
    print(f"{result.repo}: {', '.join(said + [free + ' freed'] * bool(free))}")
    if result.later:
        print(f"  {result.later} more can go in the next run (at most {most} each time)")
    others = [r for r in result.problems if r not in result.stayed]
    for r in [*result.stayed, *others]:
        print("  stayed:", shown(r.get("path") or r["branch"]), "-", shown(r["reason"].removeprefix("problem: ")))


def warn_readable(result):
    if result.readable and keep.first_time(result.repo):
        say("WARNING:", result.readable)


def out(data):
    print(json.dumps({"version": 1, **data}, indent=2))


def as_json(result):
    fields = ("repo", "note", "worktrees", "branches", "emptied", "later", "seconds")
    going = [r for r in result.worktrees if r["action"] in GO]
    lines.label(result.worktrees)
    lines.label(result.branches)
    for r in [*result.worktrees, *result.branches]:
        r.setdefault("used", None)
    for r in result.worktrees:
        r.setdefault("size", None)
    known = [r["size"] for r in going if r["size"] is not None]
    more = {"size": sum(known) if known else None, "not_measured": len(going) - len(known)}
    more.update({"would_empty": result.would_empty} if result.would_empty is not None else {})
    return {**{f: getattr(result, f) for f in fields}, **more}


# ---------- commands


def below(folders):
    """Every repo below these folders."""
    with waiting("looking for projects") as w:
        repos = [r for top in folders for r in find_repos(top, seen=lambda n, found: w.tell(f"{found} found in {n} folders"))]
    if not repos:
        raise Problem("no repos found below " + ", ".join(folders))
    return list(dict.fromkeys(repos))


def warn_trouble(repos):
    """What the user must hear about the daily runs, for each of several projects."""
    for repo in repos:
        with contextlib.suppress(Problem, OSError):  # the list says what is wrong with such a project
            if bad := auto.trouble(repo):
                say("WARNING:", f"{repo}: {bad}")


def looked_up(a):
    """The repos to work on, and the options that are the same for all."""
    if a.scan:
        repos = below(a.scan)
        warn_trouble(repos)
    else:
        with waiting("looking"):
            repos = [main_folder(a.repo)]
            bad = auto.trouble(repos[0])
        if bad:
            say("WARNING:", bad)
    return repos, Options(park=a.park, branches=a.branches, most=a.most, keep_packages=a.keep_packages)


def each(repos, a, options, dry):
    """Results and errors of all repos. With several, one that fails does not stop the others."""
    results, errors = [], []
    for n, repo in enumerate(repos, 1):
        try:
            config = read_config(repo, a.config)
            what = (f"{n} of {len(repos)}: " if len(repos) > 1 else "") + os.path.basename(repo)
            with waiting(what) as w:
                w.tell("reading the list of worktrees" if a.no_prs or a.prs else "asking git and GitHub")
                result = run(repo, options, config, dry=dry, progress=w.progress, use_gh=not a.no_prs, pulls_file=a.prs)
            results.append(result)
        except (Problem, OSError) as e:
            if len(repos) == 1:
                raise
            errors.append({"repo": repo, "error": str(e)})
    return results, errors


def add_facts(results, a):
    """Name, last use and size of what was found. Sizes cost disk reading, so only what the lists name is measured:
    first what goes, then, if there is time left, what stays.
    """
    going, stay = [], []
    for result in results:
        chats = read_config(result.repo, a.config).chats
        lines.label(result.worktrees)
        lines.label(result.branches)
        for r in result.worktrees:
            r["used"] = facts.last_used(r["path"], chats)
        if result.branches:
            times = facts.branch_times(result.repo)
            for r in result.branches:
                r["used"] = times.get(r["branch"])
        going += (mine := [r for r in result.worktrees if r["action"] in GO])
        if mine or a.all or len(results) == 1:  # else it is not listed
            stay += lines.named([r for r in result.worktrees if r["action"] not in GO], a.all)
    if (going or stay) and a.sizes:
        with waiting("measuring sizes") as w:
            paths = [r["path"] for r in [*going, *stay]]
            found = facts.measure(paths, time.monotonic() + a.sizes, lambda n, of: w.step("done", n, of, "worktrees"))
        for r in [*going, *stay]:
            r["size"] = found[r["path"]]


def again(a, command, *more):
    """The command to type next, for the same repos and with the same options as this one."""
    words = ["worktree-trash", command, *more]
    words += [x for f in a.scan or [] for x in ("--scan", f)]
    words += ["--repo", a.repo] if a.repo != "." and not a.scan else []
    if command in ("report", "clean"):
        for name in ("park", "most", "config", "prs"):
            value = getattr(a, name)
            words += [f"--{name}", str(value)] if value is not None else []
        words += ["--branches"] * a.branches + ["--no-prs"] * a.no_prs + ["--keep-packages"] * a.keep_packages
    if os.name == "nt":
        import subprocess

        return subprocess.list2cmdline(words)
    import shlex

    return shlex.join(words)


def show_plans(results, errors, a, only_look, seconds):
    """All lists, and at the end what to type next."""
    on, hidden, missing, quiet = lines.paper(), 0, 0, 0
    several = len(results) + len(errors) > 1
    for r in results:
        if not several or a.all or any(x["action"] != "keep" for x in [*r.worktrees, *r.branches]):
            h, m = lines.show_plan(on, r, a.all, bool(a.sizes))
            hidden, missing = hidden + h, missing + m
        else:
            quiet, hidden = quiet + 1, hidden + len(r.worktrees) + len(r.branches)
    show_errors(errors)
    going = [x for r in results for x in r.worktrees if x["action"] in GO]
    print()
    if several:
        free = lines.total(going)
        free = f", freeing {free}" if free else ""
        on.line(f"{len(results) + len(errors)} repos, {len(going)} worktrees can go{free}.", "bold")
        if quiet:
            print(f"In {quiet} of them nothing can go, so they are not listed.")
    if missing:
        print(f"{missing} not measured in {a.sizes} s (?). To give it longer: --sizes {max(60, a.sizes * 10)}")
    if hidden:
        print(f"{hidden} more are not named here. To see all:\n  " + again(a, "report", "--all"))
    lines.show_would_empty("clean", sum(r.would_empty or 0 for r in results))
    if not only_look:
        return
    print(f"checked in {seconds:.0f} s, nothing was changed")
    if going or any(x["action"] != "keep" for r in results for x in r.branches):
        print("Next, to remove them (it asks first, and each can be brought back):\n  " + again(a, "clean"))
    elif a.park is None and any(r.worktrees for r in results):
        print("Next, to see unfinished ones that nobody used for 14 days as well:\n  " + again(a, "report", "--park", "14"))
    else:
        print("Next, to see what was removed before:\n  " + again(a, "list"))


def do_clean(a):
    repos, options = looked_up(a)
    only_look = a.command == "report" or a.dry_run
    options.wait = only_look or a.wait
    sizes, going = {}, set()
    if only_look or not a.yes:
        if a.json and not only_look:
            raise Problem("clean --json needs --yes, or use report --json")
        start = time.time()
        results, errors = each(repos, a, options, dry=True)
        add_facts(results, a)
        if a.json:
            out({"command": "report", "repos": [as_json(r) for r in results], "errors": errors})
        else:
            show_plans(results, errors, a, only_look, time.time() - start)
        if only_look:
            return FAILED if errors else 0
        sizes = {x["path"]: x.get("size") for r in results for x in r.worktrees}
        rows = [x for r in results for x in [*r.worktrees, *r.branches]]
        going = {x["path"] for x in rows if x["action"] != "keep" and "path" in x}
        question = "Remove these? Each can be brought back."
        if all(x["action"] == "keep" for x in rows):
            if not any(r.would_empty for r in results):
                print("\nnothing to remove")
                return FAILED if errors else 0
            question = "No worktree can go. Empty these package folders?"
        print()
        if not ask(question):
            print("nothing was changed")
            return NOT_CONFIRMED
        repos = [r.repo for r in results]
    results, errors = each(repos, a, options, dry=False)
    for r in results:  # also those that were on the screen, but that the second look did not let go
        r.stayed = [x for x in r.worktrees if x in r.stayed or (x["path"] in going and not x["done"])]
        warn_readable(r)
    if a.json:
        out({"command": "clean", "repos": [as_json(r) for r in results], "errors": errors})
    else:
        for r in results:
            show_done(r, options.most, sizes)
        show_errors(errors)
        if any(x["done"] for r in results for x in [*r.worktrees, *r.branches]):
            print("Bring one back: " + again(a, "restore", "NAME"))
            if not options.wait:
                print("The space is being freed in the background.")
    return FAILED if errors else WITH_PROBLEMS if any(r.problems or r.shut for r in results) else 0


def show_errors(errors):
    for e in errors:
        print(f"\n{e['repo']}: not checked: {e['error']}")


def do_list(a, repo):
    rows = saved_rows(repo)
    if a.json:
        out({"command": "list", "repo": repo, "saved": rows})
        return 0
    lines.label(rows)
    lines.show_saved(lines.paper(), rows, auto.when)
    trees = sum(r["kind"] != "branch" for r in rows)
    print(f"{trees} worktrees and {len(rows) - trees} branches can be brought back: worktree-trash restore NAME")
    return 0


def list_all(a):
    """worktree-trash list --scan: what can be brought back in every project."""
    found, errors = [], []
    warn_trouble(repos := below(a.scan))
    for repo in repos:
        try:
            found.append({"repo": repo, "saved": saved_rows(repo)})
        except (Problem, OSError) as e:
            errors.append({"repo": repo, "error": str(e)})
    if a.json:
        out({"command": "list", "repos": found, "errors": errors})
        return FAILED if errors else 0
    on, rows = lines.paper(), [r for f in found for r in f["saved"]]
    for f in found:
        if f["saved"]:
            lines.label(f["saved"])
            on.line(f["repo"], "bold")
            lines.show_saved(on, f["saved"], auto.when)
            print()
    show_errors(errors)
    trees, some = sum(r["kind"] != "branch" for r in rows), sum(bool(f["saved"]) for f in found)
    print(f"{trees} worktrees and {len(rows) - trees} branches in {some} of {len(found)} projects")
    if rows:
        print("Next, to bring one back:\n  " + again(a, "restore", "NAME"))
    return FAILED if errors else 0


def show_back(back):
    print("restored", back.get("path") or "branch " + back["branch"])
    for note in back["notes"]:
        print("note:", shown(note))
    if back["not_installed"]:
        print("not brought back, reinstall when needed:", shown(", ".join(back["not_installed"])))


def do_restore(a, repo):
    back = bring_back(repo, a.name, say, not a.no_install)
    if a.json:
        out({"command": "restore", "repo": repo, **back})
    else:
        show_back(back)
    return 0


def do_forget(a, repo):
    if (a.name is None) == (a.older_than is None):
        raise Problem("give one name, or --older-than DAYS")
    if a.json and not a.yes:
        raise Problem("forget --json needs --yes")
    if a.name:
        records = [saved.find(repo, a.name)[1]]
    else:
        old = time.time() - a.older_than * 86400
        kept = [*restore.waiting(repo), *restore.restored(repo), *branches.gone(repo).values()]
        records = [r for r in kept if r["at"] < old]
    names = [os.path.normpath(r["path"]) if "path" in r else r["gone_branch"] for r in records]
    if records and not a.yes:
        for n in names:
            print("  ", n)
        if not ask(f"Delete what was kept of these {len(records)} for good? They can NOT be brought back."):
            print("nothing was changed")
            return NOT_CONFIRMED
    with alone(repo):
        restore.forget(repo, records)
    if a.json:
        out({"command": "forget", "repo": repo, "forgotten": names})
    else:
        print(f"{len(records)} forgotten for good")
    return 0


def daily_options(a):
    most = auto.MOST if a.most is None else a.most
    return Options(park=a.park, branches=a.branches, most=most, keep_packages=a.keep_packages, daily=True)


def do_auto(a, repo):
    if a.what == "off":
        was = auto.turn_off(repo)
        if a.json:
            out({"command": "auto off", "repo": repo, "was_on": was})
        else:
            print("automatic cleaning is off" if was else "automatic cleaning was not on")
        return 0
    if a.what == "status":
        return auto_status(a, repo)
    if a.json and not a.yes:
        raise Problem("auto on --json needs --yes")
    config = read_config(repo, a.config)
    options = daily_options(a)
    if config.backup:
        from worktree_trash import backup

        backup.from_settings(repo, config, a.config, agreed=config.backup)
        say(f"Before each daily run unsaved work and private files are copied to {config.backup}")
    if not a.yes:
        with waiting(os.path.basename(repo)) as w:
            result = run(repo, options, config, dry=True, progress=w.progress, use_gh=not a.no_prs, pulls_file=a.prs)
        a.sizes, a.all = SIZES, False
        add_facts([result], a)
        lines.show_plan(lines.paper(), result, False, True)
        print()
        lines.show_would_empty("the daily run", result.would_empty)
        if not ask(f"This is what the first automatic run would do. Do it every day at {a.at}?"):
            print("nothing was changed")
            return NOT_CONFIRMED
    args = [x for name, v in (("--park", a.park), ("--most", a.most)) if v is not None for x in (name, str(v))]
    args += [x for name, f in (("--config", a.config), ("--prs", a.prs)) if f for x in (name, os.path.abspath(f))]
    args += ["--branches"] * a.branches + ["--no-prs"] * a.no_prs + ["--keep-packages"] * a.keep_packages
    args += ["--backup", config.backup] if config.backup else []
    auto.turn_on(repo, a.at, args)
    if a.json:
        out({"command": "auto on", "repo": repo, "at": a.at, "options": args})
    else:
        print(f"automatic cleaning is on, every day at {a.at}. See: worktree-trash auto status. Stop: worktree-trash auto off")
    return 0


def auto_status(a, repo):
    on, runs, bad = auto.settings(repo), auto.runs(repo), auto.trouble(repo)
    there = bool(on) and auto.is_there(repo)
    if a.json:
        out({"command": "auto status", "repo": repo, "on": there, "settings": on, "runs": runs[-7:], "warning": bad})
        return 0
    if on and there:
        print(f"automatic cleaning is on, every day at {on['at']}, {' '.join(on['args'])}")
    elif on:
        print("automatic cleaning was on, but its timer is GONE: switch it on again")
    else:
        print("automatic cleaning is off")
    for r in runs[-7:]:
        text = [line for line in r.get("text", "").splitlines() if line.strip()]
        state = "did not finish, or still running" if "code" not in r else "FAILED" if r["code"] else "ok"
        print(auto.when(r["start"]), f" {state:8}", text[-1] if r.get("code") and text else text[0] if text else "")
        missed = [line for line in text if line.lstrip().startswith("NOT COPIED")]
        print("".join(f"                    {line.strip()}\n" for line in missed[:3]), end="")
    if bad:
        print("WARNING:", bad)
    return 0


def auto_job(a, repo):
    def job():
        from worktree_trash import backup

        pulls = None
        config = read_config(repo, a.config)
        copied, spare = backup.daily(repo, config, a.config, a.backup)  # when this fails, nothing is cleaned
        options = daily_options(a)
        options.spare = spare
        if a.park is not None and not a.no_prs:
            from worktree_trash.pulls import read_pulls

            pulls, note = read_pulls(repo, a.prs)
            if not pulls and not note.startswith(("not on GitHub", "no remote")):
                raise Problem("the list of pull requests is empty, so finished work would look unfinished; nothing was changed")
        result = run(repo, options, config, pulls=pulls, use_gh=not a.no_prs, pulls_file=a.prs)
        show_done(result, options.most)
        if copied:
            print(copied)
        if result.readable:  # nobody may read this, so it does not count as said (see warn_readable)
            print("WARNING:", result.readable)
        if result.shut:  # else it would clean nothing from now on, and nobody would hear of it
            print("nothing goes as long as this is so:", result.shut[0])
            return FAILED
        return 0

    return auto.run(repo, job)


# ---------- the menu


def do_menu(terminal=None, scan=None):
    from worktree_trash import browse

    did, where = browse.start(terminal or Terminal(), scan)
    for line in did:
        print(line)
    if did:
        print("Bring one back: worktree-trash restore NAME" + where)
    return 0


def do_demo(terminal=None):
    from worktree_trash import browse, demo

    say("making a small project to play with ...")
    with demo.project():
        browse.start(terminal or Terminal())
        say("deleting the project ...")
    print("That was a made-up project. For a real one: go to its folder and run worktree-trash, or worktree-trash report")
    return 0


# ---------- start


def main(args):
    if args[:1] == ["_complete"]:

        def names():
            return [r["name"] for r in saved_rows(main_folder("."))]

        sys.stdout.reconfigure(newline="\n")  # bash on Windows would take the other end of a line for a letter
        print("\n".join(completion.words(args[1:], names)))
        return 0
    if args[:1] in (["_auto"], ["_drop"]):
        a = hidden_parser(args[0]).parse_args(args[1:])
        repo = main_folder(a.repo)
        return remove.drop(repo) if args[0] == "_drop" else auto_job(a, repo)
    person = sys.stdin and sys.stdin.isatty() and sys.stdout.isatty()
    if not args and person:
        return do_menu()
    top = parser()
    a = top.parse_args(args)
    if a.menu_scan and a.command:
        top.error(f"write --scan after {a.command}")
    if a.menu_scan:
        if not person:
            raise Problem("the menu needs a terminal; for a script use worktree-trash report --scan FOLDER --json")
        return do_menu(scan=a.menu_scan)
    if not a.command:
        top.print_help()
        return 2
    if a.command == "demo":
        if not person:
            raise Problem("the demo is a menu, so it needs a terminal")
        return do_demo()
    if a.command == "completion":
        print(completion.SCRIPTS[a.shell], end="")
        return 0
    if a.command in ("report", "clean"):
        return do_clean(a)
    if a.command == "backup":
        from worktree_trash import backup

        return backup.command(a, out)
    if a.command == "list" and a.scan:
        return list_all(a)
    if a.command == "restore" and a.scan:
        a.repo = saved.which_repo(below(a.scan), a.name, [])
    repo = main_folder(a.repo)
    if a.command != "auto" and (bad := auto.trouble(repo)):
        say("WARNING:", bad)
    return {"list": do_list, "restore": do_restore, "forget": do_forget, "auto": do_auto}[a.command](a, repo)


def start():
    for stream in (sys.stdout, sys.stderr):
        if stream:
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        code = main(sys.argv[1:])
    except (Problem, OSError) as e:
        if "--json" in sys.argv:
            print(json.dumps({"version": 1, "error": str(e)}, indent=2))
        say(f"worktree-trash: {e}")
        code = FAILED
    except KeyboardInterrupt:
        say("\nstopped")
        code = FAILED
    sys.exit(code or 0)
