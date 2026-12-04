"""Racks delete in bulk as they do one at a time (#546): a rack that still
holds devices stays, with the reason; another tenant's rack is never
reached."""
from __future__ import annotations

from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from api.models import Device, DeviceType, Manufacturer, Rack, Site
from auth_api.models import UserProfile
from core.models import Organization, Tenant


class RackBulkDeleteTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        other = Tenant.objects.create(org=org, name="Other", slug="other")
        site = Site.objects.create(tenant=self.tenant, name="A")
        self.empty = Rack.objects.create(tenant=self.tenant, site=site, name="R1", u_height=42)
        self.full = Rack.objects.create(tenant=self.tenant, site=site, name="R2", u_height=42)
        mfr = Manufacturer.objects.create(tenant=self.tenant, name="M", slug="m")
        dt = DeviceType.objects.create(tenant=self.tenant, name="T1", u_height=1,
                                       manufacturer=mfr)
        Device.objects.create(tenant=self.tenant, name="sw1", device_type=dt, site=site,
                              rack=self.full, position=1, face="front")
        self.foreign = Rack.objects.create(
            tenant=other, site=Site.objects.create(tenant=other, name="B"), name="X1",
            u_height=42)
        admin = User.objects.create_user("a", password="x", is_superuser=True)
        UserProfile.objects.create(user=admin).tenants.add(self.tenant)
        self.client.force_login(admin)
        self.client.post(f"/api/tenants/{self.tenant.id}/switch/")

    def _delete(self, *racks, dry_run=False):
        r = self.client.post("/api/racks/bulk-delete/",
                             {"ids": [str(x.id) for x in racks], "dry_run": dry_run},
                             format="json")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_a_rack_with_devices_stays(self):
        out = self._delete(self.empty, self.full)
        self.assertEqual(out["deleted"], 1)
        self.assertEqual([s["name"] for s in out["skipped"]], ["R2"])
        self.assertIn("1 device", out["skipped"][0]["reason"])
        self.assertFalse(Rack.objects.filter(pk=self.empty.pk).exists())
        self.assertTrue(Rack.objects.filter(pk=self.full.pk).exists())

    def test_dry_run_deletes_nothing(self):
        out = self._delete(self.empty, dry_run=True)
        self.assertTrue(out["dry_run"])
        self.assertTrue(Rack.objects.filter(pk=self.empty.pk).exists())

    def test_another_tenants_rack_is_out_of_reach(self):
        out = self._delete(self.foreign)
        self.assertEqual(out["deleted"], 0)
        self.assertTrue(Rack.objects.filter(pk=self.foreign.pk).exists())
