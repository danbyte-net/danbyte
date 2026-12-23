"""A save goes through while Redis is away: an install before it runs, or a
restart of it."""
from __future__ import annotations

from unittest import mock

from django.contrib.auth.models import Group, User
from django.core.cache import cache
from django.test import TestCase
from django_redis.exceptions import ConnectionInterrupted
from redis.exceptions import ConnectionError as Refused

from api.models import Device, Site
from core.models import DeploymentSettings, Organization, Tenant
from core.whats_new import record_after_migrate

from . import bookkeeping
from .models import ChangeLogEntry


def _refused(*_args, **_kwargs):
    raise ConnectionInterrupted(connection=None) from Refused("refused")


class NoRedisTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name="O", slug="o")
        cls.tenant = Tenant.objects.create(org=org, name="T", slug="t")

    def setUp(self):
        cache.clear()
        for name in ("get", "set", "add", "delete", "incr", "get_many", "set_many", "touch"):
            p = mock.patch(f"django_redis.client.DefaultClient.{name}", side_effect=_refused)
            p.start()
            self.addCleanup(p.stop)

    def test_the_cache_is_really_away(self):
        with self.assertRaises(Refused):
            cache.get("x")

    def test_objects_are_saved_and_logged(self):
        site = Site.objects.create(tenant=self.tenant, name="S")
        device = Device.objects.create(tenant=self.tenant, name="d1", site=site)
        device.description = "new"
        device.save()
        self.assertEqual(
            list(ChangeLogEntry.objects.filter(object_id=str(device.pk)).order_by("timestamp").values_list("action", flat=True)), ["create", "update"])
        device.delete()

    def test_accounts_and_the_settings_too(self):
        user = User.objects.create_user("ann", password="x")
        user.groups.add(Group.objects.create(name="G"))
        row = DeploymentSettings.load()
        row.changelog_detail = "everything"
        row.save()
        self.assertTrue(bookkeeping.everything())

    def test_the_end_of_an_upgrade(self):
        record_after_migrate(sender=None)
