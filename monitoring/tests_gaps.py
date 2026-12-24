"""Time nobody could look is not measured (monitoring.gaps)."""
from __future__ import annotations

from datetime import timedelta
from unittest import mock

from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from audit.models import ChangeLogEntry
from auth_api.models import UserProfile
from core.models import ScheduledRun

from . import fastlane, gaps, rollups, scheduler, sla
from .models import (
    CheckResult,
    CheckRollupDaily,
    CheckRollupHourly,
    CheckState,
    MonitoringEngine,
    MonitoringEngineBinding,
    MonitoringGap,
    StateTransition,
)
from .tests_sla import _Base as SlaBase
from .timeline import integrate, segments_for_pairs

HOUR = timedelta(hours=1)


class _Base(SlaBase):
    def setUp(self):
        super().setUp()
        self.now = timezone.now().replace(minute=30, second=0, microsecond=0)
        self.dev, self.ip = self.device("leaf", 1)
        CheckState.objects.exclude(template=self.ping).delete()
        StateTransition.objects.all().delete()
        self.tr(self.ip, self.ping, self.now - timedelta(days=40), "up")
        self.edge = MonitoringEngine.objects.create(
            tenant=self.tenant, name="Edge", slug="edge", kind="remote",
            last_seen_at=self.now, poll_interval_seconds=15)
        self.member(self.dev)

    @property
    def state(self):
        return CheckState.objects.get()

    def on_edge(self, **values):
        CheckState.objects.update(engine=self.edge, **values)

    def health(self, seen=None, at=None):
        if seen is not None:
            MonitoringEngine.objects.filter(pk=self.edge.pk).update(last_seen_at=seen)
        scheduler.check_engine_health(at or self.now)

    def round(self, ago, ended=True):
        ScheduledRun.objects.create(
            name="dispatch", label="d", status="ok", started_at=self.now - ago,
            finished_at=self.now - ago if ended else None)

    def segments(self, since=None):
        since = since or self.now - timedelta(days=30)
        key = (str(self.ip.pk), str(self.ping.pk))
        return segments_for_pairs(self.tenant.pk, [key], since, self.now)[key]

    def lost(self, **kw):
        return [(s["end"] - s["start"], s["why"]) for s in self.segments(**kw)
                if s.get("note") == gaps.AWAY]

    def tr(self, ip, tmpl, at, to, was="up"):
        StateTransition.objects.create(
            tenant=self.tenant, target_ip=ip, template=tmpl, kind=tmpl.kind,
            from_status=was, to_status=to, at=at)


