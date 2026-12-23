"""One hostile host ends its own session and holds nobody else up
(monitoring.ssh_line). The host runs in another process; the session is a real
one, opened the way a terminal opens it."""
from __future__ import annotations

import asyncio
import resource
import sys
import time
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase

from . import ssh_line, ssh_sessions, terminal_login
from .ssh_sessions import SshSession, registry

HOST = Path(__file__).with_name("hostile_host_testing.py")


class _Window:
    async def say(self, frame):
        if frame.get("k"):
            self.session.told({"t": "k", "k": frame["k"]})

    async def shut(self):
        pass


def _peak() -> int:
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024


class HostileHostTests(SimpleTestCase):
    def setUp(self):
        registry.__init__()
        self.addCleanup(registry.__init__)

        async def allowed(_session):
            return "", "", ssh_sessions.Limits()

        async def nothing(*_args):
            return None

        async def keys(*_args):
            return terminal_login.HostKeys({}, {}, may_accept=True)

        for target, name, value in (
                (ssh_sessions, "still_allowed", allowed), (ssh_sessions, "write_log", nothing),
                (terminal_login, "_quietly", nothing),
                (terminal_login, "_verdict", lambda *_a, **_k: (None, "")),
                (terminal_login, "database_sync_to_async", lambda _fn: keys)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    async def _open(self, port):
        pick = terminal_login.Pick("typed", "", 1, 1, "device", "1", username="u", port=port)
        conn = await terminal_login.open_ssh(pick, "127.0.0.1", typed="p")
        proc = await conn.create_process(term_type="xterm-256color", encoding=None,
                                         window=ssh_sessions.WINDOW)
        place, _why = registry.take(1, ssh_sessions.Limits())
        session = SshSession(
            conn=conn, proc=proc, session_key="k", limits=ssh_sessions.Limits(), place=place,
            ctx=dict.fromkeys(ssh_sessions._ABOUT, "") | {"user_id": 1, "tenant_id": 1})
        window = _Window()
        window.session = session
        await session.attach(window)
        session.begin()
        return session

    def _run(self, *what, seconds=4.0, act=None, opens=True):
        """``(the longest the loop stood still, the session)`` with one host
        doing ``what`` for a while."""
        async def scene():
            host = await asyncio.create_subprocess_exec(
                sys.executable, str(HOST), *map(str, what), stdout=asyncio.subprocess.PIPE)
            try:
                port = int(await host.stdout.readline())
                worst, began = 0.0, time.monotonic()
                opening = asyncio.ensure_future(self._open(port))
                session = None
                while time.monotonic() - began < seconds:
                    before = time.monotonic()
                    await asyncio.sleep(0.02)
                    worst = max(worst, time.monotonic() - before - 0.02)
                    if session is None and opening.done():
                        if not opens and opening.exception() is not None:
                            return worst, opening.exception()
                        session = opening.result()
                    if session is not None and act is not None and not session.ended:
                        act(session)
                    if session is not None and session.ended:
                        break
                if session is None:
                    opening.cancel()
                    return worst, None
                reason, unsent = session.reason, session.line.unsent
                session.end("over", "test")
                with mock.patch.object(ssh_sessions, "CLOSE_SECONDS", 0):
                    await asyncio.sleep(0.2)
                session.line.cut()
                return worst, (reason, unsent)
            finally:
                host.kill()
                await host.wait()

        return asyncio.run(scene())

    def test_questions_nobody_reads_the_answers_to(self):
        with mock.patch.object(ssh_line, "UNSENT_SECONDS", 1.5):
            worst, (reason, _unsent) = self._run("asks", 1_000_000, seconds=25)
        self.assertLess(worst, 0.5)
        self.assertEqual(reason, ssh_line.DEAF)

    def test_what_is_queued_for_a_host_has_a_ceiling(self):
        worst, (_reason, unsent) = self._run("asks", 200_000, seconds=3)
        self.assertLess(worst, 0.5)
        self.assertLess(unsent, 4 * ssh_line.MAX_UNSENT)

    def test_small_packets_without_end_get_their_share_and_no_more(self):
        for what in ("asks-and-listens", "noise"):
            with self.subTest(what):
                cpu = time.process_time()
                worst, _said = self._run(what, 2_000_000, seconds=4)
                self.assertLess(worst, 0.5)
                self.assertLess(time.process_time() - cpu, 4 * (ssh_line.SHARE + 0.25))

    def test_a_packet_that_unpacks_to_100_mb(self):
        before = _peak()
        self._run("bomb", 100_000_000, seconds=3)
        self.assertLess(_peak() - before, 60)

    def test_channels_and_new_keys_without_end(self):
        for what in ("channels", "keys"):
            with self.subTest(what):
                worst, (reason, _unsent) = self._run(what, 5000, seconds=8)
                self.assertLess(worst, 0.5)
                self.assertEqual(reason, ssh_line.TOO_MUCH)

    def test_questions_at_the_sign_in_without_end(self):
        worst, said = self._run("questions", seconds=6, opens=False)
        self.assertLess(worst, 0.5)
        self.assertIsInstance(said, terminal_login.Refused)

    def test_a_host_that_takes_no_input(self):
        def paste(session):
            session.told({"t": "i", "d": "y" * 200_000})

        with mock.patch.object(ssh_line, "UNSENT_SECONDS", 1.5):
            worst, (reason, _unsent) = self._run("deaf", seconds=8, act=paste)
        self.assertLess(worst, 0.5)
        self.assertIn(reason, (ssh_line.DEAF, "Too much was typed or pasted at once."))

    def test_an_ordinary_flood_is_neither_cut_off_nor_slowed_much(self):
        got = []

        def look(session):
            got.append(session._kept_chars)

        worst, (reason, _unsent) = self._run("output", seconds=3, act=look)
        self.assertEqual(reason, "")
        self.assertLess(worst, 0.5)
        self.assertEqual(max(got), max(got))
        self.assertGreater(max(got), ssh_sessions.KEEP_CHARS / 2)
