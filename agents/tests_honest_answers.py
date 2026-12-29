"""What a tool answers is what happened: a write that would leave a field out
is refused, and a count is of every row."""
from __future__ import annotations

from django.contrib.auth.models import User
from django.test import override_settings

from api.models import Device, Prefix, Site
from core.models import Tag
from integrations.models import IntegrationSettings

from . import dispatch
from .tests_mcp import _Base


class SavedTests(_Base):
    def setUp(self):
        super().setUp()
        IntegrationSettings.objects.filter(tenant=self.tenant).update(ai_writes_enabled=True)
        User.objects.filter(pk=self.user.pk).update(is_superuser=True)
        self.old = Tag.objects.create(tenant=self.tenant, name="Old", slug="old")
        self.new = Tag.objects.create(tenant=self.tenant, name="azure-test", slug="azure-test")
        self.site = Site.objects.create(tenant=self.tenant, name="Odense")
        self.site.tags.add(self.old)

    def names(self):
        return set(Site.objects.get(pk=self.site.pk).tags.values_list("name", flat=True))

    def update(self, **arguments):
        return self.tool("update", {"type": "site", "id": "Odense", **arguments})

    def test_a_tag_is_added_and_the_others_stay(self):
        got = self.update(add_tags=["Azure-Test"])
        self.assertTrue(got["updated"])
        self.assertEqual(self.names(), {"Old", "azure-test"})
        self.update(remove_tags=["Old"])
        self.assertEqual(self.names(), {"azure-test"})

    def test_tags_in_the_payload(self):
        self.assertIn("add_tags", self.update(payload={"tags": ["azure-test"]})["error"])
        self.assertEqual(self.names(), {"Old"})
        self.update(payload={"add_tags": ["azure-test"]})
        self.assertEqual(self.names(), {"Old", "azure-test"})

    def test_a_tag_that_is_not_there(self):
        error = self.update(add_tags=["nope"])["error"]
        self.assertIn("Nothing was saved. There is no tag called 'nope'", error)
        self.assertEqual(self.names(), {"Old"})

    def test_a_new_object_gets_its_tags(self):
        self.tool("create", {"type": "site", "payload": {"name": "Ribe", "tags": ["old"]}})
        self.assertEqual(
            list(Site.objects.get(name="Ribe").tags.values_list("name", flat=True)), ["Old"])

    def test_a_field_that_would_be_left_out_is_refused(self):
        error = self.update(payload={"description": "x", "region": "North"})["error"]
        self.assertIn("Nothing was saved", error)
        self.assertIn("region (use region_id", error)
        self.assertEqual(Site.objects.get(pk=self.site.pk).description, "")
        self.assertIn("colour", self.tool(
            "create", {"type": "site", "payload": {"name": "Vejle", "colour": "red"}})["error"])
        self.assertFalse(Site.objects.filter(name="Vejle").exists())

    def test_an_update_of_nothing_is_no_success(self):
        self.assertIn("Nothing was saved", self.update()["error"])


class CountTests(_Base):
    def setUp(self):
        super().setUp()
        first = Device.objects.filter(tenant=self.tenant).first()
        self.site = Site.objects.create(tenant=self.tenant, name="Big")
        Device.objects.bulk_create([
            Device(tenant=self.tenant, name=f"big-{n:03}", site=self.site,
                   device_type=first.device_type, role=first.role) for n in range(12)])
        self.all = Device.objects.filter(tenant=self.tenant).count()

    @override_settings(ALLOWED_HOSTS=["danbyte.acme.com"], API_MAX_PAGE_SIZE=5)
    def test_more_than_a_page_with_the_hosts_of_an_install(self):
        """A list with a next page builds a link, and Django checks its host."""
        principal = self.principal()
        self.assertEqual(dispatch.list_objects(principal, "device", {}, limit=1)["total"], self.all)
        got = dispatch.list_objects(principal, "device", {"site": "Big"}, limit=3)
        self.assertEqual((got["total"], got["returned"], got["truncated"]), (12, 3, True))
        names, cursor = [], 0
        while cursor is not None:
            page = dispatch.list_objects(
                principal, "device", {"site": "Big"}, limit=5, cursor=cursor)
            self.assertEqual(page["total"], 12)
            names += [r["name"] for r in page["rows"]]
            cursor = page["next_cursor"]
        self.assertEqual(sorted(names), [f"big-{n:03}" for n in range(12)])

    def test_a_filter_on_nothing_is_refused(self):
        """Left out, it would give every row as a match."""
        error = self.tool("list", {"type": "device", "filters": {"used_min": 80}})["error"]
        self.assertIn("There is no used_min to filter on", error)
        self.assertIn("interface_count", error)

    def test_at_least_and_at_most(self):
        for cidr in ("10.1.0.0/24", "10.2.0.0/31", "10.3.0.0/16"):
            Prefix.objects.create(tenant=self.tenant, cidr=cidr)
        rows = [{"utilisation_pct": n} for n in (0, 80, 100, None)]
        self.assertEqual([dispatch._matches(r, "utilisation_pct_min", 80) for r in rows],
                         [False, True, True, False])
        self.assertEqual([dispatch._matches(r, "utilisation_pct__lte", "80") for r in rows],
                         [True, True, False, False])
        got = self.tool("list", {"type": "prefix", "filters": {"utilisation_pct_min": 80}})
        self.assertEqual(got["rows"], [])
        got = self.tool("count", {"type": "prefix", "filters": {"utilisation_pct_max": 80}})
        self.assertEqual(got["count"], Prefix.objects.filter(tenant=self.tenant).count())

    def principal(self):
        return dispatch.Principal(user=self.user, token=None, tenant=self.tenant, mode="read")
