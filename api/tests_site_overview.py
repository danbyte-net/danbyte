"""The Sites overview (api.site_overview, docs/features/site-overview.md)."""
from __future__ import annotations

from datetime import timedelta

from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APITestCase

from api import site_overview
from api.models import (
    Device,
    DeviceRole,
    DeviceType,
    InventoryItem,
    IPAddress,
    Manufacturer,
    Module,
    ModuleBay,
    ModuleType,
    Platform,
    Prefix,
    Rack,
    Region,
    Site,
)
from api.test_utils import status_for
from auth_api.models import (
    ApiToken,
    ObjectPermission,
    UserProfile,
    generate_api_key,
    hash_api_key,
)
from compliance.models import ComplianceRule, ComplianceTriage
from core.models import Organization, Tenant
from monitoring.models import Alert
from planning.models import Board, Task, TaskLink
from vulnerabilities import priority as prio
from vulnerabilities import record_stats
from vulnerabilities.models import (
    Cve,
    ProductMapping,
    VulnerabilityException,
    VulnerabilityMatch,
    VulnerabilitySettings,
)

URL = "/api/sites/overview/"
ALL_TYPES = ("site", "device", "virtualmachine", "installedsoftware", "rack", "inventoryitem",
             "module", "ipaddress", "compliancerule", "task")


class _Base(APITestCase):
    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name="O", slug="o")
        cls.tenant = t = Tenant.objects.create(org=org, name="T", slug="t")
        cls.other = Tenant.objects.create(org=org, name="T2", slug="t2")
        cls.today = timezone.localdate()
        cls.region = Region.objects.create(tenant=t, name="Nord", slug="nord")
        cls.a = Site.objects.create(tenant=t, name="Aarhus", region=cls.region)
        cls.b = Site.objects.create(tenant=t, name="Billund")
        cls.mfr = Manufacturer.objects.create(tenant=t, name="C", slug="c")
        cls.dt = DeviceType.objects.create(tenant=t, manufacturer=cls.mfr, model="X", u_height=1)
        cls.role = DeviceRole.objects.create(tenant=t, name="Core", slug="core")
        cls.platform = Platform.objects.create(tenant=t, name="XE", slug="xe")
        cls.active = status_for(t)
        # Named nothing like "planned": the flag decides.
        cls.planned = status_for(t, "on-order")
        cls.planned.is_planned = True
        cls.planned.save()
        # ...and a status that is called planned without the flag is not.
        cls.unflagged = status_for(t, "planned")
        VulnerabilitySettings.objects.update_or_create(pk=1, defaults={"enabled": True})
        cls.mapping = ProductMapping.objects.create(
            tenant=t, platform=cls.platform, kind="cpe", part="o", vendor="c", product="xe")
        cls.admin = User.objects.create_superuser("root", password="x")
        UserProfile.objects.create(user=cls.admin).tenants.add(t, cls.other)

    def setUp(self):
        cache.clear()
        self.login(self.admin)

    def login(self, user):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def member(self, name, *grants):
        user = User.objects.create_user(name)
        UserProfile.objects.create(user=user).tenants.add(self.tenant)
        for i, (types, sites) in enumerate(grants):
            p = ObjectPermission.objects.create(
                name=f"{name}-{i}", object_types=list(types), actions=["view"])
            p.users.add(user)
            p.sites.set(sites)
        return user

    def device(self, name, site=None, status=None, version="1.0", **kw):
        return Device.objects.create(
            tenant=kw.pop("tenant", self.tenant), name=name, site=site or self.a,
            device_type=kw.pop("device_type", self.dt), role=self.role,
            status=status or self.active, software_version=version, **kw)

    def match(self, device, n, priority="low", excepted=None):
        cve, _ = Cve.objects.get_or_create(vuln_id=f"CVE-2026-{n:04d}",
                                           defaults={"cvss_score": 7})
        now = timezone.now()
        m = VulnerabilityMatch.objects.create(
            tenant=self.tenant, cve=cve, device=device, via="platform", mapping=self.mapping,
            confidence="exact", priority=priority, rank=prio.RANK[priority], cvss_score=7,
            first_seen_at=now, last_seen_at=now, excepted=excepted)
        record_stats.refresh(self.tenant.pk)
        return m

    def alert(self, device, octet, severity="critical", site=True, **kw):
        prefix, _ = Prefix.objects.get_or_create(
            tenant=self.tenant, cidr=f"10.{device.site.name == 'Aarhus' and 1 or 2}.0.0/24",
            defaults={"site": device.site, "status": self.active})
        ip = IPAddress.objects.create(
            tenant=self.tenant, ip_address=f"{prefix.cidr.rsplit('.', 1)[0]}.{octet}",
            prefix=prefix, status=self.active, assigned_device=device)
        IPAddress.objects.filter(pk=ip.pk).update(site=device.site if site else None)
        return Alert.objects.create(
            tenant=self.tenant, target_ip=ip, kind="icmp", dedup_key=str(ip.pk),
            severity=severity, check_status="down", status="firing", **kw)

    def overview(self, **extra):
        res = self.client.get(URL, **extra)
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()

    def rows(self, **extra):
        return {r["name"]: r for r in self.overview(**extra)["results"]}

    def codes(self, row):
        return [(r["code"], r["count"]) for r in row["risk"]["reasons"]]

    def count(self, url, **params):
        res = self.client.get(url, params)
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()["count"]


