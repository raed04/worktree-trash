"""The menu at work: look, let the user choose, do it, show what happened."""

import collections
import concurrent.futures as cf
import contextlib
import os
import shutil
import threading
import time

from worktree_trash import auto, clean, facts, keep, menu
from worktree_trash.base import Problem, git, is_link, key, main_folder
from worktree_trash.config import read_config
from worktree_trash.repos import find_repos
from worktree_trash.saved import bring_back, saved_rows
from worktree_trash.waiting import Waiting

# Reasons a click cannot change: such a worktree cannot be put away either.
FIRM = (
    *("locked", "folder missing", "belongs to another", "unfinished git", "has submodules", "another worktree", "a program"),
    *("commits on no branch", "has refs of its own", "git told to ignore"),
)
GO, STAY, BACK = 0, 1, 2
LOOKING = "still looking for worktrees that lend their packages to others"
AT_ONCE = 4  # projects looked at side by side: most of that time is waiting for GitHub


class Sizes(threading.Thread):
    """Measures the folders one after the other in the background, and rests as long as it works to spare the disk."""

    def __init__(self, rows):
        super().__init__(daemon=True)
        self.todo, self.stop = rows, False
        self.hold = threading.Lock()  # Windows cannot move a folder while somebody reads it

    def run(self):
        for row in self.todo:
            size = facts.folder_size(row.path, lambda: self.stop, self.hold)
            if self.stop:
                return
            row.size = size


class Borrowers(threading.Thread):
    """Finds the listed worktrees that must stay because others use their packages.

    That means reading every folder of every worktree, so the list is shown before. Removing checks it all again.
    """

    def __init__(self, rows):
        super().__init__(daemon=True)
        self.going = collections.defaultdict(set)
        for r in rows:
            if r.kind == "worktree":
                self.going[r.repo].add(key(r.path))
        self.enough, self.found = threading.Event(), {}

    def run(self):
        for repo, going in self.going.items():
            start = time.monotonic()
            with contextlib.suppress(Problem, OSError):
                self.found |= clean.lenders(repo, going, self.enough)
            if len(self.going) > 1:  # spare the disk between two projects
                self.enough.wait(time.monotonic() - start)

    def end(self):
        """Windows cannot move a folder while somebody reads it, so wait until it has let go."""
        self.enough.set()
        if self.is_alive():
            self.join()


def bar(title, text, part, width=30):
    """What the screen shows while something goes on."""
    done = int(width * (part or 0))
    lines = [[(title, "bold")], [], [(text, "")]]
    return [*lines, [("[" + "#" * done + "." * (width - done) + "]", "")]] if part is not None else lines


