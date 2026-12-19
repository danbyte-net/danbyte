"""A grant limited to some sites, or to some tenants, writes nothing it can't
narrow: a site limit makes types with no site path read-only, and a tenant
limit never creates tenants or writes tenant groups. Otherwise a one-site
grant on ``*`` renames or deletes the tenant itself, and the delete cascades
through every other site."""
from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from api.models import Device, Site
from auth_api import rbac
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant, TenantGroup

ALL = ["view", "add", "change", "delete"]


class SiteLimitOnTenantWideTypesTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="Acme", slug="acme")
        self.site_a = Site.objects.create(tenant=self.tenant, name="A")
        self.site_b = Site.objects.create(tenant=self.tenant, name="B")
        self.dev_a = Device.objects.create(tenant=self.tenant, name="a1", site=self.site_a)
        self.dev_b = Device.objects.create(tenant=self.tenant, name="b1", site=self.site_b)
        self.user = User.objects.create_user("site1", password="x")
        UserProfile.objects.create(user=self.user).tenants.add(self.tenant)

    def _grant(self, *, sites=True, tenants=True, types=("*",)):
        perm = ObjectPermission.objects.create(
            name="g", object_types=list(types), actions=ALL)
        perm.users.add(self.user)
        if tenants:
            perm.tenants.add(self.tenant)
        if sites:
            perm.sites.add(self.site_a)
        return perm

    def _login(self):
        self.client.force_login(self.user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def test_a_one_site_grant_cannot_delete_or_rename_the_tenant(self):
        self._grant()
        self._login()
        url = f"/api/tenants/{self.tenant.id}/"
        self.assertEqual(self.client.delete(url).status_code, 403)
        self.assertEqual(self.client.patch(url, {"name": "X"}, format="json").status_code, 403)
        self.assertTrue(Tenant.objects.filter(pk=self.tenant.pk, name="Acme").exists())
        self.assertEqual(Site.objects.filter(tenant=self.tenant).count(), 2)
        self.assertEqual(self.client.post(
            "/api/tenants/", {"name": "New", "slug": "new"}, format="json").status_code, 403)
        # Reading the tenant it works in still works.
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_the_grant_still_works_at_its_site(self):
        self._grant()
        self._login()
        r = self.client.patch(f"/api/devices/{self.dev_a.id}/", {"name": "a2"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        r = self.client.patch(f"/api/devices/{self.dev_b.id}/", {"name": "b2"}, format="json")
        self.assertEqual(r.status_code, 404)

    def test_type_level_checks_agree(self):
        self._grant()
        acts = rbac.effective_actions(self.user, self.tenant)
        self.assertEqual(acts["tenant"], {"view"})
        self.assertEqual(acts["webhook"], {"view"})
        self.assertEqual(acts["device"], set(ALL))
        # Tenant-wide inventory keeps its documented behaviour.
        self.assertEqual(acts["circuit"], set(ALL))
        self.assertFalse(rbac.has_action(self.user, self.tenant, "tenant", "delete"))
        self.assertIsNone(rbac.row_filter(self.user, self.tenant, "tenant", "delete"))
        self.assertIsNone(rbac.constraints_for(self.user, self.tenant, "exporttemplate", "change"))

    def test_without_a_site_limit_the_tenant_is_writable(self):
        self._grant(sites=False)
        self._login()
        r = self.client.patch(f"/api/tenants/{self.tenant.id}/", {"name": "Acme 2"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def test_a_tenant_limited_grant_creates_no_tenant_or_group(self):
        self._grant(sites=False)
        self._login()
        r = self.client.post("/api/tenants/", {"name": "Other", "slug": "other"}, format="json")
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Tenant.objects.filter(slug="other").exists())
        r = self.client.post("/api/tenant-groups/", {"name": "G"}, format="json")
        self.assertEqual(r.status_code, 403)
        self.assertFalse(TenantGroup.objects.exists())

    def test_an_unlimited_grant_creates_tenants_and_groups(self):
        self._grant(sites=False, tenants=False)
        self._login()
        r = self.client.post("/api/tenants/", {"name": "Other", "slug": "other"}, format="json")
        self.assertIn(r.status_code, (200, 201), r.content)
        r = self.client.post("/api/tenant-groups/", {"name": "G"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)

    def test_the_read_only_list_names_only_registered_types_with_no_site(self):
        from auth_api.object_types import registry_payload
        from auth_api.site_paths import CATALOG_SITE_PATHS, SITE_LIMIT_READ_ONLY, SITE_PATHS

        known = {e["slug"] for e in registry_payload()}
        for slug in SITE_LIMIT_READ_ONLY:
            self.assertIn(slug, known)
            self.assertNotIn(slug, SITE_PATHS)
            self.assertNotIn(slug, CATALOG_SITE_PATHS)
