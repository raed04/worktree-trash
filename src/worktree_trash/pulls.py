"""Pull requests, and which commits they prove finished."""

import json
import re
import subprocess

from worktree_trash import gitlab
from worktree_trash.base import Problem, git, program, run_git

FIELDS = "number,headRefName,headRefOid,state,baseRefName,mergeCommit"
USUAL = ("main", "master", "trunk", "develop")


class NoList(Problem):
    """There may be pull requests, but nobody can say which. advice: what to do about it, short, for the menu."""

    def __init__(self, words, switch, advice):
        super().__init__(words + switch)
        self.words, self.advice = words, advice


def _ask_gh(gh, repo):
    command = [gh, "pr", "list", "--state", "all", "--limit", "20000", "--json", FIELDS]
    return subprocess.run(command, cwd=repo, capture_output=True, stdin=subprocess.DEVNULL)


def _remotes(repo):
    """{remote: (host, project), or None for a folder on this computer}, with the short names from git's settings made long."""
    out = {}
    for line in (git(repo, "remote", "-v", ok=True) or "").splitlines():
        name, _, rest = line.partition("\t")
        url, fetch, _ = rest.partition(" (fetch)")
        if fetch and url not in ("", name):  # git shows the name when there is no address
            out[name] = gitlab.address(url)
    return out


def _is_github(place):
    """github.com, a company's own server, or a name for it in ~/.ssh/config such as github-work."""
    host = place[0].partition(":")[0] if place else ""
    return bool(re.search(r"(^|[.-])github([.-]|$)", host)) or host.endswith(".ghe.com")


def _gitlab_places(repo, remotes, glab):
    """([(host, project)], also on GitHub) of the remotes; origin and upstream if they are on GitLab, else all that are.

    With remotes on both, the one called origin says which counts.
    """
    on_github = any(map(_is_github, remotes.values()))
    ours = {name: p for name, p in remotes.items() if p and not _is_github(p) and gitlab.is_gitlab(p[0], glab, repo)}
    if on_github and ("origin" not in ours or not glab):
        return [], True
    first = [ours[name] for name in ("origin", "upstream") if name in ours]
    return list(dict.fromkeys(first or ours.values())), on_github


def read_pulls(repo, file=None, strict=True):
    """(pull requests, a note for the user or ""). No GitHub is fine: then only work that is in main counts.

    NoList when there is a GitHub or GitLab that does not answer. strict: also when gh knows no server at all and a
    remote is on one we cannot name, because that one could be a company's own GitHub.
    """
    if file:
        try:
            with open(file, encoding="utf-8") as f:
                return json.load(f), ""
        except (OSError, ValueError) as e:
            raise Problem(f"cannot read the pull requests in {file}: {e}") from None
    alone = "only work that is in the main branch counts as finished"
    remotes, glab, gh, switch = _remotes(repo), program("glab"), program("gh"), " (--no-prs goes on without them)"
    if not remotes:
        return [], f"no remote: {alone}"
    places, on_github = _gitlab_places(repo, remotes, glab)
    if places and not glab:
        return [], f"not on GitHub: {alone}. {gitlab.INSTALL}"
    if places:
        try:
            return gitlab.merge_requests(glab, repo, places), ""
        except Problem as e:
            raise NoList(str(e), switch, f"glab failed, r tries again: {e}") from None
    elsewhere = all(p is None or p[0].partition(":")[0] in gitlab.ELSEWHERE for p in remotes.values())
    if elsewhere or not (gh or on_github):
        return [], f"not on GitHub: {alone}"
    if not gh:
        words = "GitHub's gh was not found. Install it (https://cli.github.com)"
        raise NoList(words, ", or use --no-prs", "Pull requests need gh: cli.github.com")
    done = _ask_gh(gh, repo)
    if not done.returncode:
        return json.loads(done.stdout), ""
    said = done.stderr.decode("utf-8", "replace").strip()
    other_host, no_login = "known GitHub host" in said, done.returncode == 4
    if not on_github and (other_host or (no_login and not strict)):
        return [], f"not on GitHub: {alone}"
    advice = "For pull requests: gh auth login, then r" if other_host or no_login else f"gh failed, r tries again: {said}"
    raise NoList(f"gh could not read the pull requests: {said[:200]}", switch, advice)


def main_branches(repo, names=()):
    """{name: ref} of the branches where finished work ends up."""
    refs = set(git(repo, "for-each-ref", "--format=%(refname)", "refs/remotes", "refs/heads").splitlines())
    found = {}
    remotes = [r for r in ("origin", "upstream") if any(x.startswith(f"refs/remotes/{r}/") for x in refs)]
    for remote in remotes:
        top = f"refs/remotes/{remote}/"
        said = (git(repo, "symbolic-ref", "-q", top + "HEAD", ok=True) or "").strip()
        first = [said.removeprefix(top)] if said in refs else [n for n in USUAL if top + n in refs][:1]
        for name in names or first:
            if top + name in refs:
                found[f"{remote}/{name}"] = top + name
    if not remotes:
        for name in names or [n for n in USUAL if "refs/heads/" + n in refs][:1]:
            if "refs/heads/" + name in refs:
                found[name] = "refs/heads/" + name
    if not found:
        raise Problem('cannot tell which branch is the main one; write main = ["name"] in worktree-trash.toml')
    return found


class Finished:
    """The commits that are proven to be in the main branch, directly or through merged pull requests."""

    def __init__(self, repo, pulls, mains):
        self.names = {r.split("/", 3 if r.startswith("refs/remotes/") else 2)[-1] for r in mains.values()}
        merged = [p for p in pulls if p["state"] == "MERGED"]
        direct = [p for p in merged if p.get("baseRefName") in (None, *self.names)]
        other = [p for p in merged if p.get("baseRefName") not in (None, *self.names)]
        here = self._existing(repo, [p["headRefOid"] for p in merged])
        roots = [*mains.values(), *(p["headRefOid"] for p in direct if p["headRefOid"] in here)]
        self.commits = self._reach(repo, roots)
        while True:  # merged into another branch: finished once that branch is, which can prove the next one
            now = [p for p in other if (p.get("mergeCommit") or {}).get("oid") in self.commits]
            if not now:
                break
            other = [p for p in other if (p.get("mergeCommit") or {}).get("oid") not in self.commits]
            roots += [p["headRefOid"] for p in now if p["headRefOid"] in here]
            self.commits = self._reach(repo, roots)
        self.elsewhere = {p["headRefOid"] for p in other} - self.commits
        self.open_commits = {p["headRefOid"] for p in pulls if p["state"] == "OPEN"}
        self.open_names = {p["headRefName"] for p in pulls if p["state"] == "OPEN"}

    @staticmethod
    def _existing(repo, commits):
        said = git(repo, "cat-file", "--batch-check", data="\n".join(commits).encode())
        return {line.split()[0] for line in said.splitlines() if " commit " in line}

    @staticmethod
    def _reach(repo, roots):
        done = run_git(repo, "rev-list", "--stdin", data="\n".join(roots).encode())
        if done.returncode:
            raise Problem("cannot read the history: " + done.stderr.decode("utf-8", "replace")[:200])
        return set(done.stdout.decode().split())

    def why_not(self, commit):
        """Why a commit is not finished, or ""."""
        if commit in self.commits:
            return ""
        if commit in self.elsewhere:
            return "merged into another branch, not in main yet"
        return "commits not proven merged"
