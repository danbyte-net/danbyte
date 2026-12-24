"""``VRF.enforce_unique`` has no effect: the API keeps the field for scripts."""
from __future__ import annotations

from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from api.models import VRF
from core.models import Organization, Tenant


class EnforceUniqueTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.client.force_login(User.objects.create_superuser("root", "r@a.c", "pw"))
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def post(self, path, **body):
        return self.client.post(path, body, format="json")

    def test_the_answer_is_the_same_with_it_on_and_off(self):
        for value in (True, False):
            vrf = self.post("/api/vrfs/", name=f"v{value}", enforce_unique=value).json()
            self.assertEqual(vrf["enforce_unique"], value)
            codes = [self.post("/api/prefixes/", cidr=cidr, vrf_id=vrf["id"]).status_code
                     for cidr in ("10.0.0.0/16", "10.0.1.0/24", "10.0.1.0/24")]
            self.assertEqual(codes, [201, 201, 400])
            prefix = self.client.get(f"/api/prefixes/?vrf={vrf['id']}&search=10.0.1.0").json()
            prefix = prefix["results"][0]["id"]
            codes = [self.post("/api/ips/", ip_address="10.0.1.5", prefix_id=prefix).status_code
                     for _ in range(2)]
            self.assertEqual(codes, [201, 409])

    def test_it_may_be_left_out(self):
        self.assertEqual(self.post("/api/vrfs/", name="a").status_code, 201)
        self.assertTrue(VRF.objects.get().enforce_unique)