class NoticedTests(_Base):
    def test_an_outpost_that_went_away_and_came_back(self):
        self.on_edge()
        gone = self.now - timedelta(days=10)
        self.health(seen=gone, at=gone + timedelta(minutes=2))
        self.assertFalse(MonitoringGap.objects.exists())  # not yet
        self.health(at=gone + timedelta(minutes=10))
        gap = MonitoringGap.objects.get()
        self.assertEqual((gap.starts_at, gap.ends_at, gap.name), (gone, None, "Edge"))
        # A restart, and more rounds: still the one.
        self.health()
        (lasted, why), = self.lost()
        self.assertEqual(why, "Edge was not connected")
        self.assertAlmostEqual(lasted, timedelta(days=10), delta=timedelta(minutes=5))
        self.health(seen=self.now - timedelta(seconds=5))
        self.assertEqual(MonitoringGap.objects.get().ends_at, self.now)

    def test_an_outpost_that_was_away_before_this_was_written(self):
        self.on_edge()
        MonitoringEngine.objects.update(stale_since=self.now - timedelta(days=3))
        self.health(seen=self.now - timedelta(days=3))
        self.assertEqual(MonitoringGap.objects.get().starts_at, self.now)

    def test_an_engine_switched_off_is_not_waited_for(self):
        self.on_edge()
        self.health(seen=self.now - HOUR)
        MonitoringEngine.objects.update(enabled=False)
        self.health()
        self.assertIsNotNone(MonitoringGap.objects.get().ends_at)

    def test_the_scheduler_stood_still(self):
        self.round(timedelta(hours=5))
        self.round(timedelta(minutes=1), ended=False)  # this one, just begun
        self.assertTrue(gaps.after_a_stop(self.now))
        (lasted, why), = self.lost()
        self.assertIn("scheduler", why)
        self.assertAlmostEqual(lasted, timedelta(hours=5), delta=timedelta(minutes=5))
        # Not of a check an Outpost runs.
        self.on_edge()
        self.assertEqual(self.lost(), [])

    def test_no_stop_between_two_rounds_nor_before_the_first(self):
        self.assertFalse(gaps.after_a_stop(self.now))
        self.round(timedelta(minutes=2))
        self.assertFalse(gaps.after_a_stop(self.now))

    def test_the_fast_lane_goes_on_alone(self):
        CheckState.objects.update(interval_ms=1000, fast_owned=True)
        self.round(timedelta(hours=5))
        result = CheckResult.objects.create(
            tenant=self.tenant, target_ip=self.ip, template=self.ping, kind="icmp", status="up",
            timestamp=self.now - HOUR)
        gaps.after_a_stop(self.now)
        self.assertEqual(self.lost(), [])
        MonitoringGap.objects.all().delete()
        result.delete()
        gaps.after_a_stop(self.now)
        self.assertEqual(len(self.lost()), 1)


class WhatACheckLosesTests(_Base):
    def gap(self, start, end, **values):
        return MonitoringGap.objects.create(
            kind="engine", tenant=self.tenant, engine=self.edge, name="Edge",
            starts_at=self.now - start, ends_at=self.now - end, **values)

    def test_not_what_was_not_due(self):
        self.on_edge(interval_seconds=86400)
        self.gap(timedelta(days=1, hours=8), timedelta(days=1))
        self.assertEqual(self.lost(), [])
        MonitoringGap.objects.all().delete()
        self.gap(timedelta(days=9), timedelta(days=5))
        (lasted, _why), = self.lost()
        self.assertGreater(lasted, timedelta(days=2))
        self.assertLess(lasted, timedelta(days=4))

    def test_not_a_few_minutes(self):
        self.on_edge(interval_seconds=300)
        self.gap(timedelta(minutes=30), timedelta(minutes=25))
        self.assertEqual(self.lost(), [])

    def test_all_of_a_time_that_was_marked(self):
        self.on_edge(interval_seconds=86400)
        self.gap(timedelta(hours=3), HOUR, by_hand=True, reason="Uplink cut")
        self.assertEqual(self.lost(), [(timedelta(hours=2), "Uplink cut")])

    def test_down_before_and_after_is_one_outage(self):
        self.on_edge(interval_seconds=300)
        self.tr(self.ip, self.ping, self.now - timedelta(hours=9), "down")
        self.gap(timedelta(hours=6), timedelta(hours=3))
        got = integrate(self.segments(), up={"up"}, down={"down"})
        self.assertEqual(got["incidents"], 1)
        self.assertAlmostEqual(got["down"], 6 * 3600, delta=300)
        rollups.roll(self.tenant.pk, HOUR, self.now - timedelta(hours=10), self.now, now=self.now)
        rows = CheckRollupHourly.objects.all()
        self.assertEqual(sum(r.blind_incidents for r in rows), 1)
        self.assertAlmostEqual(sum(r.unknown_s for r in rows), 3 * 3600, delta=300)

    def test_what_an_outpost_kept_and_reported_later(self):
        MonitoringEngine.objects.update(agent_fast=True)
        self.on_edge(interval_ms=1000, fast_owned=True)
        self.gap(timedelta(hours=5), timedelta(minutes=1), rolled=True)
        first = self.now - timedelta(hours=2)
        fastlane.ingest_samples(self.edge, {"results": [{
            "state_id": str(self.state.pk),
            "samples": [{"t": first.timestamp() * 1000, "status": "up"},
                        {"t": self.now.timestamp() * 1000, "status": "up"}]}]}, self.now)
        (lasted, _why), = self.lost()
        self.assertAlmostEqual(lasted, timedelta(hours=3), delta=timedelta(seconds=5))
        self.assertFalse(MonitoringGap.objects.get().rolled)

    def test_an_sla_leaves_it_out_even_where_unknown_is_down(self):
        self.on_edge(interval_seconds=300)
        self.gap(timedelta(days=4), timedelta(days=1))
        self.agreement.period = "rolling_30"
        self.agreement.count_unknown_as = "down"
        self.agreement.save()
        _key, start, end = sla.period_for(self.agreement, self.now)
        figures = sla.compute(self.agreement, start, end, now=self.now)["figures"]
        self.assertEqual((figures["availability"], figures["down_s"]), (100.0, 0))
        self.assertAlmostEqual(figures["coverage"], 90, delta=0.1)


