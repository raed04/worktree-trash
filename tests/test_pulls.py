"""Which branch is the main one, and which pull requests prove that work is finished."""

import json
import os
import re
import subprocess
import unittest
import urllib.parse
from unittest import mock

import practice
from helpers import Case
from practice import git

from worktree_trash import clean, gitlab, pulls
from worktree_trash.base import Problem


class MainBranch(Case):
    def rename_main(self, name, head=None):
        git(self.repo, "update-ref", "-d", "refs/remotes/origin/main")
        git(self.repo, "update-ref", f"refs/remotes/origin/{name}", "main")
        if head:
            git(self.repo, "symbolic-ref", "refs/remotes/origin/HEAD", f"refs/remotes/origin/{head}")

    def test_master(self):
        self.rename_main("master")
        self.b.add("a", True, base="master")
        self.assertEqual([r["action"] for r in self.clean().worktrees], ["remove"])

    def test_any_name_the_remote_says(self):
        self.rename_main("prod/live", head="prod/live")
        a, b = self.b.add("a", True, base="prod/live"), self.b.add("b", False, base="live")
        self.clean()
        self.assertEqual((os.path.exists(a), os.path.exists(b)), (False, True))

    def test_no_remote(self):
        git(self.repo, "update-ref", "-d", "refs/remotes/origin/main")
        a, b = self.b.add("a", True, pr=None), self.b.add("b", False, pr=None)
        git(self.repo, "merge", "-q", "b/a")
        self.clean()
        self.assertEqual((os.path.exists(a), os.path.exists(b)), (False, True))

    def test_unknown_main_removes_nothing(self):
        self.rename_main("something")
        p = self.b.add("a", True)
        with self.assertRaisesRegex(Problem, "main one"):
            self.clean()
        self.assertTrue(os.path.exists(p))
        self.config.main = ["something"]
        self.b.pulls[0]["baseRefName"] = "something"
        self.clean()
        self.assertFalse(os.path.exists(p))


class MergedElsewhere(Case):
    def test_stays_until_that_work_is_in_main(self):
        """a was squashed into b; only when b is merged into main is a finished too."""
        a = self.b.add("a", False, base="b/b")
        tip = self.commit(git(self.repo, "rev-parse", "main"), "squash of a")
        self.b.pulls[-1]["mergeCommit"] = {"oid": tip}
        self.clean()
        self.assertEqual(self.reason(a), "merged into another branch, not in main yet")
        self.b.pull("b/b", self.commit(tip, "more of b"))
        self.clean()
        self.assertFalse(os.path.exists(a))

    def test_three_deep(self):
        a, b = self.b.add("a", True, base="two"), self.b.add("b", True, base="three")
        one = self.commit(git(self.repo, "rev-parse", "main"), "squash of a")
        self.b.pulls[0]["mergeCommit"] = {"oid": one}
        two = self.commit(self.head(b), "squash of two")
        self.b.pull("two", self.commit(one, "end of two"), base="three", merge_commit=two)
        self.b.pulls[1]["mergeCommit"] = {"oid": two}
        self.b.pull("three", self.commit(two, "end of three"))
        self.clean()
        self.assertEqual((os.path.exists(a), os.path.exists(b)), (False, False))

    def test_merge_commit_we_never_fetched(self):
        a = self.b.add("a", False, base="b/b", pr="MERGED")
        self.b.pulls[-1]["mergeCommit"] = {"oid": "1" * 40}
        self.clean()
        self.assertTrue(os.path.exists(a))


class ReadPulls(Case):
    def read(self, code=0, out="[]", err="", gh="gh"):
        done = subprocess.CompletedProcess([], code, out.encode(), err.encode())
        with (
            mock.patch.object(pulls, "program", lambda name: gh if name == "gh" else None),
            mock.patch.object(pulls, "_ask_gh", return_value=done),
        ):
            return pulls.read_pulls(self.repo)

    def remote(self, url):
        git(self.repo, "config", "remote.origin.url", url)

    def test_no_remote(self):
        self.assertIn("no remote", self.read()[1])

    def test_github(self):
        self.remote("https://github.com/o/r.git")
        self.assertEqual(self.read(out=json.dumps([{"number": 1}])), ([{"number": 1}], ""))
        for bad in ({"code": 1, "err": "HTTP 401"}, {"gh": None}):
            with self.assertRaisesRegex(Problem, "--no-prs"):
                self.read(**bad)

    def test_elsewhere(self):
        self.remote("https://gitlab.com/o/r.git")
        self.assertIn("not on GitHub", self.read(gh=None)[1])
        said = "none of the git remotes configured for this repository point to a known GitHub host"
        self.assertIn("not on GitHub", self.read(code=1, err=said)[1])

    def test_bad_file(self):
        practice.write(self.b.root + "/bad.json", "{")
        with self.assertRaises(Problem):
            pulls.read_pulls(self.repo, self.b.root + "/bad.json")


