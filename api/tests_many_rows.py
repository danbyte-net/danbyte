"""What was slow with thousands of rows: the number of queries doesn't grow with
them, and each row still gets what a save of it gave."""
from __future__ import annotations

from unittest import mock

from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APITestCase

from api.models import (
    Device,
    DeviceType,
    Interface,
    InterfaceTemplate,
    IPAddress,
    MACAddress,
    Manufacturer,
    Prefix,
    SearchEntry,
    Site,
)
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant
from integrations.models import Webhook


class _Fleet(APITestCase):
    def setUp(self):
        self.org = Organization.objects.create(name="O", slug="o")
        self.tenant, self.site, self.type = self.fleet("t")
        self.login(User.objects.create_superuser("root", "r@a.c", "pw"))

    def login(self, user):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def fleet(self, slug):
        tenant = Tenant.objects.create(org=self.org, name=slug, slug=slug)
        site = Site.objects.create(tenant=tenant, name="A")
        maker = Manufacturer.objects.create(tenant=tenant, name="M", slug="m")
        kind = DeviceType.objects.create(tenant=tenant, manufacturer=maker, model="SW")
        for n in ("Gi{position}/1", "Gi{position}/2"):
            InterfaceTemplate.objects.create(device_type=kind, name=n, type="1000base-t")
        return tenant, site, kind

    def devices(self, n, *, tenant=None, site=None, kind=None, ports=("Gi1/1", "Gi1/2")):
        start = Device.objects.count()
        rows = Device.objects.bulk_create([
            Device(tenant=tenant or self.tenant, site=site or self.site, numid=start + i + 1,
                   device_type=kind or self.type, name=f"d{start + i:03}") for i in range(n)])
        Interface.objects.bulk_create([Interface(device=d, name=p) for d in rows for p in ports])
        return rows

    def queries(self, call) -> int:
        with CaptureQueriesContext(connection) as asked:
            self.assertLess(call().status_code, 300)
        return len(asked)

    def hook(self):
        return Webhook.objects.create(
            tenant=self.tenant, name="w", payload_url="https://hook.test", enabled=True,
            object_types=["*"], on_update=True)


class SyncPreviewTests(_Fleet):
    def preview(self):
        return self.client.post(f"/api/device-types/{self.type.pk}/sync-devices/", {},
                                format="json")

    def test_it_asks_the_same_for_any_number_of_devices(self):
        self.devices(3)
        few = self.queries(self.preview)
        self.devices(30)
        self.assertLessEqual(self.queries(self.preview), few)

    def test_what_it_says(self):
        self.devices(2)
        differs, = self.devices(1, ports=("Gi1/1", "Vlan1", "Vlan2"))
        member, = self.devices(1, ports=("Gi3/1", "Gi3/2"))
        Device.objects.filter(pk=member.pk).update(vc_position=3)
        prefix = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24")
        for i, name in ((1, "Vlan1"), (2, "Vlan1"), (3, "Gi1/1")):
            IPAddress.objects.create(
                tenant=self.tenant, prefix=prefix, ip_address=f"10.0.0.{i}",
                assigned_interface=differs.interfaces.get(name=name))
        self.assertEqual(self.preview().json(), {
            "applied": False,
            "totals": {"devices": 4, "changing": 1, "skipped": 0, "extra_with_ips": 1},
            "devices": [{"id": str(differs.pk), "name": differs.name, "add": 1, "extra": 2,
                         "interfaces_with_ips": 1}]})

    def test_devices_somebody_may_not_change_are_counted(self):
        other = Site.objects.create(tenant=self.tenant, name="B")
        self.devices(2, ports=())
        self.devices(3, site=other, ports=())
        user = User.objects.create_user("local", password="x")
        UserProfile.objects.create(user=user, role="custom").tenants.add(self.tenant)
        for slug, actions in (("device", ["view", "change"]), ("devicetype", ["view", "change"])):
            perm = ObjectPermission.objects.create(
                name=slug, object_types=[slug], actions=actions)
            perm.users.add(user)
            perm.tenants.add(self.tenant)
            if slug == "device":
                perm.sites.add(self.site)
        self.login(user)
        self.assertEqual(self.preview().json()["totals"],
                         {"devices": 5, "changing": 2, "skipped": 3, "extra_with_ips": 0})


