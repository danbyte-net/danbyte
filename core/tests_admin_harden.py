"""``danbyte harden``: the root copy does the work, the file beside this
program is never started as root, and what danbyte-harden wrote is shown."""
from __future__ import annotations

import json
import os
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from django.test import SimpleTestCase

from .tests_admin_upgrade import ADMIN, _run


def state(**more) -> dict:
    return {
        "version": 1, "checked_at": int(time.time()), "hardened": True, "keep_before": None,
        "parts": [{"id": "firewall", "title": "Firewall", "state": "on", "details": []},
                  {"id": "kernel", "title": "Kernel", "state": "skipped", "details": ["no"]}],
        "ports": [{"port": 443, "protocol": "tcp", "name": "Danbyte", "from": ["10.0.0.0/24"]}],
        "bans": [{"jail": "sshd", "address": "10.0.0.7", "until": "2027-01-01 10:00:00"}],
        **more,
    }


class AdminHardenTests(SimpleTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "state.json"
        self.copy = Path(tmp.name) / "danbyte-harden"
        self.calls: list = []
        self.said: list = []

        def sh(argv, **_kw):
            self.calls.append(argv)
            code = self.codes.get(argv[1], 0)
            return _run(ok=code == 0, code=code)

        self.codes: dict = {}
        for name, value in (("HARDEN", str(self.copy)), ("HARDEN_STATE", str(self.file)),
                            ("sh", sh), ("SINK", lambda kind, text: self.said.append(text)),
                            ("_service_account", lambda: ("/opt/danbyte", 990)),
                            ("resolve", lambda: SimpleNamespace(shape="systemd"))):
            p = mock.patch.object(ADMIN, name, value)
            p.start()
            self.addCleanup(p.stop)

    def owned(self, uid=0, mode=0o100755, me=1000):
        fake = SimpleNamespace(**{k: getattr(os, k) for k in ("environ", "path")},
                               stat=lambda _p: SimpleNamespace(st_uid=uid, st_mode=mode),
                               geteuid=lambda: me)
        p = mock.patch.object(ADMIN, "os", fake)
        p.start()
        self.addCleanup(p.stop)

    def test_everything_goes_to_the_root_copy_through_sudo(self):
        self.owned()
        self.assertEqual(ADMIN.main(["harden", "allow", "--ssh", "10.0.0.7", "-y"]), 0)
        self.assertEqual(self.calls, [["sudo", str(self.copy), "allow", "--ssh", "10.0.0.7", "-y"]])
        self.calls.clear()
        ADMIN.main(["harden", "--help"])
        self.assertEqual(self.calls, [["sudo", str(self.copy), "--help"]])

    def test_a_copy_that_others_can_change_is_not_started(self):
        for uid, mode in ((990, 0o100755), (0, 0o100775), (0, 0o100757)):
            with self.subTest(uid=uid, mode=oct(mode)):
                self.owned(uid, mode)
                self.assertEqual(ADMIN.main(["harden"]), 1)
                self.assertEqual(self.calls, [])

    def test_without_the_root_copy_it_says_how_to_get_it(self):
        self.assertEqual(ADMIN.main(["harden", "status"]), 1)
        self.assertEqual(self.calls, [])
        self.assertIn("--host-only", " ".join(self.said))

    def test_the_service_account_is_told_to_use_another_one(self):
        self.owned(me=990)
        self.codes = {"-n": 1}
        self.assertEqual(ADMIN.main(["harden", "keep"]), 1)
        self.assertEqual(self.calls, [["sudo", "-n", "true"]])
        self.assertIn("sudo danbyte-harden keep", " ".join(self.said))

    def test_docker_has_no_hardening(self):
        with mock.patch.object(ADMIN, "resolve", lambda: SimpleNamespace(shape="docker")):
            self.assertEqual(ADMIN.main(["harden"]), 1)
        self.assertEqual(self.calls, [])

    def line(self, data) -> tuple:
        self.file.write_text(data if isinstance(data, str) else json.dumps(data))
        return ADMIN.harden_line(ADMIN.harden_state())

    def test_the_line_for_the_overview(self):
        now = int(time.time())
        self.assertEqual(ADMIN.harden_line(ADMIN.harden_state()), (0, "no"))
        self.assertEqual(self.line(state()), (ADMIN.GOOD, "yes, 2 of 2 parts"))
        level, text = self.line(state(keep_before=now + 200))
        self.assertEqual(level, ADMIN.WARN)
        self.assertIn("not kept yet, put back at", text)
        level, text = self.line(state(checked_at=now - 9000))
        self.assertEqual(level, ADMIN.WARN)
        self.assertIn("last looked", text)
        differs = state()
        differs["parts"][0]["state"] = "differs"
        self.assertEqual(self.line(differs), (ADMIN.WARN, "yes, 1 of 2 parts"))

    def test_a_broken_state_file_breaks_nothing(self):
        for data in ("", "[]", "nonsense", "[" * 200000, '{"hardened": true}',
                     state(parts=7, ports=[{"port": "x"}], bans=[1, {"jail": 2}], checked_at="now"),
                     state(parts=[{"title": "x", "state": "?", "details": 4}, {"title": 1}],
                           ports=[{"port": 1, "protocol": "tcp", "name": "a", "from": [2]}],
                           keep_before=-5)):
            with self.subTest(data=str(data)[:40]):
                self.line(data)
                self.draw()

    def draw(self) -> str:
        drawn: list = []
        con = SimpleNamespace(
            ctx=SimpleNamespace(shape="systemd"), cols=100, A={1: 1, 2: 2, 3: 3, 4: 4},
            curses=SimpleNamespace(A_REVERSE=0, A_BOLD=0, KEY_ENTER=343, KEY_DOWN=258, KEY_UP=259),
            facts=SimpleNamespace(get=lambda _n: ADMIN.harden_state(), kick=lambda *_a: None),
            put=lambda y, x, text, *_a, **_k: drawn.append(text),
            panel=lambda y, x, w, title, *_a: (drawn.append(title), y + 1)[1],
            rule=lambda *_a: None, on_terminal=lambda fn: fn())
        self.screen = ADMIN.Harden(con)
        self.screen.draw(3, 40)
        self.screen.footer()
        return "\n".join(drawn)

    def test_the_screen(self):
        self.line(state())
        text = self.draw()
        for want in ("443/tcp", "10.0.0.0/24", "10.0.0.7", "Firewall"):
            self.assertIn(want, text)
        self.assertNotIn("keep", [label for _k, label in self.screen.footer()])
        self.owned()
        self.assertTrue(self.screen.key("u"))
        self.assertEqual(self.calls, [["sudo", str(self.copy), "unban", "10.0.0.7"]])
        self.line(state(keep_before=int(time.time()) + 200))
        self.assertIn("danbyte harden keep", self.draw())
        self.assertEqual(self.screen.footer()[0], ("K", "keep"))


class DiagnosticsTabTests(SimpleTestCase):
    def rows(self, harden, shape="systemd"):
        got = {}
        con = SimpleNamespace(
            A=defaultdict(int), cols=120, sudo="sudo ok", worker=SimpleNamespace(busy=False),
            ctx=SimpleNamespace(shape=shape),
            facts={"harden": harden, "health": {"health": {"status": "ok", "database": True}},
                   "ports": {"ports": {"443": "up", "80 (http-01)": "optional", "3000": "down"}}},
            panel=lambda y, *a, **k: y + 1,
            kv=lambda y, x, key, parts, *a: got.__setitem__(key, "".join(t for t, _a in parts)))
        tab = ADMIN.Diagnostics.__new__(ADMIN.Diagnostics)
        tab.con, tab.ran, tab.pane = con, "", lambda *a: None
        tab.draw(0, 40)
        return got

    def test_it_says_whether_the_server_is_hardened(self):
        self.assertTrue(self.rows({})["hardened"].startswith("no"))
        state = {"hardened": True, "keep_before": None, "checked": time.time(),
                 "parts": [{"state": "on"}, {"state": "warning"}]}
        self.assertTrue(self.rows(state)["hardened"].startswith("yes, 1 of 2 parts"))
        self.assertNotIn("hardened", self.rows({}, shape="docker"))

    def test_a_program_that_listens_is_not_called_open(self):
        self.assertEqual(self.rows({})["listening"].split(),
                         ["443", "up", "80", "(http-01)", "optional", "3000", "down"])
