"""Merge requests of a GitLab project, read with GitLab's own program glab, in the form pull requests have.

Tried on gitlab.com by packaging/try_gitlab.py. docs/commands.md says what to do if it fails.
"""

import concurrent.futures as cf
import json
import os
import re
import subprocess
import urllib.parse

from worktree_trash.base import Problem

PAGE = 100  # the most GitLab gives at once
MOST = 200  # pages, so 20000 merge requests, as for GitHub
STATES = {"merged": "MERGED", "opened": "OPEN", "locked": "OPEN", "closed": "CLOSED"}  # locked: being merged right now
# Servers that are neither GitHub nor GitLab.
ELSEWHERE = ("bitbucket.org", "codeberg.org", "git.sr.ht", "ssh.dev.azure.com", "dev.azure.com")
INSTALL = "GitLab's glab was not found. Install it (https://gitlab.com/gitlab-org/cli) and run: glab auth login"


def address(url):
    """(host, project) of a remote's address, or None for a folder on this computer.

    git@host:group/app.git, ssh://git@host:22/group/app.git and https://name:word@host:8443/group/app.git
    """
    if found := re.match(r"(https?|ssh|git\+ssh|git)://(?:[^/@]*@)?(\[[^\]]+\]|[^/:]+)(:\d+)?/+(.+)", url):
        way, host, port, path = found.groups()
        host += (port or "") if way.startswith("http") else ""  # the port of ssh says nothing about the website
    elif found := re.match(r"(?:[^/@:]+@)?([^/:\\]{2,}):(?!//)(.+)", url):  # two letters or more: C:\ is a disk
        host, path = found.groups()
    else:
        return None
    return host.lower(), path.strip("/").removesuffix(".git")


def _ask(glab, repo, *args):
    env = {**os.environ, "NO_PROMPT": "1", "GLAB_NO_PROMPT": "1", "GLAB_CHECK_UPDATE": "false", "NO_COLOR": "1"}
    return subprocess.run([glab, *args], cwd=repo, env=env, capture_output=True, stdin=subprocess.DEVNULL)


def is_gitlab(host, glab, repo):
    """By its name, or, for a company's own server with another name, because glab has a login for it."""
    if re.search(r"(^|[.-])gitlab([.-]|$)", host.partition(":")[0]):
        return True
    if not glab or host.partition(":")[0] in ("github.com", *ELSEWHERE):
        return False
    done = _ask(glab, repo, "auth", "status", "--hostname", host)
    return not done.returncode and b"logged in to" in (done.stdout + done.stderr).lower()


def _get(glab, repo, host, path):
    done = _ask(glab, repo, "api", "--hostname", host, path)
    if done.returncode:
        said = (done.stderr or done.stdout).decode("utf-8", "replace").strip()
        raise Problem(f"glab could not read the merge requests on {host}: {said[:200]}")
    try:
        return json.loads(done.stdout)
    except ValueError:
        raise Problem(f"glab gave something else than merge requests for {host}") from None


def _as_pull(m):
    """The names gh uses. A squash merge has its own commit; one without any (fast-forward) ended with the head itself."""
    end = m.get("merge_commit_sha") or m.get("squash_commit_sha") or m.get("sha")
    state = STATES.get(m.get("state"), "OPEN")  # a state we do not know is not a proof
    return {
        "number": m.get("iid"),
        "headRefName": m.get("source_branch") or "",
        "headRefOid": m.get("sha") or "",
        "state": state,
        "baseRefName": m.get("target_branch") or "",
        "mergeCommit": {"oid": end} if state == "MERGED" and end else None,
    }


def _of_project(glab, repo, host, project):
    """All merge requests into one project, also those that come from forks. Newest first: a new one meanwhile
    moves others to the next page, where they are read twice, but none is missed."""
    way = f"projects/{project}/merge_requests?state=all&scope=all&order_by=created_at&sort=desc&per_page={PAGE}&page="
    out, page = [], 1
    with cf.ThreadPoolExecutor(5) as pool:
        while page <= MOST:
            pages = range(page, page + (1 if page == 1 else 5))  # most projects fit on the first one
            found = list(pool.map(lambda n: _get(glab, repo, host, way + str(n)), pages))
            if not all(isinstance(f, list) for f in found):
                raise Problem(f"glab gave something else than merge requests for {host}")
            out += [m for f in found for m in f]
            if len(found[-1]) < PAGE:
                break
            page = pages[-1] + 1
    return [_as_pull(m) for m in out if m.get("sha")]


def merge_requests(glab, repo, places):
    """places: [(host, project path)]. For a fork also those of the project it was made from."""
    out, seen = [], set()
    for host, path in places:
        about = _get(glab, repo, host, "projects/" + urllib.parse.quote(path, safe=""))
        parent = about.get("forked_from_project") or {}
        for project in (about.get("id"), parent.get("id")):
            if project is not None and (host, project) not in seen:
                seen.add((host, project))
                out += _of_project(glab, repo, host, project)
    return out
