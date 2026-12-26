"""Versions a service scan read from a banner: labelled, judged by the
distribution's advisories where the banner names its package, and never a
reason to call someone."""
from __future__ import annotations

from importlib import import_module

from django.apps import apps
from django.contrib.auth.models import User
from django.test import SimpleTestCase, override_settings
from rest_framework.test import APIClient

from api.models import Application, Device, InstalledSoftware
from auth_api.models import ObjectPermission, UserProfile
from compliance.models import ComplianceRule
from compliance.vuln_rule import VulnIndex
from discovery.banner_builds import package_url
from discovery.models import HostPackage

from . import evaluate, fetch, matching, notifications, products, versions, vex
from .models import ProductMapping, VulnerabilityHostStat, VulnerabilityMatch, VulnerabilityPolicy
from .tests_matching import make_cve
from .tests_package_matching import Base as PackageBase
from .tests_package_matching import pkg

DEBIAN = "pkg:deb/debian/openssh@1%3A8.4p1-5%2Bdeb11u7?distro=debian-11"
KEY = ("purl", "", "deb", "debian/openssh")


def ssh(end):
    return [{"nodes": [{"operator": "OR", "cpeMatch": [{
        "vulnerable": True, "criteria": "cpe:2.3:a:openbsd:openssh:*:*:*:*:*:*:*:*",
        "versionEndExcluding": end}]}]}]


def debian(release, fixed):
    return {"DSA-1": {"affected": [{
        "package": "debian/openssh", "purl_type": "deb", "ecosystem": f"Debian:{release}",
        "versions": [], "ranges": [{"type": "ECOSYSTEM", "events": [
            {"introduced": "0"}, *([{"fixed": fixed}] if fixed else [])]}]}]}}


class PackageUrlTests(SimpleTestCase):
    def test_the_banner_names_the_package(self):
        for banner, url in (
                ("SSH-2.0-OpenSSH_8.4p1 Debian-5+deb11u7", DEBIAN),
                ("SSH-2.0-OpenSSH_10.2p1 Ubuntu-2ubuntu3.8",
                 "pkg:deb/ubuntu/openssh@1%3A10.2p1-2ubuntu3.8"),
                ("SSH-2.0-OpenSSH_9.2p1 Debian-2", "pkg:deb/debian/openssh@1%3A9.2p1-2"),
                ("SSH-2.0-OpenSSH_for_Windows_9.5", ""),
                ("SSH-2.0-OpenSSH_9.6", ""), ("nginx/1.28.3 (Ubuntu)", ""), ("", "")):
            self.assertEqual(package_url(banner), url, banner)


class PatchLevelTests(SimpleTestCase):
    def key(self, text):
        return versions.parse(text, "semver")

    def test_a_patch_level_is_read_and_follows_its_version(self):
        order = ["9.2p1", "9.3", "9.3p1", "9.3p2", "9.3p10", "9.4"]
        for a, b in zip(order, order[1:], strict=False):
            self.assertLess(versions.compare(self.key(a), self.key(b)), 0, (a, b))

    def test_the_update_of_a_cpe_is_that_patch_level(self):
        conf = [{"nodes": [{"operator": "OR", "cpeMatch": [{
            "vulnerable": True, "criteria": "cpe:2.3:a:openbsd:openssh:9.3:p1:*:*:*:*:*:*"}]}]}]
        for version, hit in (("9.3p1", "exact"), ("9.3p2", None), ("9.3", None)):
            t = evaluate.Target(kind="cpe", part="a", vendor="openbsd", product="openssh",
                                scheme="semver", version=version)
            self.assertEqual(evaluate.match_nvd(conf, t)[0], hit, version)


@override_settings(DISCOVERY_ENABLED=True)
class BannerBase(PackageBase):
    def setUp(self):
        super().setUp()
        self.app = Application.objects.create(tenant=self.tenant, name="OpenSSH", slug="openssh")
        self.mapping = ProductMapping.objects.create(
            tenant=self.tenant, application=self.app, part="a", vendor="openbsd",
            product="openssh")
        self.host = Device.objects.create(tenant=self.tenant, name="h", site=self.site)
        self.a = make_cve("CVE-2023-0001", ssh("9.3"), score="9.8", kev=True)

    def install(self, **kw):
        kw = {"version": "8.4p1", "version_source": "banner", "source": "discovery", **kw}
        return InstalledSoftware.objects.create(tenant=self.tenant, application=self.app,
                                                device=self.host, **kw)

    def found(self):
        matching.recompute(self.tenant)
        return {m.cve.vuln_id: m.confidence for m in self.open().filter(device=self.host)}


