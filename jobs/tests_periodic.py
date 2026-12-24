"""Settings of the periodic jobs on the Jobs page (core.job_switch)."""
from __future__ import annotations

import io
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APITestCase

from audit.models import ChangeLogEntry
from auth_api.models import UserProfile
from core import beat as beat_mod
from core import job_switch
from core.beat import Beat
from core.models import Organization, ScheduledJob, ScheduledRun, Tenant
from core.schedule import SCHEDULE, find
from core.tests_beat import FakeRedis, RecordingSpawn, _finish

T0 = datetime(2026, 8, 13, 10, 0, 0)
URL = "/api/jobs/periodic/"


class _Redis:
    """The Redis the page and the scheduler share."""

    def setUp(self):
        super().setUp()
        self.redis = FakeRedis()
        p = mock.patch("django_rq.get_connection", return_value=self.redis)
        p.start()
        self.addCleanup(p.stop)

    def scheduler(self, *names, off=(), bare_metal=True):
        """A scheduler of these jobs that runs, and what it starts."""
        spawn = RecordingSpawn()
        beat = Beat(tuple(find(n) for n in names), redis=self.redis, off=frozenset(off),
                    read_off=job_switch.switched_off, spawn=spawn,
                    about={"bare_metal": bare_metal})
        p = mock.patch.object(Beat, "reap")  # made-up pids
        p.start()
        self.addCleanup(p.stop)
        return beat, spawn


class TableTests(SimpleTestCase):
    def test_every_job_says_what_it_is(self):
        for t in SCHEDULE:
            with self.subTest(t.name):
                self.assertTrue(t.title and t.does)
                self.assertTrue(bool(t.stops) != bool(t.fixed))

    def test_the_run_names_are_the_ones_the_commands_log(self):
        """Else the page says "never" of a job that runs."""
        root = Path(settings.BASE_DIR)
        for t in SCHEDULE:
            logged = set()
            for command in t.commands:
                [path] = root.glob(f"*/management/commands/{command}.py")
                logged |= set(re.findall(r'record_run\(\s*"([\w-]+)"', path.read_text()))
            with self.subTest(t.name):
                self.assertEqual(set(t.run_names), logged)

    def test_when_it_is_due_next(self):
        every, daily = find("materialise"), find("digest")
        now = datetime(2026, 3, 1, 10, 2, 30, tzinfo=ZoneInfo("Asia/Kolkata"))
        self.assertEqual(every.next_at(now), now.replace(minute=5, second=0))
        self.assertNotEqual(every.slot(now), every.slot(every.next_at(now)))
        local = datetime(2026, 3, 1, 6, 59).astimezone()
        self.assertEqual(daily.next_at(local), datetime(2026, 3, 1, 7, 0).astimezone())
        self.assertEqual(daily.next_at(local + timedelta(minutes=1)),
                         datetime(2026, 3, 2, 7, 0).astimezone())


