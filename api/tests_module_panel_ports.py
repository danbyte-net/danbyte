"""Module types carry front and rear ports: patch-panel inserts (#544).

A modular patch panel is a device type with empty module bays; each insert
(an LC, MPO or copper cassette, or one keystone) is a module type whose
rear and front port templates stamp onto the panel when installed, owned
by the module - ``{module}`` → the bay's position. A front port lands on
the rear port its own module stamped. Install, removal, bay moves, type
changes, adoption and stack renumbering follow the rules a module's
interfaces follow.
"""
from __future__ import annotations

from audit.models import ChangeLogEntry
from core.models import Organization, Tenant

from .devicetype_import import import_moduletype_yaml
from .model_pack_update import Report, sync_templates
from .models import (
    Cable,
    CableTermination,
    Device,
    DeviceType,
    FrontPort,
    Interface,
    Module,
    ModuleBayTemplate,
    ModuleFrontPortTemplate,
    ModuleRearPortTemplate,
    ModuleType,
    RearPort,
    diff_device_components,
    materialize_device_components,
    sync_positional_interface_names,
)
from .tests_module_ownership import _Base

LC_YAML = """
manufacturer: Generic
model: LC-2Y
part_number: LC-2Y
rear-ports:
  - name: "{module}-1-R"
    type: lc
  - name: "{module}-2-R"
    type: lc
front-ports:
  - name: "{module}-1"
    type: lc
    rear_port: "{module}-1-R"
    rear_port_position: 1
  - name: "{module}-2"
    type: lc
    rear_port: "{module}-2-R"
  - name: "{module}-3"
    type: lc
"""

MPO_YAML = """
manufacturer: Generic
model: MPO-12Y
rear-ports:
  - name: "{module}-MPO"
    type: mpo
    positions: 12
front-ports:
  - name: "{module}-1"
    type: lc
  - name: "{module}-2"
    type: lc
port-mappings:
  - front_port: "{module}-1"
    rear_port: "{module}-MPO"
    rear_port_position: 1
  - front_port: "{module}-2"
    rear_port: "{module}-MPO"
    rear_port_position: 2
"""


class _Panel(_Base):
    """A 1U panel with three insert slots, an LC-6 insert (six simplex LC
    ports, each on its own rear port) and an MPO-12 cassette (twelve LC
    ports on one 12-position MPO)."""

    def setUp(self):
        super().setUp()
        self.panel_type = DeviceType.objects.create(tenant=self.tenant, name="Panel-3")
        for n in (1, 2, 3):
            ModuleBayTemplate.objects.create(
                device_type=self.panel_type, name=f"Slot {n}", position=str(n))
        self.panel = Device.objects.create(
            tenant=self.tenant, name="pp1", device_type=self.panel_type)
        materialize_device_components(self.panel)
        self.slot = {n: self.panel.module_bays.get(name=f"Slot {n}") for n in (1, 2, 3)}

        self.lc = ModuleType.objects.create(tenant=self.tenant, name="LC-6")
        for i in range(1, 7):
            rear = ModuleRearPortTemplate.objects.create(
                module_type=self.lc, name=f"{{module}}-{i}-R", type="lc")
            ModuleFrontPortTemplate.objects.create(
                module_type=self.lc, name=f"{{module}}-{i}", type="lc",
                rear_port_template=rear)

        self.mpo = ModuleType.objects.create(tenant=self.tenant, name="MPO-12")
        trunk = ModuleRearPortTemplate.objects.create(
            module_type=self.mpo, name="{module}-MPO", type="mpo", positions=12)
        for i in range(1, 13):
            ModuleFrontPortTemplate.objects.create(
                module_type=self.mpo, name=f"{{module}}-{i}", type="lc",
                rear_port_template=trunk, rear_port_position=i)

    def _put(self, module_type, slot, **extra):
        return self.client.post("/api/modules/", {
            "device_id": str(self.panel.id), "module_bay_id": str(self.slot[slot].id),
            "module_type_id": str(module_type.id), **extra,
        }, format="json")

    def _fronts(self):
        return {f.name: f.rear_port.name
                for f in self.panel.front_ports.select_related("rear_port")}

    def _rears(self):
        return dict(self.panel.rear_ports.values_list("name", "positions"))


