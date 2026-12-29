"""A superscript number (²) is a digit to Python and yet no number: it finds
nothing, and it doesn't break a list (#638)."""
from __future__ import annotations

import re
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import User
from django.test import SimpleTestCase
from rest_framework.test import APITestCase

from api.speed import normalize_speed, speed_mbps
from core.models import Organization, Tenant


class SuperscriptTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.client.force_login(User.objects.create_superuser("root", "r@example.com", "x"))
        s = self.client.session
        s["current_tenant_id"] = str(tenant.id)
        s.save()

    def test_every_list(self):
        from api.api_urls import router

        checked = 0
        for prefix, viewset, _name in router.registry:
            if not hasattr(viewset, "list") or "(" in prefix:
                continue
            r = self.client.get(f"/api/{prefix}/", {"search": "²"})
            if r.status_code == 405:
                continue
            with self.subTest(prefix):
                self.assertLess(r.status_code, 500)
            checked += 1
        self.assertGreater(checked, 150)

    def test_the_rest(self):
        for url in (
            "/api/deliveries/?search=²", "/api/monitoring/latency/?hours=²",
            "/api/monitoring/latency/?days=²", "/api/monitoring/explore/?hours=²",
            "/api/sbom/?tag=²", "/api/search/?q=²", "/api/asns/?search=as²",
        ):
            with self.subTest(url):
                self.assertLess(self.client.get(url).status_code, 500)
        r = self.client.post("/api/routing/ospf-areas/", {"name": "a", "area_id": "²"},
                             format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("area_id", r.json())
        self.assertIsNone(speed_mbps("²"))
        self.assertEqual(normalize_speed("²"), "²")


class IsDigitGuardTests(SimpleTestCase):
    def test_nothing_asks_isdigit(self):
        """``"²".isdigit()`` is true and ``int("²")`` fails: ``isdecimal()``
        says what ``int`` takes."""
        root, found = Path(settings.BASE_DIR), []
        for app in sorted(p for p in root.iterdir() if (p / "__init__.py").is_file()):
            for path in app.rglob("*.py"):
                if {"tests", "migrations"} & set(path.parts) or path.name.startswith("tests"):
                    continue
                if re.search(
                        r"\.(isdigit|isnumeric)\(", path.read_text()):
                    found.append(str(path.relative_to(root)))
        self.assertEqual(found, [], "Use isdecimal() where int() follows.")
