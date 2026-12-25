"""The scheduler's beat (``core.beat``): one process, a fork per run.

Most of these fork for real - the properties that matter (no overlap, one
failing or crashing run leaves the others alone) live in how processes are
started and reaped, which a mock would only restate.
"""
from __future__ import annotations

import io
import os
import signal
import sys
import time
from datetime import datetime, timedelta
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError
from django.test import SimpleTestCase

from core import beat as beat_mod
from core.beat import Beat, _Tagged, fork_run, run_commands
from core.schedule import ScheduledTask

T0 = datetime(2026, 8, 13, 10, 0, 0)


class FakeLock:
    def __init__(self, store, name):
        self.store, self.name, self.mine = store, name, False

    def acquire(self):
        if self.name in self.store:
            return False
        self.store[self.name] = "held"
        self.mine = True
        return True

    def release(self):
        if self.mine:
            self.store.pop(self.name, None)
            self.mine = False

    def reacquire(self):
        return True


class FakeRedis:
    """The calls the beat makes, with GETSET's and SET NX's atomicity."""

    def __init__(self):
        self.store: dict = {}
        self.locks: dict = {}
        self.sets: dict[str, set] = {}

    def getset(self, key, value):
        previous = self.store.get(key)
        self.store[key] = value
        return previous

    def get(self, key):
        return self.store.get(key)

    def set(self, key, value, ex=None):
        self.store[key] = value

    def delete(self, key):
        self.store.pop(key, None)

    def exists(self, key):
        return key in self.store or key in self.locks

    def expire(self, key, ttl):
        return True

    def lock(self, name, **kw):
        return FakeLock(self.locks, name)

    def sadd(self, key, value):
        self.sets.setdefault(key, set()).add(value)

    def sismember(self, key, value):
        return value in self.sets.get(key, ())

    def srem(self, key, value):
        there = self.sismember(key, value)
        self.sets.get(key, set()).discard(value)
        return int(there)

    def spop(self, key, count):
        items = list(self.sets.pop(key, set()))
        return items[:count]


def _task(name="t", commands=("cmd",), **kw):
    if "every" not in kw and "at" not in kw:
        kw["every"] = 60
    return ScheduledTask(unit=f"danbyte-{name}", commands=commands, **kw)


class RecordingSpawn:
    """A spawn that records what started and hands out fake pids."""

    def __init__(self):
        self.started: list[str] = []

    def __call__(self, task):
        self.started.append(task.name)
        return 10_000 + len(self.started)


def _finish(beat: Beat) -> None:
    """Every (fake) run ends: locks back, nothing running."""
    for run in beat.running.values():
        beat._unlock(run.lock)
    beat.running.clear()


def _wait_idle(beat: Beat, timeout: float = 10) -> None:
    deadline = time.monotonic() + timeout
    while beat.running and time.monotonic() < deadline:
        beat.reap()
        time.sleep(0.02)
    if beat.running:
        for run in beat.running.values():
            os.kill(run.pid, signal.SIGKILL)
        beat.reap()
        raise AssertionError("a forked run did not finish")


