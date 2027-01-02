"""The Ansible inventory reads the same few queries however many hosts there
are, and says the same about each (#641)."""
from __future__ import annotations

from unittest import mock

from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APITestCase

from api.inventory_views import device_groups, device_hostvars, vm_groups, vm_hostvars
from api.models import (
    Cluster,
    ClusterType,
    ConfigContext,
    Device,
    DeviceRole,
    Interface,
    IPAddress,
    Platform,
    Prefix,
    Region,
    Site,
    VirtualMachine,
    VLAN,
    VMInterface,
)
from api.test_utils import status_for
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tag, Tenant


class InventoryQueryTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = t = Tenant.objects.create(org=org, name="T", slug="t")
        other = Tenant.objects.create(org=org, name="X", slug="x")
        world = Region.objects.create(tenant=t, name="World", slug="world")
        self.sites = [Site.objects.create(tenant=t, name="Nowhere")]
        for n in range(3):
            country = Region.objects.create(tenant=t, name=f"C{n}", slug=f"c{n}", parent=world)
            town = Region.objects.create(tenant=t, name=f"T{n}", slug=f"t{n}", parent=country)
            self.sites.append(Site.objects.create(tenant=t, name=f"S{n}", region=town))
        self.role = DeviceRole.objects.create(tenant=t, name="R", slug="r")
        self.platform = Platform.objects.create(tenant=t, name="P", slug="p")
        self.tag = Tag.objects.create(tenant=t, name="G", slug="g")
        self.cluster = Cluster.objects.create(
            tenant=t, name="c", type=ClusterType.objects.create(tenant=t, name="K", slug="k"))

        def context(name, weight, data, tenant=t, active=True, **on):
            row = ConfigContext.objects.create(
                tenant=tenant, name=name, weight=weight, data=data, is_active=active)
            for field, value in on.items():
                getattr(row, field).add(value)

        context("all", 10, {"ntp": ["a"], "dns": {"one": 1, "two": 2}})
        context("world", 20, {"dns": {"two": 22}, "world": True}, regions=world)
        context("country", 30, {"dns": {"three": 3}}, regions=self.sites[2].region.parent)
        context("site", 40, {"site": 1}, sites=self.sites[1])
        context("role", 5, {"ntp": ["b"]}, device_roles=self.role)
        context("platform", 50, {"p": 1}, platforms=self.platform)
        context("tag", 60, {"dns": {"one": "tag"}}, tags=self.tag)
        context("off", 70, {"off": True}, active=False)
        context("foreign", 80, {"foreign": True}, tenant=other)
        self.client.force_login(User.objects.create_superuser("su", "s@example.com", "x"))
        s = self.client.session
        s["current_tenant_id"] = str(t.id)
        s.save()

    def hosts(self, start, count):
        for n in range(start, start + count):
            common = dict(
                tenant=self.tenant, site=(None, *self.sites)[n % 5],
                role=self.role if n % 2 else None, platform=self.platform if n % 3 else None,
                status=status_for(self.tenant), custom_fields={"backup": bool(n % 2)},
                local_context_data={"dns": {"local": n}} if n % 4 == 0 else None)
            if common["site"] is not None:
                device = Device.objects.create(name=f"d{n}", **common)
                if n % 2:
                    device.tags.add(self.tag)
            vm = VirtualMachine.objects.create(name=f"v{n}", cluster=self.cluster, **common)
            if n % 3 == 0:
                vm.tags.add(self.tag)

    def read(self):
        with CaptureQueriesContext(connection) as queries:
            r = self.client.get("/api/inventory/ansible/")
        self.assertEqual(r.status_code, 200)
        return r.json(), len(queries)

    def test_the_whole_answer(self):
        self.hosts(0, 20)
        answer, _ = self.read()
        hosts, groups = {}, {}
        for model, hostvars, names in ((Device, device_hostvars, device_groups),
                                       (VirtualMachine, vm_hostvars, vm_groups)):
            for pk in model.objects.filter(tenant=self.tenant).values_list("pk", flat=True):
                host = model.objects.get(pk=pk)  # one at a time, nothing shared
                hosts[host.name] = hostvars(host, **(
                    {"providers": False} if model is Device else {}))
                for group in names(host):
                    groups.setdefault(group, []).append(host.name)
        self.assertEqual(answer.pop("_meta"), {"hostvars": hosts})
        self.assertEqual(answer.pop("all"), {"children": sorted(groups)})
        self.assertEqual(answer.pop("ungrouped"), {"hosts": []})
        self.assertEqual(answer, {g: {"hosts": sorted(h)} for g, h in groups.items()})
        # What it merges to, said out loud for one host of each kind of match.
        self.assertEqual(hosts["d2"]["config_context"],
                         {"ntp": ["a"], "dns": {"one": 1, "two": 22}, "world": True,
                          "site": 1, "p": 1})
        self.assertEqual(hosts["d13"]["config_context"],
                         {"ntp": ["a"], "dns": {"one": "tag", "two": 22, "three": 3},
                          "world": True, "p": 1})
        self.assertEqual(hosts["v0"]["config_context"],
                         {"ntp": ["a"], "dns": {"one": "tag", "two": 2, "local": 0}})

    def test_the_interfaces(self):
        """In order, each with its own addresses, VLAN and tags."""
        self.hosts(0, 7)
        t = self.tenant
        vlan = VLAN.objects.create(tenant=t, vlan_id=7, name="seven")
        prefix = Prefix.objects.create(tenant=t, cidr="192.0.2.0/24", status=status_for(t))
        other = Tag.objects.create(tenant=t, name="A first", slug="z-last")
        n = 0
        for host in (*Device.objects.order_by("name"), *VirtualMachine.objects.order_by("name")):
            device = isinstance(host, Device)
            for name in ("e10", "e2"):
                n += 1
                more = {"type": "1000base-t", "virtual": False} if device else {}
                port = (Interface if device else VMInterface).objects.create(
                    **{"device" if device else "vm": host}, name=name, mtu=1500, vlan=vlan,
                    speed="1G", mac_address="02:00:00:00:00:01",
                    custom_fields={"n": n}, **more)
                port.tags.add(self.tag, other)
                for k, length in ((0, None), (1, 31)):
                    IPAddress.objects.create(
                        tenant=t, prefix=prefix, ip_address=f"192.0.2.{n * 2 + k}",
                        mask_length=length, **{
                            "assigned_interface" if device else "assigned_vm_interface": port})
        whole, _ = self.read()
        want = {"mac_address": "02:00:00:00:00:01", "mtu": 1500, "speed": "1G", "enabled": True,
                "vlan": {"vid": 7, "name": "seven"}, "tags": ["z-last", "g"]}
        first = {"name": "e2", **want, "custom_fields": {"n": 2}, "ip_addresses": [
            {"address": "192.0.2.4", "cidr": "192.0.2.4/24"},
            {"address": "192.0.2.5", "cidr": "192.0.2.5/31"}]}
        names = {h: [i["name"] for i in v["danbyte"]["interfaces"]]
                 for h, v in whole["_meta"]["hostvars"].items()}
        self.assertEqual(set(map(tuple, names.values())), {("e2", "e10")})
        device = Device.objects.order_by("name").first().name
        self.assertEqual(whole["_meta"]["hostvars"][device]["danbyte"]["interfaces"][0],
                         {**first, "type": "1000base-t", "virtual": False})
        self.assertNotIn("type", whole["_meta"]["hostvars"]["v0"]["danbyte"]["interfaces"][0])
        # The same when the hosts are read in several groups.
        with mock.patch("api.inventory_views.HOSTS_AT_ONCE", 2):
            self.assertEqual(self.read()[0], whole)

    def test_the_queries_do_not_grow(self):
        self.hosts(0, 10)
        self.read()
        _, few = self.read()
        self.hosts(10, 40)
        _, many = self.read()
        self.assertEqual(many, few)

    def test_a_reader_of_one_site_gets_its_hosts_only(self):
        self.hosts(0, 10)
        reader = User.objects.create_user("reader")
        grant = ObjectPermission.objects.create(
            name="r", object_types=["device"], actions=["view"])
        grant.tenants.add(self.tenant)
        grant.sites.add(self.sites[1])
        grant.users.add(reader)
        UserProfile.objects.get_or_create(user=reader)[0].tenants.add(self.tenant)
        self.client.force_login(reader)
        self.client.post(f"/api/tenants/{self.tenant.id}/switch/")
        self.assertEqual(sorted(self.read()[0]["_meta"]["hostvars"]), ["d2", "d7"])
