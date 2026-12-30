"""Delete merged local branches nobody uses, and bring them back. Never touches GitHub."""

import collections
import contextlib
import fnmatch
import os
import re
import time

from worktree_trash.base import Problem, add_log, all_worktrees, common, git, key, long, new_id, read_log, run_git

PROTECTED = ("main", "master", "trunk", "develop", "dev", "staging", "production", "release/*", "hotfix/*")


def settings(repo):
    """{branch: [(setting, value)]} from the repo's own git config."""
    out = collections.defaultdict(list)
    said = git(repo, "config", "--local", "-z", "--get-regexp", r"^branch\.", ok=True) or ""
    for entry in said.split("\0"):
        name, _, value = entry.partition("\n")
        branch, _, what = name[7:].rpartition(".")
        if branch:
            out[branch].append((what, value))
    return out


def last_change(top, branch, commit_date):
    """When the branch last changed, from its own log; without a log the date of its last commit."""
    file = long(os.path.join(top, "logs", "refs", "heads", branch))
    with contextlib.suppress(OSError, IndexError, TypeError), open(file, "rb") as f:
        return int(re.search(rb"> (\d+) [+-]\d+(\t|$)", f.read().splitlines()[-1])[1])
    return int(commit_date or time.time())


def _in_use(repo, top, leaving):
    """Branches a worktree is on, also the ones a rebase or bisect will come back to."""
    used = {w.get("branch", "") for w in all_worktrees(repo) if key(w["worktree"]) not in leaving}
    trees = os.path.join(top, "worktrees")
    folders = [top, *(e.path for e in (os.scandir(trees) if os.path.isdir(trees) else ()))]
    for folder in folders:
        for file in ("rebase-merge/head-name", "rebase-apply/head-name", "BISECT_START"):
            with contextlib.suppress(OSError), open(os.path.join(folder, file), encoding="utf-8") as f:
                name = f.read().strip()
                used.add(name if name.startswith("refs/") else "refs/heads/" + name)
    return used


def look(repo, finished, config, leaving=()):
    """{branch: (commit, why it stays or "")}. leaving: worktrees that go in this run, for a report."""
    top, own = common(repo), settings(repo)
    form = "--format=%(refname)%09%(objectname)%09%(committerdate:unix)%09%(symref)"
    rows = [line.split("\t") for line in git(repo, "for-each-ref", form, "refs/heads").splitlines()]
    have, used = {r[0] for r in rows}, _in_use(repo, top, leaving)
    base = {r[3].removeprefix("refs/heads/") for r in rows if r[3]}
    for name, values in own.items():
        values = dict(values)
        if values.get("remote") == "." and "refs/heads/" + name in have:
            base.add(values.get("merge", "").removeprefix("refs/heads/"))
    keep = (*PROTECTED, *finished.names, *config.keep_branches)

    def why(ref, commit, date, points_at):
        name = ref.removeprefix("refs/heads/")
        if any(fnmatch.fnmatchcase(name, k) for k in keep):
            return "protected name"
        if ref in used:
            return "in use by a worktree"
        if name in finished.open_names:
            return "open PR"
        if no := finished.why_not(commit):
            return no
        if name in base or points_at:
            return "another branch is built on it"
        if time.time() - last_change(top, name, date) < config.quiet_days * 86400:
            return f"used in the last {config.quiet_days} days"
        return ""

    return {r[0].removeprefix("refs/heads/"): (r[1], why(*r)) for r in rows}


def delete(repo, names):
    """{branch: the commit it really had}. git itself refuses one that a worktree uses."""
    out = {}
    for i in range(0, len(names), 100):
        done = run_git(repo, "-c", "core.abbrev=no", "branch", "-D", "--", *names[i : i + 100])
        said = done.stdout.decode("utf-8", "surrogateescape")
        out.update(re.findall(r"(?m)^Deleted branch (.+) \(was ([0-9a-f]{40,64})\)\.$", said))
    return out


def set_all(repo, branch, values):
    for what, value in values:
        git(repo, "config", "--local", "--add", "--", f"branch.{branch}.{what}", value)


def take(repo, commits):
    """Keep the commits, write it down, and only then delete. {branch: "" or why it stayed}"""
    own, now = settings(repo), time.time()
    records = [{"id": new_id(), "gone_branch": b, "tip": c, "config": own.get(b, []), "at": now} for b, c in commits.items()]
    if not records:
        return {}
    lines = "".join(f"create refs/worktree-trash/{r['id']} {r['tip']}\n" for r in records)
    git(repo, "update-ref", "--stdin", data=lines.encode())
    add_log(repo, *records)
    was, out = delete(repo, list(commits)), {}
    for branch, commit in commits.items():
        if branch in was and was[branch] != commit:  # it moved in between: put it back where it was
            git(repo, "branch", "--no-track", branch, was[branch])
            set_all(repo, branch, own.get(branch, []))
        fine = was.get(branch) == commit
        out[branch] = "" if fine else "problem: changed just now" if branch in was else "problem: git refused"
    return out


def gone(repo):
    """{branch: the newest note about it}, only what is really gone and not forgotten."""
    log = read_log(repo)
    done = {r.get("restored") or r.get("forgotten") for r in log}
    have = set(git(repo, "for-each-ref", "--format=%(refname)", "refs/heads").splitlines())
    return {
        r["gone_branch"]: r
        for r in log
        if "gone_branch" in r and r["id"] not in done and "refs/heads/" + r["gone_branch"] not in have
    }


def give_settings_back(repo, branch):
    found = [r for r in read_log(repo) if r.get("gone_branch") == branch]
    if found:
        set_all(repo, branch, found[-1]["config"])
        add_log(repo, {"restored": found[-1]["id"]})


def restore(repo, branch):
    record = gone(repo).get(branch)
    if not record:
        raise Problem("no deleted branch " + branch)
    git(repo, "branch", "--no-track", branch, record["tip"])
    give_settings_back(repo, branch)
