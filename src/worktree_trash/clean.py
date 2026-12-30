"""One run over one repo: look at everything, decide, and, if asked, do it."""

import concurrent.futures as cf
import dataclasses
import os
import time

from worktree_trash import branches, check, keep, remove
from worktree_trash.base import Problem, add_log, all_worktrees, alone, common, git, key, notes, plain, upward
from worktree_trash.pulls import Finished, NoList, main_branches, read_pulls

GO = ("remove", "park")
LENDS = "another worktree uses its packages"
BLIND = "cannot tell if its packages are used: "  # and behind it the folder nobody can read


@dataclasses.dataclass
class Options:
    park: int | None = None  # also put away unfinished worktrees unused for this many days
    branches: bool = False  # also delete merged local branches
    most: int | None = None  # at most this many worktrees, the longest unused first
    wait: bool = True  # free the space before returning
    only: set | None = None  # only these worktrees (paths) ...
    only_branches: set | None = None  # ... and only these branches, as chosen in the menu
    quick: bool = False  # only with dry: do not look for worktrees that lend their packages (see lenders)
    keep_packages: bool = False  # leave packages and caches in worktrees that stay alone
    daily: bool = False  # nobody watches: stop when it is not certain that there are no pull requests
    spare: frozenset = frozenset()  # these worktrees (paths) stay: the copy before the daily run has not all of them
    go_on: bool = False  # without the list of pull requests, when it cannot be read; never when it parks or is daily


@dataclasses.dataclass
class Result:
    repo: str
    worktrees: list  # {"path", "branch", "commit", "action": remove|park|keep, "reason", "done"}
    branches: list  # {"branch", "commit", "action": delete|keep, "reason", "done"}
    emptied: list  # package folders deleted in worktrees that stay
    later: int = 0  # more could go in the next run
    note: str = ""
    seconds: float = 0.0
    would_empty: int | None = None  # with dry: how many that would be; None when nobody looked
    stayed: list = dataclasses.field(default_factory=list)  # those of worktrees that were to go, but are still there
    shut: list = dataclasses.field(default_factory=list)  # why some folders cannot be read; then nothing goes
    no_list: str = ""  # what to do so that pull requests can be read; only with go_on
    readable: str = ""  # a warning: others may read the saved files

    @property
    def problems(self):
        rows = [*self.worktrees, *self.branches]
        return [r for r in rows if r["reason"].startswith("problem: ")]


def lenders(repo, going, stop=None):
    """{path: why} of these worktrees that must stay, because one that stays links, or may link, to packages in them."""
    top, *trees = all_worktrees(repo)
    plan = {k: ("remove", "") if k in going else ("keep", "") for k in (key(t["worktree"]) for t in trees)}
    walks, shut = check.walk_all(top, trees, stop=stop)
    _protect_hosts(plan, _leads(walks))
    _all_stay(plan, shut)
    return {k: plan[k][1] for k in going if k in plan and plan[k][0] == "keep"}


def _all_stay(plan, shut):
    """A folder we cannot read may hold a link to packages in any other worktree, so then all of them stay."""
    if not shut:
        return
    folder = min(shut.values()).rpartition(": ")[0]
    for k, (action, _) in plan.items():
        if action != "keep":
            plan[k] = "keep", BLIND + folder
    for k in shut.keys() & plan.keys():
        plan[k] = "keep", "problem: " + shut[k]


def _leads(walks):
    """{worktree: where its links lead}"""
    return {k: {key(plain(os.path.realpath(link))) for link in links} for k, (links, _) in walks.items()}


def _next(left, leads):
    """Which of these go first: those that lend nothing to the others. In a ring there is none, so then just one."""
    lend = {up for k in left for target in leads.get(k, ()) for up in upward(target) if up in left and up != k}
    return left - lend or {min(left)}


