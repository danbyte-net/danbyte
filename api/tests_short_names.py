"""Site and location short names (``code``): unique per tenant for sites,
per parent for locations, blank any number of times, searchable."""
from __future__ import annotations

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.test import TestCase
from rest_framework.test import APIClient

from api.models import Location, Site
from core.models import Organization, Tenant


class ShortNameTests(TestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.other = Tenant.objects.create(org=org, name="U", slug="u")
        admin = User.objects.create_superuser("short-admin", password="x")
        self.api = APIClient()
        self.api.force_authenticate(admin)
        s = self.api.session
        s["tenant_id"] = str(self.tenant.id)
        s.save()

    def post_site(self, name, code):
        return self.api.post("/api/sites/", {"name": name, "code": code}, format="json")

    def test_site_code_is_unique_per_tenant(self):
        self.assertEqual(self.post_site("København HQ", " KBH ").status_code, 201)
        self.assertEqual(Site.objects.get(name="København HQ").code, "KBH")
        r = self.post_site("Kastrup", "kbh")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(r.json()["code"], ["Another site already uses this short name."])
        # Saving a site with its own short name is no clash.
        site = Site.objects.get(name="København HQ")
        r = self.api.patch(f"/api/sites/{site.id}/", {"code": "KBH", "description": "x"},
                           format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def test_blank_is_allowed_many_times(self):
        for name in ("A", "B", "C"):
            self.assertEqual(self.post_site(name, "").status_code, 201)
        Site.objects.create(tenant=self.tenant, name="D")
        self.assertEqual(Site.objects.filter(tenant=self.tenant, code="").count(), 4)

    def test_another_tenant_may_use_the_same_code(self):
        Site.objects.create(tenant=self.other, name="Elsewhere", code="KBH")
        self.assertEqual(self.post_site("København HQ", "KBH").status_code, 201)

    def test_database_constraint(self):
        Site.objects.create(tenant=self.tenant, name="A", code="KBH")
        with self.assertRaises(IntegrityError), transaction.atomic():
            Site.objects.create(tenant=self.tenant, name="B", code="KBH")

    def test_search_and_picker(self):
        Site.objects.create(tenant=self.tenant, name="København HQ", code="KBH")
        Site.objects.create(tenant=self.tenant, name="Odense")
        Site.objects.create(tenant=self.other, name="Hidden", code="KBH")
        r = self.api.get("/api/sites/?search=kbh")
        self.assertEqual([s["name"] for s in r.json()["results"]], ["København HQ"])
        r = self.api.get("/api/sites/?picker=1")
        codes = {s["name"]: s["code"] for s in r.json()["results"]}
        self.assertEqual(codes, {"København HQ": "KBH", "Odense": ""})

    def test_short_name_property(self):
        self.assertEqual(Site(name="København HQ", code="KBH").short_name, "KBH")
        self.assertEqual(Site(name="København HQ").short_name, "København HQ")
        self.assertEqual(Location(name="Floor 1").short_name, "Floor 1")

    def test_location_code_is_unique_among_siblings(self):
        site = Site.objects.create(tenant=self.tenant, name="HQ")

        def post(name, code, parent=None):
            body = {"name": name, "code": code, "site_id": str(site.id)}
            if parent:
                body["parent_id"] = str(parent)
            return self.api.post("/api/locations/", body, format="json")

        a = post("Building A", "A").json()["id"]
        b = post("Building B", "B").json()["id"]
        self.assertEqual(post("Floor 1", "F1", a).status_code, 201)
        # Another building may have its own F1.
        self.assertEqual(post("Floor 1", "F1", b).status_code, 201)
        r = post("First floor", "f1", a)
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn("code", r.json())
        self.assertEqual(post("Annex", "").status_code, 201)
        self.assertEqual(post("Shed", "").status_code, 201)
        r = self.api.get(f"/api/locations/?search=F1&site={site.id}")
        self.assertEqual(r.json()["count"], 2)
