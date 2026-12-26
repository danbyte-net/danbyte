"""Danbyte's own advisories reach the hosts that run it."""
from __future__ import annotations

from unittest.mock import patch

from django.db import connection
from django.test import TestCase
from django.utils.text import slugify

from api.models import Application, Device, InstalledSoftware
from core.advisories import normalise
from core.models import Organization, Tenant
from core.tests_advisories import raw

from . import own_advisories
from .matching import recompute
from .models import Cve, ProductMapping, VulnerabilityMatch, VulnerabilitySettings


class OwnAdvisoryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name="O", slug="o")
        cls.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        cls.app = Application.objects.create(tenant=cls.tenant, name="Danbyte",
                                             slug=slugify("Danbyte"))
        for version in ("0.18.0", "0.18.1", "0.18.1-dev1"):
            device = Device.objects.create(tenant=cls.tenant, name=f"host {version}")
            InstalledSoftware.objects.create(tenant=cls.tenant, application=cls.app,
                                             device=device, version=version)
        row = VulnerabilitySettings.load()
        row.enabled = True
        row.save()

    def map(self):
        return ProductMapping.objects.create(
            tenant=self.tenant, application=self.app, kind="purl", vendor="github",
            product=own_advisories.NAME)

    def test_nothing_is_stored_until_danbyte_is_mapped(self):
        self.assertIsNone(own_advisories.store([normalise(raw())]))
        self.assertFalse(Cve.objects.exists())

    def test_the_hosts_with_an_affected_version_match(self):
        self.map()
        own_advisories.store([normalise(raw())])
        cve = Cve.objects.get()
        self.assertEqual((cve.vuln_id, cve.cvss_severity, cve.cvss_score, cve.source),
                         ("GHSA-aaaa-bbbb-cccc", "high", None, "osv"))
        recompute(self.tenant)
        self.assertEqual(
            set(VulnerabilityMatch.objects.values_list("device__name", flat=True)),
            {"host 0.18.0", "host 0.18.1-dev1"})
        # High without a score is not low.
        self.assertEqual(set(VulnerabilityMatch.objects.values_list("priority", flat=True)),
                         {"medium"})

    def test_a_corrected_range_and_a_cve_number_move_the_record(self):
        self.map()
        own_advisories.store([normalise(raw(rng="0.18.0"))])
        self.assertEqual(own_advisories.store([normalise(raw(rng="0.18.0"))])["unchanged"], 1)
        own_advisories.store([normalise(raw(
            cve_id="CVE-2026-12345", updated_at="2026-12-28T00:00:00Z",
            cvss={"vector_string": "CVSS:3.1/AV:N/AC:H/PR:L/UI:N/S:C/C:H/I:H/A:H"}))])
        cve = Cve.objects.get()
        self.assertEqual((cve.vuln_id, cve.aliases, float(cve.cvss_score)),
                         ("CVE-2026-12345", ["GHSA-aaaa-bbbb-cccc"], 8.5))

    def test_mapping_danbyte_files_the_last_known_list_at_once(self):
        connection.run_on_commit.clear()  # what setUpTestData left waiting
        with patch("core.update_check.cached", return_value={"advisories": [normalise(raw())]}), \
             patch("vulnerabilities.jobs._push", side_effect=lambda f, *a: f(*a)), \
             self.captureOnCommitCallbacks(execute=True):
            self.map()
        self.assertTrue(Cve.objects.filter(vuln_id="GHSA-aaaa-bbbb-cccc").exists())