class FollowsTests(_Redis, TestCase):
    """The running scheduler does what the switch says, without a restart."""

    def switch(self, name, on):
        self.assertTrue(job_switch.switch(find(name), on, None))

    def test_within_a_minute(self):
        clock = [0.0]
        beat, spawn = self.scheduler("dispatch")
        with mock.patch.object(beat_mod.time, "monotonic", side_effect=lambda: clock[0]):
            def minute(n):
                clock[0] = n * 60.0
                beat.tick(T0 + timedelta(minutes=n))
                _finish(beat)
                return len(spawn.started)

            self.assertEqual(minute(0), 1)
            self.switch("dispatch", False)
            self.assertEqual([minute(1), minute(2)], [1, 1])
            self.switch("dispatch", True)
            self.assertEqual(minute(3), 2)

    def test_what_was_missed_is_not_made_up_for(self):
        """Off over 07:00, on again at nine, and a restart: no late email."""
        beat, spawn = self.scheduler("digest")
        beat.tick(T0.replace(hour=7) - timedelta(days=1))
        _finish(beat)
        self.switch("digest", False)
        beat._off_read = float("-inf")
        beat.tick(T0.replace(hour=7))
        self.switch("digest", True)
        again, late = self.scheduler("digest")
        again.tick(T0.replace(hour=9))
        self.assertEqual((spawn.started, late.started), (["digest"], []))
        again.tick(T0.replace(hour=7) + timedelta(days=1))
        self.assertEqual(late.started, ["digest"])

    def test_the_file_wins(self):
        ScheduledJob.objects.create(name="dispatch", on=True)
        beat, spawn = self.scheduler("dispatch", off={"dispatch"})
        beat.tick(T0)
        self.assertEqual(spawn.started, [])

    def test_a_job_without_a_switch_runs_whatever_the_row_says(self):
        ScheduledJob.objects.create(name="background-runs", on=False)
        beat, spawn = self.scheduler("background-runs")
        beat.tick(T0)
        self.assertEqual(spawn.started, ["background-runs"])
        self.assertTrue(job_switch.job_state("background-runs").on)

    def test_a_database_that_is_away_changes_nothing(self):
        beat, spawn = self.scheduler("dispatch", "digest")
        beat._switched_off = frozenset({"dispatch"})
        beat.read_off = mock.Mock(side_effect=OSError)
        with self.assertLogs("danbyte.scheduler", "WARNING"):
            beat.tick(T0)
        self.assertEqual(spawn.started, [])

    def test_it_says_that_it_runs_and_finds_redis_again(self):
        beat, _ = self.scheduler("dispatch", off={"digest"})
        beat.redis, beat.connect = None, lambda: self.redis
        beat.tick(T0)
        self.assertEqual(job_switch.scheduler(), {
            "bare_metal": True, "off": ["digest"], "since": beat._since})
        beat.say_stopped()
        self.assertIsNone(job_switch.scheduler())


