"""``/api/ips/?unassigned=1`` backs the assign picker's "Hide assigned"."""
from __future__ import annotations

from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from api.models import Device, Interface, IPAddress, Prefix, Site
from core.models import Organization, Tenant


class UnassignedFilterTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="Acme", slug="acme")
        self.tenant = Tenant.objects.create(org=org, name="Acme", slug="acme")
        site = Site.objects.create(tenant=self.tenant, name="A")
        dev = Device.objects.create(tenant=self.tenant, name="sw1", site=site)
        eth0 = Interface.objects.create(device=dev, name="eth0")
        prefix = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24")

        def ip(addr, **kw):
            return IPAddress.objects.create(
                tenant=self.tenant, prefix=prefix, ip_address=addr, **kw)

        self.free = ip("10.0.0.5")
        ip("10.0.0.6", assigned_interface=eth0)
        ip("10.0.0.7", assigned_device=dev)
        admin = User.objects.create_superuser("admin", "a@example.com", "x")
        self.client.force_login(admin)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def _addresses(self, query):
        r = self.client.get(f"/api/ips/?{query}")
        self.assertEqual(r.status_code, 200, r.content)
        return sorted(row["ip_address"].split("/")[0] for row in r.json()["results"])

    def test_only_free_addresses_with_the_flag(self):
        self.assertEqual(self._addresses("unassigned=1"), ["10.0.0.5"])

    def test_every_address_without_it(self):
        self.assertEqual(len(self._addresses("page_size=50")), 3)