class MovingTests(_Base):
    """A check keeps what its old engine missed, and nothing of the new one."""

    def test_to_another_engine(self):
        self.on_edge(interval_seconds=300)
        other = MonitoringEngine.objects.create(
            tenant=self.tenant, name="Other", slug="other", kind="remote")
        for engine, days in ((self.edge, 9), (other, 6)):
            MonitoringGap.objects.create(
                kind="engine", tenant=self.tenant, engine=engine, name=engine.name,
                starts_at=self.now - timedelta(days=days),
                ends_at=self.now - timedelta(days=days - 1))
        before = self.lost()
        self.assertEqual([why for _t, why in before], ["Edge was not connected"])
        MonitoringEngineBinding.objects.create(
            tenant=self.tenant, scope="device", object_id=self.dev.pk, engine=other)
        from .models import CheckAssignment

        CheckAssignment.objects.create(
            tenant=self.tenant, template=self.ping, ip_address=self.ip)
        scheduler.materialise_states(self.tenant, self.now)
        self.assertEqual(self.state.engine_id, other.pk)
        self.assertEqual([why for _t, why in self.lost()], ["Edge was not connected"])

    def test_when_the_engine_is_deleted(self):
        self.on_edge(interval_seconds=300)
        MonitoringGap.objects.create(
            kind="engine", tenant=self.tenant, engine=self.edge, name="Edge",
            starts_at=self.now - timedelta(days=9), ends_at=self.now - timedelta(days=8))
        self.client.force_login(User.objects.create_superuser("chief", "r@a.c", "x"))
        session = self.client.session
        session["current_tenant_id"] = str(self.tenant.pk)
        session.save()
        r = self.client.delete(f"/api/monitoring/engines/{self.edge.pk}/")
        self.assertEqual(r.status_code, 204, r.content)
        self.assertEqual([why for _t, why in self.lost()], ["Edge was not connected"])


class StoredFiguresTests(_Base):
    def test_a_stop_is_written_into_the_hours_and_days_it_covers(self):
        start = self.now - timedelta(days=3)
        rollups.roll(self.tenant.pk, rollups.HOUR, start - HOUR, start + 3 * HOUR, now=self.now)
        self.round(timedelta(days=3))
        gaps.after_a_stop(self.now)
        rollups.refresh(self.now)
        self.assertFalse(MonitoringGap.objects.get().rolled)  # in turns
        rollups.refresh(self.now)
        self.assertTrue(MonitoringGap.objects.get().rolled)
        hours = CheckRollupHourly.objects.filter(bucket__gte=start + HOUR, bucket__lt=self.now - HOUR)
        self.assertGreaterEqual(hours.count(), 69)
        self.assertEqual({(h.up_s, h.unknown_s) for h in hours}, {(0, 3600)})
        whole = CheckRollupDaily.objects.filter(bucket__gt=start, bucket__lt=self.now - timedelta(days=1))
        self.assertEqual({d.unknown_s for d in whole}, {86400})
        with CaptureQueriesContext(connection) as asked:
            self.assertEqual(gaps.rewrite(self.now), 0)
        self.assertEqual(len(asked), 1)

    def test_one_question_when_there_is_no_gap(self):
        with CaptureQueriesContext(connection) as asked:
            gaps.lay_over(self.tenant.pk, {(str(self.ip.pk), str(self.ping.pk)): []},
                          self.now - HOUR, self.now)
        self.assertEqual(len(asked), 1)


