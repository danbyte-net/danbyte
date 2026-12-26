"""A scheduler that has stopped is noticed and told once (core.scheduler_watch)."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.core import mail
from django.db import connection
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APITestCase

from core import job_switch, scheduler_watch
from core.beat import Beat
from core.models import DeploymentSettings, Notification, ScheduledRun
from core.schedule import find
from core.scheduler_watch import _look, how_long, state

T0 = datetime(2026, 8, 13, 10, 0, tzinfo=UTC)
MIN = timedelta(minutes=1)


class Clocked:
    """A Redis whose keys run out by a clock the test moves."""

    def __init__(self, now=T0):
        self.now, self.keys, self.down = now, {}, False

    def _live(self, key):
        if self.down:
            raise ConnectionError("refused")
        value, ends = self.keys.get(key, (None, None))
        return None if ends is not None and ends <= self.now else value

    def get(self, key):
        value = self._live(key)
        return None if value is None else str(value).encode()

    def set(self, key, value, ex=None, nx=False):
        if self._live(key) is not None and nx:
            return None
        self.keys[key] = (value, self.now + timedelta(seconds=ex) if ex else None)
        return True

    def expire(self, key, ttl):
        if self._live(key) is not None:
            self.keys[key] = (self.keys[key][0], self.now + timedelta(seconds=ttl))

    def delete(self, key):
        self.keys.pop(key, None)

    def exists(self, key):
        return self._live(key) is not None


class Watched:
    def setUp(self):
        super().setUp()
        self.redis = Clocked()
        self.busy = mock.Mock(return_value=False)
        for p in (mock.patch("django_rq.get_connection", side_effect=lambda *a: self.redis),
                  mock.patch.object(scheduler_watch, "_on_purpose", self.busy)):
            p.start()
            self.addCleanup(p.stop)
        self.root = User.objects.create_superuser("root", "root@example.com", "x")
        User.objects.create_user("plain", "plain@example.com", "x")

    def beats(self):
        """The scheduler is there."""
        self.redis.set(job_switch.ALIVE_KEY, json.dumps({"bare_metal": True, "off": []}), ex=60)
        self.redis.set(job_switch.LAST_KEY, self.redis.now.timestamp())

    def pass_(self, minutes, *, runs=False, watched=True, processes=1):
        for _ in range(minutes):
            self.redis.now += MIN
            if runs:
                self.beats()
            for _ in range(processes if watched else 0):
                _look(self.redis.now)

    def told(self):
        return list(Notification.objects.order_by("created_at").values_list("kind", flat=True))


class TellingTests(Watched, TestCase):
    def test_once_when_it_stops_and_once_when_it_is_back(self):
        self.beats()
        self.pass_(9)
        self.assertEqual(self.told(), [])
        self.pass_(60, processes=4)
        self.assertEqual(self.told(), ["scheduler_stopped"])
        note = Notification.objects.get()
        self.assertEqual((note.user, note.url), (self.root, "/jobs?tab=scheduled"))
        self.assertIn("hasn't run for", note.body)
        self.pass_(30, runs=True, processes=4)
        self.assertEqual(self.told(), ["scheduler_stopped", "scheduler_back"])
        self.assertEqual([m.to for m in mail.outbox], [["root@example.com"]] * 2)
        # The next stop is another one.
        self.pass_(15)
        self.assertEqual(len(self.told()), 3)

    def test_the_mail_goes_to_the_summary_emails_readers(self):
        DeploymentSettings.objects.update_or_create(
            pk=1, defaults={"digest_recipients": "noc@example.com, boss@example.com"})
        self.beats()
        self.pass_(15)
        self.assertEqual(mail.outbox[0].to, ["noc@example.com", "boss@example.com"])
        self.assertIn("danbyte-scheduler", mail.outbox[0].body)

    def test_a_mail_server_that_fails_does_not_repeat_it(self):
        self.beats()
        with mock.patch("core.email.send_mail", side_effect=OSError):
            for _ in range(15):
                self.redis.now += MIN
                with mock.patch.object(scheduler_watch.timezone, "now",
                                       return_value=self.redis.now):
                    scheduler_watch.look()
        self.assertEqual(self.told(), ["scheduler_stopped"])

    def test_a_restart_is_no_alarm(self):
        for _ in range(5):
            self.pass_(8)
            self.pass_(1, runs=True)
        self.assertEqual(self.told(), [])

    def test_an_upgrade_or_a_restore_is_no_alarm(self):
        self.beats()
        self.busy.return_value = True
        self.pass_(90)
        self.busy.return_value = False
        self.pass_(9)
        self.assertEqual(self.told(), [])

    def test_a_server_that_was_off_counts_from_its_start(self):
        self.beats()
        self.pass_(8 * 60, watched=False)
        self.pass_(3)
        self.assertEqual(self.told(), [])
        self.pass_(1, runs=True)
        self.assertEqual(self.told(), [])

    def test_a_server_that_was_off_and_whose_scheduler_never_comes(self):
        self.beats()
        self.pass_(8 * 60, watched=False)
        self.pass_(12)
        self.assertEqual(self.told(), ["scheduler_stopped"])
        self.assertIn("8 hours", Notification.objects.get().body)

    def test_a_scheduler_that_cron_starts_is_at_work(self):
        for _ in range(30):
            self.pass_(1)
            self.redis.set(job_switch.LAST_KEY, self.redis.now.timestamp())
        self.assertEqual(self.told(), [])

    def test_without_redis_nobody_is_told(self):
        self.beats()
        self.redis.down = True
        for _ in range(20):
            self.redis.now += MIN
            scheduler_watch.look()
        self.assertEqual(self.told(), [])
        self.assertEqual(state().state, "unknown")

    def test_a_flushed_redis_does_not_tell_it_again(self):
        self.beats()
        self.pass_(15)
        self.redis.keys.clear()
        self.pass_(30)
        self.assertEqual(self.told(), ["scheduler_stopped"])

    def test_a_restore_brings_no_old_stop_back(self):
        DeploymentSettings.objects.update_or_create(
            pk=1, defaults={"scheduler_down_since": T0 - timedelta(days=9)})
        scheduler_watch.forget()
        self.pass_(3, runs=True)
        self.assertEqual(self.told(), [])

    def test_two_processes_at_the_same_moment(self):
        """The loser of the UPDATE says nothing, whatever it read before."""
        self.assertTrue(connection.features.supports_transactions)
        for _ in range(2):
            scheduler_watch._tell_stopped(T0, T0, T0 + 20 * MIN)
        self.assertEqual(self.told(), ["scheduler_stopped"])
        with mock.patch.object(scheduler_watch, "_bell") as bell:
            scheduler_watch._tell_back(T0 + 30 * MIN)
            scheduler_watch._tell_back(T0 + 30 * MIN)
        self.assertEqual(bell.call_count, 1)


class StateTests(Watched, TestCase):
    def test_the_scheduler_leaves_the_time_behind(self):
        beat = Beat((), redis=self.redis, about={"bare_metal": False})
        beat._say_alive()
        self.assertEqual(state().state, "running")
        self.assertIn("since", state().said)
        beat.say_stopped()
        now = state()
        self.assertEqual(now.state, "stopped")
        self.assertIsNotNone(now.last)

    def test_the_log_of_the_runs_when_redis_was_emptied(self):
        self.assertIsNone(state().last)
        ScheduledRun.objects.create(name="dispatch", label="x", started_at=T0)
        # Has a timer of its own: says nothing about the scheduler.
        ScheduledRun.objects.create(name="backups", label="x", started_at=T0 + MIN)
        self.assertEqual(state().last, T0)


class HealthTests(Watched, APITestCase):
    URL = "/api/health/"

    def test_an_outsider_gets_a_state_and_an_age(self):
        self.beats()
        self.redis.now += 26 * MIN
        with mock.patch.object(scheduler_watch.timezone, "now", return_value=self.redis.now):
            res = self.client.get(self.URL)
        self.assertEqual((res.status_code, res.json()["status"]), (200, "ok"))
        self.assertEqual(res.json()["scheduler"], {"state": "stopped", "age_seconds": 26 * 60})

    def test_who_is_signed_in_gets_the_time(self):
        self.beats()
        self.client.force_login(self.root)
        self.assertIsNotNone(self.client.get(self.URL).json()["scheduler"]["last_run"])

    def test_redis_away(self):
        self.redis.down = True
        res = self.client.get(self.URL)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.json()["scheduler"], {"state": "unknown", "age_seconds": None})


class WhoLooksTests(SimpleTestCase):
    def test_a_request_looks_once_a_minute_and_does_not_wait(self):
        with override_settings(TESTING=False), \
                mock.patch.object(scheduler_watch, "_next_glance", 0.0), \
                mock.patch.object(scheduler_watch.time, "monotonic", side_effect=[100, 100, 130, 161, 161]), \
                mock.patch.object(scheduler_watch.threading, "Thread") as thread:
            for _ in range(3):
                scheduler_watch.glance()
        self.assertEqual(thread.call_count, 2)
        self.assertIs(thread.call_args.kwargs["target"], scheduler_watch.look)

    def test_the_worker_pool_looks(self):
        from jobs.pool import Pool

        pool = Pool.__new__(Pool)
        pool.status, pool.num_workers, pool.worker_dict, pool.roles = None, 0, {}, {}
        pool._looked, pool._watched = float("inf"), 0.0
        with mock.patch.object(Pool, "reap_workers"), \
                mock.patch("jobs.pool.time.monotonic", side_effect=[0, 100, 100, 0, 130]), \
                mock.patch.object(scheduler_watch, "look") as look:
            pool.check_workers()
            pool.check_workers()
        self.assertEqual(look.call_count, 1)


class WordsTests(SimpleTestCase):
    def test_how_long(self):
        for minutes, words in ((0, "1 minute"), (26, "26 minutes"), (119, "119 minutes"),
                               (185, "3 hours"), (47 * 60, "47 hours"), (50 * 60, "2 days")):
            self.assertEqual(how_long(T0, T0 + minutes * MIN), words)


class LateTests(SimpleTestCase):
    """ScheduledTask.is_late on a moved clock."""

    def at(self, hhmm, day=13):
        h, m = map(int, hhmm.split(":"))
        return datetime(2026, 8, day, h, m).astimezone()

    def test_three_turns(self):
        task = find("discover")  # every 5 minutes
        self.assertFalse(task.is_late(self.at("10:16"), self.at("10:00")))
        self.assertTrue(task.is_late(self.at("10:17"), self.at("10:00")))

    def test_a_daily_job_an_hour_after_its_time(self):
        task = find("digest")  # 07:00
        yesterday = self.at("07:00", 12)
        self.assertFalse(task.is_late(self.at("06:59"), yesterday))
        self.assertFalse(task.is_late(self.at("07:59"), yesterday))
        self.assertTrue(task.is_late(self.at("08:01"), yesterday))
        self.assertFalse(task.is_late(self.at("08:01"), self.at("07:00")))
        # In the night it is still yesterday's turn that counts.
        self.assertTrue(task.is_late(self.at("00:30"), self.at("06:00", 12)))