class ScheduleHonouredTests(SimpleTestCase):
    """Each occurrence runs once, at its time, however often the beat ticks."""

    def setUp(self):
        reap = mock.patch.object(Beat, "reap")  # fake pids: nothing to reap
        reap.start()
        self.addCleanup(reap.stop)

    def beat(self, *tasks, redis=None, off=()):
        spawn = RecordingSpawn()
        return Beat(tasks, redis=redis, off=frozenset(off), spawn=spawn), spawn

    def test_an_interval_task_runs_once_per_slot(self):
        b, spawn = self.beat(_task(), redis=FakeRedis())
        for s in (0, 1, 10, 59):
            b.tick(T0 + timedelta(seconds=s))
            _finish(b)
        self.assertEqual(spawn.started, ["t"])
        b.tick(T0 + timedelta(seconds=61))
        self.assertEqual(spawn.started, ["t", "t"])

    def test_every_n_minutes_means_every_n_minutes(self):
        b, spawn = self.beat(_task(every=300), redis=FakeRedis())
        for minute in range(30):
            b.tick(T0 + timedelta(minutes=minute))
            _finish(b)
        self.assertEqual(len(spawn.started), 6)

    def test_a_daily_task_runs_at_its_time_and_not_before(self):
        b, spawn = self.beat(_task(at=("07:00",)), redis=FakeRedis())
        b.tick(datetime(2026, 8, 13, 6, 59))
        self.assertEqual(spawn.started, [])
        b.tick(datetime(2026, 8, 13, 7, 0, 1))
        _finish(b)
        b.tick(datetime(2026, 8, 13, 9, 0))
        self.assertEqual(spawn.started, ["t"])

    def test_a_restart_does_not_repeat_todays_daily_task(self):
        redis = FakeRedis()
        b, spawn = self.beat(_task(at=("07:00",)), redis=redis)
        b.tick(datetime(2026, 8, 13, 7, 0))
        _finish(b)
        b2, spawn2 = self.beat(_task(at=("07:00",)), redis=redis)  # a new process
        b2.tick(datetime(2026, 8, 13, 9, 30))
        self.assertEqual(spawn2.started, [])
        b2.tick(datetime(2026, 8, 14, 7, 0))
        self.assertEqual(spawn2.started, ["t"])

    def test_a_missed_daily_run_is_caught_up(self):
        """Stopped over 05:50 (an upgrade): the run happens when it is back."""
        redis = FakeRedis()
        b, _ = self.beat(_task(at=("05:50",)), redis=redis)
        b.tick(datetime(2026, 8, 12, 5, 50))
        _finish(b)
        b2, spawn = self.beat(_task(at=("05:50",)), redis=redis)
        b2.tick(datetime(2026, 8, 13, 6, 40))
        self.assertEqual(spawn.started, ["t"])

    def test_no_history_does_not_resend_this_mornings_digest(self):
        """The first start after the timers (or a flushed Redis) knows nothing
        of the 07:00 run the timer already made today."""
        b, spawn = self.beat(_task(at=("07:00",)), redis=FakeRedis())
        b.tick(datetime(2026, 8, 13, 14, 0))
        self.assertEqual(spawn.started, [])
        b.tick(datetime(2026, 8, 14, 7, 0))
        self.assertEqual(spawn.started, ["t"])

    def test_two_schedulers_run_an_occurrence_once(self):
        redis = FakeRedis()
        a, spawn_a = self.beat(_task(), redis=redis)
        b, spawn_b = self.beat(_task(), redis=redis)
        a.tick(T0)
        b.tick(T0 + timedelta(seconds=2))
        self.assertEqual(spawn_a.started + spawn_b.started, ["t"])

    def test_without_redis_the_beat_still_runs(self):
        b, spawn = self.beat(_task())
        b.tick(T0)
        _finish(b)
        b.tick(T0 + timedelta(seconds=5))
        self.assertEqual(spawn.started, ["t"])

    def test_a_job_switched_off_does_not_run(self):
        b, spawn = self.beat(_task("dispatch"), _task("digest"), off={"dispatch"})
        b.tick(T0)
        self.assertEqual(spawn.started, ["digest"])

    def test_dispatch_waits_briefly_for_materialise(self):
        mat = _task("materialise", every=300)
        disp = _task("dispatch", after="danbyte-materialise")
        b, spawn = self.beat(mat, disp)
        b.tick(T0)
        self.assertEqual(spawn.started, ["materialise"])
        b.tick(T0 + timedelta(seconds=1))
        self.assertEqual(spawn.started, ["materialise"])
        _finish(b)  # materialise finished
        b.tick(T0 + timedelta(seconds=2))
        self.assertEqual(spawn.started, ["materialise", "dispatch"])

    def test_a_slow_materialise_does_not_hold_dispatch_for_long(self):
        mat = _task("materialise", every=300)
        disp = _task("dispatch", after="danbyte-materialise")
        b, spawn = self.beat(mat, disp)
        clock = [0.0]
        with mock.patch.object(beat_mod.time, "monotonic", side_effect=lambda: clock[0]):
            b.tick(T0)
            clock[0] = 10.0
            b.tick(T0 + timedelta(seconds=10))
            self.assertEqual(spawn.started, ["materialise"])
            clock[0] = beat_mod.AFTER_WAIT + 1
            b.tick(T0 + timedelta(seconds=beat_mod.AFTER_WAIT + 1))
        self.assertEqual(spawn.started, ["materialise", "dispatch"])

    def test_a_requested_job_starts_at_once(self):
        redis = FakeRedis()
        b, spawn = self.beat(_task("search-reindex", at=("03:40",)), redis=redis)
        b.tick(datetime(2026, 8, 13, 2, 0))
        self.assertEqual(spawn.started, [])
        redis.sadd(beat_mod.REQUESTS_KEY, b"search-reindex")
        b.tick(datetime(2026, 8, 13, 2, 0, 1))
        self.assertEqual(spawn.started, ["search-reindex"])


