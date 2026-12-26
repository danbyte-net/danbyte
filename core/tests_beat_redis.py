"""The scheduler goes back to Redis after an outage (#618)."""
from __future__ import annotations

import io
from datetime import datetime, timedelta
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase

from core import beat as beat_mod
from core import job_switch
from core.beat import Beat
from core.tests_beat import FakeRedis, RecordingSpawn, _finish, _task

T0 = datetime(2026, 8, 13, 10, 0, 0)
KEY = beat_mod.SLOT_KEY.format(unit="danbyte-dispatch")


class Server:
    """A Redis that can be away, and the clients that talk to it."""

    def __init__(self):
        self.data, self.up, self.asked = FakeRedis(), True, 0

    def client(self):
        server = self

        class Client:
            def __getattr__(self, name):
                if not server.up:
                    raise ConnectionError("refused")
                return getattr(server.data, name)

        return Client()

    def connect(self):
        self.asked += 1
        return self.client() if self.up else None

    def empties(self):
        self.data = FakeRedis()


class OutageTests(SimpleTestCase):
    def setUp(self):
        self.server, self.clock = Server(), 0
        for p in (mock.patch.object(beat_mod.time, "monotonic", lambda: float(self.clock)),
                  mock.patch.object(Beat, "reap"),
                  mock.patch.object(beat_mod.log, "exception")):
            p.start()
            self.addCleanup(p.stop)

    def scheduler(self, *tasks):
        spawn = RecordingSpawn()
        redis = self.server.client() if self.server.up else None
        beat = Beat(tasks or (_task("dispatch"),), redis=redis, spawn=spawn,
                    connect=self.server.connect)
        return beat, spawn

    def seconds(self, n, *beats, finish=True):
        for _ in range(n):
            for beat in beats:
                beat.tick(T0 + timedelta(seconds=self.clock))
                if finish:
                    _finish(beat)
            self.clock += 1

    def test_75_seconds(self):
        beat, spawn = self.scheduler()
        self.seconds(30, beat)
        self.server.up = False
        self.seconds(75, beat)
        self.assertIsNone(beat.redis)
        self.assertEqual(len(spawn.started), 2)  # at :00 and 1:00, by its memory
        self.server.up = True
        self.server.data.store.pop(job_switch.ALIVE_KEY, None)
        self.seconds(31, beat)
        self.assertIsNotNone(beat.redis)
        self.assertIn(job_switch.ALIVE_KEY, self.server.data.store)
        # No minute twice: 2:00 is the only new one.
        self.assertEqual(len(spawn.started), 3)
        self.server.data.sadd(beat_mod.REQUESTS_KEY, "dispatch")
        self.seconds(1, beat)
        self.assertEqual(len(spawn.started), 4)

    def test_it_started_before_redis(self):
        self.server.up = False
        beat, spawn = self.scheduler()
        self.seconds(20, beat)
        self.server.up = True
        self.server.data.sadd(beat_mod.REQUESTS_KEY, "dispatch")
        self.seconds(31, beat)
        self.assertEqual(spawn.started, ["dispatch", "dispatch"])

    def test_it_asks_seldom_while_nothing_is_due(self):
        self.server.up = False
        beat, _ = self.scheduler(_task("daily", at=("23:00",)))
        self.seconds(300, beat)
        self.assertLessEqual(self.server.asked, 11)

    def test_a_restart_after_the_outage_repeats_nothing(self):
        self.server.up = False
        beat, _ = self.scheduler()
        self.seconds(5, beat)
        self.server.up = True
        self.seconds(30, beat)
        again, spawn = self.scheduler()
        self.seconds(5, again)
        self.assertEqual(spawn.started, [])

    def test_a_newer_slot_in_redis_stays(self):
        self.server.up = False
        beat, _ = self.scheduler()
        self.seconds(5, beat)
        self.server.up = True
        newer = str(int(beat._memory[KEY]) + 1)
        self.server.data.store[KEY] = newer
        beat._find_redis(due=True)
        self.assertEqual(self.server.data.store[KEY], newer)
        self.assertEqual(beat._memory, {})

    def test_two_schedulers_take_turns_again(self):
        (a, one), (b, two) = self.scheduler(), self.scheduler()
        self.seconds(30, a, b)
        self.assertEqual(len(one.started) + len(two.started), 1)
        self.server.up = False
        self.seconds(75, a, b)
        before = len(one.started) + len(two.started)
        self.server.up = True
        # Redis is back, neither has looked: the first job that is due looks.
        self.clock = 120
        self.seconds(180, a, b)
        self.assertEqual(len(one.started) + len(two.started) - before, 3)

    def test_what_still_runs_is_locked_again(self):
        beat, _ = self.scheduler()
        self.seconds(1, beat, finish=False)
        self.server.up = False
        self.seconds(5, beat, finish=False)
        self.server.up = True
        self.server.empties()
        run = beat.running["danbyte-dispatch"]
        run.lock.reacquire = mock.Mock(side_effect=ConnectionError)
        self.seconds(31, beat, finish=False)
        self.assertIn(beat_mod.LOCK_KEY.format(name="dispatch"), self.server.data.locks)

    def test_slots_in_the_order_of_time(self):
        order = beat_mod._order
        self.assertLess(order("999"), order("1000"))
        self.assertLess(order("2026-08-13:23:00"), order("2026-08-14:07:00"))


class RequestTests(SimpleTestCase):
    def ask(self, redis, **kw):
        out, clock = io.StringIO(), iter(range(1000))
        module = "core.management.commands.run_scheduler"
        with mock.patch(f"{module}._redis_or_none", return_value=redis), \
                mock.patch(f"{module}.time.monotonic", lambda: next(clock)), \
                mock.patch(f"{module}.time.sleep", **kw):
            call_command("run_scheduler", "--bare-metal", request="search-reindex", stdout=out)
        return out.getvalue()

    def test_a_scheduler_takes_it(self):
        redis = FakeRedis()
        said = self.ask(redis, side_effect=lambda s: redis.spop(beat_mod.REQUESTS_KEY, 9))
        self.assertIn("the scheduler starts search-reindex", said)

    def test_nobody_answers(self):
        redis = FakeRedis()
        with self.assertRaisesMessage(CommandError, "no scheduler answers"):
            self.ask(redis)
        # Not left behind for a scheduler that comes later.
        self.assertFalse(redis.sismember(beat_mod.REQUESTS_KEY, "search-reindex"))