class Browser:
    """One project, or several in one list."""

    def __init__(self, repos, terminal, place=""):
        self.repos, self.terminal, self.place = repos, terminal, place
        self.names = facts.short_names(repos) if len(repos) > 1 else dict.fromkeys(repos, "")
        self.configs, self.kept = {}, {}
        self.no_list = {}  # {repo: what to do about it} where the pull requests cannot be read
        self.sizes, self.borrowers, self.did = None, None, []

    @contextlib.contextmanager
    def waiting(self, what):
        with Waiting(what, lambda text, part: self.terminal.paint(bar(self.title(), text, part))) as w:
            yield w

    # ---------- what the lists hold

    def look(self, message=""):
        found, bad = self.look_at_all()
        go, stay = [], []
        for repo, result in found.items():
            self.sort_all(repo, result, go, stay)
        for rows in (go, stay):
            rows.sort(key=lambda r: (r.kind == "branch", r.name.lower()))
        for repo, why in bad.items():  # on top, so nobody thinks this project has nothing to clean
            why = "problem: " + why
            stay.insert(0, menu.Row(self.names[repo], "repo", repo, why=why, fixed=why, repo=repo, project=self.names[repo]))
        undo, nothing = "Each can be brought back.", "Nothing is finished: there is nothing to remove."
        tabs = [
            menu.Tab("Can go", "remove", "Remove", undo, go, self.only_main() or nothing, needs_tick=True),
            menu.Tab("Stays", "park", "Put away", "All unsaved work is kept. " + undo, stay, "Nothing else is here."),
            menu.Tab("Bring back", "back", "Bring back", "", [], "There is nothing to bring back."),
        ]
        self.menu = menu.Menu(self.title(), tabs, self.only_main() or message or self.said(found, bad))
        self.saved(self.repos)
        self.find_lenders()
        self.measure()

    def look_at_all(self):
        """({repo: result}, {repo: why it could not be checked}). A single project that fails ends the menu."""
        options = clean.Options(branches=True, quick=True, go_on=True)
        self.no_list = {}

        def one(repo, progress=None):
            self.configs[repo] = config = read_config(repo)
            result = clean.run(repo, options, config, dry=True, progress=progress)
            if result.no_list:
                self.no_list[repo] = result.no_list
            return result

        if len(self.repos) == 1:
            with self.waiting("Looking, and asking GitHub") as w:
                # with quick there is only the first quarter of the work
                return {self.repos[0]: one(self.repos[0], lambda n, of: w.step("checked", n, of // 4, "worktrees"))}, {}
        found, bad = {}, {}
        with self.waiting("Looking, and asking GitHub") as w, cf.ThreadPoolExecutor(AT_ONCE) as pool:
            w.step("checked", 0, len(self.repos), "projects")
            jobs = {pool.submit(one, repo): repo for repo in self.repos}
            try:
                for n, job in enumerate(cf.as_completed(jobs), 1):
                    try:
                        found[jobs[job]] = job.result()
                    except (Problem, OSError) as e:
                        bad[jobs[job]] = str(e)
                    w.step("checked", n, len(self.repos), "projects")
            except BaseException:
                pool.shutdown(wait=False, cancel_futures=True)
                raise
        return {r: found[r] for r in self.repos if r in found}, bad

    def only_main(self):
        """One line when pull requests could not be read, short enough for a small screen: what to do is at its end."""
        if not self.no_list:
            return ""
        what = f"In {len(self.no_list)} of {len(self.repos)} projects only main counts. "
        what = what if len(self.repos) > 1 else "Only work in the main branch counts. "
        return what + next(iter(self.no_list.values()))

    def said(self, found, bad):
        """What the user should know first."""
        if bad:
            what = f"{len(bad)} projects" if len(bad) > 1 else "1 project"
            return f"{what} could not be checked; see the top of the list Stays (press 2)"
        troubles = [(r, t) for r in self.repos if (t := auto.trouble(r))]
        if troubles:
            repo, trouble = troubles[0]
            return f"{self.names[repo]}: {trouble}" if self.names[repo] else trouble
        notes = [r.note for r in found.values() if r.note]
        return notes[0] if len(self.repos) == 1 and notes else ""

    def sort_all(self, repo, found, go, stay):
        merged = {r["branch"] for r in found.branches if r["action"] != "keep"}
        names = facts.short_names(r["path"] for r in found.worktrees)
        chats, mine, here = self.configs[repo].chats, [], {"repo": repo, "project": self.names[repo]}
        for r in found.worktrees:
            path = r["path"]
            row = menu.Row(names[path], path=path, branch=r["branch"], used=facts.last_used(path, chats), **here)
            self.sort_in(row, r, mine, stay)
            if repo in self.no_list and row not in mine:
                row.fixed = "cannot be put away: it may have an open pull request, and the list of them could not be read"
        for row in mine:
            row.with_branch = row.branch in merged
        for name in merged - {r.branch for r in mine}:
            mine.append(menu.Row(name, "branch", branch=name, why="merged, no worktree uses it", ticked=True, **here))
        go += mine

    def find_lenders(self):
        self.let_go()
        self.borrowers = Borrowers(self.menu.tabs[GO].rows)
        self.menu.working = LOOKING if self.borrowers.going else ""
        if self.menu.working:
            self.borrowers.start()

    def let_go(self):
        if self.borrowers:
            self.borrowers.end()

    def lenders_found(self):
        """Moves them to the other list, but never under a question the user is reading."""
        if not self.menu.working or self.borrowers.is_alive() or self.menu.mode == "confirm":
            return
        go, stay = self.menu.tabs[GO].rows, self.menu.tabs[STAY].rows
        for row in [r for r in go if r.kind == "worktree" and key(r.path) in self.borrowers.found]:
            go.remove(row)
            row.why = self.borrowers.found[key(row.path)].removeprefix("problem: ")
            row.fixed = "cannot be put away: " + row.why
            row.ticked = row.with_branch = False
            stay.append(row)
        self.menu.working = ""

    def title(self):
        what = self.repos[0] if len(self.repos) == 1 else f"{len(self.repos)} projects in {self.place}"
        return f"worktree-trash   {menu.show_size(shutil.disk_usage(self.repos[0]).free)} free on this disk   {what}"

    @staticmethod
    def sort_in(row, found, go, stay):
        if found["action"] == "remove":
            row.why, row.ticked = "finished and merged", True
            go.append(row)
        else:
            row.why = found["reason"]
            row.fixed = "cannot be put away: " + row.why if row.why.startswith(FIRM) else ""
            stay.append(row)

    def saved(self, repos):
        """Reads again what can be brought back in these projects."""
        for repo in repos:
            try:
                self.kept[repo] = self.saved_in(repo)
            except (Problem, OSError):
                if len(self.repos) == 1:
                    raise
                self.kept[repo] = []  # it is in the list as a problem already
        rows = [r for repo in self.repos for r in self.kept.get(repo, ())]
        self.menu.tabs[BACK].rows = rows if len(self.repos) == 1 else sorted(rows, key=lambda r: -r.used)

    def saved_in(self, repo):
        whys = {"finished": "was finished", "parked": "unfinished, all its work is kept", "branch": "merged branch"}
        saved, here = saved_rows(repo)[::-1], {"repo": repo, "project": self.names[repo]}
        names = facts.short_names(r["path"] for r in saved if "path" in r)
        gone = {(r["branch"], r["commit"]) for r in saved if r["kind"] == "branch"}
        rows, together = [], set()
        for r in saved:
            path = r.get("path", "")
            name, why = names.get(path, r["name"]), whys[r["kind"]]
            row = menu.Row(name, r["kind"], path, r["branch"] or "", why, r["removed_at"], **here)
            rows.append(row)
            if r["kind"] != "branch" and (r["branch"], r["commit"]) in gone - together:
                row.with_branch = True  # git makes the branch again together with the worktree
                together.add((r["branch"], r["commit"]))
        return [r for r in rows if r.kind != "branch" or r.branch not in {b for b, _ in together}]

    def measure(self):
        if self.sizes:
            self.sizes.stop = True
        rows = [r for t in self.menu.tabs[:BACK] for r in t.rows if r.kind == "worktree" and r.size is None]
        self.sizes = Sizes([r for r in rows if os.path.isdir(r.path)])
        self.sizes.start()

    # ---------- doing things

    def take(self, verb, rows):
        """Remove or put away, one project after the other. What cannot be done stays, and says why."""
        mine = collections.defaultdict(list)
        for r in rows:
            mine[r.repo].append(r)
        done, stayed, failed, self.warning = [], [], [], ""
        word = "Removing" if verb == "remove" else "Putting away"
        self.let_go()
        with self.sizes.hold:
            for n, (repo, some) in enumerate(mine.items(), 1):
                what = f"{word} {menu.many(some)}" + (f" in {self.names[repo]}, {n} of {len(mine)}" if len(mine) > 1 else "")
                try:
                    with self.waiting(what) as w:
                        self.take_in(repo, verb, some, w.progress, done, stayed)
                except (Problem, OSError) as e:  # such as another worktree-trash at work in it: the other projects go on
                    why = getattr(e, "words", str(e))  # without the switch, which the menu does not have
                    failed.append(f"{self.names[repo]}: {why}" if self.names[repo] else why)
        self.saved(mine)
        size = menu.show_size(sum(r.size or 0 for r in done)) if any(r.size for r in done) else ""
        said = f"{menu.many(done) or 'nothing'} {'removed' if verb == 'remove' else 'put away'}" + (f", {size}" if size else "")
        self.did += [said] if done else []
        if stayed:
            said += f"; {len(stayed)} stayed: {stayed[0].name}: {stayed[0].why}"
        if failed:
            said += "; not done: " + "; ".join(failed)
        if self.menu.working:
            self.find_lenders()  # it was interrupted
        self.menu.message = said + ("   (3 shows what can be brought back)" if done else "")
        if self.warning:
            self.menu.show(["WARNING", "", self.warning])

    def take_in(self, repo, verb, rows, progress, done, stayed):
        paths = {key(r.path): r for r in rows if r.kind == "worktree"}
        names = {r.branch: r for r in rows if r.kind == "branch" or r.with_branch}
        options = clean.Options(branches=bool(names), wait=False, only=set(paths), only_branches=set(names))
        if verb == "park":
            options.park = self.configs[repo].quiet_days
        options.go_on = repo in self.no_list  # the user was told; the engine still refuses to put anything away then
        found = clean.run(repo, options, self.configs[repo], progress=progress)
        if found.readable and keep.first_time(repo):
            self.warning = found.readable
        go, stay = self.menu.tabs[GO].rows, self.menu.tabs[STAY].rows
        for r in [*found.worktrees, *found.branches]:
            row = paths.get(key(r["path"])) if "path" in r else names.get(r["branch"])
            if not row:
                continue
            if "path" not in r and row.with_branch:
                row.with_branch = r["done"]
                continue
            (done if r["done"] else stayed).append(row)
            (go if row in go else stay).remove(row)
            if not r["done"]:
                row.why, row.ticked, row.with_branch = r["reason"].removeprefix("problem: "), False, False
                stay.append(row)

    def back(self, rows):
        self.let_go()
        said, stay = [], self.menu.tabs[STAY].rows
        for row in rows:
            name = f"{row.name} in {row.project}" if row.project else row.name
            try:
                with self.terminal.away(), self.sizes.hold:
                    print(f"bringing back {name} ...", flush=True)
                    back = bring_back(row.repo, row.name if row.kind == "branch" else row.path, say=print)
            except (Problem, OSError) as e:
                said.append(f"{name}: {e}")
                continue
            self.did.append(f"{name} brought back")
            left = ", ".join(back["not_installed"])
            said += [f"{name} is back" + (f" (install again: {left})" if left else ""), *back["notes"]]
            if row.kind != "branch":
                here = {"why": "just brought back", "used": time.time(), "repo": row.repo, "project": row.project}
                stay.insert(0, menu.Row(row.name, path=row.path, branch=row.branch, **here))
        self.saved({r.repo for r in rows})
        self.find_lenders()
        self.measure()
        self.menu.message = "; ".join(said)

    def details(self, row):
        lines = [row.name, ""]
        for name, value in (("project", row.project), ("folder", row.path), ("branch", row.branch), ("why", row.why)):
            lines += [f"{name:10}{value}"] if value else []
        lines += [f"{'':10}merged, it goes and comes back together with the worktree"] if row.with_branch else []
        if row.kind == "worktree":
            lines.append(f"{'size':10}{menu.show_size(row.size)}")
        if row.used:
            word = "last used" if row.kind == "worktree" else "removed"
            lines.append(f"{word:10}{auto.when(row.used)}  ({menu.show_age(row.used)} ago)")
        if row.kind == "worktree" and os.path.isdir(row.path) and not is_link(row.path):
            last = git(row.path, "log", "-3", "--format=%h  %s", ok=True) or ""
            changed = [x for x in (git(row.path, "status", "--short", ok=True) or "").splitlines() if x]
            lines += ["", "last commits", *("  " + x for x in last.splitlines()), ""]
            lines.append(f"{len(changed)} files are not committed" if changed else "everything is committed")
            lines += ["  " + x for x in changed]
        self.menu.show(lines)

    # ---------- the loop

    def run(self):
        self.look()
        try:
            while True:
                self.lenders_found()
                m, (width, height) = self.menu, self.terminal.size()
                self.terminal.paint(menu.draw(m, width, height))
                m.press(self.terminal.key(), page=max(1, height - 8))
                if not m.todo:
                    continue
                (what, rows), m.todo = m.todo, None
                if what == "quit":
                    return
                if what == "rescan":
                    self.look("looked again")
                elif what == "details":
                    self.details(rows[0])
                elif what == "back":
                    self.back(rows)
                else:
                    self.take(what, rows)
        finally:
            self.sizes.stop = True
            if self.borrowers:
                self.borrowers.enough.set()


def below(folders, terminal):
    """All repos below these folders; says so on the screen when it takes a moment."""
    title = "worktree-trash   " + ", ".join(folders)
    with Waiting("looking for projects", lambda text, part: terminal.paint(bar(title, text, part)), at_once=False) as w:
        repos = [r for top in folders for r in find_repos(top, seen=lambda n, found: w.tell(f"{found} found in {n} folders"))]
    return list(dict.fromkeys(repos))


def pick_repos(terminal):
    """The repo we are in; else one, some or all of those below this folder, as the user chooses."""
    try:
        return [main_folder(".")]
    except Problem:
        repos = below(["."], terminal)
        if not repos:
            raise Problem("there is no git repo here or in the folders below; go to one, or use --scan FOLDER") from None
    if len(repos) == 1:
        return repos
    top = os.getcwd()
    rows = [menu.Row(os.path.relpath(r, top), "repo", r) for r in repos]
    m = menu.Menu(
        f"worktree-trash   which project? {len(repos)} below {top}", [menu.Tab("Projects", "open", "", "", rows, plain=True)]
    )
    m.message = "enter opens this one; a, then enter: all in one list; space picks some"
    while not m.todo or m.todo[0] not in ("open", "quit"):
        m.todo = None
        width, height = terminal.size()
        terminal.paint(menu.draw(m, width, height))
        m.press(terminal.key(), page=max(1, height - 8))
    return [r.path for r in m.todo[1]] if m.todo[0] == "open" else []


def start(terminal, scan=None):
    """What was done, in words, for the screen the user comes back to; and what `worktree-trash restore NAME` needs behind it.

    scan: show all projects below these folders, without asking which.
    """
    with terminal:
        terminal.paint(bar("worktree-trash", "starting ...", None))
        repos = below(scan, terminal) if scan else pick_repos(terminal)
        if scan and not repos:
            raise Problem("no repos found below " + ", ".join(scan))
        if not repos:
            return [], ""
        browser = Browser(repos, terminal, ", ".join(map(os.path.abspath, scan)) if scan else os.getcwd())
        browser.run()
    inside = len(repos) == 1 and not scan and _here(repos[0])
    return browser.did, "" if inside else "".join(f' --scan "{f}"' for f in scan or ["."])


def _here(repo):
    try:
        return key(main_folder(".")) == key(repo)
    except Problem:
        return False
