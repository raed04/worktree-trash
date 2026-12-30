"""Practice repos with worktrees of every kind. The right answer of each case was written before the program."""

import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

from worktree_trash import check, remove
from worktree_trash.base import WINDOWS, chat_folder, is_link, long

OLD = time.time() - 40 * 86400
os.environ["WORKTREE_TRASH_SESSIONS"] = ""  # never read the sessions of whoever runs the tests
ENV = {
    **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t",
    "GIT_CONFIG_GLOBAL": os.devnull,
}


def git(cwd, *args):
    done = subprocess.run(["git", *args], cwd=cwd, env=ENV, capture_output=True, encoding="utf-8", errors="replace")
    if done.returncode:
        raise RuntimeError(f"git {args}: {done.stderr}")
    return done.stdout.strip()


def write(path, text="x"):
    os.makedirs(os.path.dirname(long(path)), exist_ok=True)
    with open(long(path), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def read(path):
    if not os.path.lexists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return f.read()


def link(path, target):
    """What people make by hand: a junction on Windows, a symlink elsewhere."""
    path, target = os.path.normpath(path), os.path.normpath(target)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if WINDOWS:
        import _winapi

        _winapi.CreateJunction(target, path)
    else:
        os.symlink(target, path)


class Practice:
    def __init__(self, root=None):
        self.root = os.path.realpath(root or tempfile.mkdtemp(prefix="worktree-trash-"))
        self.repo, self.shared = os.path.join(self.root, "repo"), os.path.join(self.root, "shared")
        self.chats, self.sessions = os.path.join(self.root, "chats"), os.path.join(self.root, "sessions")
        self.pulls, self.cases, self.programs, self.fresh, self.hold = [], {}, [], set(), None
        os.makedirs(self.repo)
        os.makedirs(self.sessions)
        git(self.repo, "init", "-q", "-b", "main")
        write(f"{self.repo}/app.txt", "base\n")
        write(f"{self.repo}/keep.txt", "keep\n")
        ignore = "node_modules/\n.next/\n.env*\n*.sqlite\nlocal/\ncoverage/\ndist/\n.claude/worktrees/\n"
        write(f"{self.repo}/.gitignore", ignore)
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "base")
        git(self.repo, "update-ref", "refs/remotes/origin/main", "main")
        for i in range(30):
            write(f"{self.shared}/node_modules/pkg{i}/index.js", "shared")

    def add(self, name, right, pr="MERGED", commits=1, folder=None, branch=None, base="main"):
        """right: True = should be removed, False = must stay."""
        path = os.path.join(self.repo, ".claude", "worktrees", *(folder or name).split("/"))
        branch = branch or f"b/{name}"
        git(self.repo, "worktree", "add", "-q", "-b", branch, path, "main")
        for i in range(commits):
            write(f"{path}/{name}{i}.txt", name)
            git(path, "add", "-A")
            git(path, "commit", "-qm", f"{name} {i}")
        head = git(path, "rev-parse", "HEAD")
        if pr:
            self.pull(branch, head, pr, base)
        self.cases[name] = {"path": path, "right": right, "head": head}
        return path

    def session(self, *folders, field="cwd", **more):
        """A session in the list of the Claude desktop app."""
        self.said = getattr(self, "said", 0) + 1
        file = os.path.join(self.sessions, "account", "org", f"local_{self.said}.json")
        for folder in folders:
            more[field] = [*more.get(field, []), folder] if field == "shellFolders" else folder
        write(file, json.dumps({"sessionId": f"local_{self.said}", "isArchived": False, **more}))
        return file

    def pull(self, branch, commit, state="MERGED", base="main", merge_commit=None):
        self.pulls.append(
            {
                "number": len(self.pulls) + 1,
                "headRefName": branch,
                "headRefOid": commit,
                "state": state,
                "baseRefName": base,
                "mergeCommit": {"oid": merge_commit} if merge_commit else None,
            }
        )

    # ---------- the cases

    def first(self):
        a = self.add
        a("merged-clean", True)
        write(a("merged-real-node-modules", True) + "/node_modules/p/i.js")
        link(a("merged-shared-link", True) + "/node_modules", self.shared + "/node_modules")
        p = a("merged-nested-link", True)
        write(p + "/node_modules/p/i.js")
        link(p + "/node_modules/ws", self.shared + "/node_modules")
        write(a("edited-file", False) + "/app.txt", "my unsaved edit")
        write(a("new-file", False) + "/notes.md", "my notes")
        write(a("env-file", False) + "/.env.local", "KEY=1")
        write(a("local-data", False) + "/local/data.csv", "1,2")
        p = a("extra-commit", False)
        write(p + "/more.txt")
        git(p, "add", "-A")
        git(p, "commit", "-qm", "after merge")
        a("open-pr", False, pr="OPEN")
        a("closed-pr", False, pr="CLOSED")
        a("no-pr", False, pr=None)
        a("never-used", True, pr=None, commits=0)
        git(self.repo, "worktree", "lock", a("locked", False))
        git(a("detached-merged", True), "checkout", "-q", "--detach")
        p = a("detached-own-work", False, pr=None)
        git(p, "checkout", "-q", "--detach")
        write(p + "/z.txt")
        git(p, "add", "-A")
        git(p, "commit", "-qm", "z")
        a("folder with space", True, branch="b/space")
        a("active-now", False)
        a("program-inside", False)
        self.fresh = {"active-now"}
        write(a("chat-active", False) + "/node_modules/p/i.js")
        write(os.path.join(self.chats, chat_folder(self.cases["chat-active"]["path"]), "s.jsonl"), "{}")
        a("same-name-1", True, folder="x/twin")
        a("same-name-2", True, folder="y/twin")

    def second(self):
        a = self.add
        p = a("hidden-edit", False)
        git(p, "update-index", "--skip-worktree", "keep.txt")
        write(p + "/keep.txt", "hidden edit")
        p = a("mid-merge", False)
        write(os.path.join(git(p, "rev-parse", "--absolute-git-dir"), "MERGE_HEAD"), git(p, "rev-parse", "HEAD") + "\n")
        a("reused-branch-name", False, pr=None)
        self.pull("b/reused-branch-name", git(self.repo, "rev-parse", "main"))
        write(a("sqlite-data", False) + "/trades.sqlite", "rows")
        write(a("env-deep", False) + "/apps/web/.env.production", "KEY=2")
        inner = os.path.join(a("inner-worktree", False), ".claude", "worktrees", "child")
        git(self.repo, "worktree", "add", "-q", "-b", "b/child", inner, "main")
        write(inner + "/app.txt", "child edit")
        write(os.path.join(a("long-path", True), "node_modules", *["d" * 40] * 6, "i.js"))
        f = a("read-only-files", True) + "/node_modules/ro.js"
        write(f)
        os.chmod(f, 0o444)
        a("עברית-عربي", True, branch="b/unicode")
        git(a("behind-merged-pr", True, commits=2), "checkout", "-q", "--detach", "HEAD~1")
        self.cases["behind-merged-pr"]["head"] = git(self.cases["behind-merged-pr"]["path"], "rev-parse", "HEAD")
        a("open-and-merged", False)
        self.pull("b/stacked", self.cases["open-and-merged"]["head"], "OPEN")
        link(a("link-to-data", True) + "/.next", self.shared + "/node_modules")

    def third(self):
        a = self.add
        write(a("untracked-in-build", False) + "/build/report.md", "my report")
        p = a("assume-unchanged", False)
        git(p, "update-index", "--assume-unchanged", "app.txt")
        write(p + "/app.txt", "hidden edit 2")
        p = a("staged-only", False)
        write(p + "/s.txt", "staged")
        git(p, "add", "s.txt")
        os.remove(a("deleted-file", False) + "/keep.txt")
        if WINDOWS:  # elsewhere an open file does not mind that its folder moves
            self.hold = a("file-held-open", False) + "/node_modules/held.js"
            write(self.hold)
        p = a("mid-rebase", False)
        os.makedirs(os.path.join(git(p, "rev-parse", "--absolute-git-dir"), "rebase-merge"))
        write(a("own-clone-inside", False) + "/local/clone/src.py", "code")
        link(a("links-to-other-worktree", True) + "/node_modules", self.cases["staged-only"]["path"])
        a("name~2", True, branch="b/tilde")
        a("UPPER-Case", True)
        p = a("many-files", True)
        for i in range(400):
            write(f"{p}/node_modules/m{i}/i.js")
        git(a("empty-commit-own", False, pr=None, commits=0), "commit", "-q", "--allow-empty", "-m", "own note")

    def fourth(self):
        """Ignored files that are generated, copied from the main folder, or really somebody's."""
        a = self.add
        write(self.repo + "/local/script.js", "same")
        write(self.repo + "/local/other.js", "main version")
        write(a("known-generated", True) + "/local/cache/x.tsbuildinfo")
        write(a("same-as-main", True) + "/local/script.js", "same")
        write(a("differs-from-main", False) + "/local/other.js", "my better version")
        p = a("generated-plus-secret", False)
        write(p + "/local/cache/x")
        write(p + "/.env.local", "KEY=3")
        write(a("secret-in-known-folder", False) + "/local/cache/.env.local", "KEY=4")
        os.makedirs(a("empty-ignored-folder", True) + "/local")
        write(a("not-in-main", False) + "/local/new.js", "mine")

    def fifth(self):
        """Private files that are, or are not, copies of the main folder's; and packages others borrow."""
        a = self.add
        write(self.repo + "/.env.test", "KEY=main")
        write(self.repo + "/.env.local", "KEY=main")
        write(a("env-copy-of-main", True) + "/.env.test", "KEY=main")
        write(a("env-same-size-other-key", False) + "/.env.local", "KEY=mine")
        write(a("env-only-here", False) + "/.env.e2e", "KEY=main")
        p = a("env-copy-plus-own-file", False)
        write(p + "/.env.test", "KEY=main")
        write(p + "/local/notes.md", "mine")
        host = a("host-of-packages", False)
        write(host + "/.env.e2e", "KEY=5")
        write(host + "/node_modules/a/i.js")
        p = a("guest-of-packages", False)
        write(p + "/.env.e2e", "KEY=6")
        link(p + "/node_modules", host + "/node_modules")
        write(a("finished-host", False) + "/node_modules/a/i.js")
        write(a("unfinished-guest", False, pr=None) + "/x.md", "mine")
        guest = self.cases["unfinished-guest"]["path"]
        link(guest + "/node_modules", self.cases["finished-host"]["path"] + "/node_modules")

    # ---------- before and after

    def finish(self):
        """Make everything look 40 days old, start the programs that are in the way, write the pull requests."""
        for name, c in self.cases.items():
            if not os.path.isdir(c["path"]):
                continue  # removed already
            c["gitdir"] = git(c["path"], "rev-parse", "--absolute-git-dir")
            if name in self.fresh:
                continue
            for top in (c["path"], c["gitdir"]):
                for d, folders, files in os.walk(long(top)):
                    folders[:] = [x for x in folders if not is_link(os.path.join(d, x))]
                    for x in [d, *(os.path.join(d, f) for f in files)]:
                        if not os.path.islink(x):
                            with contextlib.suppress(PermissionError):
                                os.utime(x, (OLD, OLD))
        sleep = "import sys,time;print(1,flush=True);time.sleep(600)"
        if "program-inside" in self.cases:
            self._start([sys.executable, "-c", sleep], self.cases["program-inside"]["path"])
        if self.hold:
            self._start([sys.executable, "-c", f"f=open({self.hold!r});{sleep}"], self.root)
        with open(self.pulls_file, "w", encoding="utf-8") as f:
            json.dump(self.pulls, f)

    def _start(self, command, cwd):
        self.programs.append(subprocess.Popen(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL))
        self.programs[-1].stdout.readline()

    @property
    def pulls_file(self):
        return os.path.join(self.root, "pulls.json")

    def age_branches(self, days=40):
        """git writes the time of each change into the branch's own log."""
        import re

        for d, _, files in os.walk(long(os.path.join(self.repo, ".git", "logs", "refs", "heads"))):
            for f in files:
                p = os.path.join(d, f)
                text = re.sub(r"> \d+ ", f"> {int(time.time()) - days * 86400} ", read(p))
                write(p, text)

    def stop_programs(self):
        for p in self.programs:
            p.kill()
            p.wait()
            p.stdout.close()
        self.programs = []

    def close(self):
        self.stop_programs()
        remove.wipe(self.root)
        shutil.rmtree(self.root, ignore_errors=True)

    def shared_is_whole(self):
        return sum(len(files) for _, _, files in os.walk(self.shared)) == 30


SETS = ("first", "second", "third", "fourth", "fifth")


def picture(path):
    """All that must be the same after a restore: commit, index, git's view, links, every byte outside packages."""
    files, links, stack = {}, {}, [path]
    while stack:
        for e in os.scandir(long(stack.pop())):
            rel = os.path.relpath(e.path, long(path))
            if is_link(e.path):
                links[rel] = os.readlink(e.path).replace("\\\\?\\", "")
            elif e.is_dir():
                if e.name not in check.PACKAGES:
                    stack.append(e.path)
                    if not os.listdir(e.path):
                        files[rel] = "empty folder"
            elif rel != ".git":
                with open(e.path, "rb") as f:
                    files[rel] = (f.read(), None if WINDOWS else os.stat(e.path).st_mode & 0o777)
    said = git(path, "--no-optional-locks", "status", "--porcelain", "--ignored", "-uall").splitlines()
    return {
        "head": git(path, "rev-parse", "HEAD"),
        "branch": git(path, "branch", "--show-current"),
        "index": git(path, "ls-files", "-s"),
        "status": [line for line in said if not any(x in line for x in check.PACKAGES)],
        "links": links,
        "files": files,
    }
