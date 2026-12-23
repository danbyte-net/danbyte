"""The table of the Monitoring tabs: which addresses, in which order, how many
in each state, and the squares over it (monitoring.address_rows)."""
from __future__ import annotations

from datetime import timedelta

from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import (
    VRF,
    Cluster,
    ClusterType,
    Device,
    IPAddress,
    Prefix,
    VirtualMachine,
)
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant

from .models import CheckAssignment, CheckState, CheckTemplate, MonitoringSettings

ROWS = "/api/monitoring/addresses/"


class _Base(APITestCase):
    def setUp(self):
        self.org = Organization.objects.create(name="A", slug="a")
        self.tenant = Tenant.objects.create(org=self.org, name="A", slug="a")
        self.now = timezone.now()
        self.ping = self.template("Ping", "icmp")
        self.web = self.template("Web login", "http")
        self.prefix = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24")
        self.sw = Device.objects.create(tenant=self.tenant, name="sw1")
        self.login(User.objects.create_superuser("root", "r@a.c", "x"))

    def login(self, user):
        self.client.force_login(user)
        session = self.client.session
        session["current_tenant_id"] = str(self.tenant.pk)
        session.save()

    def template(self, name, kind):
        return CheckTemplate.objects.create(
            tenant=self.tenant, name=name, slug=name.lower().replace(" ", "-"), kind=kind)

    def ip(self, host, *states, prefix=None, minutes=5, **values):
        """An address with a check per state: ping, then the web login."""
        ip = IPAddress.objects.create(
            tenant=self.tenant, prefix=prefix or self.prefix,
            ip_address=host if "." in str(host) or ":" in str(host) else f"10.0.0.{host}",
            **values)
        for template, status in zip((self.ping, self.web), states, strict=False):
            CheckState.objects.create(
                tenant=self.tenant, target_ip=ip, template=template, kind=template.kind,
                status=status, since=self.now - timedelta(minutes=minutes),
                last_checked=self.now, last_latency_ms=1.5, interval_seconds=60)
        return ip

    def ask(self, url=ROWS, **params):
        r = self.client.get(url, params or {"prefix": self.prefix.pk})
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def order(self, **params):
        return [r["ip_address"].split(".")[-1]
                for r in self.ask(prefix=self.prefix.pk, **params)["results"]]


