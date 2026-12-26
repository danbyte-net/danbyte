"""Windows by its build, plain numbers for other systems, and what is said
when records could not be compared: never an all clear (#451)."""
from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APITestCase

from api.models import Application, Device, InstalledSoftware, Platform, VirtualMachine

from . import matching
from .models import (
    Cve,
    CveProduct,
    ProductMapping,
    VulnerabilityException,
    VulnerabilityMatch,
)
from .tests_msrc import Base, fact

BOTH = "CVE-2026-100223"


def ranged(vuln_id, product, end, *, vendor="microsoft", part="o"):
    cve, _ = Cve.objects.get_or_create(vuln_id=vuln_id)
    cve.configurations = [*(cve.configurations or []), {"nodes": [{"operator": "OR", "cpeMatch": [
        {"vulnerable": True, "criteria": f"cpe:2.3:{part}:{vendor}:{product}:*:*:*:*:*:*:*:*",
         "versionEndExcluding": end}]}]}]
    cve.save()
    CveProduct.objects.get_or_create(cve=cve, kind="cpe", part=part, vendor=vendor,
                                     product=product)
    return cve


class ComparisonTests(APITestCase, Base):
    def setUp(self):
        super().setUp()
        self.plat = Platform.objects.create(tenant=self.tenant, name="Server 2022", slug="s22")
        self.client.force_login(User.objects.create_superuser("root", "r@example.com", "x"))
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.pk)
        s.save()

    def map(self, product="windows_server_2022", vendor="microsoft", **kw):
        kw = kw or {"platform": self.plat}
        return ProductMapping.objects.create(tenant=self.tenant, kind="cpe", part="o",
                                             vendor=vendor, product=product, **kw)

    def host(self, version, name="other"):
        return Device.objects.create(tenant=self.tenant, name=name, site=self.site,
                                     platform=self.plat, software_version=version)

    def row(self, **q):
        return self.client.get("/api/vulnerabilities/coverage/", q).json()["results"][0]

    def tab(self, obj, path):
        return self.client.get(f"/api/{path}/{obj.pk}/vulnerabilities/").json()

    def test_a_mapped_windows_is_compared_by_its_build(self):
        ranged("CVE-2026-1", "windows_server_2022", "10.0.20348.5870")
        old, new = self.host("10.0.20348.2849", "old"), self.host("10.0.20348.5870", "new")
        none = self.host("10.0.20348", "none")
        m = self.map()
        matching.recompute(self.tenant)
        rows = VulnerabilityMatch.objects.filter(mapping=m)
        self.assertEqual({(r.device_id, r.confidence) for r in rows}, {(old.pk, "range")})
        row = self.row(platform=self.plat.pk)
        self.assertEqual((row["matched"], row["objects"], row["version_not_understood"]), (1, 3, 1))
        self.assertIsNone(row["not_compared"])
        # No vulnerability is known of the patched one; of the third nobody knows.
        self.assertEqual(self.tab(new, "devices")["not_compared"], [])
        self.assertTrue(self.tab(new, "devices")["compared"])
        said = self.tab(none, "devices")
        self.assertFalse(said["compared"])
        self.assertEqual((said["not_compared"][0]["reason"], said["not_compared"][0]["hosts"]),
                         ("version", 1))

    def test_another_build_is_no_all_clear(self):
        ranged("CVE-2026-1", "windows_server_2022", "10.0.20348.5870")
        self.host("10.0.17763.1")
        self.map()
        matching.recompute(self.tenant)
        self.assertEqual(self.row(platform=self.plat.pk)["not_compared"],
                         {"records": 1, "candidates": 1, "reason": "build"})
        # One range of several is for its own build: that one was compared.
        ranged("CVE-2026-1", "windows_server_2022", "10.0.17763.1")
        matching.recompute(self.tenant)
        self.assertIsNone(self.row(platform=self.plat.pk)["not_compared"])

    def test_other_systems(self):
        ranged("CVE-2026-2", "fortios", "7.2.6", vendor="fortinet")
        ranged("CVE-2026-3", "fortios", "7.2.6 beta", vendor="fortinet")
        old, new = self.host("v7.2.5,build1517", "old"), self.host("7.2.10", "new")
        m = self.map("fortios", "fortinet")
        matching.recompute(self.tenant)
        self.assertEqual({r.device_id for r in VulnerabilityMatch.objects.filter(mapping=m)},
                         {old.pk})
        said = self.tab(new, "devices")
        self.assertEqual(said["results"], [])
        self.assertEqual([(n["records"], n["reason"]) for n in said["not_compared"]],
                         [(1, "bounds")])
        m.version_scheme = "generic"
        m.save()
        matching.recompute(self.tenant)
        self.assertEqual(self.tab(self.plat, "platforms")["not_compared"][0]["reason"],
                         "exact_only")

    def test_nothing_mapped_is_said(self):
        bare = self.host("1.0")
        self.assertEqual(
            {k: self.tab(bare, "devices")[k] for k in ("compared", "not_compared")},
            {"compared": False, "not_compared": []})
        app = Application.objects.create(tenant=self.tenant, name="A", slug="a")
        InstalledSoftware.objects.create(tenant=self.tenant, application=app, device=bare,
                                         version="1.0")
        self.assertFalse(self.tab(app, "applications")["compared"])

    # ── both the mapping and the build ───────────────────────────────────────

    def both(self):
        for h in (self.srv, self.vm):
            h.platform = self.plat
            h.save()
        self.srv.software_version, self.vm.software_version = "10.0.20348.2849", "10.0.20348.5870"
        self.srv.save()
        self.vm.save()
        ranged(BOTH, "windows_server_2022", "10.0.20348.9999")
        ranged("CVE-2026-4", "windows_server_2022", "10.0.20348.9999")

    def test_one_row_for_a_record_and_a_host(self):
        self.both()
        matching.recompute(self.tenant)
        first = {r.pk: r.first_seen_at for r in self.open()}
        self.assertEqual({r.mapping_id for r in self.open()}, {None})
        m = self.map()
        counts = matching.recompute(self.tenant)
        # The rows of before stay, with when they were first seen.
        self.assertEqual(counts["resolved"], 0)
        rows = {(r.cve.vuln_id, r.device_id or r.virtual_machine_id): r for r in self.open()}
        self.assertEqual(len(rows), self.open().count())
        self.assertEqual({(k[0], r.via, r.mapping_id) for k, r in rows.items()
                          if k[1] == self.srv.pk},
                         {(BOTH, "os_build", m.pk), ("CVE-2026-105520", "os_build", m.pk),
                          ("CVE-2026-4", "platform", m.pk)})
        self.assertEqual({r.pk for r in rows.values()} & set(first), set(first))
        # NVD would list the patched VM; Microsoft's build says no.
        self.assertNotIn((BOTH, self.vm.pk), rows)
        self.assertIn(("CVE-2026-4", self.vm.pk), rows)
        body = self.client.get("/api/vulnerabilities/coverage/", {"platform": self.plat.pk}).json()
        self.assertEqual(body["windows"], {"hosts": 2, "loaded": True})
        # An exception of the platform covers what the build says too.
        VulnerabilityException.objects.create(
            tenant=self.tenant, cve=Cve.objects.get(vuln_id=BOTH), platform=self.plat,
            status="accepted", reason="x")
        matching.recompute(self.tenant)
        self.assertIsNotNone(self.open().get(cve__vuln_id=BOTH).excepted_id)
        # Without the mapping the build's rows go on.
        m.delete()
        matching.recompute(self.tenant)
        self.assertEqual({r.pk for r in self.open()}, set(first))
        self.assertEqual({r.first_seen_at for r in self.open()}, set(first.values()))

    def test_the_platform_needs_no_mapping(self):
        self.both()
        self.assertTrue(self.tab(self.plat, "platforms")["compared"])
        CveProduct.objects.filter(kind="msrc").delete()
        self.assertFalse(self.tab(self.plat, "platforms")["compared"])
        body = self.client.get("/api/vulnerabilities/coverage/", {"platform": self.plat.pk}).json()
        self.assertEqual(body["windows"], {"hosts": 2, "loaded": False})

    def test_queries_do_not_grow(self):
        self.both()
        self.map()
        matching.recompute(self.tenant)
        self.tab(self.plat, "platforms")
        with CaptureQueriesContext(connection, ) as one:
            self.tab(self.plat, "platforms")
        for i in range(4):
            vm = VirtualMachine.objects.create(tenant=self.tenant, cluster=self.cluster,
                                               name=f"v{i}", platform=self.plat)
            fact(self.tenant, vm)
        with CaptureQueriesContext(connection) as more:
            self.tab(self.plat, "platforms")
        self.assertEqual(len(more), len(one))
