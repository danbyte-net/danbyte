"""How the connections are doing, on Settings → Integrations."""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APITestCase

from core.models import Organization, Tenant
from oxidized.models import OxidizedConnection

from .models import VirtualizationSource, WindowsServerConnection
from .toggles import KEYS

URL = "/api/integrations/settings/connections/"
#: Switches with nothing to connect to.
NO_CONNECTION = {"ai_access_enabled", "ai_writes_enabled", "ai_chat_enabled", "discovery_enabled"}


class ConnectionStateTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="Acme", slug="acme")
        self.tenant = Tenant.objects.create(org=org, name="Acme", slug="acme")
        self.other = Tenant.objects.create(org=org, name="Other", slug="other")
        self.root = get_user_model().objects.create_superuser("root", password="x")
        self.now = timezone.now()
        for tenant, name in ((self.tenant, "pve"), (self.other, "secret-pve")):
            VirtualizationSource.objects.create(
                tenant=tenant, name=name, kind="proxmox", host="pve.example",
                last_sync_status="failed", last_sync_error="login refused for bob",
                last_sync_at=self.now)

    def get(self, user):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.pk)
        s.save()
        return self.client.get(URL)

    def test_only_this_tenant_and_no_error_text(self):
        res = self.get(self.root)
        self.assertEqual(res.status_code, 200, res.content)
        got = res.json()["virt_proxmox_enabled"]
        self.assertEqual((got["count"], got["name"], got["failed"], got["off"]),
                         (1, "pve", 1, 0))
        self.assertIsNotNone(got["last_at"])
        self.assertNotContains(res, "secret-pve")
        self.assertNotContains(res, "bob")

    def test_every_integration_with_a_connection_is_there(self):
        self.assertEqual(set(self.get(self.root).json()),
                         set(KEYS.values()) - NO_CONNECTION)

    def test_a_connection_that_is_off_has_not_failed(self):
        OxidizedConnection.objects.create(
            tenant=self.tenant, name="ox", url="https://ox.example", enabled=False,
            last_error="no answer")
        WindowsServerConnection.objects.create(
            tenant=self.tenant, name="dc", host="dc.example", username="u", dhcp_enabled=True)
        got = self.get(self.root).json()
        self.assertEqual((got["oxidized_enabled"]["failed"], got["oxidized_enabled"]["off"]), (0, 1))
        self.assertEqual(got["dhcp_sync_enabled"]["count"], 1)
        self.assertEqual(got["dns_sync_enabled"]["count"], 0)

    def test_only_for_tenant_administrators(self):
        user = get_user_model().objects.create_user("plain", password="x")
        self.assertIn(self.get(user).status_code, (400, 403))