def _protect_hosts(plan, leads, done=()):
    """Packages another worktree links to must stay, and then that worktree's own links count too."""
    while True:
        used = {target for k, targets in leads.items() if k not in plan or plan[k][0] == "keep" for target in targets}
        hosts = {up for target in used for up in upward(target) if up in plan and up not in done and plan[up][0] != "keep"}
        if not hosts:
            return used
        for k in hosts:
            plan[k] = "keep", LENDS


def _spare(repo, tree, walks, used, above, config, opened):
    """Packages and caches in a worktree that stays, if it is not in use, that nobody links to and git ignores."""
    path, days = tree["worktree"], config.quiet_days
    if not os.path.isdir(path) or "locked" in tree or check.in_use(path):
        return []
    try:
        if opened.has(path):
            return []
        own, shared = check.git_folders(path)
        if not os.path.samefile(shared, common(repo)):
            return []  # another copy of the repo owns it
        if check.used_recently(path, own, days) or check.chat_recent(config.chats, path, days):
            return []
        packs = [p for p in walks[key(path)][1] if key(p) not in above and not used & set(upward(key(p)))]
        packs = [p for p in packs if not check.own_in_package(p)]
    except (OSError, ValueError, Problem):
        return []
    names = {os.path.relpath(p, path).replace("\\", "/"): p for p in packs}
    asked = "\0".join(names).encode("utf-8", "surrogateescape")
    said = git(path, "check-ignore", "-z", "--stdin", data=asked, ok=True) if names else ""  # "fails" when none is ignored
    found = [name for name in (said or "").split("\0") if name]
    listed = []
    for i in range(0, len(found), 50):  # Windows takes no command that is much longer
        listed += git(path, "--literal-pathspecs", "ls-files", "-z", "--", *found[i : i + 50]).split("\0")
    kept = {up for name in listed for up in upward(name)}  # git keeps files of these
    return [names[name] for name in found if name not in kept]


def _empty_packages(repo, trees, walks, used, config, opened):
    """In worktrees that stay but are not in use: delete packages and caches nobody links to."""
    out, above = [], {up for target in used for up in upward(target)}
    for tree in trees:
        for full in _spare(repo, tree, walks, used, above, config, opened):
            parent = os.path.dirname(full)
            was = os.stat(parent)
            try:
                note = remove.aside(repo, full)
            except (RuntimeError, OSError):
                continue
            os.utime(parent, ns=(was.st_atime_ns, was.st_mtime_ns))  # else this makes the worktree look used
            add_log(repo, {"id": note["id"], "cleared": full, "worktree": tree["worktree"], "at": time.time()})
            out.append(full)
    return out


def _count_packages(repo, trees, walks, used, config, opened):
    """How many the same would delete."""
    above = {up for target in used for up in upward(target)}
    with cf.ThreadPoolExecutor(6) as pool:
        return sum(pool.map(lambda tree: len(_spare(repo, tree, walks, used, above, config, opened)), trees))


def run(repo, options, config, pulls=None, dry=False, progress=None, use_gh=True, pulls_file=None):
    """The whole job. dry: only look; nothing on disk changes, not even worktree-trash's own notes."""
    if dry:
        return _run(repo, options, config, pulls, True, progress, use_gh, pulls_file)
    with alone(repo):
        readable = keep.prepare(repo)
        remove.sweep(repo)
        result = _run(repo, options, config, pulls, False, progress, use_gh, pulls_file)
        result.readable = readable
        return result


def _part(progress, part):
    """The checks fill the first quarter of the bar, reading the folders the rest."""
    if not progress:
        return None
    return lambda n, of: progress(*((3 * n + of, 4 * of) if part else (n, 4 * of)))


def _pulls(repo, options, file):
    """(pull requests, note, what to do so that they can be read)"""
    strict = options.daily or options.park is not None  # an open one must never look like work nobody wants any more
    try:
        return *read_pulls(repo, file, strict), ""
    except NoList as e:
        if strict or not options.go_on:
            raise
        return [], "", e.advice


