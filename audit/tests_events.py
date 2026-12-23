"""Entries that hold plain facts, and a machine's logins on its own log."""
from __future__ import annotations

from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from api.models import Device
from audit import events
from audit.models import ChangeAction, ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile
from core.models import DeploymentSettings, Organization, Tenant
from monitoring.models import DeviceCredential


class FactsTests(APITestCase):
    def test_an_old_terminal_entry_reads_as_facts(self):
        got = events.facts({"connected": "ssh_terminal", "host": "10.0.0.5"})
        self.assertEqual([(f["label"], f["value"]) for f in got],
                         [("Session", "SSH terminal"), ("Host", "10.0.0.5")])

    def test_a_before_and_after_is_no_fact(self):
        self.assertEqual(events.facts({"name": {"old": "a", "new": "b"},
                                       "site": {"old_hidden": True, "new": None}}), [])

    def test_an_unknown_key_reads_in_words(self):
        self.assertEqual(events.facts({"some_thing": True})[0],
                         {"key": "some_thing", "label": "Some thing", "value": "Yes"})


class MachineLoginLogTests(APITestCase):
    def setUp(self):
        s = DeploymentSettings.load()
        s.secrets_provider = "local"
        s.save()
        self.tenant = Tenant.objects.create(
            org=Organization.objects.create(name="O", slug="o"), name="T", slug="t")
        self.device = Device.objects.create(tenant=self.tenant, name="sw-1")
        self.admin = User.objects.create_superuser("root", "r@x.test", "pw")
        self._login(self.admin)

    def _login(self, user):
        UserProfile.objects.get_or_create(user=user)[0].tenants.add(self.tenant)
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def _log(self):
        return list(ChangeLogEntry.objects.filter(
            object_type="api.device", object_id=str(self.device.pk)).order_by("timestamp"))

    def _add(self, **over):
        body = {"device": str(self.device.pk), "name": "netadmin", "kind": "ssh_password",
                "username": "admin", "secret_managed": True, "password": "S3cret-marked", **over}
        r = self.client.post("/api/monitoring/device-credentials/", body, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()["id"]

    def test_added_changed_replaced_removed(self):
        before = len(self._log())
        pk = self._add()
        url = f"/api/monitoring/device-credentials/{pk}/"
        self.client.patch(url, {"username": "root"}, format="json")
        self.client.patch(url, {"password": "An0ther-marked"}, format="json")
        self.client.delete(url)
        new = self._log()[before:]
        self.assertEqual([e.changes for e in new], [
            {"login": {"old": None, "new": "netadmin (SSH password, admin)"}},
            {"login": {"old": "netadmin (SSH password, admin)",
                       "new": "netadmin (SSH password, root)"}},
            {"login": "netadmin", "login_secret": "Replaced"},
            {"login": {"old": "netadmin (SSH password, root)", "new": None}},
        ])
        self.assertEqual({e.user_name for e in new}, {"root"})
        self.assertNotIn("marked", str([(e.changes, e.pre_change, e.post_change)
                                        for e in ChangeLogEntry.objects.all()]))
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_id=pk, changes={"login_secret": "Replaced"}).exists())

    def test_deleting_the_device_says_nothing_about_its_logins(self):
        self._add()
        before = len(self._log())
        Device.objects.get(pk=self.device.pk).delete()
        self.assertEqual([e.action for e in self._log()[before:]], [ChangeAction.DELETE])
        self.assertFalse(DeviceCredential.objects.exists())

    def test_who_may_not_see_the_logins_reads_no_name(self):
        self._add()
        events.record(self.device, ChangeAction.CONNECT, {
            "connected": "ssh_terminal", "host": "10.0.0.5", "connected_as": "admin",
            "login": "netadmin"})
        reader = User.objects.create_user("reader", password="pw")
        grant = ObjectPermission.objects.create(
            name="devices", object_types=["device"], actions=["view"])
        grant.users.add(reader)
        url = f"/api/changelog/?object_type=api.device&object_id={self.device.pk}"
        self._login(reader)
        r = self.client.get(url)
        self.assertNotIn("netadmin", r.content.decode())
        self.assertNotIn("Connected as", r.content.decode())
        self.assertIn("10.0.0.5", r.content.decode())
        self._login(self.admin)
        self.assertIn("Connected as", self.client.get(url).content.decode())