class ScopeTests(_Base):
    """``?site=`` and ``?region=``, as a dashboard's scope names them."""

    def names(self, **params):
        res = self.client.get(URL, params)
        self.assertEqual(res.status_code, 200, res.content)
        return sorted(r["name"] for r in res.json()["results"])

    def test_sites_and_regions_with_their_sub_regions(self):
        below = Region.objects.create(tenant=self.tenant, name="Vest", slug="vest",
                                      parent=self.region)
        Site.objects.create(tenant=self.tenant, name="Esbjerg", region=below)
        self.assertEqual(self.names(), ["Aarhus", "Billund", "Esbjerg"])
        self.assertEqual(self.names(site=self.b.pk), ["Billund"])
        self.assertEqual(self.names(region=self.region.pk), ["Aarhus", "Esbjerg"])
        self.assertEqual(self.names(region=below.pk, site=self.b.pk), ["Billund", "Esbjerg"])

    def test_the_numbers_are_those_of_the_whole_page(self):
        # The lists' helpers read ?site= and ?source= as filters of their own.
        self.device("old", site=self.a, warranty_end=self.today - timedelta(days=1))
        InventoryItem.objects.create(site=self.b, name="psu")
        whole = self.client.get(URL).json()["results"]
        for params in ({"site": f"{self.a.pk},{self.b.pk}"}, {"source": "os"}):
            got = self.client.get(URL, params)
            self.assertEqual((got.status_code, got.json()["results"]), (200, whole))
        one = self.client.get(URL, {"site": self.b.pk}).json()["results"]
        self.assertEqual(one, [r for r in whole if r["id"] == str(self.b.pk)])

    def test_it_never_adds_a_site(self):
        abroad = Region.objects.create(tenant=self.other, name="Abroad", slug="abroad")
        theirs = Site.objects.create(tenant=self.other, name="Theirs", region=abroad)
        self.assertEqual(self.names(site=theirs.pk), [])
        self.assertEqual(self.names(region=abroad.pk), [])
        self.login(self.member("bo", (ALL_TYPES, [self.a])))
        self.assertEqual(self.names(site=self.b.pk), [])

    def test_a_bad_id_is_a_400(self):
        self.assertEqual(self.client.get(URL, {"region": "north"}).status_code, 400)


class ArrivingDateTests(_Base):
    def test_the_date_is_only_of_what_the_reader_may_view(self):
        late, due = self.today - timedelta(days=3), self.today + timedelta(days=5)
        self.device("p1", status=self.planned, expected_on=late)
        InventoryItem.objects.create(site=self.a, name="psu", status=self.planned,
                                     expected_on=due)
        # A date left on something installed says nothing.
        self.device("d1", site=self.b, expected_on=late)
        self.assertEqual(self.rows()["Aarhus"]["arriving"]["first_expected_on"], str(late))
        self.assertIsNone(self.rows()["Billund"]["arriving"]["first_expected_on"])
        self.login(self.member("parts", (("site", "inventoryitem"), [])))
        self.assertEqual(self.rows()["Aarhus"]["arriving"]["first_expected_on"], str(due))