class NoOverlapTests(SimpleTestCase):
    """A run still going when its next slot comes round: that slot is skipped."""

    def test_a_long_run_skips_its_next_slot_instead_of_overlapping(self):
        task = _task(every=60)
        b = Beat((task,), redis=FakeRedis())
        with mock.patch("core.beat.call_command", side_effect=lambda *a, **k: time.sleep(1.0)):
            b.tick(T0)
            pid = b.running[task.unit].pid
            with self.assertLogs("danbyte.scheduler", "WARNING") as logs:
                b.tick(T0 + timedelta(seconds=61))
            self.assertIn("t is still running", logs.output[0])
            self.assertEqual(b.running[task.unit].pid, pid)  # the same run
            _wait_idle(b)
            b.tick(T0 + timedelta(seconds=121))
            self.assertNotEqual(b.running[task.unit].pid, pid)
            _wait_idle(b)

    def test_a_run_elsewhere_holds_the_lock(self):
        """A second scheduler, or ``run_scheduler --run`` by hand."""
        redis = FakeRedis()
        redis.locks[beat_mod.LOCK_KEY.format(name="t")] = "held"
        spawn = RecordingSpawn()
        b = Beat((_task(),), redis=redis, spawn=spawn)
        with self.assertLogs("danbyte.scheduler", "WARNING") as logs:
            b.tick(T0)
        self.assertEqual(spawn.started, [])
        self.assertIn("already running elsewhere", logs.output[0])

    def test_the_lock_is_released_when_the_run_ends(self):
        redis = FakeRedis()
        b = Beat((_task(),), redis=redis)
        with mock.patch("core.beat.call_command"):
            b.tick(T0)
            self.assertTrue(redis.locks)
            _wait_idle(b)
        self.assertFalse(redis.locks)


class ShortRoundTests(SimpleTestCase):
    """The rounds between two runs of a task (``ScheduledTask.between``)."""

    def setUp(self):
        reap = mock.patch.object(Beat, "reap")  # fake pids: nothing to reap
        reap.start()
        self.addCleanup(reap.stop)
        self.task = _task("dispatch", between="cmd --between", between_every=10)

    def beat(self, redis=None, **kw):
        spawn = RecordingSpawn()
        return Beat((self.task,), redis=FakeRedis() if redis is None else redis,
                    spawn=spawn, **kw), spawn

    def at(self, beat, *seconds, finish=True):
        for s in seconds:
            beat.tick(T0 + timedelta(seconds=s))
            if finish:
                _finish(beat)

    def test_five_rounds_between_two_runs(self):
        b, spawn = self.beat()
        self.at(b, *range(121))
        minute = ["dispatch"] + ["dispatch-between"] * 5
        self.assertEqual(spawn.started, [*minute, *minute, "dispatch"])

    def test_no_round_while_the_run_or_a_round_goes(self):
        b, spawn = self.beat()
        self.at(b, 0, 10, 20, finish=False)
        self.assertEqual(spawn.started, ["dispatch"])
        _finish(b)
        self.at(b, 30, 40, 50, finish=False)
        self.assertEqual(spawn.started, ["dispatch", "dispatch-between"])

    def test_a_round_that_still_goes_does_not_hold_up_the_run(self):
        b, spawn = self.beat()
        self.at(b, 0)
        self.at(b, 50, 60, 61, finish=False)
        self.assertEqual(spawn.started, ["dispatch", "dispatch-between", "dispatch"])
        self.assertEqual(set(b.running), {self.task.unit, self.task.round.unit})

    def test_a_round_that_hangs_is_reported_once_a_minute(self):
        b, _ = self.beat()
        clock = [0.0]
        with mock.patch.object(beat_mod.time, "monotonic", side_effect=lambda: clock[0]), \
                self.assertLogs("danbyte.scheduler", "WARNING") as logs:
            self.at(b, 0)
            for s in range(10, 125):
                clock[0] = float(s)
                b.tick(T0 + timedelta(seconds=s))
                if b.running.get(self.task.unit):
                    b._unlock(b.running.pop(self.task.unit).lock)
        self.assertEqual(len(logs.output), 1)
        self.assertIn("dispatch-between is still running", logs.output[0])

    def test_two_schedulers_do_a_round_once(self):
        redis = FakeRedis()
        (a, spawn_a), (b, spawn_b) = self.beat(redis), self.beat(redis)
        for s in range(60):
            self.at(a, s)
            self.at(b, s)
        self.assertEqual(sorted(spawn_a.started + spawn_b.started),
                         ["dispatch"] + ["dispatch-between"] * 5)

    def test_no_round_while_the_job_runs_elsewhere(self):
        redis = FakeRedis()
        b, spawn = self.beat(redis)
        self.at(b, 0)
        redis.locks[beat_mod.LOCK_KEY.format(name="dispatch")] = "held"
        self.at(b, 10)
        self.assertEqual(spawn.started, ["dispatch"])

    def test_a_job_that_is_off_has_no_rounds(self):
        b, spawn = self.beat(off=frozenset({"dispatch"}))
        self.at(b, *range(60))
        self.assertEqual(spawn.started, [])
        off = [frozenset()]
        b, spawn = self.beat(read_off=lambda: off[0])
        with mock.patch.object(beat_mod, "OFF_REFRESH", 0):
            self.at(b, 0, 10)
            off[0] = frozenset({"dispatch"})
            self.at(b, *range(20, 60))
        self.assertEqual(spawn.started, ["dispatch", "dispatch-between"])

    def test_no_rounds_without_redis(self):
        spawn = RecordingSpawn()
        self.at(Beat((self.task,), spawn=spawn), *range(61))
        self.assertEqual(spawn.started, ["dispatch", "dispatch"])

    def test_no_rounds_when_cron_drives_it(self):
        b, spawn = self.beat(between=False)
        self.at(b, *range(61))
        self.assertEqual(spawn.started, ["dispatch", "dispatch"])

    def test_a_failed_round_waits_for_the_next_run(self):
        b, spawn = self.beat()
        self.at(b, 0)
        b._failed.add(self.task.round.unit)
        self.at(b, *range(10, 71))
        self.assertEqual(spawn.started, ["dispatch", "dispatch", "dispatch-between"])

    def test_a_round_does_not_stop_a_run_by_hand(self):
        redis = FakeRedis()
        b, _ = self.beat(redis)
        self.at(b, 0)
        self.at(b, 10, finish=False)
        self.assertIn(self.task.round.unit, b.running)
        with mock.patch("core.management.commands.run_scheduler._redis_or_none",
                        return_value=redis), \
                mock.patch("core.beat.call_command") as called:
            call_command("run_scheduler", run="dispatch")
        self.assertEqual(called.call_args.args, ("dispatch_checks",))


