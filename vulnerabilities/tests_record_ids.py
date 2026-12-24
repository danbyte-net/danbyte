"""One CVE is one record: what OSV files under a distribution's id goes to its
CVE, with the decisions and history that hang on it."""
from __future__ import annotations

import json
from datetime import date, timedelta
from io import StringIO
from unittest import mock

import django_rq
from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import IntegrityError
from django.test import SimpleTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from audit.api import _label_for
from core.models import ScheduledRun

from . import exceptions, fetch, matching, notifications, record_ids, sources
from .models import (
    Cve,
    VulnerabilityException,
    VulnerabilityHostStat,
    VulnerabilityMatch,
    VulnerabilityPolicy,
    VulnerabilityRecordStat,
    VulnerabilitySettings,
    VulnerabilityTenantState,
)
from .tests_banner_versions import debian, ssh
from .tests_matching import load_osv, make_cve
from .tests_package_matching import Base, pkg

OLD, NEW = "DEBIAN-CVE-2023-0001", "CVE-2023-0001"


def osv(osv_id, upstream=(), *, modified="2024-01-01T00:00:00Z", fixed="1:9", release="11", **kw):
    return {"id": osv_id, "modified": modified, "upstream": list(upstream), "affected": [{
        "package": {"ecosystem": f"Debian:{release}", "name": "openssh",
                    "purl": "pkg:deb/debian/openssh?arch=source"},
        "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"fixed": fixed}]}]}],
        **kw}


class FilingTests(SimpleTestCase):
    def test_upstream_is_read_like_aliases(self):
        for rec, want in (
                (osv(OLD, [NEW]), NEW),
                (osv("UBUNTU-CVE-2023-1111", ["CVE-2023-1111"]), "CVE-2023-1111"),
                (osv("RLSA-2024:1", ["CVE-2024-1234"]), "CVE-2024-1234"),
                (osv("GHSA-aaaa-bbbb-cccc", aliases=["CVE-2024-5555"]), "CVE-2024-5555"),
                # Over several CVEs: none of them is it.
                (osv("DSA-1-1", ["CVE-2024-1111", "CVE-2024-2222"]), "DSA-1-1"),
                (osv("DSA-2-1"), "DSA-2-1")):
            got = sources.normalise_osv(rec)
            self.assertEqual(got["vuln_id"], want, rec["id"])
            self.assertIn(rec["id"], [got["vuln_id"], *got["aliases"]])
        self.assertEqual(sources.normalise_osv(osv("DSA-1-1", ["CVE-2024-2222", "x"]))
                         ["osv"]["upstream"], ["CVE-2024-2222"])


@override_settings(DISCOVERY_ENABLED=True)
class MoveBase(Base):
    def setUp(self):
        super().setUp()
        VulnerabilityMatch.objects.all().delete()
        self.pkg = pkg(self.tenant, self.d11, "openssh-server", "1:8.4p1-5+deb11u1",
                       source="openssh", ecosystem="Debian:11")
        self.old = make_cve(OLD, osv={OLD: debian("11", "1:9")["DSA-1"]})

    def matched(self, tenant=None):
        matching.recompute(tenant or self.tenant)
        return {m.cve.vuln_id for m in self.open(tenant).filter(device=self.d11)
                if "0001" in m.cve.vuln_id}


class MoveTests(MoveBase):
    def test_without_the_cve_it_gets_its_id(self):
        self.assertEqual(self.matched(), {OLD})
        m = self.open().get(cve=self.old)
        self.assertEqual(record_ids.waiting(), {
            "records": 1, "renamed": 1, "merged": 0, "matches": 1, "exceptions": 0})
        self.assertEqual(record_ids.work()["renamed"], 1)
        self.old.refresh_from_db()
        self.assertEqual((self.old.vuln_id, self.old.aliases), (NEW, [OLD]))
        m.refresh_from_db()
        self.assertEqual(m.cve_id, self.old.pk)
        self.assertEqual(self.matched(), {NEW})
        self.assertEqual(record_ids.work(), {"left": 0})

    def test_into_the_cve_that_is_there(self):
        self.matched()
        told = timezone.now() - timedelta(days=9)
        m = self.open().get(cve=self.old)
        VulnerabilityMatch.objects.filter(pk=m.pk).update(first_seen_at=told, notified_at=told)
        gone = VulnerabilityMatch.objects.create(
            tenant=self.tenant, cve=self.old, device=self.d12, via="package", version="1",
            confidence="range", priority="low",
            host_package=pkg(self.tenant, self.d12, "openssh-client", "1", source="openssh",
                             removed=True), first_seen_at=told, last_seen_at=told,
            resolved_at=told)
        new = make_cve(NEW, ssh("9.0"), score="9.8", kev=True)
        exc = VulnerabilityException.objects.create(
            tenant=self.tenant, cve=self.old, device=self.d11, status="not_applicable",
            reason="r")
        self.assertEqual(record_ids.waiting(), {
            "records": 1, "renamed": 0, "merged": 1, "matches": 2, "exceptions": 1})
        counts = record_ids.work()
        self.assertEqual((counts["merged"], counts["matches"], counts["exceptions"],
                          counts["left"]), (1, 2, 1, 0))
        self.assertFalse(Cve.objects.filter(pk=self.old.pk).exists())
        m.refresh_from_db()
        # The score and priority of the CVE, the history of the match.
        self.assertEqual((m.cve, m.priority, m.rank, float(m.cvss_score), m.first_seen_at,
                          m.notified_at, m.notified_kev, m.excepted),
                         (new, "fix_first", 0, 9.8, told, told, True, exc))
        gone.refresh_from_db()
        self.assertEqual((gone.cve, gone.resolved_at), (new, told))
        exc.refresh_from_db()
        self.assertEqual(exc.cve, new)
        new.refresh_from_db()
        self.assertEqual((new.aliases, new.former_ids), ([OLD], [str(self.old.pk)]))
        self.assertEqual(VulnerabilityRecordStat.objects.get(cve=new).excepted, 1)
        # The next recompute finds what is there.
        self.assertEqual(self.matched(), {NEW})
        m.refresh_from_db()
        self.assertIsNone(m.resolved_at)

    def test_two_open_matches_become_one(self):
        self.matched()
        first = timezone.now() - timedelta(days=30)
        old = self.open().get(cve=self.old)
        VulnerabilityMatch.objects.filter(pk=old.pk).update(first_seen_at=first,
                                                            notified_at=first)
        new = make_cve(NEW, osv={"X": debian("11", "1:9")["DSA-1"]}, score="9.8", kev=True)
        self.matched()
        twin = self.open().get(cve=new)
        self.assertIsNone(twin.notified_at)
        exc = VulnerabilityException.objects.create(
            tenant=self.tenant, cve=self.old, status="not_applicable", reason="everywhere")
        record_ids.work()
        [m] = self.open().filter(cve=new)
        self.assertEqual((m.pk, m.first_seen_at, m.notified_at, m.notified_kev, m.excepted),
                         (twin.pk, first, first, True, exc))
        self.assertEqual(VulnerabilityHostStat.objects.filter(device=self.d11,
                                                              kev=True).count(), 0)

    def test_other_tenants_keep_their_own(self):
        host = pkg(self.other, _device(self.other), "openssh-server", "1:8.4p1-5+deb11u1",
                   source="openssh", ecosystem="Debian:11").device
        self.matched()
        self.matched(self.other)
        VulnerabilityException.objects.create(
            tenant=self.other, cve=self.old, status="not_applicable", reason="theirs")
        make_cve(NEW, ssh("9.0"))
        record_ids.work()
        self.assertIsNone(self.open().get(cve__vuln_id=NEW).excepted)
        theirs = self.open(self.other).get(cve__vuln_id=NEW)
        self.assertEqual((theirs.device, theirs.excepted.reason), (host, "theirs"))

    def test_nobody_is_told_twice(self):
        VulnerabilityPolicy.objects.update_or_create(tenant=self.tenant, defaults={
            "notify_on": ["fix_first", "critical", "kev"], "notify_enabled": True})
        for renamed in (True, False):
            with self.subTest(renamed=renamed):
                VulnerabilityMatch.objects.all().delete()
                Cve.objects.filter(vuln_id__contains="0001").delete()
                rec = make_cve(OLD, osv={OLD: debian("11", "1:9")["DSA-1"]}, score="9.9")
                self.matched()
                self.assertEqual(len(notifications.claim(self.tenant)), 1)
                if not renamed:
                    make_cve(NEW, score="9.9", kev=True)
                record_ids.work()
                # The KEV date it could not have before, from 2024.
                Cve.objects.filter(vuln_id=NEW).update(kev_added=date(2024, 1, 1))
                self.matched()
                self.assertEqual(notifications.claim(self.tenant), [])
                # Joining the list from now on is news again for the renamed.
                Cve.objects.filter(vuln_id=NEW).update(kev_added=timezone.localdate())
                self.assertEqual(len(notifications.claim(self.tenant)), 1 if renamed else 0)
                self.assertTrue(rec.pk)

    def test_it_stops_and_goes_on(self):
        for n in range(1000, 1060):
            make_cve(f"UBUNTU-CVE-2024-{n}", osv={"a": {}})
        self.assertEqual(record_ids.work(0)["left"], 61)
        real = record_ids.merge
        calls = []

        def once(moves, counts=None):
            calls.append(moves)
            if len(calls) == 2:
                raise KeyboardInterrupt
            return real(moves, counts)

        with mock.patch.object(record_ids, "merge", once), self.assertRaises(KeyboardInterrupt):
            record_ids.work()
        self.assertEqual(record_ids.waiting()["records"], 61 - record_ids.BATCH)
        self.assertEqual(record_ids.work()["left"], 0)

    def test_what_fails_is_left_for_the_next_run(self):
        with mock.patch.object(record_ids, "merge", side_effect=IntegrityError):
            record_ids.work()
        self.assertEqual(record_ids.waiting()["records"], 1)

    def test_the_command_counts_or_moves(self):
        self.matched()
        out = StringIO()
        call_command("vuln_record_ids", "--dry-run", stdout=out)
        self.assertIn("1 records would move: 1 get their CVE's id, 0 are merged", out.getvalue())
        self.assertTrue(Cve.objects.filter(vuln_id=OLD).exists())
        self.assertFalse(ScheduledRun.objects.filter(name="vuln-record-ids").exists())
        call_command("vuln_record_ids", stdout=out)
        self.assertIn("1 records filed under their CVE", out.getvalue())
        self.assertTrue(ScheduledRun.objects.filter(name="vuln-record-ids").exists())

    def test_links_and_the_change_log_lead_to_the_cve(self):
        self.matched()
        new = make_cve(NEW, ssh("9.0"))
        self.assertEqual(_label_for(Cve, self.old.pk), OLD)
        record_ids.work()
        self.assertEqual(_label_for(Cve, self.old.pk), NEW)
        c = APIClient()
        root = User.objects.create_superuser("root", password="x")
        c.force_login(root)
        s = c.session
        s["current_tenant_id"] = str(self.tenant.pk)
        s.save()
        r = c.get(f"/api/vulnerabilities/{OLD}/")
        self.assertEqual((r.status_code, r.data["vuln_id"]), (200, NEW))
        self.assertEqual(c.get(f"/api/vulnerabilities/matches/?cve={OLD}").data["count"], 1)
        r = c.post("/api/vulnerability-exceptions/", {
            "vuln_id": OLD, "status": "not_applicable", "reason": "x",
            "owner_id": root.pk, "device_id": str(self.d11.pk)}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual(VulnerabilityException.objects.get().cve, new)


class CatchUpTests(MoveBase):
    """Matches made by the rules of an older release are made again, once."""

    def setUp(self):
        super().setUp()
        for t in (self.tenant, self.other):
            django_rq.get_connection("low").delete(f"danbyte:vuln:rules:{t.pk}")

    def test_once_per_tenant_after_the_records_moved(self):
        self.matched()
        self.matched(self.other)
        record_ids.work()
        state = VulnerabilityTenantState.objects
        self.assertEqual(set(state.values_list("rules", flat=True)), {matching.RULES})
        with mock.patch("vulnerabilities.jobs.enqueue_recompute") as ask:
            self.assertEqual(record_ids.catch_up(), 0)
            state.filter(tenant=self.tenant).update(rules=0)
            out = StringIO()
            call_command("vuln_record_ids", stdout=out)
            self.assertIn("Matching 1 tenant again", out.getvalue())
            ask.assert_called_once_with(self.tenant.pk)
            # Asked already, and not done yet.
            self.assertEqual(record_ids.catch_up(), 0)
        matching.recompute(self.tenant)
        self.assertEqual(state.get(tenant=self.tenant).rules, matching.RULES)

    def test_not_while_vulnerability_data_is_off(self):
        self.matched()
        VulnerabilityTenantState.objects.update(rules=0)
        VulnerabilitySettings.objects.update(enabled=False)
        with mock.patch("vulnerabilities.jobs.enqueue_recompute") as ask:
            self.assertEqual(record_ids.catch_up(), 0)
        ask.assert_not_called()


class StoreTests(MoveBase):
    def store(self, *recs):
        return load_osv(json.dumps(list(recs)).encode())

    def test_a_fetched_record_moves_the_old_one_first(self):
        """Else its matches would come up as new under the CVE."""
        self.matched()
        m = self.open().get(cve=self.old)
        self.store(osv(OLD, [NEW], modified="2025-01-01T00:00:00Z"))
        self.assertEqual(self.matched(), {NEW})
        m.refresh_from_db()
        self.assertEqual((m.cve.vuln_id, m.resolved_at), (NEW, None))

    def test_an_advisory_over_several_cves_is_not_a_match_of_its_own(self):
        self.store(osv(OLD, [NEW]), osv("DSA-9-1", [NEW, "CVE-2023-0002"]))
        # The other CVE has no record here: the advisory still says it.
        matching.recompute(self.tenant)
        names = {m.cve.vuln_id for m in self.open().filter(device=self.d11)}
        self.assertLessEqual({NEW, "DSA-9-1"}, names)
        self.store(osv("DEBIAN-CVE-2023-0002", ["CVE-2023-0002"]))
        matching.recompute(self.tenant)
        names = {m.cve.vuln_id for m in self.open().filter(device=self.d11)}
        self.assertNotIn("DSA-9-1", names)
        self.assertLessEqual({NEW, "CVE-2023-0002"}, names)

    def test_what_was_stored_without_its_cves_is_asked_for_once(self):
        make_cve("DSA-9-1", osv={"DSA-9-1": {"modified": "2024-01-01T00:00:00+00:00"}})
        seen = {"DSA-9-1": "2024-01-01T00:00:00Z", OLD: "2020-01-01T00:00:00Z"}
        self.assertEqual(fetch._osv_stale(seen), [OLD, "DSA-9-1"])
        self.store(osv("DSA-9-1", [NEW, "CVE-2023-0002"]), osv(OLD, [NEW]))
        self.assertEqual(fetch._osv_stale(seen), [])

    def test_exceptions_resolve_after_a_move(self):
        self.matched()
        VulnerabilityException.objects.create(tenant=self.tenant, cve=self.old,
                                              status="not_applicable", reason="r")
        exceptions.apply(self.tenant.pk)
        self.store(osv(OLD, [NEW], modified="2025-01-01T00:00:00Z"))
        self.matched()
        self.assertIsNotNone(self.open().get(cve__vuln_id=NEW).excepted)


def _device(tenant):
    from api.models import Device

    return Device.objects.create(tenant=tenant, name="t")
