"""Tabs pinned to the bar of a detail page (#586): storage and validation of
the ``tab_pins`` preference."""
from __future__ import annotations

from django.contrib.auth.models import User
from django.test import SimpleTestCase
from rest_framework.test import APITestCase

from auth_api.models import UserProfile
from auth_api.tab_pins import clean_tab_pins
from core.models import Organization, Tenant

PINS = {"/devices/$id": ["snmp", "routing"], "/sites/$id": ["racks"]}


class CleanTabPinsTests(SimpleTestCase):
    def test_keeps_the_order_and_drops_duplicates_and_empty_pages(self):
        self.assertEqual(clean_tab_pins(PINS), PINS)
        self.assertEqual(
            clean_tab_pins({"/devices/$id": ["snmp", "ips", "snmp"], "/racks/$id": []}),
            {"/devices/$id": ["snmp", "ips"]},
        )

    def test_rejects_malformed_pins(self):
        bad = [
            [],
            "snmp",
            {"": ["snmp"]},
            {"p" * 201: ["snmp"]},
            {"/devices/$id": "snmp"},
            {"/devices/$id": [1]},
            {"/devices/$id": [""]},
            {"/devices/$id": ["x" * 201]},
            {"/devices/$id": [f"t{n}" for n in range(51)]},
            {f"/p{n}": ["snmp"] for n in range(201)},
        ]
        for value in bad:
            with self.subTest(value=value), self.assertRaises(ValueError):
                clean_tab_pins(value)


class TabPinsEndpointTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="Org", slug="org")
        self.t = Tenant.objects.create(org=org, name="Acme", slug="acme")

    def _login(self, name):
        user, created = User.objects.get_or_create(username=name)
        if created:
            UserProfile.objects.create(user=user, role="reader").tenants.add(self.t)
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.t.id)
        s.save()

    def _put(self, value):
        return self.client.put("/api/me/prefs/", {"tab_pins": value}, format="json")

    def _get(self):
        return self.client.get("/api/me/prefs/").json()["values"]["tab_pins"]

    def test_pins_are_each_persons_own(self):
        self._login("a")
        self.assertIsNone(self._get())
        self.assertEqual(self._put(PINS).status_code, 200)
        self._login("b")
        self.assertIsNone(self._get())
        self._put({"/devices/$id": ["config"]})
        self._login("a")
        self.assertEqual(self._get(), PINS)

    def test_a_malformed_value_is_refused_and_nothing_changes(self):
        self._login("a")
        self._put(PINS)
        r = self._put({"/devices/$id": "snmp"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("tab_pins", r.json()["error"])
        self.assertEqual(self._get(), PINS)