class ShortRoundLogTests(SimpleTestCase):
    """Forks for real."""

    def run_one(self, **command):
        task = _task("dispatch", between="cmd --between", between_every=10)
        b = Beat((task,), redis=FakeRedis())
        b._seen[task.unit] = task.slot(T0)
        with mock.patch("core.beat.call_command", **command), \
                self.assertLogs("danbyte.scheduler", "DEBUG") as logs:
            b.tick(T0 + timedelta(seconds=10))
            self.assertIn(task.round.unit, b.running)
            _wait_idle(b)
        return b, task, logs.records

    def test_a_good_round_is_not_in_the_journal(self):
        b, _, records = self.run_one()
        self.assertEqual({r.levelname for r in records}, {"DEBUG"})
        self.assertFalse(b._failed)

    def test_a_failed_round_is(self):
        b, task, records = self.run_one(side_effect=RuntimeError("nope"))
        self.assertIn("ERROR", {r.levelname for r in records})
        self.assertEqual(b._failed, {task.round.unit})

    def test_the_arguments_reach_the_command(self):
        with mock.patch("core.beat.call_command") as called:
            run_commands(_task(commands=("cmd --between",)), tag=False)
        self.assertEqual(called.call_args.args, ("cmd", "--between"))


class FailureIsolationTests(SimpleTestCase):
    """One run failing, crashing or hanging leaves the beat and the others be."""

    def test_a_failing_job_does_not_stop_the_others(self):
        def command(name, **kw):
            if name == "boom":
                raise RuntimeError("nope")
            time.sleep(0.2)

        bad, good = _task("bad", ("boom",)), _task("good", ("fine",))
        b = Beat((bad, good), redis=FakeRedis())
        with mock.patch("core.beat.call_command", side_effect=command), \
                self.assertLogs("danbyte.scheduler", "INFO") as logs:
            b.tick(T0)
            self.assertEqual(set(b.running), {bad.unit, good.unit})
            _wait_idle(b)
            b.tick(T0 + timedelta(seconds=61))   # the beat goes on
            self.assertEqual(set(b.running), {bad.unit, good.unit})
            _wait_idle(b)
        out = "\n".join(logs.output)
        self.assertIn("bad failed (exit 1)", out)
        self.assertIn("good finished", out)

    def test_a_crashing_child_is_reported_by_name(self):
        def command(name, **kw):
            os.kill(os.getpid(), signal.SIGKILL)

        task = _task("crashy")
        b = Beat((task,))
        with mock.patch("core.beat.call_command", side_effect=command), \
                self.assertLogs("danbyte.scheduler", "ERROR") as logs:
            b.tick(T0)
            _wait_idle(b)
        self.assertIn("crashy was killed by signal 9", logs.output[-1])

    def test_a_hung_job_holds_up_only_itself(self):
        hung, quick = _task("hung", ("hang",)), _task("quick", ("fine",))
        b = Beat((hung, quick))

        def command(name, **kw):
            if name == "hang":
                time.sleep(30)

        with mock.patch("core.beat.call_command", side_effect=command):
            b.tick(T0)
            deadline = time.monotonic() + 10
            while quick.unit in b.running and time.monotonic() < deadline:
                b.reap()
                time.sleep(0.02)
            self.assertNotIn(quick.unit, b.running)
            self.assertIn(hung.unit, b.running)
            b.tick(T0 + timedelta(seconds=61))
            self.assertIn(quick.unit, b.running)
            b.drain(lambda: True)  # a second stop signal ends it
        self.assertFalse(b.running)

    def test_a_job_that_cannot_start_is_retried_next_slot(self):
        def spawn(task):
            raise OSError("fork: Resource temporarily unavailable")

        b = Beat((_task(),), spawn=spawn)
        with self.assertLogs("danbyte.scheduler", "ERROR"):
            b.tick(T0)
        self.assertFalse(b.running)

    def test_each_command_of_a_job_runs_even_if_one_fails(self):
        with mock.patch("core.beat.call_command",
                        side_effect=[RuntimeError("nope"), None]) as called, \
                self.assertLogs("danbyte.scheduler", "ERROR"):
            code = run_commands(_task(commands=("boom", "after")), tag=False)
        self.assertEqual(code, 1)
        self.assertEqual([c.args[0] for c in called.call_args_list], ["boom", "after"])