class BannerMatchTests(BannerBase):
    def test_it_says_that_the_version_is_from_a_banner(self):
        inst = self.install()
        self.assertEqual(self.found(), {"CVE-2023-0001": "banner"})
        r = matching.recompute(self.tenant)
        self.assertEqual(r["unchanged"] > 0, True)
        # Once a person sets the version it is theirs.
        inst.version = "8.5p1"
        inst.save()
        inst.refresh_from_db()
        self.assertEqual(inst.version_source, "")
        self.assertEqual(self.found(), {"CVE-2023-0001": "range"})

    def test_another_edit_keeps_it(self):
        inst = self.install()
        inst.description = "x"
        inst.save()
        inst.refresh_from_db()
        self.assertEqual(inst.version_source, "banner")

    def test_the_distribution_decides_what_it_names(self):
        self.install(purl=DEBIAN)
        # Without its advisories: by the version, and labelled.
        self.assertEqual(self.found(), {"CVE-2023-0001": "banner"})
        # Fixed in 5+deb11u2, which the upstream version does not show.
        self.a.osv = debian("11", "1:8.4p1-5+deb11u2")
        self.a.save()
        self.a.products.get_or_create(kind="purl", vendor="deb", product="debian/openssh")
        self.assertEqual(self.found(), {})
        # Not fixed there yet, and one it does not name.
        self.a.osv = debian("11", "1:8.4p1-5+deb11u9")
        self.a.save()
        make_cve("CVE-2023-0002", ssh("9.0"))
        self.assertEqual(self.found(), {"CVE-2023-0001": "range", "CVE-2023-0002": "banner"})

    def test_a_record_the_distribution_files_under_its_own_id(self):
        """As OSV has them: DEBIAN-CVE-…, not the CVE."""
        self.install(purl=DEBIAN)
        make_cve("DEBIAN-CVE-2023-0001", osv=debian("11", "1:8.4p1-5+deb11u2"))
        self.assertEqual(self.found(), {})

    def test_the_package_on_the_host_decides(self):
        self.install()
        pkg(self.tenant, self.host, "openssh-server", "1:8.4p1-5+deb11u7", source="openssh",
            ecosystem="Debian:11")
        self.assertEqual(self.found(), {})
        HostPackage.objects.filter(device=self.host).delete()
        self.assertEqual(self.found(), {"CVE-2023-0001": "banner"})

    def test_nobody_is_notified(self):
        VulnerabilityPolicy.objects.update_or_create(
            tenant=self.tenant, defaults={"notify_on": ["fix_first", "critical", "kev"],
                                          "notify_enabled": True})
        inst = self.install()
        self.found()
        self.assertEqual(notifications.claim(self.tenant), [])
        inst.version = "8.5p1"
        inst.save()
        self.found()
        self.assertEqual(len(notifications.claim(self.tenant)), 1)

    def test_the_named_package_is_asked_for(self):
        self.assertNotIn(KEY, products.tracked().keys)
        self.install(purl=DEBIAN)
        self.assertIn(KEY, products.tracked().keys)
        self.assertEqual(fetch.package_releases()[KEY], {("debian", "11")})

    def test_what_was_accepted_before_is_marked(self):
        old = self.install(version_source="")
        kept = InstalledSoftware.objects.create(
            tenant=self.tenant, application=self.app, device=self.d11, version="9.2p1",
            observed_version="9.2p1", source="discovery")
        mine = InstalledSoftware.objects.create(
            tenant=self.tenant, application=self.app, device=self.d12, version="9.2p1")
        import_module("api.migrations.0326_banner_versions").mark(apps, None)
        for inst, source in ((old, "banner"), (kept, ""), (mine, "")):
            inst.refresh_from_db()
            self.assertEqual(inst.version_source, source)