class InstallTests(_Panel):
    def test_lc_insert_in_bay_two(self):
        r = self._put(self.lc, 2)
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        self.assertEqual((body["created_rear_ports"], body["created_front_ports"]), (6, 6))
        self.assertEqual(self._fronts(), {f"2-{i}": f"2-{i}-R" for i in range(1, 7)})
        self.assertEqual(self._rears(), {f"2-{i}-R": 1 for i in range(1, 7)})
        module = Module.objects.get(pk=body["id"])
        self.assertEqual(module.front_ports.count(), 6)
        self.assertEqual(module.rear_ports.count(), 6)
        # Each front port sits on the rear port of its own module.
        self.assertFalse(FrontPort.objects.filter(module=module).exclude(
            rear_port__module=module).exists())
        row = self.client.get(f"/api/front-ports/?device={self.panel.id}").json()
        self.assertTrue(all(p["module_id"] == body["id"] for p in row["results"]))
        # Never a sync-from-type extra.
        diff = diff_device_components(self.panel)
        self.assertNotIn("front_ports", diff)
        self.assertNotIn("rear_ports", diff)

    def test_mpo_cassette_maps_twelve_positions(self):
        self.assertEqual(self._put(self.mpo, 1).status_code, 201)
        self.assertEqual(self._rears(), {"1-MPO": 12})
        fronts = {f.name: (f.rear_port.name, f.rear_port_position)
                  for f in self.panel.front_ports.select_related("rear_port")}
        self.assertEqual(fronts, {f"1-{i}": ("1-MPO", i) for i in range(1, 13)})

    def test_three_inserts_side_by_side(self):
        for slot, mt in ((1, self.lc), (2, self.mpo), (3, self.lc)):
            self.assertEqual(self._put(mt, slot).status_code, 201)
        self.assertEqual(self.panel.front_ports.count(), 24)
        self.assertEqual(self.panel.front_ports.get(name="3-4").rear_port.name, "3-4-R")
        self.assertEqual(self.panel.front_ports.get(name="2-4").rear_port.name, "2-MPO")

    def test_remove_deletes_ports_and_their_cables(self):
        mid = self._put(self.lc, 2).json()["id"]
        port = self.panel.front_ports.get(name="2-1")
        other = Device.objects.create(tenant=self.tenant, name="sw9")
        iface = Interface.objects.create(device=other, name="Gi1")
        cable = Cable.objects.create(tenant=self.tenant, label="F1")
        CableTermination.objects.create(cable=cable, end="A", front_port=port)
        CableTermination.objects.create(cable=cable, end="B", interface=iface)
        self.assertEqual(self.client.delete(f"/api/modules/{mid}/").status_code, 204)
        self.assertEqual(self._fronts(), {})
        self.assertEqual(self._rears(), {})
        # As an interface's cable: a cable left with an empty end goes (#378).
        self.assertFalse(Cable.objects.filter(pk=cable.pk).exists())
        self.assertTrue(Interface.objects.filter(pk=iface.pk).exists())

    def test_device_ports_sharing_no_name_are_untouched(self):
        rear = RearPort.objects.create(device=self.panel, name="own-R")
        FrontPort.objects.create(device=self.panel, name="own", rear_port=rear)
        mid = self._put(self.lc, 2).json()["id"]
        self.client.delete(f"/api/modules/{mid}/")
        self.assertEqual(self._fronts(), {"own": "own-R"})