class LogTagTests(SimpleTestCase):
    def test_command_output_is_tagged_with_the_job(self):
        out = io.StringIO()
        tagged = _Tagged("dispatch", out)
        tagged.write("12 due\nqueued")
        tagged.write(" 12\n")
        tagged.flush()
        self.assertEqual(out.getvalue(), "[dispatch] 12 due\n[dispatch] queued 12\n")

    def test_a_childs_lines_name_the_job(self):
        read, write = os.pipe()

        def command(name, stdout=None, **kw):
            stdout.write("did the work\n")

        saved = sys.stdout
        with mock.patch("core.beat.call_command", side_effect=command):
            sys.stdout = os.fdopen(os.dup(write), "w")
            try:
                pid = fork_run(_task("dispatch"))
            finally:
                sys.stdout.close()
                sys.stdout = saved
        os.close(write)
        os.waitpid(pid, 0)
        with os.fdopen(read) as fh:
            self.assertIn("[dispatch] did the work", fh.read())


class CommandTests(SimpleTestCase):
    def test_run_by_hand_runs_in_the_foreground(self):
        with mock.patch("core.management.commands.run_scheduler._redis_or_none",
                        return_value=None), \
                mock.patch("core.beat.call_command") as called:
            call_command("run_scheduler", run="dispatch")
        self.assertEqual(called.call_args.args[0], "dispatch_checks")

    def test_run_by_hand_refuses_while_the_job_runs(self):
        redis = FakeRedis()
        redis.locks[beat_mod.LOCK_KEY.format(name="dispatch")] = "held"
        with mock.patch("core.management.commands.run_scheduler._redis_or_none",
                        return_value=redis), \
                mock.patch("core.beat.call_command") as called, \
                self.assertRaisesMessage(CommandError, "dispatch is running now"):
            call_command("run_scheduler", run="dispatch")
        called.assert_not_called()

    def test_run_by_hand_reports_a_failure(self):
        with mock.patch("core.management.commands.run_scheduler._redis_or_none",
                        return_value=None), \
                mock.patch("core.beat.call_command", side_effect=RuntimeError("nope")), \
                self.assertLogs("danbyte.scheduler", "ERROR"), \
                self.assertRaisesMessage(CommandError, "dispatch failed"):
            call_command("run_scheduler", run="dispatch")

    def test_bare_metal_does_not_take_the_own_timer_jobs(self):
        with self.assertRaisesMessage(CommandError, "does not run 'backups'"):
            call_command("run_scheduler", "--bare-metal", request="backups")

    def test_list_says_where_each_job_runs(self):
        out = io.StringIO()
        with mock.patch("core.management.commands.run_scheduler.job_states",
                        side_effect=OperationalError):  # says it without the database too
            call_command("run_scheduler", "--list", "--bare-metal", stdout=out,
                         stderr=io.StringIO())
        lines = {line.split()[0]: line for line in out.getvalue().splitlines()}
        self.assertIn("scheduler", lines["dispatch"])
        self.assertIn("own timer", lines["backups"])
