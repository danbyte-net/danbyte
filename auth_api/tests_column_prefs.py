"""Per-user table column layouts - /api/prefs/columns/<table_id>/.

A layout is ``order`` + ``hidden``, and since pinned columns an optional
``pinned`` list. Layouts saved before pins existed carry no ``pinned`` key and
must keep loading and saving unchanged. ``widths`` is the same: optional, and
kept when a page that does not know it saves.
"""
from __future__ import annotations

from django.contrib.auth.models import User
from django.test import SimpleTestCase
from rest_framework.test import APITestCase

from auth_api.column_prefs import (
    MAX_COLUMN_ID,
    MAX_WIDTH,
    MAX_WIDTHS,
    MIN_WIDTH,
    _validate_payload,
    clean_layout,
)
from auth_api.models import UserPreference, UserProfile
from core.models import Organization, Tenant


def _body(data) -> bytes:
    import json

    return json.dumps(data).encode()


class ValidatePayloadTests(SimpleTestCase):
    def test_old_layout_without_pins_keeps_its_shape(self):
        out = _validate_payload(_body({"order": ["name"], "hidden": ["x"]}))
        self.assertEqual(out, {"order": ["name"], "hidden": ["x"]})

    def test_pins_are_kept_in_order_without_duplicates(self):
        out = _validate_payload(_body({
            "order": ["name", "site"], "hidden": [],
            "pinned": ["site", "name", "site"],
        }))
        self.assertEqual(out["pinned"], ["site", "name"])

    def test_rejects_malformed_pins(self):
        for bad in ("name", [1], [None], {"name": True}):
            with self.subTest(pinned=bad), self.assertRaises(ValueError):
                _validate_payload(_body({"order": [], "hidden": [], "pinned": bad}))

    def _widths(self, widths):
        return _validate_payload(
            _body({"order": [], "hidden": [], "widths": widths})
        )["widths"]

    def test_widths_are_kept(self):
        for good in ({}, {"name": MIN_WIDTH, "cf_owner": MAX_WIDTH}):
            with self.subTest(widths=good):
                self.assertEqual(self._widths(good), good)

    def test_rejects_malformed_widths(self):
        bad = [
            None, [], ["name"], "name", 120,
            {"name": "120"}, {"name": 120.5}, {"name": True}, {"name": None},
            {"name": MIN_WIDTH - 1}, {"name": MAX_WIDTH + 1}, {"name": -100},
            {"": 120}, {"x" * (MAX_COLUMN_ID + 1): 120},
            {f"c{i}": 120 for i in range(MAX_WIDTHS + 1)},
        ]
        for widths in bad:
            with self.subTest(widths=str(widths)[:60]), self.assertRaises(ValueError):
                self._widths(widths)

    def test_clean_layout_drops_what_is_no_width(self):
        raw = {"order": ["a"], "hidden": [],
               "widths": {"a": 120, "b": True, "c": "90", "d": 5}}
        self.assertEqual(clean_layout(raw)["widths"], {"a": 120})
        # Broken widths do not cost the rest of the layout.
        self.assertEqual(
            clean_layout({"order": ["a"], "widths": "wide"}),
            {"order": ["a"], "hidden": []},
        )


class ColumnPrefPinsEndpointTests(APITestCase):
    URL = "/api/prefs/columns/devices/"

    def setUp(self):
        org = Organization.objects.create(name="Org", slug="org")
        self.t = Tenant.objects.create(org=org, name="Acme", slug="acme")
        self.user = User.objects.create_user("m", password="x")
        prof = UserProfile.objects.create(user=self.user, role="reader")
        prof.tenants.add(self.t)
        self.client.force_login(self.user)
        s = self.client.session
        s["current_tenant_id"] = str(self.t.id)
        s.save()

    def test_pins_round_trip(self):
        layout = {"order": ["name", "site"], "hidden": [], "pinned": ["name"]}
        r = self.client.put(self.URL, layout, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        r = self.client.get(self.URL)
        self.assertEqual(r.json()["data"], layout)

    def test_a_layout_saved_before_pins_still_loads(self):
        UserPreference.objects.create(
            user=self.user, tenant=self.t, table_id="devices",
            data={"order": ["name"], "hidden": ["site"]},
        )
        r = self.client.get(self.URL)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["data"], {"order": ["name"], "hidden": ["site"]})

    def test_bad_pins_are_refused(self):
        r = self.client.put(
            self.URL, {"order": [], "hidden": [], "pinned": "name"}, format="json"
        )
        self.assertEqual(r.status_code, 400)

    def _put(self, **layout):
        r = self.client.put(
            self.URL, {"order": ["name"], "hidden": [], **layout}, format="json"
        )
        self.assertEqual(r.status_code, 200, r.content)
        return self.client.get(self.URL).json()["data"]

    def test_widths_round_trip(self):
        self.assertEqual(self._put(widths={"name": 180})["widths"], {"name": 180})
        r = self.client.put(
            self.URL, {"order": [], "hidden": [], "widths": {"name": 1}}, format="json"
        )
        self.assertEqual(r.status_code, 400)

    def test_a_save_that_does_not_name_them_keeps_pins_and_widths(self):
        self._put(pinned=["name"], widths={"name": 180})
        now = self._put(hidden=["site"])
        self.assertEqual(now, {
            "order": ["name"], "hidden": ["site"],
            "pinned": ["name"], "widths": {"name": 180},
        })

    def test_empty_pins_and_widths_clear_them(self):
        self._put(pinned=["name"], widths={"name": 180})
        now = self._put(pinned=[], widths={})
        self.assertEqual((now["pinned"], now["widths"]), ([], {}))

    def test_a_first_save_keeps_the_widths_of_the_default(self):
        UserPreference.objects.create(
            user=None, tenant=self.t, table_id="devices",
            data={"order": ["name"], "hidden": [], "widths": {"name": 200}},
        )
        self.assertEqual(self._put(hidden=["site"])["widths"], {"name": 200})
