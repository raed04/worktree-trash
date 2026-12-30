"""README.md and docs/ say what the program really does: its commands, options and reasons. And their links lead somewhere."""

import argparse
import ast
import contextlib
import glob
import io
import os
import re
import shlex
import unittest

from worktree_trash import cli

TOP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ["README.md", *(f"docs/{os.path.basename(f)}" for f in sorted(glob.glob(os.path.join(TOP, "docs", "*.md"))))]
STANDS_FOR = {"COMMAND": "report", "SHELL": "bash", "DAYS": "14", "N": "5", "SECONDS": "60", "HH:MM": "03:30"}
OTHERS = {"--no-skip-worktree", "--no-assume-unchanged", "--force"}  # options of git the text names alone
NOT_SHOWN = {"not chosen"}  # the menu says this to itself about rows nobody ticked


def read(name):
    with open(os.path.join(TOP, name), encoding="utf-8") as f:
        return f.read()


def code(text):
    """Every piece of code: each line of a block, and what is between two ` in a sentence or table."""
    blocks = re.findall(r"^```.*?\n(.*?)^```", text, re.M | re.S)
    rest = re.sub(r"^```.*?^```", "", text, flags=re.M | re.S)
    return [*(line for b in blocks for line in b.splitlines()), *re.findall(r"`([^`]+)`", rest)]


def commands(text):
    """The words behind worktree-trash, of each command somebody could type. The tables of commands.md leave it out."""
    names = set().union(*options().values())
    for piece in code(text):
        if piece.split()[:1] and piece.split()[0] in names and re.match(r"\w+ (-|on |[A-Z]+\b)", piece):
            yield shlex.split(piece)
        for found in re.finditer(r"(?:^|\$ |\$\()worktree-trash(?= |$|\))([^|>)#\\]*)", piece):
            line = re.split(r" {2,}", found[1].rstrip())[0]  # in a block the explanation comes after some spaces
            if not re.match(r" \d", line):  # "worktree-trash 0.2.0" is an answer
                yield shlex.split(line)


def options():
    """{option: the commands that have it}"""
    top, out = cli.parser(), {}
    subs = next(a for a in top._actions if isinstance(a, argparse._SubParsersAction))
    for name, p in [("", top), *subs.choices.items()]:
        for a in p._actions:
            for word in a.option_strings:
                out.setdefault(word, set()).add(name)
    return out


# ---------- the reasons, read from the code itself


def beginnings(node, names):
    """What a text can begin with, "" for the parts only a run knows. Both sides of an if."""
    if isinstance(node, ast.Constant):
        return [node.value] if isinstance(node.value, str) else []
    if isinstance(node, ast.JoinedStr):
        return ["".join(v.value if isinstance(v, ast.Constant) else "\0" for v in node.values)]
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return [text + "\0" for text in beginnings(node.left, names)]
    if isinstance(node, ast.IfExp):
        return beginnings(node.body, names) + beginnings(node.orelse, names)
    if isinstance(node, ast.BoolOp):
        return [text for v in node.values for text in beginnings(v, names)]
    if isinstance(node, ast.Name | ast.Attribute):
        return [names[name]] if (name := getattr(node, "id", None) or node.attr) in names else []
    return []


def reasons():
    """Everything a worktree or branch that stays can have as its reason."""
    trees = {n: ast.parse(read(f"src/worktree_trash/{n}.py")) for n in ("check", "clean", "branches", "pulls", "remove")}
    names = {
        a.targets[0].id: a.value.value
        for tree in trees.values()
        for a in tree.body
        if isinstance(a, ast.Assign) and isinstance(a.targets[0], ast.Name) and isinstance(a.value, ast.Constant)
        if isinstance(a.value.value, str)
    }
    out = set()
    for module, tree in trees.items():
        for node in ast.walk(tree):
            if isinstance(node, ast.Tuple) and len(node.elts) == 2 and getattr(node.elts[0], "value", None) == "keep":
                out.update(beginnings(node.elts[1], names))
            elif isinstance(node, ast.Return) and node.value and module in ("check", "branches", "pulls"):
                out.update(t for t in beginnings(node.value, names) if " " in t)
            elif isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call) and module in ("check", "remove"):
                out.update(beginnings(node.exc.args[0], names) if getattr(node.exc.func, "id", "") == "Problem" else ())
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.startswith("problem: "):
                out.add(node.value)
    return {t.rstrip() for t in out if t.strip("\0 ")} - NOT_SHOWN - {"problem:"}


