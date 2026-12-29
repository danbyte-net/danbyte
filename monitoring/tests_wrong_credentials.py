"""A credential that isn't an object is refused, and one that was saved wrong
before doesn't close the page (#640)."""
from __future__ import annotations

from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from core.models import Organization, Tenant
from monitoring.models import MonitoringEngine, MonitoringSettings

SETTINGS = "/api/monitoring/settings/"
WRONG = ([[1]], [], 5, "ghp_x", True, None, {"token": [1]}, {"token": {"a": 1}})


class WrongCredentialTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.client.force_login(User.objects.create_superuser("root", "r@example.com", "x"))
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def test_a_wrong_outpost_token_is_refused_and_nothing_is_saved(self):
        r = self.client.patch(SETTINGS, {"outpost_repo_token": {"token": "ghp_1"}}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        for value in WRONG:
            with self.subTest(value=value):
                r = self.client.patch(SETTINGS, {"outpost_repo_token": value}, format="json")
                self.assertEqual(r.status_code, 400, r.content)
                self.assertIn("outpost_repo_token", r.json())
        self.assertEqual(
            MonitoringSettings.objects.get(tenant=self.tenant).outpost_repo_token,
            {"token": "ghp_1"})
        r = self.client.patch(SETTINGS, {"outpost_repo_token": {}}, format="json")
        self.assertEqual((r.status_code, r.json()["outpost_repo_token_set"]), (200, False))

    def test_a_token_that_was_saved_wrong_still_opens(self):
        row = MonitoringSettings.for_tenant(self.tenant)
        row.outpost_repo_url = "https://example.com/outpost"
        for value in ([[1]], 5, "ghp_x"):
            row.outpost_repo_token = value
            row.save()
            with self.subTest(value=value):
                r = self.client.get(SETTINGS)
                self.assertEqual(r.status_code, 200, r.content)
                self.assertFalse(r.json()["outpost_repo_token_set"])
                r = self.client.patch(SETTINGS, {"stale_after_scans": 4}, format="json")
                self.assertEqual(r.status_code, 200, r.content)

    def test_the_ssh_login_of_an_engine(self):
        engine = MonitoringEngine.objects.create(
            tenant=self.tenant, name="far", slug="far", kind="remote")
        url = f"/api/monitoring/engines/{engine.pk}/"
        for value in ([[1]], 5, "x", {"password": [1]}):
            with self.subTest(value=value):
                r = self.client.patch(url, {"ssh_credential": value}, format="json")
                self.assertEqual(r.status_code, 400, r.content)
        MonitoringEngine.objects.filter(pk=engine.pk).update(ssh_credential=[[1]])
        self.assertEqual(self.client.get(url).status_code, 200)