@override_settings(DISCOVERY_ENABLED=True)
class VersionOnlyCountTests(BannerBase):
    """They stand beside the counts, never in them: for a reader of
    everything (the stored counts) and for one bound to a site (the matches)."""

    def readers(self):
        su = User.objects.create_superuser("root", password="x")
        ed = User.objects.create_user("ed", password="x")
        UserProfile.objects.create(user=ed, role="custom").tenants.add(self.tenant)
        for slug in ("device", "installedsoftware"):
            perm = ObjectPermission.objects.create(name=slug, object_types=[slug],
                                                   actions=["view"])
            perm.users.add(ed)
            perm.tenants.add(self.tenant)
            perm.sites.add(self.site)
        for user in (su, ed):
            c = APIClient()
            c.force_login(user)
            s = c.session
            s["current_tenant_id"] = str(self.tenant.pk)
            s.save()
            yield user.username, c

    def row(self, client, url, pk):
        return next(r for r in client.get(url).data["results"] if r["id"] == str(pk))

    def test_only_by_version(self):
        self.install()
        matching.recompute(self.tenant)
        VulnerabilityMatch.objects.exclude(device=self.host).delete()
        matching.record_stats.refresh(self.tenant.pk)
        self.assertEqual(
            VulnerabilityHostStat.objects.values_list("rank", "open_records", "version_only",
                                                      "kev", "max_cvss").get(device=self.host),
            (4, 0, 1, False, None))
        for who, c in self.readers():
            with self.subTest(who):
                row = self.row(c, "/api/devices/?view=table", self.host.pk)
                self.assertEqual(row["vulnerabilities"], {
                    "open": 0, "priority": "", "kev": False, "version_only": 1})
                s = c.get(f"/api/devices/{self.host.pk}/").data["vulnerability_summary"]
                self.assertEqual((s["open"], s["worst_severity"], s["max_cvss"], s["kev"],
                                  s["version_only"]), (0, "", None, 0, 1))
                ids = {r["id"] for r in c.get("/api/devices/?vuln_kev=true").data["results"]}
                self.assertNotIn(str(self.host.pk), ids)
                # The lists: left out, counted in the rail, there when asked for.
                for url in ("/api/vulnerabilities/", "/api/vulnerabilities/matches/"):
                    self.assertEqual(c.get(url).data["count"], 0, url)
                    facets = c.get(f"{url}facets/").data["facets"]
                    self.assertEqual([(f["value"], f["count"]) for f in facets["confidence"]],
                                     [("banner", 1)], url)
                    self.assertEqual(facets["priority"], [], url)
                    self.assertEqual(c.get(f"{url}?f_confidence=banner").data["count"], 1, url)
                own = f"/api/devices/{self.host.pk}/vulnerabilities/"
                self.assertEqual(c.get(own).data["count"], 0)
                self.assertEqual(c.get(f"{own}?confidence=banner").data["count"], 1)
                s = c.get("/api/vulnerabilities/summary/").data
                self.assertEqual((s["records"], s["devices"], s["kev"], s["version_only"],
                                  s["version_only_records"]), (0, 0, 0, 1, 1))
                r = c.get("/api/vulnerabilities/CVE-2023-0001/").data
                self.assertEqual((r["affected_count"], r["version_only_count"]), (0, 1))

    def test_beside_known_ones(self):
        self.install()
        app = Application.objects.create(tenant=self.tenant, name="Other", slug="other")
        ProductMapping.objects.create(tenant=self.tenant, application=app, part="a",
                                      vendor="openbsd", product="openssh")
        InstalledSoftware.objects.create(tenant=self.tenant, application=app, device=self.host,
                                         version="9.1p1")
        make_cve("CVE-2023-0009", ssh("9.0"), score="10.0")
        matching.recompute(self.tenant)
        for who, c in self.readers():
            with self.subTest(who):
                s = c.get(f"/api/devices/{self.host.pk}/").data["vulnerability_summary"]
                # The 10.0 is by version only: not the score that is shown.
                self.assertEqual((s["open"], s["max_cvss"], s["version_only"]), (1, 9.8, 2))
                [row] = [r for r in c.get("/api/vulnerabilities/").data["results"]
                         if r["vuln_id"] == "CVE-2023-0001"]
                self.assertEqual((row["matches"], row["version_only"]), (1, 1))

    def test_it_says_that_the_advisories_are_not_there(self):
        self.install(purl=DEBIAN)
        matching.recompute(self.tenant)
        url = f"/api/devices/{self.host.pk}/vulnerabilities/"
        clients = dict(self.readers())
        for who, c in clients.items():
            with self.subTest(who):
                self.assertEqual(c.get(url).data["advisories_missing"], ["Debian"])
        make_cve("CVE-2023-0077", osv=debian("11", "1:1"))
        self.assertEqual(clients["root"].get(url).data["advisories_missing"], [])

    def test_a_governance_rule_has_to_ask_for_them(self):
        self.install()
        matching.recompute(self.tenant)
        rule = ComplianceRule(tenant=self.tenant, name="k", object_type="device",
                              check_type="vulnerabilities", vuln_fail_on="kev")
        self.assertFalse(VulnIndex(self.tenant).fails(rule, self.host))
        rule.vuln_version_only = True
        self.assertTrue(VulnIndex(self.tenant).fails(rule, self.host))

    def test_a_report_does_not_call_them_exploitable(self):
        self.install()
        matching.recompute(self.tenant)
        m = VulnerabilityMatch.objects.get(device=self.host)
        self.assertEqual(vex.default_analysis(m)["state"], "in_triage")
