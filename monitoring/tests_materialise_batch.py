"""Materialising many addresses writes only what changed, and reads the
tenant's rules once (monitoring.scheduler.materialise_states)."""
from __future__ import annotations

from unittest import mock

from django.db import IntegrityError, connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext

from api.models import Device, IPAddress, Location, Prefix, Region, Site
from core.models import Organization, Tenant

from . import scheduler
from .models import (
    CheckAssignment,
    CheckState,
    CheckTemplate,
    MonitoringDenySubnet,
    MonitoringEngine,
    MonitoringEngineBinding,
    MonitoringPolicy,
)


class MaterialiseBatchTests(TestCase):
    def setUp(self):
        org = Organization.objects.create(name="A", slug="a")
        self.tenant = Tenant.objects.create(org=org, name="A", slug="a")
        self.prefix = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24")
        self.ping, self.web, self.ssh = (CheckTemplate.objects.create(
            tenant=self.tenant, name=name, slug=name, kind=kind) for name, kind in (
            ("ping", "icmp"), ("web", "http"), ("ssh", "tcp")))
        self.on_prefix = CheckAssignment.objects.create(
            tenant=self.tenant, template=self.ping, prefix=self.prefix)
        self.ips = [self.ip(n) for n in range(1, 6)]

    def ip(self, n, **values):
        return IPAddress.objects.create(
            tenant=self.tenant, prefix=self.prefix, ip_address=f"10.0.0.{n}", **values)

    def run_pass(self):
        with CaptureQueriesContext(connection) as asked:
            result = scheduler.materialise_states(self.tenant)
        writes = [q["sql"] for q in asked if "monitoring_checkstate" in q["sql"]
                  and q["sql"].startswith(("INSERT", "UPDATE", "DELETE"))]
        return result["effective_checks"], writes, len(asked)

    def states(self):
        return {(s.target_ip.ip_address, s.template.slug): (
            s.assignment_id, s.kind, s.engine_id, s.interval_seconds, s.interval_ms)
            for s in CheckState.objects.select_related("target_ip", "template")}

    def test_a_pass_over_nothing_new_writes_nothing(self):
        total, writes, _n = self.run_pass()
        self.assertEqual((total, len(writes)), (5, 1))
        self.assertTrue(all(CheckState.objects.values_list("next_run", flat=True)))
        self.assertEqual(self.run_pass()[1], [])

    def test_no_more_queries_for_more_addresses(self):
        """With everything the resolver reads in play."""
        region = Region.objects.create(tenant=self.tenant, name="R", slug="r")
        site = Site.objects.create(tenant=self.tenant, name="S", region=region)
        top = Location.objects.create(tenant=self.tenant, site=site, name="Top", slug="top")
        room = Location.objects.create(
            tenant=self.tenant, site=site, name="Room", slug="room", parent=top)
        engine = MonitoringEngine.objects.create(
            tenant=self.tenant, name="Edge", slug="edge", kind="remote")
        MonitoringEngineBinding.objects.create(
            tenant=self.tenant, scope="location", object_id=top.pk, engine=engine)
        policy = MonitoringPolicy.objects.create(
            tenant=self.tenant, scope="region", region=region, interval_seconds=90)
        policy.templates.add(self.web)
        tagged = MonitoringPolicy.objects.create(
            tenant=self.tenant, scope="site", target_site=site, match_tags=["x"],
            match_hardware="psu*")
        tagged.templates.add(self.web)
        MonitoringDenySubnet.objects.create(tenant=self.tenant, cidr="10.9.0.0/16")

        def device(n):
            d = Device.objects.create(
                tenant=self.tenant, name=f"d{n}", site=site, location=room)
            ip = self.ip(100 + n, assigned_device=d)
            CheckAssignment.objects.create(tenant=self.tenant, template=self.ssh, ip_address=ip)

        device(1)
        self.run_pass()
        before = self.run_pass()[2]
        for n in range(2, 12):
            device(n)
        self.run_pass()
        total, _writes, after = self.run_pass()
        self.assertEqual((after, total), (before, 5 + 11 * 3))
        got = self.states()
        self.assertEqual(got["10.0.0.105", "web"], (None, "http", engine.pk, 90, None))
        self.assertEqual(got["10.0.0.105", "ping"][:3], (self.on_prefix.pk, "icmp", engine.pk))

        # The same as one address at a time.
        CheckState.objects.all().delete()
        for ip in IPAddress.objects.all():
            scheduler.materialise_ip(ip)
        self.assertEqual(self.states(), got)

    def test_what_changed_is_written_and_what_is_gone_is_deleted(self):
        self.run_pass()
        CheckState.objects.update(next_run=None, status="up")
        self.on_prefix.exclusions.add(self.ips[0])
        own = CheckAssignment.objects.create(
            tenant=self.tenant, template=self.ping, ip_address=self.ips[1],
            overrides={"interval_ms": 500})
        total, writes, _n = self.run_pass()
        self.assertEqual((total, len(writes)), (4, 2))
        self.assertNotIn(("10.0.0.1", "ping"), self.states())
        state = CheckState.objects.get(target_ip=self.ips[1])
        self.assertEqual((state.assignment_id, state.interval_ms), (own.pk, 500))
        # Its own schedule and what it last said stay.
        self.assertEqual((state.next_run, state.status), (None, "up"))

    def test_an_excluded_address_starts_parked(self):
        IPAddress.objects.filter(pk=self.ips[0].pk).update(monitoring_excluded=True)
        self.run_pass()
        state = CheckState.objects.get(target_ip=self.ips[0])
        self.assertEqual((state.status, state.next_run), ("skipped", None))

    def test_a_rule_deleted_during_the_pass_is_read_again(self):
        """The foreign key of a state fails when the pass commits."""
        real = scheduler._materialise_chunk
        with mock.patch.object(scheduler, "_materialise_chunk",
                               side_effect=[IntegrityError, *[mock.DEFAULT] * 9],
                               wraps=real) as asked:
            self.assertEqual(self.run_pass()[0], 5)
        self.assertEqual(asked.call_count, 2)
        with mock.patch.object(scheduler, "_materialise_chunk", side_effect=IntegrityError):
            with self.assertRaises(IntegrityError):
                self.run_pass()
