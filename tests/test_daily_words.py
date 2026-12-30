"""What `worktree-trash auto` says, and what happens when the system's timer says no. The timer itself is a made-up one."""

import contextlib
import io
import json
import os
import subprocess
from unittest import mock

from helpers import Case

from worktree_trash import auto, cli
from worktree_trash.base import WINDOWS, Problem


class DailyWords(Case):
    def setUp(self):
        super().setUp()
        self.addCleanup(mock.patch.stopall)
        self.on, self.answer = set(), 0
        self.table = ""
        name = "_schtasks" if WINDOWS else "_crontab"
        mock.patch.object(auto, name, self.schtasks if WINDOWS else self.crontab).start()
        mock.patch.dict(os.environ, {"WORKTREE_TRASH_CHATS": self.b.chats}).start()

    def schtasks(self, action, *args):
        name = args[args.index("/TN") + 1]
        if action == "/Query":
            return subprocess.CompletedProcess(args, name not in self.on, "", "")
        if not self.answer:
            (self.on.add if action == "/Create" else self.on.discard)(name)
        return subprocess.CompletedProcess(args, self.answer, "", "access denied")

    def crontab(self, text=None):
        if text is not None:
            if self.answer:
                raise Problem("crontab refused the line: access denied")
            self.table = text
        return self.table

    def say(self, *words, answer="yes"):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch("builtins.input", return_value=answer):
            code = cli.main(["auto", *words, "--repo", self.repo])
        return code, out.getvalue()

    def test_on_status_off(self):
        self.b.add("a", True)
        self.b.finish()
        prs = ("--prs", self.b.pulls_file)
        self.assertIn("automatic cleaning is off", self.say("status")[1])
        code, said = self.say("on", *prs, answer="no")
        self.assertEqual(code, 3)
        self.assertIn("1 of 1 worktrees can go", said)
        self.assertIn("nothing was changed", said)
        self.assertFalse(auto.is_there(self.repo))
        code, said = self.say("on", *prs, "--at", "05:15")
        self.assertEqual(code, 0)
        self.assertIn("every day at 05:15", said)
        self.assertIn("every day at 05:15", self.say("status")[1])
        self.assertTrue(json.loads(self.say("status", "--json")[1])["on"])
        self.assertTrue(json.loads(self.say("off", "--json")[1])["was_on"])
        self.assertIn("was not on", self.say("off")[1])
        done = json.loads(self.say("on", *prs, "--json", "--yes")[1])
        self.assertEqual((done["at"], done["options"]), ("03:30", list(prs)))
        self.on.clear()
        self.table = ""
        self.assertIn("its timer is GONE", self.say("status")[1])
        self.assertTrue(os.path.isdir(self.b.cases["a"]["path"]))

    def test_the_system_says_no(self):
        self.answer = 1
        with self.assertRaisesRegex(Problem, "access denied"):
            self.say("on", "--no-prs", "--yes")
        self.assertIsNone(auto.settings(self.repo))
        self.answer = 0
        self.say("on", "--no-prs", "--yes")
        self.answer = 1
        with self.assertRaisesRegex(Problem, "access denied"):
            self.say("off")
        self.assertIsNotNone(auto.settings(self.repo))

    def test_a_crash_is_kept(self):
        def job():
            raise ValueError("a bug")

        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(auto.run(self.repo, job), 1)
        self.assertIn("ValueError: a bug", auto.trouble(self.repo))
        said = self.say("status")[1]
        self.assertIn("FAILED", said)
        self.assertIn("WARNING", said)