def slug(title):
    """The name GitHub gives a heading."""
    return re.sub(r"[^\w\- ]", "", title.lower().replace("`", "")).strip().replace(" ", "-")


class Docs(unittest.TestCase):
    def test_every_command_can_be_typed(self):
        count, words, names = 0, set(), set().union(*options().values())
        for name in FILES:
            for line in commands(read(name)):
                line = [STANDS_FOR.get(w, w) for w in line]
                if len(line) == 1 and line[0] in names:
                    line.append("--help")  # a sentence about this command, such as "what `worktree-trash restore` brings back"
                    words.add(line[0])
                said = io.StringIO()
                try:
                    with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
                        a = cli.parser().parse_args(line)
                    words.add(a.command)
                except SystemExit as e:
                    self.assertFalse(e.code, f"{name}: worktree-trash {shlex.join(line)}: {said.getvalue()}")
                count += 1
        self.assertGreater(count, 50)
        self.assertEqual(words - {None}, names - {""})  # all are shown

    def test_options_named_alone_exist(self):
        known = set(options()) | OTHERS
        for name in FILES:
            for piece in code(read(name)):
                if piece.startswith("--"):
                    self.assertIn(piece.split()[0], known, name)

    def test_every_option_is_in_the_list_of_commands(self):
        text = " ".join(code(read("docs/commands.md")))
        for option in set(options()) - {"-h"}:
            self.assertRegex(text, rf"(^|[ \[]){re.escape(option)}\b", option)

    def test_every_reason_is_explained(self):
        found, text = reasons(), read("docs/trouble.md")
        some = {"locked", "open PR", "uncommitted: \0", "used in the last \0 days", "has submodules", "protected name"}
        self.assertLessEqual(some, found)  # else this test would look at nothing
        self.assertGreater(len(found), 25)
        cells = [c for c in code(text) if c]
        for reason in found:
            form = re.escape(reason.removeprefix("problem: ")).replace("\0", ".+").replace(r"\ ", " ")
            self.assertTrue(any(re.fullmatch(form, c.removeprefix("problem: ")) for c in cells), f"not in trouble.md: {reason!r}")

    def test_links_lead_somewhere(self):
        titles = {n: {slug(t) for t in re.findall(r"^#+ (.+)$", read(n), re.M)} for n in FILES}
        for name in FILES:
            for to in re.findall(r"\]\(([^)\s]+)\)", re.sub(r"^```.*?^```", "", read(name), flags=re.M | re.S)):
                if re.match(r"[a-z]+:", to):
                    continue
                file, _, title = to.partition("#")
                file = os.path.normpath(os.path.join(os.path.dirname(name), file)).replace("\\", "/") if file else name
                self.assertTrue(os.path.exists(os.path.join(TOP, file)), f"{name}: {to}")
                if title:
                    self.assertIn(title, titles[file], f"{name}: {to}")

    def test_readme_is_short(self):
        self.assertLessEqual(len(read("README.md").splitlines()), 135)

    def test_pictures(self):
        """They have words for people who cannot see them, and nobody's own folders."""
        for name in ("report", "menu"):
            text = read(f"docs/{name}.svg")
            self.assertRegex(read("docs/commands.md"), rf"!\[[^\]]{{20,}}\]\({name}\.svg\)")
            self.assertRegex(text, r'aria-label="[^"]{20,}"')
            self.assertIn("~/code/shop", text)
            self.assertNotRegex(text, r"(?i)[a-z]:\\|/home/|/users/|/tmp/|worktree-trash-picture")
        for name in ("space", "report"):
            self.assertRegex(read("README.md"), rf"!\[[^\]]{{20,}}\]\(docs/{name}\.svg\)")


if __name__ == "__main__":
    unittest.main()
