"""danbyte-admin's console reads the journal through sudo. A password typed in
the terminal counts only in that session, so it can't always follow."""
from __future__ import annotations

import json
from unittest import mock

from django.test import SimpleTestCase

from .tests_admin_upgrade import ADMIN, _run


def _line(n: int) -> str:
    return json.dumps({"__CURSOR": f"c{n}", "__REALTIME_TIMESTAMP": str(n * 1_000_000),
                       "_SYSTEMD_USER_UNIT": "danbyte-web.service", "MESSAGE": f"line {n}"})


class JournalWithATypedPasswordTests(SimpleTestCase):
    ARGV = ["sudo", "-n", "journalctl", "-f", "-n", "200", "-o", "json", "--all", "_UID=7"]

    def setUp(self):
        self.journal = ADMIN.Journal(ADMIN.Ctx(app=None, shape="systemd"))
        self.journal.mode = "sudo"
        self.journal.POLL = 0

    def poll(self, answers):
        """Poll until ``answers`` run out. Returns the commands that ran."""
        calls = []

        def sh(argv, **_):
            calls.append(argv)
            if argv == ["sudo", "-n", "true"]:
                return _run(ok=False, code=1)
            answer = answers.pop(0)
            if not answers:
                self.journal.restart.set()
            return answer

        with mock.patch.object(ADMIN, "sh", side_effect=sh):
            self.journal._poll(self.ARGV)
        return calls

    def test_it_reads_on_from_the_last_line(self):
        calls = self.poll([_run(out=f"{_line(1)}\n{_line(2)}\n"), _run(out=""),
                           _run(out=_line(3))])
        self.assertEqual([e[3] for e in self.journal.snapshot()], ["line 1", "line 2", "line 3"])
        rest = ["-o", "json", "--all", "_UID=7"]
        self.assertEqual(calls, [
            ["sudo", "-n", "journalctl", "-n", "200", *rest],
            ["sudo", "-n", "journalctl", "--after-cursor", "c2", *rest],
            ["sudo", "-n", "journalctl", "--after-cursor", "c2", *rest]])
        self.assertEqual(self.journal.note, "")

    def test_it_says_so_when_sudo_asks_again(self):
        self.poll([_run(out=_line(1)), _run(ok=False, code=1), _run()])
        self.assertIn("needs sudo", self.journal.note)
        self.assertEqual(len(self.journal.snapshot()), 1)

    def test_it_follows_only_when_sudo_works_in_its_own_session(self):
        for alone in (True, False):
            journal = ADMIN.Journal(ADMIN.Ctx(app=None, shape="systemd"))
            journal.stopping = True
            journal.restart = mock.Mock(is_set=lambda: False)
            with self.subTest(alone=alone), \
                    mock.patch.object(journal, "_argv", return_value=self.ARGV), \
                    mock.patch.object(journal, "_sudo_alone", return_value=alone), \
                    mock.patch.object(journal, "_poll") as poll, \
                    mock.patch.object(ADMIN.subprocess, "Popen") as popen:
                popen.return_value.stdout = []
                journal.run()
            self.assertEqual((popen.called, poll.called), (alone, not alone))

    def test_a_reader_that_ends_is_not_silent(self):
        journal = ADMIN.Journal(ADMIN.Ctx(app=None, shape="systemd"))
        journal.restart = mock.Mock(is_set=lambda: False)
        journal.restart.wait.side_effect = lambda: setattr(journal, "stopping", True)
        with mock.patch.object(journal, "_argv", return_value=["journalctl"]), \
                mock.patch.object(ADMIN.subprocess, "Popen") as popen:
            popen.return_value.stdout = []
            journal.run()
        self.assertIn("stopped", journal.note)