def _run(repo, options, config, pulls, dry, progress, use_gh, pulls_file):
    start, note, no_list = time.time(), "", ""
    top, *trees = all_worktrees(repo)
    if pulls is None:
        pulls, note, no_list = _pulls(repo, options, pulls_file) if use_gh else ([], "without pull requests", "")
    finished = Finished(repo, pulls, main_branches(repo, config.main))
    checker = check.Checker(repo, finished, config, options.park, trees)
    plan = check.look_at_all(checker, trees, _part(progress, 0), options.only)
    for k in options.spare & plan.keys():
        if plan[k][0] in GO:
            plan[k] = "keep", "a file in it could not be copied to the other disk"
    quick = dry and options.quick
    # Deleting packages in worktrees that stay: for that it must know who links to them.
    empties = options.only is None and not quick and not (options.keep_packages or config.keep_packages)
    some_go = any(action in GO for action, _ in plan.values()) and not quick
    walks, shut = check.walk_all(top, trees, _part(progress, 1)) if some_go or empties else ({}, {})
    going = sorted((k for k, v in plan.items() if v[0] in GO), key=os.path.getmtime)
    over = set(going[options.most :]) if options.most is not None else set()
    for k in over:
        plan[k] = "keep", "over the limit, next run"
    leads = _leads(walks)
    used = _protect_hosts(plan, leads)
    listed = {k for k, v in plan.items() if v[0] in GO}
    _all_stay(plan, shut)
    empties = empties and not shut
    done, emptied = {}, []
    if not dry:

        def go(tree):
            k = key(tree["worktree"])
            if plan[k][0] not in GO:
                return
            try:
                remove.take(repo, tree, plan[k][0] == "park", config)
                done[k] = True
            except Exception as e:
                harmless = str(e) == remove.IN_USE
                plan[k] = "keep", str(e) if harmless else f"problem: {e or type(e).__name__}"

        with cf.ThreadPoolExecutor(6) as pool:
            while left := {k for k, v in plan.items() if v[0] in GO and k not in done}:
                now = _next(left, leads)
                list(pool.map(go, [t for t in trees if key(t["worktree"]) in now]))
                used = _protect_hosts(plan, leads, done)  # one that could not go still needs what it borrows
        stay = [t for t in trees if key(t["worktree"]) not in done]
        emptied = _empty_packages(repo, stay, walks, used, config, checker.sessions) if empties else []
    result = Result(repo, [], [], emptied, len(over), note, shut=sorted(shut.values()), no_list=no_list)
    if dry and not quick:
        stay = [t for t in trees if plan[key(t["worktree"])][0] not in GO]
        result.would_empty = _count_packages(repo, stay, walks, used, config, checker.sessions) if empties else 0
    for t in trees:
        k = key(t["worktree"])
        branch = t.get("branch", "").removeprefix("refs/heads/")
        row = {"path": os.path.normpath(t["worktree"]), "branch": branch, "commit": t["HEAD"]}
        result.worktrees.append({**row, "action": plan[k][0], "reason": plan[k][1], "done": k in done})
        if not dry and k in listed and k not in done:
            result.stayed.append(result.worktrees[-1])
    if options.branches:
        leaving = {k for k, v in plan.items() if v[0] in GO} if dry else ()
        result.branches = _branches(repo, finished, config, options, leaving, dry)
    if not dry:
        if options.wait:
            remove.drop(repo)
        elif os.listdir(notes(repo, "moving")) if os.path.isdir(notes(repo, "moving")) else ():
            remove.drop_in_background(repo)
    result.seconds = round(time.time() - start, 1)
    return result


def _branches(repo, finished, config, options, leaving, dry):
    plan = branches.look(repo, finished, config, leaving)
    if options.only_branches is not None:
        plan = {b: (c, why or ("" if b in options.only_branches else "not chosen")) for b, (c, why) in plan.items()}
    said = {} if dry else branches.take(repo, {b: c for b, (c, why) in plan.items() if not why})
    out = []
    for b, (commit, why) in plan.items():
        why = why or said.get(b, "")
        row = {"branch": b, "commit": commit, "action": "keep" if why else "delete"}
        out.append({**row, "reason": why, "done": b in said and not why})
    return out
