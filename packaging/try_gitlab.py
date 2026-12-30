"""Asks the real gitlab.com, through the real glab, about a public project, and compares with what the website itself says.

    python packaging/try_gitlab.py [group/project]

It makes worktrees of three merge requests: one that was squashed (so only GitLab knows it is merged), one that was closed and
one that is open. The first must go, the others must stay.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request

from build import TOP

sys.path[:0] = [os.path.join(TOP, "src"), os.path.join(TOP, "tests")]
from practice import git  # noqa: E402

PROJECT = "gitlab-org/api/client-go"


def ask(project, state):
    way = f"https://gitlab.com/api/v4/projects/{urllib.parse.quote(project, safe='')}/merge_requests"
    with urllib.request.urlopen(f"{way}?state={state}&order_by=created_at&per_page=100", timeout=60) as f:
        return json.load(f)


def old(repo, name, path):
    then = time.time() - 30 * 86400
    own = os.path.join(repo, ".git", "worktrees", name)
    for f in (path, *(os.path.join(own, x) for x in ("HEAD", "index", os.path.join("logs", "HEAD")))):
        os.utime(f, (then, then))


def pick(repo, requests, fits=lambda m: True):
    """The newest one whose commits can still be had and are not in main."""
    for m in filter(fits, requests):
        there = f"refs/merge-requests/{m['iid']}/head"
        if subprocess.run(["git", "fetch", "-q", "origin", there], cwd=repo, capture_output=True).returncode:
            continue
        if git(repo, "rev-parse", "FETCH_HEAD") != m["sha"]:
            continue
        if subprocess.run(["git", "merge-base", "--is-ancestor", m["sha"], "origin/HEAD"], cwd=repo).returncode:
            return m
    return None


def main(project):
    with tempfile.TemporaryDirectory(prefix="worktree-trash-gitlab-") as top:
        repo = os.path.join(top, "repo")
        git(top, "clone", "-q", f"https://gitlab.com/{project}.git", repo)
        squashed = pick(repo, ask(project, "merged"), lambda m: m.get("squash_commit_sha"))
        cases = {"squashed": squashed, "closed": pick(repo, ask(project, "closed")), "open": pick(repo, ask(project, "opened"))}
        cases = {name: m for name, m in cases.items() if m}
        for name, m in cases.items():
            path = os.path.join(top, name)
            git(repo, "worktree", "add", "-q", "--detach", path, m["sha"])
            old(repo, name, path)
        env = {**os.environ, "PYTHONPATH": os.path.join(TOP, "src")}
        said = subprocess.run(
            [sys.executable, "-m", "worktree_trash", "report", "--json"], cwd=repo, env=env, capture_output=True, text=True
        )
        if said.returncode:
            raise SystemExit(said.stdout + said.stderr)
        rows = {os.path.basename(w["path"]): w for w in json.loads(said.stdout)["repos"][0]["worktrees"]}
        for name, m in cases.items():
            print(f"{name:9} {m['web_url']}: {rows[name]['action']} {rows[name]['reason']}")
        assert "squashed" in cases and len(cases) > 1, "the project has no fitting merge requests"
        assert {n: r["action"] for n, r in rows.items()} == {n: "remove" if n == "squashed" else "keep" for n in cases}
        assert "open" not in cases or rows["open"]["reason"] == "open PR"
    print("all fine")


if __name__ == "__main__":
    main(*sys.argv[1:] or [PROJECT])
