"""Ports, bays and interfaces through import and export (#578). They have no
tenant column, so the first question is always whose they are."""
import csv
import io

from django.contrib.auth.models import User
from rest_framework.test import APITestCase

from api.io import io_for, io_types, tenant_path
from api.models import (
    VLAN,
    Cluster,
    ClusterType,
    ConsolePort,
    CoolingIntake,
    CoolingOutflow,
    Device,
    DeviceRole,
    DeviceType,
    FrontPort,
    Interface,
    InterfaceTemplate,
    InventoryItem,
    Manufacturer,
    RearPort,
    Site,
    VirtualMachine,
    VMInterface,
)
from api.test_utils import status_for
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tag, Tenant

COMPONENTS = ("interface", "frontport", "rearport", "consoleport", "consoleserverport",
              "powerport", "poweroutlet", "auxport", "antenna", "coolingintake",
              "coolingoutflow", "modulebay", "devicebay", "inventoryitem")


class ComponentImportTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name="O", slug="o")
        cls.t1 = Tenant.objects.create(org=org, name="T1", slug="t1")
        cls.t2 = Tenant.objects.create(org=org, name="T2", slug="t2")
        cls.root = User.objects.create_user("root", password="x", is_superuser=True)
        cls.user = User.objects.create_user("ann", password="x")
        for u in (cls.root, cls.user):
            UserProfile.objects.create(user=u).tenants.add(cls.t1)
        cls.ams = Site.objects.create(tenant=cls.t1, name="AMS")
        cls.ber = Site.objects.create(tenant=cls.t1, name="BER")
        cls.kind = cls._type(cls.t1)
        for i in range(2):
            InterfaceTemplate.objects.create(device_type=cls.kind, name=f"ge{i}", type="1000base-t")
        cls.sw1 = cls._device(cls.t1, "sw1", cls.ams, cls.kind)
        cls.sw2 = cls._device(cls.t1, "sw2", cls.ber, cls.kind)
        cls.theirs = cls._device(
            cls.t2, "sw1", Site.objects.create(tenant=cls.t2, name="AMS"), cls._type(cls.t2))
        cls.vlans = {}
        for site in (cls.ams, cls.ber):
            for n in (10, 20):
                cls.vlans[site.name, n] = VLAN.objects.create(
                    tenant=cls.t1, site=site, vlan_id=n, name=f"v{n}-{site.name}",
                    status=status_for(cls.t1))

    @staticmethod
    def _type(tenant):
        maker = Manufacturer.objects.create(tenant=tenant, name="Acme", slug="acme")
        return DeviceType.objects.create(tenant=tenant, manufacturer=maker, model="X", name="X")

    @staticmethod
    def _device(tenant, name, site, kind):
        role, _ = DeviceRole.objects.get_or_create(tenant=tenant, name="Leaf", slug="leaf")
        return Device.objects.create(tenant=tenant, name=name, site=site, device_type=kind,
                                     role=role, status=status_for(tenant))

    def setUp(self):
        self.as_(self.root)

    def as_(self, user):
        self.client.force_login(user)
        self.client.post(f"/api/tenants/{self.t1.id}/switch/")

    def send(self, slug, rows, **kw):
        resp = self.client.post(f"/api/io/{slug}/import/", {"rows": rows, **kw}, format="json")
        self.assertEqual(resp.status_code, 200, resp.content[:300])
        return resp.json()

    def ok(self, slug, rows, **kw):
        body = self.send(slug, rows, **kw)
        self.assertEqual(body["errors"], [])
        return body

    def export(self, slug, query=""):
        resp = self.client.get(f"/api/io/{slug}/export/{query}")
        self.assertEqual(resp.status_code, 200)
        return list(csv.DictReader(io.StringIO(b"".join(resp.streaming_content).decode())))

    # ── whose is it ──────────────────────────────────────────────────────
    def test_an_id_of_another_tenant_is_no_match(self):
        """Without a tenant column the lookup by id would find it."""
        for slug in COMPONENTS:
            with self.subTest(slug):
                handler = io_for(slug)
                extra = {}
                if slug == "frontport":
                    extra["rear_port"] = RearPort.objects.create(device=self.theirs, name="R")
                theirs = handler.model.objects.create(device=self.theirs, name="x9", **extra)
                self.send(slug, [{"id": str(theirs.pk), "device": "sw1", "name": "x9",
                                  "description": "taken"},
                                 {"id": str(theirs.pk), "name": "x9", "description": "taken"}])
                theirs.refresh_from_db()
                self.assertEqual((theirs.description, theirs.device_id), ("", self.theirs.pk))
                self.assertIsNone(handler.lookup({"id": str(theirs.pk), "device": "sw2",
                                                  "name": "x9"}, self.t1))

    def test_a_device_or_port_of_another_tenant_is_not_named(self):
        far = Interface.objects.create(device=self.theirs, name="ae1", type="lag")
        body = self.send("interface", [
            {"device": str(self.theirs.pk), "name": "a"},
            {"device": "sw1", "name": "b", "lag": str(far.pk)},
        ])
        self.assertEqual(len(body["errors"]), 2)
        self.assertEqual(Interface.objects.filter(device=self.theirs).count(), 1)

    def test_an_export_holds_the_tenants_own(self):
        Interface.objects.create(device=self.theirs, name="secret")
        Interface.objects.create(device=self.sw1, name="mine")
        self.assertEqual([r["name"] for r in self.export("interface")], ["mine"])

    def test_every_importable_type_reaches_a_tenant(self):
        for t in (t for t in io_types() if t["importable"]):
            self.assertIsNotNone(tenant_path(io_for(t["slug"]).model), t["slug"])

    def test_every_reference_of_a_component_stays_in_the_tenant(self):
        for slug in (*COMPONENTS, "vminterface"):
            handler = io_for(slug)
            for f in (*handler._fields.values(), *handler._lists.values()):
                if f.is_relation:
                    self.assertIsNotNone(tenant_path(f.related_model), f"{slug}.{f.name}")

    def test_site_limits(self):
        perm = ObjectPermission.objects.create(
            name="p", object_types=["interface", "device"], actions=["view", "add", "change"])
        perm.users.add(self.user)
        perm.sites.add(self.ams)
        port = Interface.objects.create(device=self.sw2, name="ge0")
        self.as_(self.user)
        body = self.send("interface", [
            {"device": "sw1", "name": "ok"},
            {"device": "sw2", "name": "no"},
            {"id": str(port.pk), "device": "sw1", "name": "ge0", "description": "x"},
        ])
        self.assertEqual([e["row"] for e in body["errors"]], [2, 3])
        port.refresh_from_db()
        self.assertEqual(port.description, "")
        self.assertEqual([r["name"] for r in self.export("interface")], ["ok"])

    # ── matching ─────────────────────────────────────────────────────────
    def test_ports_the_type_made_are_updated(self):
        self.ok("device", [{"name": "new", "site": "AMS", "device_type": "X", "role": "leaf",
                            "status": "active"}])
        body = self.ok("interface", [{"device": "new", "name": "ge0", "description": "uplink"},
                                     {"device": "new", "name": "ge9", "description": "extra"}])
        self.assertEqual((body["updated"], body["created"]), (1, 1))
        ports = Interface.objects.filter(device__name="new")
        self.assertEqual(sorted(ports.values_list("name", "description")),
                         [("ge0", "uplink"), ("ge1", ""), ("ge9", "extra")])
        self.assertEqual(ports.get(name="ge0").type, "1000base-t")

    def test_yes_and_no_as_people_write_them(self):
        words = {"true": True, "TRUE": True, "Yes": True, "1": True, "false": False, "no": False}
        self.ok("interface", [{"device": "sw1", "name": f"p{i}", "enabled": w}
                              for i, w in enumerate(words)])
        self.assertEqual([p.enabled for p in self.sw1.interfaces.order_by("name")],
                         list(words.values()))
        body = self.send("interface", [{"device": "sw1", "name": "x", "enabled": "maybe"}])
        self.assertEqual(len(body["errors"]), 1)

    def test_a_row_must_name_its_device(self):
        Interface.objects.create(device=self.sw1, name="ge0")
        body = self.send("interface", [{"name": "ge0", "description": "x"}])
        self.assertIn("device", body["errors"][0]["error"])

    def test_a_range_is_refused(self):
        body = self.send("interface", [{"device": "sw1", "name": "ge[0-3]"}])
        self.assertIn("own row", body["errors"][0]["error"])
        self.assertFalse(self.sw1.interfaces.exists())

    def test_lag_members_name_the_bundle_on_their_own_device(self):
        rows = [{"device": d, "name": "ae1", "type": "lag"} for d in ("sw1", "sw2")]
        rows += [{"device": d, "name": "ge5", "type": "1000base-t", "lag": "ae1"}
                 for d in ("sw1", "sw2")]
        self.ok("interface", rows)
        for sw in (self.sw1, self.sw2):
            self.assertEqual(sw.interfaces.get(name="ge5").lag.device_id, sw.pk)

    # ── VLANs ────────────────────────────────────────────────────────────
    def test_vlans_are_those_of_the_devices_site(self):
        rows = [{"device": d, "name": "t1", "mode": "tagged", "vlan": "10",
                 "tagged_vlans": cell}
                for d, cell in (("sw1", "10;20"), ("sw2", "10, 20"))]
        self.ok("interface", rows)
        for sw, site in ((self.sw1, "AMS"), (self.sw2, "BER")):
            port = sw.interfaces.get(name="t1")
            self.assertEqual(port.vlan, self.vlans[site, 10])
            self.assertEqual(set(port.tagged_vlans.all()),
                             {self.vlans[site, 10], self.vlans[site, 20]})

    def test_the_vlan_list_is_replaced_emptied_or_left(self):
        port = Interface.objects.create(device=self.sw1, name="t1", mode="tagged")
        port.tagged_vlans.set([self.vlans["AMS", 10]])
        row = {"device": "sw1", "name": "t1"}
        self.ok("interface", [{**row, "description": "x"}])
        self.assertEqual(port.tagged_vlans.count(), 1)
        body = self.ok("interface", [{**row, "tagged_vlans": "20"}], dry_run=True)
        self.assertEqual(body["preview"][0]["changes"], {"tagged_vlans": ["10", "20"]})
        self.assertEqual([v.vlan_id for v in port.tagged_vlans.all()], [10])
        self.ok("interface", [{**row, "tagged_vlans": "20"}])
        self.assertEqual([v.vlan_id for v in port.tagged_vlans.all()], [20])
        self.ok("interface", [{**row, "tagged_vlans": ""}])
        self.assertEqual(port.tagged_vlans.count(), 0)
        body = self.send("interface", [{**row, "tagged_vlans": "10;99"}])
        self.assertIn("99", body["errors"][0]["error"])
        self.assertEqual(port.tagged_vlans.count(), 0)

    def test_an_export_reads_back_unchanged(self):
        ae = {d.pk: Interface.objects.create(device=d, name="ae1", type="lag")
              for d in (self.sw1, self.sw2)}
        for d, site in ((self.sw1, "AMS"), (self.sw2, "BER")):
            p = Interface.objects.create(device=d, name="ge0", type="1000base-t", mode="tagged",
                                         vlan=self.vlans[site, 10], lag=ae[d.pk])
            p.tagged_vlans.set([self.vlans[site, 20]])
        # One that names the other site's VLAN travels as its id.
        self.sw1.interfaces.get(name="ge0").tagged_vlans.add(self.vlans["BER", 10])
        rows = self.export("interface")
        ge0 = next(r for r in rows if r["device"] == "sw1" and r["name"] == "ge0")
        self.assertEqual((ge0["vlan"], ge0["lag"]), ("10", "ae1"))
        self.assertEqual(set(ge0["tagged_vlans"].split(";")),
                         {"20", str(self.vlans["BER", 10].pk)})
        body = self.ok("interface", rows, dry_run=True)
        self.assertEqual([p["changes"] for p in body["preview"]], [{}] * 4)

    # ── the others ───────────────────────────────────────────────────────
    def test_front_ports_land_on_their_devices_rear_port(self):
        self.ok("rearport", [{"device": d, "name": "R1", "type": "lc", "positions": 2}
                             for d in ("sw1", "sw2")])
        self.ok("frontport", [{"device": d, "name": f"F{i}", "type": "lc", "rear_port": "R1",
                               "rear_port_position": i} for d in ("sw1", "sw2") for i in (1, 2)])
        self.assertEqual(FrontPort.objects.count(), 4)
        for f in FrontPort.objects.select_related("rear_port"):
            self.assertEqual(f.rear_port.device_id, f.device_id)
        self.assertEqual(RearPort.objects.count(), 2)

    def test_an_intake_is_fed_by_another_devices_outflow(self):
        out = CoolingOutflow.objects.create(device=self.sw2, name="S1")
        self.ok("coolingintake", [{"device": "sw1", "name": "In", "outflow": "S1"}])
        self.assertEqual(CoolingIntake.objects.get().outflow, out)

    def test_parts_in_stock_are_matched_by_id_only(self):
        part = InventoryItem.objects.create(site=self.ams, name="SFP", part_id="old")
        self.ok("inventoryitem", [{"name": "SFP", "site": "AMS", "part_id": "new"}])
        self.assertEqual(InventoryItem.objects.count(), 2)
        self.ok("inventoryitem", [{"id": str(part.pk), "name": "SFP", "part_id": "new"}])
        part.refresh_from_db()
        self.assertEqual((part.part_id, part.site), ("new", self.ams))

    def test_vm_interfaces(self):
        vms = {}
        for t in (self.t1, self.t2):
            kind = ClusterType.objects.create(tenant=t, name="KVM", slug="kvm")
            vms[t.pk] = VirtualMachine.objects.create(
                tenant=t, name="web", cluster=Cluster.objects.create(
                    tenant=t, name="c", type=kind), site=Site.objects.get(tenant=t, name="AMS"),
                status=status_for(t))
        theirs = VMInterface.objects.create(vm=vms[self.t2.pk], name="eth0")
        self.ok("vminterface", [
            {"id": str(theirs.pk), "vm": "web", "name": "eth0", "mode": "tagged",
             "tagged_vlans": "10,20"},
            {"vm": "web", "name": "wg0", "parent": "eth0"},
        ])
        mine = VMInterface.objects.get(vm=vms[self.t1.pk], name="eth0")
        self.assertEqual(mine.tagged_vlans.count(), 2)
        self.assertEqual(VMInterface.objects.get(name="wg0").parent, mine)
        theirs.refresh_from_db()
        self.assertEqual(theirs.mode, "")

    def test_a_new_tag_belongs_to_the_tenant(self):
        self.ok("consoleport", [{"device": "sw1", "name": "con0", "tags": "oob"}])
        self.assertEqual(Tag.objects.get(name="oob").tenant, self.t1)
        self.assertEqual(ConsolePort.objects.get().tags.count(), 1)
