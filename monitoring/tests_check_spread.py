"""Checks are spread over their interval, and run as often as it says
(worker.next_turn, scheduler._spread_after_a_stop, scheduler.dispatch_between)."""
from __future__ import annotations

import random
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from unittest import mock

from django.core.management import call_command
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from api.models import IPAddress, Prefix
from core.models import Organization, ScheduledRun, Tenant

from . import scheduler
from .models import (
    CheckAssignment,
    CheckState,
    CheckTemplate,
    MonitoringEngine,
    MonitoringGap,
    MonitoringSettings,
)
from .worker import next_turn

START = datetime(2026, 12, 23, 12, 0, 0, tzinfo=UTC)


def states(many, kind="icmp"):
    rng = random.Random(1)
    return [CheckState(pk=uuid.UUID(int=rng.getrandbits(128), version=4), kind=kind)
            for _ in range(many)]


class NextTurnTests(SimpleTestCase):
    def run_for(self, checks, interval, minutes):
        """A dispatcher every minute: ``{check: [minutes it ran in]}``. All of
        them are due at the start."""
        due, ran = dict.fromkeys((s.pk for s in checks), START), {s.pk: [] for s in checks}
        for minute in range(minutes):
            now = START + timedelta(minutes=minute)
            for s in checks:
                if due[s.pk] <= now:
                    ran[s.pk].append(minute)
                    due[s.pk] = next_turn(s, interval, now)
        return ran

    def test_spread_after_one_burst_and_never_together_again(self):
        ran = self.run_for(states(3000), 300, 30)
        per_minute = Counter(m for minutes in ran.values() for m in minutes)
        self.assertEqual(per_minute[0], 3000)
        for minute in range(10, 30):
            self.assertAlmostEqual(per_minute[minute], 600, delta=120)

    def test_as_often_as_the_interval_says(self):
        for interval, every in ((60, 1), (120, 2), (300, 5), (900, 15)):
            with self.subTest(interval=interval):
                for minutes in self.run_for(states(50), interval, 100).values():
                    gaps = [b - a for a, b in zip(minutes[1:], minutes[2:], strict=False)]
                    self.assertEqual(set(gaps), {every})

    def test_in_short_rounds_they_start_in_six_groups_and_keep_their_distance(self):
        for interval in (60, 120, 300, 3600):
            checks = states(600)
            due, ran = dict.fromkeys((s.pk for s in checks), START), {s.pk: [] for s in checks}
            starts = Counter()
            for n in range(3 * interval // 10):
                # Not to the second: the scheduler looks once in a second.
                now = START + timedelta(seconds=10 * n + n % 7 / 7)
                for s in checks:
                    if due[s.pk] <= now:
                        ran[s.pk].append(now)
                        starts[n % 6] += len(ran[s.pk]) > 1
                        due[s.pk] = next_turn(s, interval, now)
            with self.subTest(interval=interval):
                for times in ran.values():
                    self.assertGreaterEqual(len(times), 3)
                    for a, b in zip(times[1:], times[2:], strict=False):
                        self.assertAlmostEqual((b - a).total_seconds(), interval, delta=11)
                for many in starts.values():
                    self.assertAlmostEqual(many / starts.total(), 1 / 6, delta=0.06)

    def test_the_turn_right_after_a_check_by_hand_is_left_out(self):
        for s in states(200):
            wait = (next_turn(s, 300, START) - START).total_seconds()
            self.assertGreaterEqual(wait, 75)
            self.assertLess(wait, 375)

    def test_what_an_integration_answers_for_stays_together(self):
        self.assertEqual({next_turn(s, 300, START) for s in states(20, "zabbix")},
                         {START + timedelta(seconds=300)})


class Checks(TestCase):
    """30 checks that are an hour late, and one of them asked for just now."""

    def setUp(self):
        org = Organization.objects.create(name="A", slug="a")
        self.tenant = Tenant.objects.create(org=org, name="A", slug="a")
        prefix = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24")
        template = CheckTemplate.objects.create(
            tenant=self.tenant, name="p", slug="p", kind="icmp", interval_seconds=60)
        MonitoringSettings.for_tenant(self.tenant)
        often = CheckAssignment.objects.create(
            tenant=self.tenant, template=template, prefix=prefix, schedule_mode="custom_on")
        for n in range(1, 31):
            CheckState.objects.create(
                tenant=self.tenant, template=template, kind="icmp",
                assignment=often if n % 2 else None, next_run=START - timedelta(hours=1),
                target_ip=IPAddress.objects.create(
                    tenant=self.tenant, prefix=prefix, ip_address=f"10.0.0.{n}"))
        self.by_hand = CheckState.objects.first()
        CheckState.objects.filter(pk=self.by_hand.pk).update(next_run=START)

    def ended(self, ago):
        ScheduledRun.objects.create(name="dispatch", label="d", status="ok",
                                    started_at=START - ago, finished_at=START - ago)


class AfterAStopTests(Checks):
    def due(self, last_round, most=10):
        if last_round is not None:
            self.ended(last_round)
        with mock.patch.object(scheduler, "CATCH_UP", most):
            due = CheckState.objects.filter(next_run__lte=START).select_related(
                "template", "assignment")
            return scheduler._spread_after_a_stop(list(due), START)

    def test_many_get_a_turn_soon_and_what_was_asked_for_runs(self):
        now = self.due(timedelta(hours=1))
        self.assertIn(self.by_hand, now)
        self.assertLess(len(now), 5)
        waits = [(s.next_run - START).total_seconds() for s in
                 CheckState.objects.filter(next_run__gt=START).select_related("assignment")]
        self.assertLessEqual(max(waits), 300)
        self.assertGreater(len(set(waits)), 15)
        often = CheckState.objects.exclude(assignment=None).order_by("-next_run").first()
        self.assertLessEqual(often.next_run, START + timedelta(seconds=60))

    def test_a_few_or_a_busy_server_just_run(self):
        self.assertEqual(len(self.due(timedelta(hours=1), most=1000)), 30)
        self.assertEqual(len(self.due(timedelta(minutes=1))), 30)

    def test_the_first_round_ever_runs_everything(self):
        self.assertEqual(len(self.due(None)), 30)


class ShortRoundTests(Checks):
    """scheduler.dispatch_between: the rounds between two minute runs."""

    def setUp(self):
        super().setUp()
        self.queue = mock.Mock()
        self.lane = False
        for p in (mock.patch.object(scheduler.django_rq, "get_queue", return_value=self.queue),
                  mock.patch("monitoring.fastlane.lane_alive", side_effect=lambda now: self.lane)):
            p.start()
            self.addCleanup(p.stop)

    def round(self, now=START):
        """The ids of the checks it hands out."""
        self.queue.reset_mock()
        told = scheduler.dispatch_between(now)
        ids = [i for call in self.queue.enqueue.call_args_list for i in call.args[1]]
        self.assertEqual((told["due"], told["jobs"]), (len(ids), self.queue.enqueue.call_count))
        return ids

    def wait_all_but(self, *states):
        CheckState.objects.exclude(pk__in=[s.pk for s in states]).update(
            next_run=START + timedelta(seconds=30))

    def test_what_is_due_goes_out_once(self):
        self.ended(timedelta(seconds=20))
        self.wait_all_but(self.by_hand)
        self.assertEqual(self.round(), [str(self.by_hand.pk)])
        self.assertEqual(self.round(START + timedelta(seconds=10)), [])
        rest = self.round(START + timedelta(seconds=30))
        self.assertEqual(len(set(rest)), 29)
        self.assertEqual(scheduler.dispatch(START + timedelta(seconds=30))["due"], 0)

    def test_it_does_nothing_else(self):
        self.ended(timedelta(seconds=20))
        ScheduledRun.objects.update(started_at=timezone.now(), finished_at=timezone.now())
        with mock.patch.object(scheduler, "check_engine_health") as health, \
                mock.patch.object(scheduler, "reap_stale_in_flight") as reap, \
                mock.patch.object(scheduler, "dispatch_drivers") as drivers, \
                mock.patch("monitoring.watched_endpoints.run_due_watched_endpoints") as watched, \
                mock.patch("monitoring.notify.run_due_status_change_digests") as digests:
            call_command("dispatch_checks", "--between")
        for other in (health, reap, drivers, watched, digests):
            other.assert_not_called()
        self.queue.enqueue.assert_called()
        self.assertEqual(ScheduledRun.objects.count(), 1)

    def test_one_query_when_nothing_is_due(self):
        self.ended(timedelta(seconds=20))
        CheckState.objects.update(next_run=START + timedelta(seconds=1))
        with self.assertNumQueries(1):
            self.assertEqual(self.round(), [])

    def test_after_a_stop_the_minute_run_comes_first(self):
        self.ended(timedelta(hours=1))
        self.assertEqual(self.round(), [])
        with mock.patch.object(scheduler, "CATCH_UP", 10):
            self.assertLess(scheduler.dispatch(START)["due"], 5)
        self.assertEqual(MonitoringGap.objects.count(), 1)
        self.ended(timedelta(0))
        # And what it spread stays spread.
        soon = START + timedelta(seconds=10)
        meant = set(CheckState.objects.filter(next_run__lte=soon, in_flight=False)
                    .values_list("pk", flat=True))
        self.assertEqual({uuid.UUID(i) for i in self.round(soon)}, meant)
        self.assertLess(len(meant), 15)

    def test_the_first_run_ever_is_a_minute_run(self):
        self.assertEqual(self.round(), [])

    def test_not_what_is_excluded_or_being_deleted(self):
        self.ended(timedelta(seconds=20))
        CheckState.objects.filter(pk=self.by_hand.pk).update(next_run=None)
        self.assertNotIn(str(self.by_hand.pk), self.round())
        CheckState.objects.update(next_run=START, in_flight=False)
        Tenant.objects.update(deleting_at=START)
        self.assertEqual(self.round(), [])

    def test_an_outpost_and_a_driver_keep_their_own(self):
        self.ended(timedelta(seconds=20))
        outpost = MonitoringEngine.objects.create(
            tenant=self.tenant, name="o", slug="o", kind=MonitoringEngine.REMOTE)
        zabbix = MonitoringEngine.objects.create(
            tenant=self.tenant, name="z", slug="z", kind="zabbix")
        theirs, asked, ping = CheckState.objects.all()[:3]
        CheckState.objects.filter(pk=theirs.pk).update(engine=outpost)
        CheckState.objects.filter(pk=asked.pk).update(engine=zabbix, kind="zabbix")
        # Zabbix doesn't answer a ping, so it runs here.
        CheckState.objects.filter(pk=ping.pk).update(engine=zabbix)
        ids = self.round()
        self.assertEqual(len(ids), 28)
        self.assertIn(str(ping.pk), ids)
        self.assertFalse({str(theirs.pk), str(asked.pk)} & set(ids))

    def test_checks_under_a_minute_only_without_their_lane(self):
        self.ended(timedelta(seconds=20))
        self.wait_all_but(self.by_hand)
        CheckState.objects.filter(pk=self.by_hand.pk).update(interval_ms=1000, fast_owned=True)
        self.lane = True
        self.assertEqual(self.round(), [])
        self.lane = False
        self.assertEqual(self.round(), [str(self.by_hand.pk)])
