"""*Set as gateway* on an address (api.gateway)."""
from __future__ import annotations

from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from api.models import IPAddress, IPRole, Prefix, Site
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant


class SetGatewayTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.other_tenant = Tenant.objects.create(org=org, name="U", slug="u")
        self.role = IPRole.objects.create(
            tenant=self.tenant, name="Gateway", slug="gateway", is_gateway=True)
        self.site = Site.objects.create(tenant=self.tenant, name="S")
        self.prefix = Prefix.objects.create(
            tenant=self.tenant, cidr="10.0.0.0/24", site=self.site, gateway="10.0.0.1")
        self.old = self.ip("10.0.0.1", role=self.role)
        self.new = self.ip("10.0.0.254")
        self.login(User.objects.create_superuser("root", "r@a.c", "pw"))

    def ip(self, address, **values):
        return IPAddress.objects.create(
            tenant=self.tenant, prefix=self.prefix, ip_address=address, **values)

    def login(self, user):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def person(self, *types, site=None):
        user = User.objects.create_user(f"u{User.objects.count()}", password="x")
        UserProfile.objects.create(user=user, role="custom").tenants.add(self.tenant)
        for slug in ("ipaddress", "prefix"):
            perm = ObjectPermission.objects.create(
                name=slug, object_types=[slug],
                actions=["view", "change"] if slug in types else ["view"])
            perm.users.add(user)
            perm.tenants.add(self.tenant)
            if site and slug == "prefix":
                perm.sites.add(site)
        self.login(user)

    def post(self, ip=None):
        return self.client.post(f"/api/ips/{(ip or self.new).pk}/set-gateway/").status_code

    def state(self):
        for row in (self.prefix, self.old, self.new):
            row.refresh_from_db()
        return self.prefix.gateway, self.old.role, self.new.role

    def test_the_prefix_and_the_role_follow(self):
        self.assertEqual(self.post(), 200)
        self.assertEqual(self.state(), ("10.0.0.254", None, self.role))
        changed = ChangeLogEntry.objects.filter(action="update").values_list(
            "object_type", flat=True)
        self.assertEqual(sorted(changed), ["api.ipaddress", "api.ipaddress", "api.prefix"])

    def test_an_address_keeps_a_role_of_its_own(self):
        vip = IPRole.objects.create(tenant=self.tenant, name="VIP", slug="vip")
        self.new.role = vip
        self.new.save()
        self.assertEqual(self.post(), 200)
        self.assertEqual(self.state(), ("10.0.0.254", None, vip))

    def test_it_needs_both_rights(self):
        before = self.state()
        for types in (("ipaddress",), ("prefix",)):
            self.person(*types)
            self.assertIn(self.post(), (403, 404), types)
        self.assertEqual(self.state(), before)
        self.person("ipaddress", "prefix")
        self.assertEqual(self.post(), 200)

    def test_a_prefix_at_another_site(self):
        self.person("ipaddress", "prefix",
                    site=Site.objects.create(tenant=self.tenant, name="Elsewhere"))
        self.assertEqual(self.post(), 403)
        self.assertEqual(self.state()[0], "10.0.0.1")

    def test_another_tenants_address(self):
        prefix = Prefix.objects.create(tenant=self.other_tenant, cidr="10.0.0.0/24")
        ip = IPAddress.objects.create(
            tenant=self.other_tenant, prefix=prefix, ip_address="10.0.0.9")
        self.assertEqual(self.post(ip), 404)
        prefix.refresh_from_db()
        self.assertIsNone(prefix.gateway)