class FakeGlab:
    """Answers like glab: one page of 100 at a time, errors on standard error, only for hosts it has a login for."""

    def __init__(self, projects, logins=("gitlab.com",)):
        self.projects, self.logins, self.asked = projects, logins, []

    def __call__(self, glab, repo, *args):
        self.asked.append(args)
        code, out, err = self.answer(*args)
        return subprocess.CompletedProcess(args, code, out.encode(), err.encode())

    def answer(self, what, *args):
        host = args[args.index("--hostname") + 1]
        if what == "auth":
            if host in self.logins:
                return 0, "", f"{host}\n  \u2713 Logged in to {host} as me (keyring)\n"
            return 1, "", f"x {host} has not been authenticated with glab."
        if host not in self.logins:
            return 1, "", "glab: 401 Unauthorized (HTTP 401)"
        way, _, query = args[-1].partition("?")
        name = urllib.parse.unquote(way.split("/")[1])
        found = next((p for p in self.projects if name in (p["path"], str(p["id"]))), None)
        if not found:
            return 1, "", "glab: 404 Project Not Found (HTTP 404)"
        if not query:
            about = {"id": found["id"], "path_with_namespace": found["path"]}
            parent = {"forked_from_project": {"id": found["parent"]}} if "parent" in found else {}
            return 0, json.dumps({**about, **parent}), ""
        q = dict(urllib.parse.parse_qsl(query))
        size, page = int(q["per_page"]), int(q["page"])
        return 0, json.dumps(found["requests"][(page - 1) * size : page * size]), ""


def request(n, sha, state="merged", target="main", branch=None, **more):
    empty = {"merge_commit_sha": None, "squash_commit_sha": None}
    names = {"source_branch": branch or f"b{n}", "target_branch": target}
    return {"iid": n, "sha": sha, "state": state, **names, **empty, **more}