class CountTests(_Base):
    def test_counts_and_planned_equipment(self):
        rack = Rack.objects.create(tenant=self.tenant, name="r1", site=self.a, u_height=10,
                                   status=self.active)
        coming = Rack.objects.create(tenant=self.tenant, name="r2", site=self.a, u_height=40,
                                     status=self.planned)
        self.device("d1", rack=rack, position=1)
        self.device("d2", rack=rack, position=3, version="")
        self.device("d3", status=self.unflagged)
        self.device("p1", status=self.planned, rack=rack, position=5,
                    expected_on=self.today - timedelta(days=1))
        self.device("p2", status=self.planned, rack=coming, position=1,
                    expected_on=self.today + timedelta(days=1))
        Device.objects.filter(name="d3").update(status=None)  # no status is installed
        for name, status in (("s1", self.active), ("s2", None), ("s3", self.planned)):
            InventoryItem.objects.create(site=self.a, name=name, status=status)
        InventoryItem.objects.create(device=Device.objects.get(name="d1"), name="psu",
                                     status=self.planned,
                                     expected_on=self.today - timedelta(days=9))
        bay = ModuleBay.objects.create(device=Device.objects.get(name="d1"), name="1")
        mt = ModuleType.objects.create(tenant=self.tenant, manufacturer=self.mfr, name="LC")
        Module.objects.create(device=bay.device, module_bay=bay, module_type=mt,
                              status=self.planned)

        data = self.overview()
        row = next(r for r in data["results"] if r["name"] == "Aarhus")
        self.assertEqual(row["region"]["name"], "Nord")
        self.assertEqual((row["devices"], row["devices_planned"]), (3, 2))
        self.assertEqual((row["racks"], row["racks_planned"]), (1, 1))
        self.assertEqual(row["capacity"], {"used": 2, "total": 10, "pct": 20.0})
        self.assertNotIn("capacity", row["linked"])  # its tab counts the planned ones
        self.assertEqual(row["arriving"],
                         {"devices": 2, "parts": 3, "late_devices": 1, "late_parts": 1,
                          # The PSU's: the earliest of both.
                          "first_expected_on": str(self.today - timedelta(days=9))})
        self.assertEqual((row["stock"], row["stock_planned"]), (2, 1))
        self.assertEqual(row["coverage"], {"known": 2, "total": 3})
        self.assertTrue(data["planned_devices_marked"])
        self.assertEqual(data["installed_rack_statuses"], [str(self.active.pk)])

        # Each number is the linked list's.
        a = str(self.a.pk)
        table = {"view": "table", "f_site": a}
        self.assertEqual(self.count("/api/devices/", **table, f_expected_on="__none__"), 3)
        self.assertEqual(self.count("/api/devices/", **table, f_expected_on="due,late"), 2)
        self.assertEqual(self.count("/api/devices/", **table, f_expected_on="late"), 1)
        self.assertEqual(
            self.count("/api/racks/", **table,
                       f_status=",".join(data["installed_rack_statuses"])), 1)
        self.assertEqual(self.count("/api/inventory/", f_site=a, f_expected_on="due,late"), 3)
        self.assertEqual(self.count("/api/inventory/", f_site=a, f_expected_on="late"), 1)
        self.assertEqual(self.count("/api/inventory/", f_site=a, f_home="stock",
                                    f_expected_on="__none__"), 2)
        self.assertEqual(self.count("/api/devices/", **table, f_expected_on="__none__",
                                    f_software_version="__none__"), 1)

    def test_no_planned_status_gives_no_arriving_devices(self):
        self.planned.is_planned = False
        self.planned.save()
        self.device("d1", status=self.planned)
        data = self.overview()
        self.assertFalse(data["planned_devices_marked"])
        row = next(r for r in data["results"] if r["name"] == "Aarhus")
        self.assertIsNone(row["arriving"]["devices"])
        self.assertEqual(row["devices"], 1)

    def test_capacity_counts_as_the_rack_does(self):
        tall = DeviceType.objects.create(tenant=self.tenant, manufacturer=self.mfr, name="4U", model="4U",
                                         u_height=4)
        zero = DeviceType.objects.create(tenant=self.tenant, manufacturer=self.mfr, name="0U", model="0U",
                                         u_height=0)
        skip = DeviceType.objects.create(tenant=self.tenant, manufacturer=self.mfr, name="S", model="S",
                                         u_height=2, exclude_from_utilization=True)
        rack = Rack.objects.create(tenant=self.tenant, name="r", site=self.a, u_height=12)
        self.device("a", rack=rack, position=1, device_type=tall, face="front")
        self.device("b", rack=rack, position=4, face="rear")  # shares U4
        self.device("c", rack=rack, position=6, device_type=zero)
        self.device("d", rack=rack, position=8, device_type=skip)
        self.device("e", rack=rack)  # not placed
        row = self.rows()["Aarhus"]
        self.assertEqual((row["capacity"]["used"], row["capacity"]["total"]), (4, 12))
        self.assertIn("capacity", row["linked"])
        tab = self.client.get(f"/api/sites/{self.a.pk}/capacity/").json()["totals"]
        self.assertEqual((tab["u_used"], tab["u_height"]), (4, 12))

    def test_open_tasks(self):
        d = self.device("d")
        board = Board.objects.create(tenant=self.tenant, name="B", slug="b")
        if not board.statuses.exists():
            board.statuses.create(tenant=self.tenant, name="To do", semantic_group="unstarted")
            board.statuses.create(tenant=self.tenant, name="Done", semantic_group="completed")
        todo = board.statuses.exclude(
            semantic_group__in=("completed", "cancelled")).first()
        done = board.statuses.filter(semantic_group="completed").first()
        for title, status in (("one", todo), ("two", done)):
            task = Task.objects.create(tenant=self.tenant, board=board, status=status,
                                       title=title)
            for label, oid in (("api.device", d.pk), ("api.site", self.a.pk)):
                TaskLink.objects.create(tenant=self.tenant, task=task, object_type=label,
                                        object_id=oid, object_site_id=self.a.pk)
        self.assertEqual(self.rows()["Aarhus"]["tasks"], 1)
        self.assertEqual(self.rows()["Billund"]["tasks"], 0)
        # A reader who may not view what it is linked to does not count it.
        self.login(self.member("t", (("site", "task"), ())))
        self.assertEqual(self.rows()["Aarhus"]["tasks"], 1)  # through the site
        self.login(self.member("t2", (("site", "task"), [self.b])))
        self.assertEqual(self.rows()["Billund"]["tasks"], 0)

    def test_the_working_site_does_not_narrow_it(self):
        self.device("a1")
        self.device("b1", site=self.b)
        res = self.client.put("/api/working-site/", {"site": str(self.a.pk)}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        InventoryItem.objects.create(site=self.b, name="x")
        row = self.rows()["Billund"]
        self.assertEqual((row["devices"], row["stock"]), (1, 1))
        # The links name their site, which wins over the working site.
        self.assertEqual(self.count("/api/devices/", view="table", f_site=str(self.b.pk)), 1)


class RiskTests(_Base):
    def test_low_no_data_and_sorting(self):
        self.device("a")
        data = self.overview()
        self.assertEqual([(r["name"], r["risk"]["level"]) for r in data["results"]],
                         [("Aarhus", "low"), ("Billund", "no_data")])
        self.assertEqual(self.codes(data["results"][1]), [("no_devices", None)])
        self.match(self.device("b", site=self.b), 1, "fix_first")
        data = self.overview()["results"]
        self.assertEqual([r["name"] for r in data], ["Billund", "Aarhus"])
        # Same level: the one with more to fix first leads.
        for n in (2, 3):
            self.match(Device.objects.get(name="a"), n, "fix_first")
        self.assertEqual([r["name"] for r in self.overview()["results"]],
                         ["Aarhus", "Billund"])

    def test_distinct_cves_exceptions_and_links(self):
        d1, d2 = self.device("a"), self.device("b")
        for d in (d1, d2):
            self.match(d, 1, "fix_first")
            self.match(d, 2, "high")
        row = self.rows()["Aarhus"]
        self.assertEqual((row["cves"], row["fix_first"]), (2, 1))
        self.assertEqual(self.codes(row), [("fix_first", 1), ("high_cves", 1)])
        self.assertEqual(row["risk"]["level"], "high")
        a = str(self.a.pk)
        self.assertEqual(self.count("/api/vulnerabilities/", site=a), 2)
        self.assertEqual(self.count("/api/vulnerabilities/", site=a, priority="fix_first"), 1)
        self.assertEqual(self.count("/api/vulnerabilities/", site=a, priority="high"), 1)
        self.assertLessEqual({"cves", "fix_first", "high_cves"}, set(row["linked"]))
        VulnerabilityException.objects.create(
            tenant=self.tenant, cve=Cve.objects.get(vuln_id="CVE-2026-0001"), reason="x")
        record_stats.refresh(self.tenant.pk)
        row = self.rows()["Aarhus"]
        self.assertEqual((row["cves"], row["fix_first"], row["risk"]["level"]), (1, 0, "medium"))

    def test_planned_hosts_raise_nothing(self):
        d = self.device("live")
        p = self.device("coming", status=self.planned,
                        warranty_end=self.today + timedelta(days=5))
        self.match(p, 1, "fix_first")
        self.match(p, 2, "low")
        self.match(d, 2, "low")
        self.alert(p, 5)
        ComplianceRule.objects.create(
            tenant=self.tenant, name="R", object_types=["device"], check_type="expression",
            severity="critical",
            condition={"kind": "cmp", "field": "name", "cmp": "=", "value": "live"})
        for who in (self.admin, self.member("m", (ALL_TYPES, [self.a]))):
            with self.subTest(who=who.username):
                self.login(who)
                row = self.rows()["Aarhus"]
                self.assertEqual((row["cves"], row["fix_first"]), (1, 0))
                self.assertEqual((row["alerts"], row["ending"]), (0, 0))
                self.assertEqual(row["risk"], {"level": "low", "reasons": []})
                # The list counts the planned device's too: no link.
                self.assertNotIn("cves", row["linked"])

    def test_alerts(self):
        d = self.device("a")
        self.alert(d, 5, "warning")
        row = self.rows()["Aarhus"]
        self.assertEqual((row["alerts"], row["risk"]["level"]), (1, "low"))
        self.alert(d, 6)
        self.alert(d, 7, notify_state="explained")
        row = self.rows()["Aarhus"]
        self.assertEqual(row["alerts"], 2)
        self.assertEqual(self.codes(row), [("critical_alerts", 1)])
        self.assertEqual(row["risk"]["level"], "high")
        self.assertIn("alerts", row["linked"])
        got = self.client.get("/api/monitoring/alerts/", {
            "site": str(self.a.pk), "explained": "exclude"}).json()["results"]
        self.assertEqual(len(got), 2)
        # An address placed only by its prefix counts, but its list can't find it.
        self.alert(d, 8, site=False)
        row = self.rows()["Aarhus"]
        self.assertEqual(row["alerts"], 3)
        self.assertNotIn("alerts", row["linked"])

    def test_lifecycle(self):
        soon = self.today + timedelta(days=30)
        self.device("a", warranty_end=soon)
        row = self.rows()["Aarhus"]
        self.assertEqual((row["ending"], row["risk"]["level"]), (1, "medium"))
        self.assertEqual(self.codes(row), [("ending", 1)])
        a = str(self.a.pk)
        self.assertEqual(self.count("/api/lifecycle/", f_site=a, f_window="90"), 1)
        Device.objects.update(warranty_end=self.today - timedelta(days=30))
        row = self.rows()["Aarhus"]
        self.assertEqual((self.codes(row), row["risk"]["level"]),
                         ([("past_coverage", 1)], "medium"))
        DeviceType.objects.update(end_of_support=self.today - timedelta(days=1))
        row = self.rows()["Aarhus"]
        self.assertEqual((self.codes(row), row["risk"]["level"]),
                         ([("past_support", 1), ("past_coverage", 1)], "high"))
        self.assertEqual(self.count("/api/lifecycle/", f_site=a, f_window="past",
                                    f_source="hardware,os"), 1)

    def rule(self, severity="critical"):
        return ComplianceRule.objects.create(
            tenant=self.tenant, name=severity, object_types=["device"], severity=severity,
            check_type="expression",
            condition={"kind": "cmp", "field": "name", "cmp": "=", "value": "ok"})

    def test_compliance(self):
        d = self.device("a")
        self.rule("warning")
        self.assertEqual(self.rows()["Aarhus"]["risk"]["level"], "low")
        rule = self.rule()
        row = self.rows()["Aarhus"]
        self.assertEqual((self.codes(row), row["risk"]["level"]), ([("violations", 1)], "medium"))
        # Acknowledged is dealt with, and reading clears no acknowledgement.
        ComplianceTriage.objects.create(tenant=self.tenant, rule=rule, object_type="device",
                                        object_id=d.pk, acknowledged_at=timezone.now())
        Device.objects.filter(pk=d.pk).update(name="ok")
        self.assertEqual(self.rows()["Aarhus"]["risk"]["level"], "low")
        self.assertTrue(ComplianceTriage.objects.filter(object_id=d.pk).exists())

    def test_compliance_checks_run_in_python(self):
        self.device("a")
        self.device("p", status=self.planned)
        ComplianceRule.objects.create(
            tenant=self.tenant, name="serial", object_types=["device"], severity="critical",
            check_type="required", field="serial_number")
        row = self.rows()["Aarhus"]
        self.assertEqual(self.codes(row), [("violations", 1)])
        self.assertNotIn("violations", row["linked"])  # the list has the planned one too
        Device.objects.filter(name="p").delete()
        self.assertIn("violations", self.rows()["Aarhus"]["linked"])

    def test_capacity_over_the_critical_threshold(self):
        rack = Rack.objects.create(tenant=self.tenant, name="r", site=self.a, u_height=2)
        self.device("a", rack=rack, position=1)
        self.device("b", rack=rack, position=2)
        row = self.rows()["Aarhus"]
        self.assertEqual((self.codes(row), row["risk"]["level"]), ([("capacity", 100.0)],
                                                                   "medium"))

    def test_few_known_versions(self):
        for i in range(4):
            self.device(f"d{i}", version="1" if i < 1 else "")
        row = self.rows()["Aarhus"]
        self.assertEqual(row["risk"]["level"], "no_data")
        self.assertEqual(self.codes(row), [("few_versions", 3)])
        Device.objects.filter(name="d1").update(software_version="2")  # exactly the limit
        self.assertEqual(site_overview.MIN_VERSION_COVERAGE_PCT, 50)
        self.assertEqual(self.rows()["Aarhus"]["risk"]["level"], "low")

    def test_vulnerability_checking_off(self):
        self.match(self.device("a"), 1, "fix_first")
        VulnerabilitySettings.objects.update(enabled=False)
        data = self.overview()
        row = next(r for r in data["results"] if r["name"] == "Aarhus")
        self.assertFalse(data["vulnerabilities_enabled"])
        self.assertIsNone(row["cves"])
        self.assertIsNone(row["fix_first"])
        self.assertEqual((row["risk"]["level"], self.codes(row)),
                         ("no_data", [("vulnerabilities_off", None)]))
        self.alert(Device.objects.get(name="a"), 9)
        self.assertEqual(self.rows()["Aarhus"]["risk"]["level"], "high")


class AccessTests(_Base):
    def setUp(self):
        super().setUp()
        self.da, self.db = self.device("a"), self.device("b", site=self.b)
        for d in (self.da, self.db):
            self.match(d, 1, "fix_first")
            self.alert(d, 5)
        Rack.objects.create(tenant=self.tenant, name="ra", site=self.a)

    def test_site_limited_reader(self):
        self.login(self.member("m", (ALL_TYPES, [self.a])))
        rows = self.rows()
        self.assertEqual(set(rows), {"Aarhus"})
        self.assertEqual((rows["Aarhus"]["devices"], rows["Aarhus"]["cves"],
                          rows["Aarhus"]["alerts"]), (1, 1, 1))

    def test_a_type_limited_to_one_site_has_no_number_elsewhere(self):
        self.login(self.member("m", (("site",), ()), (("device",), [self.a]),
                               (("rack",), ())))
        rows = self.rows()
        self.assertEqual(set(rows), {"Aarhus", "Billund"})
        self.assertEqual(rows["Aarhus"]["devices"], 1)
        b = rows["Billund"]
        self.assertEqual((b["devices"], b["cves"], b["coverage"], b["ending"]),
                         (None, None, None, None))
        self.assertEqual(self.codes(b), [("not_visible", None)])

    def test_no_view_on_a_type_gives_no_number_and_no_hint(self):
        self.login(self.member("m", (("site", "rack"), ())))
        row = self.rows()["Aarhus"]
        self.assertEqual(row["racks"], 1)
        for key in ("devices", "cves", "fix_first", "alerts", "ending", "stock", "tasks",
                    "coverage"):
            self.assertIsNone(row[key], key)
        self.assertEqual(row["arriving"], {"devices": None, "parts": None, "late_devices": 0,
                                           "late_parts": 0, "first_expected_on": None})
        self.assertEqual(row["risk"], {"level": "no_data", "reasons": [
            {"code": "not_visible", "level": "no_data", "count": None, "linked": False}]})
        self.assertNotIn("cve", str(row["linked"]))

    def test_reasons_follow_the_grants(self):
        self.login(self.member("m", (("site", "ipaddress"), ())))
        self.assertEqual(self.codes(self.rows()["Aarhus"]), [("critical_alerts", 1)])
        self.login(self.member("n", (("site", "device"), ())))
        self.assertEqual(self.codes(self.rows()["Aarhus"]), [("fix_first", 1)])

    def test_stored_rows_only_for_who_sees_every_match(self):
        from vulnerabilities.models import VulnerabilityMatchGroup

        VulnerabilityMatchGroup.objects.update(priority="low")
        self.assertEqual(self.rows()["Aarhus"]["fix_first"], 0)  # the admin reads them
        self.login(self.member("m", (("site", "device"), ())))
        self.assertEqual(self.rows()["Aarhus"]["fix_first"], 1)

    def test_tenant_isolation(self):
        foreign = Site.objects.create(tenant=self.other, name="Foreign")
        Device.objects.create(tenant=self.other, name="f", site=foreign)
        self.assertEqual(set(self.rows()), {"Aarhus", "Billund"})
        s = self.client.session
        s["current_tenant_id"] = str(self.other.id)
        s.save()
        rows = self.rows()
        self.assertEqual(set(rows), {"Foreign"})
        self.assertEqual((rows["Foreign"]["devices"], rows["Foreign"]["cves"]), (1, 0))

    def test_token_reads_as_its_user(self):
        user = self.member("m", (ALL_TYPES, [self.a]))
        key = generate_api_key()
        ApiToken.objects.create(user=user, tenant=self.tenant, name="t",
                                key_hash=hash_api_key(key), prefix=key[:11])
        self.login(user)
        session = self.overview()["results"]
        self.client.logout()
        self.assertEqual(self.overview(HTTP_AUTHORIZATION=f"Token {key}")["results"], session)

    def test_needs_site_view(self):
        self.login(self.member("m", (("device",), ())))
        self.assertEqual(self.client.get(URL).status_code, 403)
        self.client.logout()
        self.assertIn(self.client.get(URL).status_code, (401, 403))


class QueryCountTests(_Base):
    def fill(self, start, n):
        for i in range(start, start + n):
            site = Site.objects.create(tenant=self.tenant, name=f"S{i}")
            rack = Rack.objects.create(tenant=self.tenant, name="r", site=site)
            d = self.device(f"d{i}", site=site, rack=rack, position=1)
            self.device(f"p{i}", site=site, status=self.planned)
            self.match(d, i, "fix_first")
            InventoryItem.objects.create(site=site, name="x")
            IPAddress.objects.create(
                tenant=self.tenant, ip_address=f"10.9.{i}.1", status=self.active,
                prefix=Prefix.objects.create(tenant=self.tenant, cidr=f"10.9.{i}.0/24",
                                             site=site, status=self.active))

    def measure(self):
        cache.clear()
        with CaptureQueriesContext(connection, ) as ctx:
            rows = self.overview()["results"]
        return len(rows), len(ctx)

    def test_same_queries_for_3_and_30_sites(self):
        ComplianceRule.objects.create(
            tenant=self.tenant, name="R", object_types=["device"], check_type="expression",
            severity="critical",
            condition={"kind": "cmp", "field": "name", "cmp": "=", "value": "x"})
        Site.objects.all().delete()
        self.fill(0, 3)
        member = self.member("m", (ALL_TYPES, ()))
        limited = self.member("l", (ALL_TYPES, list(Site.objects.all())))
        users = (self.admin, member, limited)
        before = []
        for u in users:
            self.login(u)
            self.measure()
            before.append(self.measure())
        self.fill(3, 27)
        limited_perm = ObjectPermission.objects.get(name="l-0")
        limited_perm.sites.set(Site.objects.all())
        for u, (n3, q3) in zip(users, before, strict=True):
            with self.subTest(user=u.username):
                self.login(u)
                n30, q30 = self.measure()
                self.assertEqual((n3, n30), (3, 30))
                self.assertEqual(q3, q30)
                self.assertLessEqual(q30, 60)