@override_settings(SCHEDULER_OFF=frozenset())
class PageTests(_Redis, APITestCase):
    def setUp(self):
        super().setUp()
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.root = User.objects.create_superuser("root", password="x")
        self.alive()

    def alive(self, off=(), bare_metal=True):
        self.redis.store[job_switch.ALIVE_KEY] = json.dumps(
            {"bare_metal": bare_metal, "off": list(off)}).encode()

    def as_(self, user):
        UserProfile.objects.get_or_create(user=user)[0].tenants.add(self.tenant)
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.pk)
        s.save()

    def person(self, name, *types):
        from auth_api.models import ObjectPermission

        user = User.objects.create_user(name)
        UserProfile.objects.create(user=user, role="custom", permissions=["jobs.manage"])
        if types:
            p = ObjectPermission.objects.create(name=name, object_types=list(types),
                                                actions=["view", "change"])
            p.users.add(user)
            p.tenants.add(self.tenant)
        return user

    def rows(self):
        r = self.client.get(URL)
        self.assertEqual(r.status_code, 200, r.content)
        return {j["name"]: j for j in r.json()["jobs"]}, r.json()["scheduler_running"]

    def switch(self, name, on):
        return self.client.patch(f"{URL}{name}/", {"on": on}, format="json")

    def test_off_and_on_again(self):
        self.as_(self.root)
        self.assertTrue(self.rows()[0]["discover"]["next_run"])
        r = self.switch("discover", False)
        self.assertEqual((r.status_code, r.json()["on"], r.json()["off_by"],
                          r.json()["off_by_user"], r.json()["next_run"]),
                         (200, False, "user", "root", None))
        state = job_switch.job_state("discover")
        self.assertEqual((state.on, state.off_by, state.by), (False, "user", "root"))
        entry = ChangeLogEntry.objects.get(object_type="core.scheduledjob", action="update")
        self.assertTrue(entry.access)
        self.assertEqual((entry.object_repr, entry.user), ("Discover addresses", self.root))
        self.assertEqual(list(entry.changes), ["on"])
        self.assertTrue(self.switch("discover", True).json()["on"])

    def test_the_file_wins_and_says_so(self):
        """As the running scheduler has it, which may know another file."""
        self.alive(off=["discover"])
        self.as_(self.root)
        row = self.rows()[0]["discover"]
        self.assertEqual((row["on"], row["off_by"], row["may_switch"], row["may_run"]),
                         (False, "server", False, False))
        r = self.switch("discover", True)
        self.assertEqual(r.status_code, 400)
        self.assertIn("off on the server", r.json()["on"][0])
        self.assertEqual(self.client.post(f"{URL}discover/run/").status_code, 409)
        self.assertFalse(ScheduledJob.objects.exists())

    @override_settings(SCHEDULER_OFF=frozenset({"digest"}))
    def test_the_file_when_no_scheduler_runs(self):
        self.redis.store.clear()
        self.as_(self.root)
        rows, running = self.rows()
        self.assertEqual((running, rows["digest"]["off_by"], rows["discover"]["next_run"]),
                         (False, "server", None))

    def test_a_job_that_may_not_be_switched(self):
        self.as_(self.root)
        for t in SCHEDULE:
            if t.fixed:
                self.assertEqual(self.switch(t.name, False).json(), {"on": [t.fixed]})
                self.assertFalse(self.rows()[0][t.name]["may_switch"])
        self.assertEqual(self.switch("nothing", False).status_code, 404)
        self.assertEqual(self.switch("digest", "no").status_code, 400)

    def test_who_may(self):
        admin = self.person("admin", "user")
        ScheduledRun.objects.create(
            name="discover", label="x", status="failed", summary="Secret-tenant: no route",
            detail={"tenant": "Secret-tenant"}, started_at=timezone.now())
        self.as_(admin)
        for url in (URL, f"{URL}discover/", "/api/jobs/scheduled/"):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200)
            self.assertNotIn("Secret-tenant", r.content.decode())
        row = self.rows()[0]["discover"]
        self.assertEqual((row["last_run"]["status"], row["may_switch"], row["may_run"]),
                         ("failed", False, False))
        self.assertEqual(self.switch("discover", False).status_code, 403)
        self.assertEqual(self.client.post(f"{URL}discover/run/").status_code, 403)
        job_switch.switch(find("digest"), False, self.root)
        self.assertEqual(self.rows()[0]["digest"]["off_by_user"], "")
        plain = User.objects.create_user("plain")
        self.as_(plain)
        self.assertEqual(self.client.get(URL).status_code, 403)
        self.assertEqual(self.client.get(f"{URL}discover/").status_code, 403)
        # But which work stops is no secret: pages say it.
        self.assertEqual(self.client.get(f"{URL}off/").json(), {"jobs": [{
            "name": "digest", "title": "Summary email", "off_by": "user",
            "stops": "The summary email is not sent."}]})
        self.as_(self.root)
        self.assertIn("Secret-tenant", self.client.get(URL).content.decode())

    def test_run_now(self):
        self.as_(self.root)
        run = lambda n: self.client.post(f"{URL}{n}/run/")  # noqa: E731
        self.assertEqual(run("discover").status_code, 202)
        beat, spawn = self.scheduler("discover")
        beat._seen["danbyte-discover"] = find("discover").slot(T0)
        beat.tick(T0)
        self.assertEqual(spawn.started, ["discover"])
        self.redis.locks[beat_mod.LOCK_KEY.format(name="discover")] = "held"
        self.assertIn("running now", run("discover").json()["detail"])
        self.assertEqual([run(n).status_code for n in ("digest", "backups", "auto-upgrade")],
                         [409, 409, 409])
        self.redis.store.clear()
        self.assertIn("not running", run("dispatch").json()["detail"])

    def test_a_container(self):
        self.alive(bare_metal=False)
        self.as_(self.root)
        rows, _ = self.rows()
        self.assertNotIn("auto-upgrade", rows)
        self.assertTrue(rows["backups"]["may_run"])

    def test_several_commands_are_one_run(self):
        now = timezone.now()

        def ran(name, status, ago, took):
            ScheduledRun.objects.create(
                name=name, label=name, status=status, started_at=now - timedelta(seconds=ago),
                finished_at=now - timedelta(seconds=ago - took))

        ran("prune-results", "ok", 100, 10)
        ran("prune-changelog", "failed", 90, 5)
        ran("housekeeping", "ok", 85, 25)
        ran("prune-stored-configs", "failed", 90_000, 5)  # yesterday's
        ran("my-plugin", "ok", 5, 1)
        self.as_(self.root)
        rows, _ = self.rows()
        last = rows["prune"]["last_run"]
        self.assertEqual((last["status"], round(last["duration_seconds"])), ("failed", 40))
        self.assertEqual(rows["my-plugin"]["fixed"], "Not started by the scheduler.")
        self.assertEqual(len(self.client.get(f"{URL}prune/").json()["runs"]), 4)
        self.assertEqual(self.client.get(f"{URL}my-plugin/").status_code, 200)

    def test_the_command_shows_the_same(self):
        job_switch.switch(find("dispatch"), False, self.root)
        job_switch.switch(find("discover"), False, self.root)
        self.alive(off=["discover"])
        out = io.StringIO()
        call_command("run_scheduler", "--list", "--bare-metal", stdout=out)
        lines = {line.split()[0]: line for line in out.getvalue().splitlines()}
        self.assertIn("off on the Jobs page, by root", lines["dispatch"])
        self.assertIn("off on the server, .env", lines["discover"])
        self.assertNotIn("(off", lines["digest"])


