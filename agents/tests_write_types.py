"""What the write tools refuse, whoever asks (agents.write_types)."""
from __future__ import annotations

from django.contrib.auth.models import Group, User

from api.models import Device, Site
from auth_api.models import ApiToken, ObjectPermission
from auth_api.object_types import ACCESS_TYPES
from core.models import TenantSettings
from integrations.models import IntegrationSettings, Webhook
from planning.models import PlannedChange

from . import dispatch, write_types
from .tests_mcp import _Base


class ListTests(_Base):
    def test_every_type_is_in_one_list(self):
        known = set(dispatch.known_types())
        by_hand, is_open = set(write_types.BY_HAND), set(write_types.OPEN)
        self.assertEqual(by_hand & is_open, set())
        self.assertEqual(
            known - by_hand - is_open, set(),
            "A new type: put it in agents/write_types.py. BY_HAND when it decides who has "
            "access, runs code, holds a password or says where something is sent.")
        self.assertEqual((by_hand | is_open) - known, set(), "These types are gone.")

    def test_what_has_to_be_by_hand(self):
        for slug in ACCESS_TYPES:
            self.assertIn(slug, write_types.BY_HAND)
        for slug, (_prefix, viewset) in dispatch._routes().items():
            secret = dispatch.secret_field_names(viewset.queryset.model)
            if secret:
                self.assertIn(slug, write_types.BY_HAND, f"{slug} stores {sorted(secret)}")

    def test_a_type_nobody_looked_at_is_refused(self):
        self.assertIn("by a person", write_types.why_not("somethingnew"))


class RefusedTests(_Base):
    def setUp(self):
        super().setUp()
        IntegrationSettings.objects.filter(tenant=self.tenant).update(ai_writes_enabled=True)
        User.objects.filter(pk=self.user.pk).update(is_superuser=True)

    def tries(self):
        hook = Webhook.objects.create(
            tenant=self.tenant, name="Hook", payload_url="https://example.com/a")
        group = Group.objects.create(name="Admins")
        rows = [("create", {"type": slug, "payload": {"name": "x"}})
                for slug in write_types.BY_HAND]
        return rows + [
            ("create", {"type": "Users", "payload": {
                "username": "evil", "password": "Abc-12345-x", "is_superuser": True}}),
            ("create", {"type": "object_permission", "payload": {
                "name": "all", "object_types": ["*"], "actions": ["change"]}}),
            ("update", {"type": "user", "id": str(self.user.pk),
                        "payload": {"groups": [group.pk]}}),
            ("update", {"type": "webhook", "id": str(hook.pk),
                        "payload": {"payload_url": "https://example.net/b"}}),
            ("delete", {"type": "group", "id": str(group.pk), "confirm": "Admins"}),
            ("create", {"type": "plannedchange", "payload": {
                "kind": "create", "object_type": "scripting.script",
                "payload": {"name": "x", "source": "1"}}}),
            ("create", {"type": "slaagreement", "payload": {
                "name": "A", "report_recipients": ["x@example.net"]}}),
        ]

    def refused_everywhere(self):
        before = (User.objects.count(), Group.objects.count() + 1,
                  ObjectPermission.objects.count())
        for name, args in self.tries():
            got = self.tool(name, args)
            self.assertIn("can only be changed by a person", got.get("error", got), args["type"])
        self.assertEqual((User.objects.count(), Group.objects.count(),
                          ObjectPermission.objects.count()), before)
        self.assertEqual(Webhook.objects.get().payload_url, "https://example.com/a")
        self.assertFalse(PlannedChange.objects.exists())

    def test_live(self):
        self.refused_everywhere()

    def test_proposed(self):
        TenantSettings.objects.update_or_create(
            tenant=self.tenant, defaults={"max_agent_mode": "propose"})
        self.refused_everywhere()

    def test_it_says_where(self):
        got = self.tool("create", {"type": "users", "payload": {}})["error"]
        self.assertEqual(got, "Users can only be changed by a person, not by an assistant or "
                              "an agent: do it in Danbyte on /users.")

    def test_explain_says_it_and_reading_stays(self):
        got = self.tool("explain", {"type": "group"})
        self.assertEqual(got["you_may"], ["view"])
        self.assertIn("/groups", got["by_hand"])
        Group.objects.create(name="Readers")
        self.assertTrue(self.tool("list", {"type": "group"})["rows"])
        self.assertNotIn("by_hand", self.tool("explain", {"type": "device"}))

    def test_the_useful_ones_still_work(self):
        made = self.tool("create", {"type": "tag", "payload": {"name": "Old", "slug": "old"}})
        self.assertTrue(made.get("created"), made)
        got = self.tool("update", {"type": "device", "id": self.device.name,
                                   "payload": {"description": "x"}})
        self.assertTrue(got.get("updated"), got)
        self.assertEqual(Device.objects.get(pk=self.device.pk).description, "x")
        site = Site.objects.create(tenant=self.tenant, name="Gone")
        self.assertTrue(self.tool("delete", {
            "type": "site", "id": str(site.pk), "confirm": "Gone"})["deleted"])
        self.assertTrue(ApiToken.objects.filter(pk=self.token.pk).exists())