class RestampTests(_Panel):
    def test_bay_move_renames_and_keeps_the_cable(self):
        mid = self._put(self.lc, 2).json()["id"]
        port = self.panel.front_ports.get(name="2-3")
        other = Device.objects.create(tenant=self.tenant, name="sw9")
        iface = Interface.objects.create(device=other, name="Gi1")
        cable = Cable.objects.create(tenant=self.tenant, label="F1")
        CableTermination.objects.create(cable=cable, end="A", front_port=port)
        CableTermination.objects.create(cable=cable, end="B", interface=iface)
        r = self.client.patch(f"/api/modules/{mid}/", {"module_bay_id": str(self.slot[3].id)},
                              format="json")
        self.assertEqual(r.status_code, 200, r.content)
        report = r.json()["interfaces"]
        self.assertIn({"from": "2-3", "to": "3-3"}, report["front_ports"]["renamed"])
        self.assertIn({"from": "2-3-R", "to": "3-3-R"}, report["rear_ports"]["renamed"])
        self.assertEqual(self._fronts(), {f"3-{i}": f"3-{i}-R" for i in range(1, 7)})
        port.refresh_from_db()
        self.assertEqual(port.name, "3-3")
        self.assertTrue(CableTermination.objects.filter(cable=cable, front_port=port).exists())

    def test_type_change_lc_to_mpo(self):
        mid = self._put(self.lc, 2).json()["id"]
        r = self.client.patch(f"/api/modules/{mid}/", {"module_type_id": str(self.mpo.id)},
                              format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self._rears(), {"2-MPO": 12})
        fronts = {f.name: (f.rear_port.name, f.rear_port_position, f.module_id)
                  for f in self.panel.front_ports.select_related("rear_port")}
        self.assertEqual(fronts, {f"2-{i}": ("2-MPO", i, Module.objects.get(pk=mid).pk)
                                  for i in range(1, 13)})

    def test_type_change_dropping_a_cabled_port_needs_confirm(self):
        mid = self._put(self.lc, 2).json()["id"]
        rear = self.panel.rear_ports.get(name="2-1-R")
        other = Device.objects.create(tenant=self.tenant, name="sw9")
        iface = Interface.objects.create(device=other, name="Gi1")
        cable = Cable.objects.create(tenant=self.tenant, label="T1")
        CableTermination.objects.create(cable=cable, end="A", rear_port=rear)
        CableTermination.objects.create(cable=cable, end="B", interface=iface)
        r = self.client.patch(f"/api/modules/{mid}/", {"module_type_id": str(self.mpo.id)},
                              format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("2-1-R (cable)", str(r.json()["confirm_remove"]))
        self.assertEqual(self.panel.rear_ports.count(), 6)
        r = self.client.patch(f"/api/modules/{mid}/", {
            "module_type_id": str(self.mpo.id), "confirm_remove": True}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self._rears(), {"2-MPO": 12})

    def test_stack_renumbering_follows(self):
        keystone = ModuleType.objects.create(tenant=self.tenant, name="Keystone")
        rear = ModuleRearPortTemplate.objects.create(
            module_type=keystone, name="{position}/{module}-R", type="8p8c")
        ModuleFrontPortTemplate.objects.create(
            module_type=keystone, name="{position}/{module}", type="8p8c",
            rear_port_template=rear)
        self.assertEqual(self._put(keystone, 1).status_code, 201)
        self.assertEqual(self._fronts(), {"1/1": "1/1-R"})
        Device.objects.filter(pk=self.panel.pk).update(vc_position=2)
        self.panel.refresh_from_db()
        sync_positional_interface_names(self.panel, None, 2)
        self.assertEqual(self._fronts(), {"2/1": "2/1-R"})


class AdoptTests(_Panel):
    def test_clash_offers_adopting_and_adopt_takes_them(self):
        rear = RearPort.objects.create(device=self.panel, name="2-1-R", type="lc")
        front = FrontPort.objects.create(device=self.panel, name="2-1", type="lc",
                                         rear_port=rear)
        r = self._put(self.lc, 2)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(sorted(r.json()["adoptable"]), ["2-1", "2-1-R"])
        r = self._put(self.lc, 2, adopt_components=True)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(sorted(r.json()["adopted"]), ["2-1", "2-1-R"])
        front.refresh_from_db()
        rear.refresh_from_db()
        self.assertEqual((str(front.module_id), str(rear.module_id)), (r.json()["id"],) * 2)
        self.assertEqual(front.rear_port_id, rear.pk)
        self.assertEqual(self.panel.front_ports.count(), 6)


class TemplateApiTests(_Panel):
    REAR = "/api/module-rear-port-templates/"
    FRONT = "/api/module-front-port-templates/"

    def test_crud_range_and_audit(self):
        mt = ModuleType.objects.create(tenant=self.tenant, name="Duplex-4")
        r = self.client.post(self.REAR, {
            "module_type_id": str(mt.id), "name": "{module}-MPO", "type": "mpo",
            "positions": 8,
        }, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        rear_id = r.json()["id"]
        # Four duplex LCs: a range fans out over consecutive positions.
        r = self.client.post(self.FRONT, {
            "module_type_id": str(mt.id), "name": "{module}-[1-4]", "type": "lc",
            "rear_port_template_id": rear_id, "positions": 2,
        }, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        listed = self.client.get(f"{self.FRONT}?module_type={mt.id}").json()["results"]
        self.assertEqual(
            {(t["name"], t["rear_port_position"]) for t in listed},
            {("{module}-1", 1), ("{module}-2", 3), ("{module}-3", 5), ("{module}-4", 7)},
        )
        self.assertEqual(listed[0]["rear_port_template"]["id"], rear_id)
        # A fifth would run past the rear port's eight positions.
        r = self.client.post(self.FRONT, {
            "module_type_id": str(mt.id), "name": "{module}-5",
            "rear_port_template_id": rear_id, "rear_port_position": 9,
        }, format="json")
        self.assertEqual(r.status_code, 400)
        # Shrinking the rear port under its front ports is refused.
        r = self.client.patch(f"{self.REAR}{rear_id}/", {"positions": 4}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_type="api.modulerearporttemplate", object_id=rear_id).exists())
        one = mt.front_port_templates.get(name="{module}-1")
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_type="api.modulefrontporttemplate", object_id=str(one.id)).exists())
        self.assertEqual(self.client.delete(f"{self.FRONT}{one.id}/").status_code, 204)

    def test_rear_port_of_another_module_type_is_refused(self):
        other = self.mpo.rear_port_templates.get()
        r = self.client.post(self.FRONT, {
            "module_type_id": str(self.lc.id), "name": "{module}-9",
            "rear_port_template_id": str(other.id),
        }, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("rear_port_template_id", r.json())

    def test_foreign_tenant_is_invisible_and_refused(self):
        org = Organization.objects.create(name="Evil", slug="evil")
        evil = Tenant.objects.create(org=org, name="Evil", slug="evil")
        foreign = ModuleType.objects.create(tenant=evil, name="X-LC")
        f_rear = ModuleRearPortTemplate.objects.create(module_type=foreign, name="R")
        ModuleFrontPortTemplate.objects.create(
            module_type=foreign, name="F", rear_port_template=f_rear)
        for url in (self.REAR, self.FRONT):
            data = self.client.get(f"{url}?module_type={foreign.id}").json()
            self.assertEqual(data["count"], 0)
        r = self.client.post(self.REAR, {"module_type_id": str(foreign.id), "name": "R2"},
                             format="json")
        self.assertEqual(r.status_code, 400)
        # Their rear port from our type: not found in this tenant.
        r = self.client.post(self.FRONT, {
            "module_type_id": str(self.lc.id), "name": "{module}-9",
            "rear_port_template_id": str(f_rear.id),
        }, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertFalse(self.lc.front_port_templates.filter(name="{module}-9").exists())
        self.assertEqual(self.client.patch(
            f"{self.REAR}{f_rear.id}/", {"name": "x"}, format="json").status_code, 404)


class YamlImportTests(_Panel):
    def test_classic_form(self):
        rep = import_moduletype_yaml(self.tenant, LC_YAML)
        self.assertTrue(rep["ok"], rep)
        self.assertEqual((rep["created"]["rear_ports"], rep["created"]["front_ports"]), (2, 2))
        self.assertFalse(any("not modelled" in n for n in rep["skipped"]))
        self.assertTrue(any("{module}-3" in n and "no rear port" in n for n in rep["skipped"]))
        mt = ModuleType.objects.get(pk=rep["id"])
        f = mt.front_port_templates.get(name="{module}-2")
        self.assertEqual((f.rear_port_template.name, f.rear_port_position, f.type),
                         ("{module}-2-R", 1, "lc"))

    def test_port_mappings_form(self):
        rep = import_moduletype_yaml(self.tenant, MPO_YAML)
        self.assertTrue(rep["ok"], rep)
        mt = ModuleType.objects.get(pk=rep["id"])
        self.assertEqual(mt.rear_port_templates.get().positions, 12)
        self.assertEqual(
            {(f.name, f.rear_port_template.name, f.rear_port_position)
             for f in mt.front_port_templates.all()},
            {("{module}-1", "{module}-MPO", 1), ("{module}-2", "{module}-MPO", 2)},
        )
        self.assertEqual(self._put(mt, 3).status_code, 201)
        self.assertEqual(self.panel.front_ports.get(name="3-2").rear_port_position, 2)

    def test_pack_sync_adds_ports_from_either_form(self):
        import yaml

        mt = ModuleType.objects.create(tenant=self.tenant, name="MPO-12b")
        report = Report()
        snapshot, notes = sync_templates(mt, yaml.safe_load(MPO_YAML), None, module=True,
                                         overwrite=False, report=report)
        self.assertEqual(notes, [])
        self.assertEqual(set(snapshot), {"rear-ports", "front-ports"})
        self.assertEqual(snapshot["front-ports"]["{module}-2"]["rear_port"], "{module}-MPO")
        self.assertEqual(mt.front_port_templates.get(name="{module}-2").rear_port_position, 2)
        # The same again changes nothing.
        again = Report()
        sync_templates(mt, yaml.safe_load(MPO_YAML), snapshot, module=True,
                       overwrite=False, report=again)
        self.assertFalse(again.changed)