class MoveTests(_Fleet):
    def setUp(self):
        super().setUp()
        r = self.client.post(f"/api/device-types/{self.type.pk}/copy/",
                             {"site_id": str(self.site.pk)}, format="json")
        self.copy = DeviceType.objects.get(pk=r.json()["id"])

    def move(self, back=False):
        source, target = (self.copy, self.type) if back else (self.type, self.copy)
        return self.client.post(f"/api/device-types/{source.pk}/move-devices/",
                                {"to": str(target.pk), "ids": "all"}, format="json")

    def test_it_asks_the_same_for_any_number_of_devices(self):
        self.devices(3)
        few = self.queries(self.move)
        self.devices(30)
        self.assertLessEqual(self.queries(self.move), few)
        self.assertEqual(Device.objects.filter(device_type=self.copy).count(), 33)

    def test_each_device_gets_what_a_save_gives(self):
        rows = self.devices(3)
        before = Device.objects.get(pk=rows[0].pk).updated_at
        self.hook()
        with mock.patch("integrations.webhooks._enqueue") as sent, \
                self.captureOnCommitCallbacks(execute=True):
            self.move()
        self.assertEqual({c.args[3] for c in sent.call_args_list}, {str(d.pk) for d in rows})
        entries = ChangeLogEntry.objects.filter(object_type="api.device")
        self.assertEqual(entries.count(), 3)
        entry = entries.first()
        self.assertEqual(entry.changes, {"device_type": {
            "old": str(self.type.pk), "new": str(self.copy.pk)}})
        self.assertIn("Moved from", entry.cause)
        self.assertGreater(Device.objects.get(pk=rows[0].pk).updated_at, before)
        self.assertEqual(SearchEntry.objects.filter(
            object_type="device", object_id__in=[d.pk for d in rows]).count(), 3)


class NewPrefixTests(_Fleet):
    def setUp(self):
        super().setUp()
        self.wide = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/8")

    def addresses(self, third, n):
        IPAddress.objects.bulk_create([IPAddress(
            tenant=self.tenant, prefix=self.wide, ip_address=f"10.{third}.0.{i + 1}",
            numid=third * 1000 + i) for i in range(n)])

    def add(self, cidr):
        return self.client.post("/api/prefixes/", {"cidr": cidr}, format="json")

    def test_it_asks_the_same_for_any_number_of_addresses(self):
        self.addresses(1, 3)
        few = self.queries(lambda: self.add("10.1.0.0/16"))
        self.addresses(2, 40)
        self.assertLessEqual(self.queries(lambda: self.add("10.2.0.0/16")), few)
        self.assertEqual(IPAddress.objects.filter(prefix__cidr="10.2.0.0/16").count(), 40)

    def test_each_address_is_logged_and_told(self):
        self.addresses(1, 2)
        self.hook()
        with mock.patch("integrations.webhooks._enqueue") as sent, \
                self.captureOnCommitCallbacks(execute=True):
            new = self.add("10.1.0.0/16").json()["id"]
        self.assertEqual([c.args[2] for c in sent.call_args_list].count("ipaddress"), 2)
        entries = ChangeLogEntry.objects.filter(object_type="api.ipaddress")
        self.assertEqual([e.changes["prefix"]["new"] for e in entries], [new, new])


class DeleteTenantTests(_Fleet):
    def test_a_large_one(self):
        """Every table that points at a port is asked once, not with each id."""
        ports = 150
        other, site, kind = self.fleet("u")
        few = self.delete_with(other, site, kind, ports)
        other, site, kind = self.fleet("v")
        self.assertLessEqual(self.delete_with(other, site, kind, ports * 2), few + 10)
        # The neighbour is untouched.
        self.assertTrue(DeviceType.objects.filter(pk=self.type.pk).exists())

    def delete_with(self, tenant, site, kind, n) -> int:
        rows = self.devices(n, tenant=tenant, site=site, kind=kind, ports=("a", "b"))
        ports = list(Interface.objects.filter(device__in=rows))
        Interface.objects.filter(pk=ports[0].pk).update(lag=ports[1])
        # Two ports with one MAC would become the same unassigned one (#37).
        for p in ports[:2]:
            MACAddress.objects.create(tenant=tenant, mac_address="02:00:00:00:00:01",
                                      assigned_interface=p)
        asked = self.queries(
            lambda: self.client.delete(f"/api/tenants/{tenant.pk}/"))
        self.assertFalse(Device.objects.filter(pk__in=[d.pk for d in rows]).exists())
        self.assertFalse(SearchEntry.objects.filter(tenant_id=tenant.pk).exists())
        return asked

    def test_rows_of_another_tenant_are_looked_up(self):
        """A table without rows for the tenant can have some for another one."""
        from core import tenant_delete

        other, site, kind = self.fleet("u")
        theirs = Interface.objects.filter(device__in=self.devices(
            2, tenant=other, site=site, kind=kind, ports=("a",)))
        mac = MACAddress.objects.create(tenant=other, mac_address="02:00:00:00:00:02",
                                        assigned_interface=theirs[0])
        field = MACAddress._meta.get_field("assigned_interface")
        going = tenant_delete._going.set({"tenant": self.tenant.pk, "files": set(), "empty": {}})
        self.addCleanup(tenant_delete._going.reset, going)
        collector = tenant_delete._Collector(self.tenant, using="default")
        with mock.patch.object(tenant_delete, "MANY", 1):
            found = collector.related_objects(MACAddress, [field], list(theirs))
        self.assertEqual(list(found), [mac])
