"""Which tenants do not follow the install's settings: said on its cards."""
from __future__ import annotations

from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from auth_api.models import ObjectPermission, UserProfile

from .models import DeploymentSettings, Organization, Tenant, TenantSettings

URL = "/api/deployment/own-values/"


class OwnValuesTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.b = Tenant.objects.create(org=org, name="Beta", slug="beta")
        self.a = Tenant.objects.create(org=org, name="Alpha", slug="alpha")
        self.root = User.objects.create_superuser("root", password="x")
        for t in (self.b, self.a):
            TenantSettings.objects.update_or_create(
                tenant=t, defaults={"override_datetime": True})
        TenantSettings.objects.filter(tenant=self.a).update(override_email=True)

    def test_names_the_tenants_per_group(self):
        self.client.force_login(self.root)
        got = self.client.get(URL).json()
        self.assertEqual(got["datetime"], ["Alpha", "Beta"])
        self.assertEqual(got["email"], ["Alpha"])
        self.assertEqual(got["human_ids"], [])

    def test_a_tenant_administrator_is_not_told_of_other_tenants(self):
        user = User.objects.create_user("ta", password="x")
        UserProfile.objects.create(user=user, role="custom").tenants.add(self.a)
        p = ObjectPermission.objects.create(
            name="users", object_types=["user"], actions=["view", "change"])
        p.users.add(user)
        p.tenants.add(self.a)
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.a.pk)
        s.save()
        self.assertTrue(self.client.get("/api/me/").json()["can_manage_users"])
        self.assertEqual(self.client.get(URL).status_code, 403)
        # They publish their own tenant's layouts, as the page now offers.
        res = self.client.put("/api/prefs/columns/devices/default/",
                              {"order": [], "hidden": []}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(self.client.get("/api/prefs/presets/").status_code, 403)

    def test_locking_keeps_what_is_published(self):
        self.client.force_login(self.root)
        s = self.client.session
        s["current_tenant_id"] = str(self.a.pk)
        s.save()
        url = "/api/prefs/columns/devices/default/"
        layout = {"order": ["name", "site"], "hidden": ["serial"]}
        self.assertEqual(self.client.put(url, layout, format="json").status_code, 200)
        self.assertEqual(self.client.put(url, {"forced": True}, format="json").status_code, 200)
        got = self.client.get("/api/prefs/columns/devices/").json()
        self.assertTrue(got["is_forced"])
        self.assertEqual({k: got["data"][k] for k in layout}, layout)
        listed = self.client.get("/api/prefs/columns/").json()["devices"]
        self.assertTrue(listed["has_tenant_default"])
        self.client.put("/api/prefs/columns/racks/", layout, format="json")
        listed = self.client.get("/api/prefs/columns/").json()["racks"]
        self.assertFalse(listed["has_tenant_default"])

    def test_a_card_saves_only_its_own_fields(self):
        """The page sends what changed, so a colleague's change stays."""
        self.client.force_login(self.root)
        dep = DeploymentSettings.load()
        dep.deployment_name = "Theirs"
        dep.save()
        res = self.client.put("/api/deployment/email/", {"date_format": "DD.MM.YYYY"},
                              format="json")
        self.assertEqual(res.status_code, 200, res.content)
        dep.refresh_from_db()
        self.assertEqual((dep.deployment_name, dep.date_format), ("Theirs", "DD.MM.YYYY"))