class MarkedByHandTests(_Base):
    def setUp(self):
        super().setUp()
        self.on_edge()
        self.url = f"/api/monitoring/engines/{self.edge.pk}/not-measured/"
        self.login(User.objects.create_superuser("chief", "r@a.c", "x"))

    def login(self, user):
        self.client.force_login(user)
        session = self.client.session
        session["current_tenant_id"] = str(self.tenant.pk)
        session.save()

    def mark(self, start=timedelta(hours=5), end=HOUR, reason="Uplink cut", url=None):
        now = timezone.now()
        return self.client.post(url or self.url, {
            "starts_at": (now - start).isoformat(), "ends_at": (now - end).isoformat(),
            "reason": reason}, content_type="application/json")

    def test_marked_and_taken_back(self):
        r = self.mark()
        self.assertEqual(r.status_code, 201, r.content)
        (_lasted, why), = self.lost()
        self.assertEqual(why, "Uplink cut")
        listed = self.client.get(self.url).json()["results"]
        self.assertEqual((listed[0]["why"], listed[0]["created_by_name"]), ("Uplink cut", "chief"))
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_type="monitoring.monitoringgap").exists())
        rollups.refresh()
        one = f"{self.url}{listed[0]['id']}/"
        self.assertEqual(self.client.delete(one).status_code, 204)
        self.assertEqual((self.lost(), self.client.get(self.url).json()["results"]), ([], []))
        rollups.refresh()
        self.assertFalse(MonitoringGap.objects.exists())
        self.assertFalse(CheckRollupHourly.objects.filter(unknown_s__gt=0).exists())

    def test_what_is_refused(self):
        self.assertEqual(self.mark(end=timedelta(hours=-1)).status_code, 400)
        self.assertEqual(self.mark(start=timedelta(minutes=5), end=HOUR).status_code, 400)
        self.assertEqual(self.mark(start=timedelta(days=80)).status_code, 400)
        self.assertEqual(self.mark(reason="").status_code, 400)
        # What Danbyte noticed isn't taken back by hand.
        gap = MonitoringGap.objects.create(
            kind="engine", tenant=self.tenant, engine=self.edge, starts_at=self.now - HOUR)
        self.assertEqual(self.client.delete(f"{self.url}{gap.pk}/").status_code, 404)
        reader = User.objects.create_user("reader", password="x")
        UserProfile.objects.create(user=reader, role="custom").tenants.add(self.tenant)
        self.login(reader)
        self.assertEqual(self.mark().status_code, 403)

    def test_the_built_in_engine_too(self):
        CheckState.objects.update(engine=None)
        local = MonitoringEngine.local_for(self.tenant)
        r = self.mark(url=f"/api/monitoring/engines/{local.pk}/not-measured/")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(len(self.lost()), 1)


class DispatchTests(_Base):
    def test_a_round_writes_the_stop_before_it(self):
        self.round(timedelta(hours=2))
        with mock.patch.object(scheduler, "check_engine_health"), \
                mock.patch.object(scheduler, "dispatch_drivers", return_value=0):
            CheckState.objects.update(next_run=None)
            scheduler.dispatch(self.now)
        self.assertEqual(MonitoringGap.objects.get().kind, "server")