class RowTests(_Base):
    def setUp(self):
        super().setUp()
        self.ip(10, "up", "up", dns_name="nas.example.net")
        self.ip(9, "up", "degraded", assigned_device=self.sw)
        self.ip(100, "down", "up")
        self.ip(2, "down", "degraded", minutes=90)
        self.ip(50, "stale")
        self.ip(60)
        self.ip(61, "down", monitoring_excluded=True)

    def test_trouble_first_then_by_address(self):
        self.assertEqual(self.order(), ["2", "100", "50", "9", "10", "61", "60"])
        self.assertEqual(self.order(ordering="ip"), ["2", "9", "10", "50", "60", "61", "100"])
        self.assertEqual(self.order(ordering="-ip")[0], "100")
        self.assertEqual(self.order(ordering="device")[0], "9")
        self.assertEqual(self.order(ordering="name")[0], "10")
        self.assertEqual(self.order(ordering="since")[0], "2")
        r = self.client.get(ROWS, {"prefix": self.prefix.pk, "ordering": "tenant"})
        self.assertEqual(r.status_code, 400)

    def test_counts_and_the_filter_agree(self):
        """An address with two troubles is counted, and found, under both."""
        counts = self.ask()["counts"]
        self.assertEqual(counts, {"down": 2, "degraded": 2, "stale": 1, "up": 1,
                                  "excluded": 1, "not_monitored": 1})
        for state, n in counts.items():
            got = self.ask(prefix=self.prefix.pk, state=state)
            self.assertEqual((got["count"], got["counts"]), (n, counts), state)
        self.assertEqual(self.order(state="problem"), ["2", "100", "50", "9"])
        self.assertEqual(self.order(state="up,not_monitored"), ["10", "60"])

    def test_flapping(self):
        CheckState.objects.filter(target_ip__ip_address="10.0.0.10").update(
            flapping_since=self.now)
        self.assertEqual(self.ask()["counts"]["flapping"], 1)
        self.assertEqual(self.order(state="flapping"), ["10"])

    def test_a_row(self):
        row = self.ask(prefix=self.prefix.pk, search="sw1")["results"][0]
        self.assertEqual((row["status"], row["device"]["name"], row["last_latency_ms"]),
                         ("degraded", "sw1", 1.5))
        self.assertEqual([(c["template"]["name"], c["status"]) for c in row["checks"]],
                         [("Ping", "up"), ("Web login", "degraded")])
        self.assertTrue(row["segments"])

    def test_search(self):
        self.assertEqual(self.order(search="10.0.0.1"), ["100", "10"])
        self.assertEqual(self.order(search="NAS"), ["10"])
        self.assertEqual(self.order(search="web 10.0.0.9"), ["9"])
        self.assertEqual(self.order(search="nothing"), [])

    def test_pages_and_the_page_of_one(self):
        got = self.ask(prefix=self.prefix.pk, page_size=3, page=3)
        self.assertEqual((got["count"], got["page"], len(got["results"])), (7, 3, 1))
        ip = IPAddress.objects.get(ip_address="10.0.0.10")
        got = self.ask(prefix=self.prefix.pk, page_size=3, at=ip.pk)
        self.assertEqual(got["page"], 2)
        self.assertIn(str(ip.pk), [r["id"] for r in got["results"]])

    def test_a_page_costs_the_same_however_many_there_are(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        def cost():
            with CaptureQueriesContext(connection) as q:
                self.ask()
            return len(q)

        before = cost()
        for n in range(120, 150):
            self.ip(n, "up", "down")
        self.assertLessEqual(cost(), before)

    def test_of_a_device_and_a_vm(self):
        self.assertEqual([r["ip_address"] for r in self.ask(device=self.sw.pk)["results"]],
                         ["10.0.0.9"])
        kind = ClusterType.objects.create(tenant=self.tenant, name="KVM", slug="kvm")
        vm = VirtualMachine.objects.create(
            tenant=self.tenant, name="vm1",
            cluster=Cluster.objects.create(tenant=self.tenant, name="c", type=kind))
        self.ip(77, "up", assigned_vm=vm)
        self.ip(78, assigned_vm=vm)
        self.assertEqual(self.ask(virtual_machine=vm.pk)["counts"],
                         {"up": 1, "not_monitored": 1})
        self.assertEqual(self.client.get(ROWS).status_code, 400)

    def test_who_may_see_what(self):
        user = User.objects.create_user("ann", password="x")
        UserProfile.objects.create(user=user, role="custom").tenants.add(self.tenant)
        self.login(user)
        for url in (ROWS, f"{ROWS}board/"):
            self.assertEqual(self.client.get(url, {"prefix": self.prefix.pk}).status_code, 404)
        for kind, only in (("prefix", {}), ("ipaddress", {"ip_address": "10.0.0.100"})):
            perm = ObjectPermission.objects.create(
                name=kind, object_types=[kind], actions=["view"], constraints=only)
            perm.users.add(user)
            perm.tenants.add(self.tenant)
        self.assertEqual((self.order(), self.ask()["total"]), (["100"], 1))
        board = self.ask(f"{ROWS}board/", prefix=self.prefix.pk)
        self.assertEqual(([c[0] for c in board["cells"]], board["checked"]), ([100], 1))
        other = Tenant.objects.create(org=self.org, name="B", slug="b")
        theirs = Prefix.objects.create(tenant=other, cidr="10.0.0.0/24")
        self.login(User.objects.get(username="root"))
        self.assertEqual(self.client.get(ROWS, {"prefix": theirs.pk}).status_code, 404)


class BoardTests(_Base):
    def board(self, prefix=None):
        return self.ask(f"{ROWS}board/", prefix=(prefix or self.prefix).pk)

    def test_each_address_in_its_place(self):
        ip = self.ip(17, "down", "degraded", dns_name="nas")
        self.ip(254)
        got = self.board()
        self.assertEqual((got["kind"], got["size"]), ("addresses", 256))
        self.assertEqual([(c[0], c[1], c[2], c[3], c[5]) for c in got["cells"]], [
            (17, str(ip.pk), "down", "nas", ["degraded", "down"]),
            (254, str(IPAddress.objects.get(ip_address="10.0.0.254").pk), "not_monitored", "",
             ["not_monitored"])])

    def test_problems_worst_and_newest_first(self):
        self.ip(1, "degraded", minutes=1)
        self.ip(2, "down", minutes=60)
        self.ip(3, "down", minutes=2)
        for n in range(10, 14):
            self.ip(n, "unknown")
        got = self.board()
        self.assertEqual([p["ip_address"].split(".")[-1] for p in got["problems"]][:3],
                         ["3", "2", "1"])
        self.assertEqual((len(got["problems"]), got["problem_count"], got["fine_since"]),
                         (5, 7, None))

    def test_nothing_wrong_and_nothing_checked(self):
        self.assertEqual((self.board()["checked"], self.board()["fine_since"]), (0, None))
        self.ip(1, "up", minutes=60)
        self.ip(2, "up", minutes=10)
        got = self.board()
        self.assertEqual((got["problem_count"], got["checked"]), (0, 2))
        self.assertEqual(got["fine_since"][:16],
                         (self.now - timedelta(minutes=10)).isoformat()[:16])

    def test_a_larger_one_has_a_square_per_24(self):
        big = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/20")
        self.ip("10.0.3.7", "down", prefix=big)
        self.ip(1, "up")
        cells = self.board(big)["cells"]
        self.assertEqual((len(cells), cells[0]["id"], cells[0]["status"], cells[3]["status"],
                          cells[3]["id"], cells[5]["status"]),
                         (16, str(self.prefix.pk), "up", "down", None, None))

    def test_then_child_prefixes_and_then_nothing(self):
        six = Prefix.objects.create(tenant=self.tenant, cidr="2001:db8::/48")
        self.ip("2001:db8:0:1::5", "down", prefix=six)
        got = self.board(six)
        self.assertEqual((got["kind"], got["problem_count"]), ("none", 1))
        one = Prefix.objects.create(tenant=self.tenant, cidr="2001:db8:0:1::/64")
        Prefix.objects.create(tenant=self.tenant, cidr="2001:db8:0:1::/80")
        Prefix.objects.create(tenant=self.tenant, cidr="2001:db8:0:2::/64")
        Prefix.objects.create(tenant=self.tenant, cidr="2001:db8:0:3::/64",
                              vrf=VRF.objects.create(tenant=self.tenant, name="v"))
        cells = self.board(six)["cells"]
        self.assertEqual([(c["cidr"], c["status"]) for c in cells],
                         [("2001:db8:0:1::/64", "down"), ("2001:db8:0:2::/64", None)])
        self.assertEqual(cells[0]["id"], str(one.pk))


class GlanceTests(_Base):
    """The board as the prefix's Overview asks for it."""

    def glance(self):
        return self.ask(f"{ROWS}board/", prefix=self.prefix.pk, glance=1)

    def test_nothing_when_no_address_is_monitored(self):
        self.ip(1)
        self.assertEqual((self.glance()["checked"], self.glance()["kind"]), (0, "none"))
        self.assertFalse(self.client.get("/api/me/").json()["monitoring_used"])

    def test_the_same_counts_as_the_table_child_prefixes_included(self):
        inside = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.128/25")
        self.ip(1, "up", "down")
        self.ip(2)
        self.ip(130, "degraded", prefix=inside)
        got = self.glance()
        self.assertEqual(got["counts"], self.ask()["counts"])
        self.assertEqual((got["checked"], got["problem_count"]), (2, 2))
        self.assertIsNone(got["discovery"])
        self.assertTrue(self.client.get("/api/me/").json()["monitoring_used"])

    def test_why_discovery_cannot_run(self):
        self.ip(1, "up")
        Prefix.objects.filter(pk=self.prefix.pk).update(auto_discover=True)
        settings = MonitoringSettings.for_tenant(self.tenant)
        settings.discovery_enabled = False
        settings.save()
        self.assertEqual(self.glance()["discovery"]["why"]["code"], "off")


class InheritedTests(_Base):
    def checks(self):
        r = self.client.get(f"/api/monitoring/prefixes/{self.prefix.pk}/checks/")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_where_each_check_comes_from(self):
        around = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/8")
        own = CheckAssignment.objects.create(
            tenant=self.tenant, template=self.web, prefix=self.prefix)
        up = CheckAssignment.objects.create(tenant=self.tenant, template=self.ping, prefix=around)
        for n in (1, 2):
            self.ip(n, "up", "up")
        CheckState.objects.filter(template=self.ping).update(assignment=up)
        CheckState.objects.filter(template=self.web).update(assignment=own)
        got = self.checks()
        self.assertEqual([a["template"]["name"] for a in got["assignments"]], ["Web login"])
        self.assertEqual([(c["template"]["name"], c["source"], c["prefix"], c["addresses"])
                          for c in got["inherited"]],
                         [("Ping", "prefix", {"id": str(around.pk), "cidr": "10.0.0.0/8"}, 2)])
        CheckState.objects.filter(template=self.ping).update(assignment=None)
        self.assertEqual(self.checks()["inherited"][0]["source"], "policy")

    def test_how_often_a_check_set_on_an_address_runs(self):
        """The state itself has no interval: it follows its assignment."""
        ip = self.ip(1, "up")
        a = CheckAssignment.objects.create(
            tenant=self.tenant, template=self.ping, ip_address=ip, schedule_mode="custom_on")
        CheckState.objects.update(assignment=a, interval_seconds=None)
        self.ping.interval_seconds = 120
        self.ping.save()

        def row():
            got = self.checks()["inherited"]
            self.assertEqual(len(got), 1, got)
            return tuple(got[0][k] for k in (
                "source", "runs_every", "schedule_mode", "varies", "address"))

        self.assertEqual(row(), ("address", 120, "custom_on", [], "10.0.0.1"))
        CheckAssignment.objects.update(overrides={"interval_seconds": 45})
        self.assertEqual(row()[1], 45)
        CheckAssignment.objects.update(schedule_mode="follow_global")
        settings = MonitoringSettings.for_tenant(self.tenant)
        settings.default_interval_seconds = 600
        settings.save()
        self.assertEqual(row()[1], 600)
        CheckAssignment.objects.update(schedule_mode="custom_off")
        self.assertEqual(row()[1:4], (None, "custom_off", []))
        # Another address has it on another interval: one row, and it says so.
        other = CheckAssignment.objects.create(
            tenant=self.tenant, template=self.ping, ip_address=self.ip(2, "up"),
            schedule_mode="custom_on")
        CheckState.objects.filter(target_ip=other.ip_address).update(
            assignment=other, interval_seconds=None)
        self.assertEqual(row(), ("address", None, None, ["interval", "schedule"], None))

    def test_a_prefix_the_reader_may_not_view_is_not_named(self):
        around = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/8")
        up = CheckAssignment.objects.create(tenant=self.tenant, template=self.ping, prefix=around)
        self.ip(1, "up")
        CheckState.objects.update(assignment=up)
        user = User.objects.create_user("ann", password="x")
        UserProfile.objects.create(user=user, role="custom").tenants.add(self.tenant)
        for kind, only in (("prefix", {"cidr": "10.0.0.0/24"}), ("ipaddress", {})):
            perm = ObjectPermission.objects.create(
                name=kind, object_types=[kind], actions=["view"], constraints=only)
            perm.users.add(user)
            perm.tenants.add(self.tenant)
        self.login(user)
        got = self.checks()["inherited"]
        self.assertEqual((got[0]["source"], got[0]["prefix"]), ("prefix", None))
        self.assertNotIn(str(around.pk), str(got))
