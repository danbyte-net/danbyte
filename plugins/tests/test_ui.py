"""Server-driven UI metadata endpoint (/api/plugins/ui/)."""
from __future__ import annotations

from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from auth_api.models import UserProfile
from core.models import Organization, Tenant
from plugins import ui_registry
from plugins.models import PluginConfig
from plugins.ui_registry import NavItemSpec, NavSectionSpec, ui_payload

UI_URL = "/api/plugins/ui/"


class PluginUiTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        u = User.objects.create_user("m", password="x")
        UserProfile.objects.create(user=u, role="custom").tenants.add(self.tenant)
        self.client.force_login(u)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def test_returns_example_specs_when_enabled(self):
        data = self.client.get(UI_URL).json()
        nav_titles = [n["title"] for n in data["nav"]]
        self.assertIn("Widgets", nav_titles)
        kinds = sorted(p["kind"] for p in data["pages"] if p["plugin"] == "example")
        self.assertEqual(kinds, ["detail", "list"])
        self.assertTrue(any(p["plugin"] == "example" for p in data["panels"]))
        # A nav item carries its RBAC gate for the frontend.
        widgets = next(n for n in data["nav"] if n["title"] == "Widgets")
        self.assertEqual(widgets["object_type"], "widget")

    def test_empty_when_plugin_disabled_for_tenant(self):
        PluginConfig.objects.create(
            tenant=self.tenant, plugin_slug="example", enabled=False
        )
        data = self.client.get(UI_URL).json()
        self.assertFalse(any(n["plugin"] == "example" for n in data["nav"]))
        self.assertFalse(any(p["plugin"] == "example" for p in data["pages"]))
        self.assertFalse(any(p["plugin"] == "example" for p in data["panels"]))

    def test_requires_auth(self):
        self.client.logout()
        self.assertIn(self.client.get(UI_URL).status_code, (401, 403))


class NavPlacementTests(APITestCase):
    """Where a plugin's menu entries start out (#589)."""

    def setUp(self):
        self.nav, self.sections = list(ui_registry._NAV), list(ui_registry._SECTIONS)
        self.addCleanup(self._restore)

    def _restore(self):
        ui_registry._NAV[:] = self.nav
        ui_registry._SECTIONS[:] = self.sections

    def test_an_item_scrolls_with_its_section_unless_it_asks(self):
        ui_registry.register_nav_item(NavItemSpec(plugin="acme", title="A", url="/p/acme/a"))
        ui_registry.register_nav_item(
            NavItemSpec(plugin="acme", title="B", url="/p/acme/b", bottom=True))
        nav = ui_payload({"acme"})["nav"]
        self.assertEqual([(n["title"], n["bottom"]) for n in nav], [("A", False), ("B", True)])

    def test_a_section_is_sent_for_enabled_plugins_only(self):
        ui_registry.register_nav_section(
            NavSectionSpec(plugin="acme", title="Acme", bottom=True))
        self.assertEqual(ui_payload({"acme"})["sections"],
                         [{"plugin": "acme", "title": "Acme", "bottom": True}])
        self.assertEqual(ui_payload({"other"})["sections"], [])

    def test_bottom_must_be_a_bool(self):
        # "no" is truthy: it would put the entry where it was told not to.
        for bad in ("no", 1, None):
            with self.subTest(value=bad):
                with self.assertRaisesMessage(TypeError, "plugin 'acme': bottom must be"):
                    NavItemSpec(plugin="acme", title="A", url="/p/acme/a", bottom=bad)
                with self.assertRaisesMessage(TypeError, "plugin 'acme': bottom must be"):
                    NavSectionSpec(plugin="acme", title="Acme", bottom=bad)
