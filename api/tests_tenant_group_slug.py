"""A tenant group whose name gives no slug still saves, and a slug clash
names the field (#568)."""
from __future__ import annotations

from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from core.models import Organization, TenantGroup

URL = "/api/tenant-groups/"


class TenantGroupSlugTests(APITestCase):
    def setUp(self):
        Organization.objects.create(name="O", slug="o")
        self.client.force_login(User.objects.create_superuser("a", "a@b.c", "x"))

    def post(self, **body):
        return self.client.post(URL, body, format="json")

    def test_non_latin_names_get_distinct_slugs(self):
        a = self.post(name="Москва", slug="")
        b = self.post(name="東京", slug="")
        c = self.post(name="Αθήνα")
        self.assertEqual((a.status_code, b.status_code, c.status_code), (201, 201, 201), b.content)
        self.assertEqual([a.json()["slug"], b.json()["slug"], c.json()["slug"]],
                         ["group", "group-2", "group-3"])

    def test_a_latin_name_slugifies(self):
        r = self.post(name="North Europe", slug="")
        self.assertEqual(r.json()["slug"], "north-europe")
        self.assertEqual(self.post(name="North  Europe").json()["slug"], "north-europe-2")

    def test_a_taken_slug_is_a_field_error(self):
        self.post(name="One", slug="core")
        r = self.post(name="Two", slug="core")
        self.assertEqual(r.status_code, 400)
        self.assertIn("slug", r.json())
        self.assertEqual(TenantGroup.objects.count(), 1)

    def test_a_blank_slug_on_edit_keeps_the_current_one(self):
        g = self.post(name="Edge", slug="edge").json()
        r = self.client.patch(f"{URL}{g['id']}/", {"name": "Edge 2", "slug": ""}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["slug"], "edge")
        # Its own slug is not a clash with itself.
        r = self.client.patch(f"{URL}{g['id']}/", {"slug": "edge"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