class GitLab(Case):
    def read(self, fake, glab="glab"):
        with (
            mock.patch.object(pulls, "program", lambda name: glab if name == "glab" else None),
            mock.patch.object(gitlab, "_ask", fake),
        ):
            return pulls.read_pulls(self.repo)

    def remote(self, url, name="origin"):
        git(self.repo, "config", f"remote.{name}.url", url)

    def test_addresses(self):
        for url, want in {
            "git@gitlab.com:g/sub/app.git": ("gitlab.com", "g/sub/app"),
            "https://gitlab.com/g/app": ("gitlab.com", "g/app"),
            "https://me:word@git.firm.de:8443/g/app.git/": ("git.firm.de:8443", "g/app"),
            "ssh://git@git.firm.de:2222/g/app.git": ("git.firm.de", "g/app"),
            "git.firm.de:g/app.git": ("git.firm.de", "g/app"),
            "C:/repos/app": None,
            "C:\\repos\\app": None,
            "/srv/app.git": None,
            "../app": None,
            "file:///srv/app.git": None,
        }.items():
            self.assertEqual(gitlab.address(url), want, url)

    def test_all_pages(self):
        for count in (0, 1, 100, 101, 600, 777):
            fake = FakeGlab([{"id": 7, "path": "g/app", "requests": [request(n, f"{n:040x}") for n in range(count)]}])
            self.remote("git@gitlab.com:g/app.git")
            found, note = self.read(fake)
            self.assertEqual((sorted(p["number"] for p in found), note), (list(range(count)), ""))

    def test_fields(self):
        a, b, c = "a" * 40, "b" * 40, "c" * 40
        rows = [
            request(1, a, merge_commit_sha=b, squash_commit_sha=c),
            request(2, a, squash_commit_sha=c, target="next"),
            request(3, a),
            request(4, a, "opened"),
            request(5, a, "locked"),
            request(6, a, "closed"),
            request(7, a, "something new"),
            request(8, None),
        ]
        self.remote("https://gitlab.com/g/app.git")
        found, _ = self.read(FakeGlab([{"id": 7, "path": "g/app", "requests": rows}]))
        self.assertEqual([(p["mergeCommit"] or {}).get("oid") for p in found], [b, c, a, None, None, None, None])
        states = ["MERGED", "MERGED", "MERGED", "OPEN", "OPEN", "CLOSED", "OPEN"]
        self.assertEqual([p["state"] for p in found], states)
        self.assertEqual((found[1]["baseRefName"], found[1]["headRefName"], found[1]["headRefOid"]), ("next", "b2", a))

    def test_fork_reads_both(self):
        projects = [
            {"id": 1, "path": "big/app", "requests": [request(1, "1" * 40)]},
            {"id": 2, "path": "me/app", "parent": 1, "requests": [request(1, "2" * 40)]},
        ]
        self.remote("git@gitlab.com:me/app.git")
        self.remote("git@gitlab.com:big/app.git", "upstream")
        found, _ = self.read(FakeGlab(projects))
        self.assertEqual(sorted(p["headRefOid"][0] for p in found), ["1", "2"])

    def test_own_server(self):
        fake = FakeGlab([{"id": 1, "path": "g/app", "requests": [request(1, "1" * 40)]}], logins=("code.firm.de",))
        self.remote("git@code.firm.de:g/app.git")
        self.assertEqual(len(self.read(fake)[0]), 1)
        self.remote("git@other.firm.de:g/app.git")  # glab has no login there, so it is something else
        self.assertRegex(self.read(fake)[1], "^not on GitHub")

    def test_glab_is_missing(self):
        self.remote("git@gitlab.firm.de:g/app.git")
        found, note = self.read(None, glab=None)
        self.assertEqual(found, [])
        self.assertRegex(note, "^not on GitHub.*Install it.*gitlab.com/gitlab-org/cli.*glab auth login")

    def test_errors_stop(self):
        """An unreadable list must not look like an empty one."""
        self.remote("git@gitlab.firm.de:g/app.git")
        with self.assertRaisesRegex(Problem, "401.*--no-prs"):
            self.read(FakeGlab([]))
        self.remote("git@gitlab.com:g/app.git")
        with self.assertRaisesRegex(Problem, "404.*--no-prs"):
            self.read(FakeGlab([]))
        with self.assertRaisesRegex(Problem, "something else.*--no-prs"):
            self.read(lambda *a: subprocess.CompletedProcess(a, 0, b"<html>", b""))

    def test_github_and_gitlab(self):
        gh = mock.patch.object(pulls, "_ask_gh", return_value=subprocess.CompletedProcess([], 0, b"[1]", b""))
        both = mock.patch.object(pulls, "program", lambda name: name)
        fake = FakeGlab([{"id": 1, "path": "g/me.github.io", "requests": [request(1, "1" * 40)]}])
        with gh, both, mock.patch.object(gitlab, "_ask", fake):
            self.remote("git@github.com:g/app.git")
            self.remote("git@gitlab.com:g/me.github.io.git", "mirror")
            self.assertEqual(pulls.read_pulls(self.repo), ([1], ""))
            self.assertFalse(any(a[0] == "api" for a in fake.asked))
            self.remote("git@gitlab.com:g/me.github.io.git")
            self.remote("git@github.com:g/app.git", "mirror")
            self.assertEqual(pulls.read_pulls(self.repo)[0][0]["number"], 1)

    def test_finished_work_goes(self):
        """The whole way: squashed, merged into another branch, still open, and one from a fork."""
        squashed, stacked = self.b.add("squashed", True), self.b.add("stacked", False)
        opened, fork = self.b.add("opened", False), self.b.add("fork", True)
        base = git(self.repo, "rev-parse", "main")
        rows = [
            request(1, self.head(squashed), squash_commit_sha=self.commit(base, "squash 1")),
            request(2, self.head(stacked), target="next", merge_commit_sha=self.commit(base, "merge 2")),
            request(3, self.head(opened), "opened"),
            request(4, self.head(fork), branch="main", source_project_id=99),
        ]
        self.remote("git@gitlab.com:g/app.git")
        self.b.finish()
        found, _ = self.read(FakeGlab([{"id": 1, "path": "g/app", "requests": rows}]))
        result = clean.run(self.repo, clean.Options(), self.config, pulls=found)
        why = {re.split(r"[\\/]", r["path"])[-1]: r["reason"] for r in result.worktrees}
        self.assertEqual(why.pop("opened"), "open PR")
        self.assertEqual(why, {"squashed": "", "stacked": "merged into another branch, not in main yet", "fork": ""})


if __name__ == "__main__":
    unittest.main()