class LateJobTests(_Redis, APITestCase):
    """The Late badge: a job that is on and missed its turns."""

    def setUp(self):
        super().setUp()
        self.client.force_login(User.objects.create_superuser("late", password="x"))
        self.now = timezone.now()

    def runs(self, since_hours=5):
        self.redis.set(job_switch.ALIVE_KEY, json.dumps({
            "bare_metal": True, "off": [],
            "since": (self.now - timedelta(hours=since_hours)).timestamp()}))

    def ran(self, name, minutes, status=ScheduledRun.OK):
        ScheduledRun.objects.create(name=name, label=name, status=status,
                                    started_at=self.now - timedelta(minutes=minutes))

    def late(self, name):
        return {j["name"]: j for j in self.client.get(URL).json()["jobs"]}[name]["late"]

    def test_it_missed_three_turns(self):
        self.runs()
        self.ran("dispatch", 26)
        self.ran("discover", 12)
        self.assertTrue(self.late("dispatch"))
        self.assertFalse(self.late("discover"))
        tasks = {t["name"]: t for t in self.client.get("/api/jobs/scheduled/").json()["tasks"]}
        self.assertTrue(tasks["dispatch"]["late"])

    def test_the_scheduler_has_stopped(self):
        self.redis.set(job_switch.LAST_KEY, (self.now - timedelta(minutes=26)).timestamp())
        self.ran("dispatch", 26)
        self.assertTrue(self.late("dispatch"))
        got = self.client.get(URL).json()
        self.assertIs(got["scheduler_running"], False)
        self.assertIsNotNone(got["scheduler_last_run"])
        # Never ran: "Not run yet" says it.
        self.assertFalse(self.late("discover"))

    def test_its_turn_comes_after_a_restart(self):
        self.runs(since_hours=0)
        self.ran("dispatch", 600)
        self.ran("digest", 60 * 48)
        self.assertFalse(self.late("dispatch"))
        self.assertFalse(self.late("digest"))

    def test_it_is_still_running(self):
        self.runs()
        self.ran("discover", 90, ScheduledRun.RUNNING)
        self.assertTrue(self.late("discover"))  # its process is gone
        self.redis.set(beat_mod.LOCK_KEY.format(name="discover"), "held")
        self.assertFalse(self.late("discover"))

    def test_it_is_off_or_was_just_switched_on(self):
        self.runs()
        self.ran("discover", 600)
        row = ScheduledJob.objects.create(name="discover", on=False)
        self.assertFalse(self.late("discover"))
        row.on = True
        row.save()
        self.assertFalse(self.late("discover"))
        ScheduledJob.objects.update(updated_at=self.now - timedelta(hours=1))
        self.assertTrue(self.late("discover"))

    def test_nobody_knows_without_redis(self):
        self.ran("dispatch", 600)
        with mock.patch("django_rq.get_connection", side_effect=ConnectionError):
            got = self.client.get(URL).json()
        self.assertIsNone(got["scheduler_running"])
        self.assertFalse(any(j["late"] for j in got["jobs"]))
