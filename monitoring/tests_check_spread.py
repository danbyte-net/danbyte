"""Checks are spread over their interval, and run as often as it says
(worker.next_turn, scheduler._spread_after_a_stop)."""
from __future__ import annotations

import random
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from unittest import mock

from django.test import SimpleTestCase, TestCase

from api.models import IPAddress, Prefix
from core.models import Organization, ScheduledRun, Tenant

from . import scheduler
from .models import CheckAssignment, CheckState, CheckTemplate, MonitoringSettings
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

    def test_the_turn_right_after_a_check_by_hand_is_left_out(self):
        for s in states(200):
            wait = (next_turn(s, 300, START) - START).total_seconds()
            self.assertGreaterEqual(wait, 75)
            self.assertLess(wait, 375)

    def test_what_an_integration_answers_for_stays_together(self):
        self.assertEqual({next_turn(s, 300, START) for s in states(20, "zabbix")},
                         {START + timedelta(seconds=300)})


class AfterAStopTests(TestCase):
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

    def due(self, last_round, most=10):
        if last_round is not None:
            ScheduledRun.objects.create(name="dispatch", label="d", status="ok",
                                        started_at=START - last_round,
                                        finished_at=START - last_round)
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
