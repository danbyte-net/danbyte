"""Catalyst Center: modules, power supplies and fans, from what the controller
reports, what the ports prove and what a person picks."""
from __future__ import annotations

import json
from datetime import timedelta

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import (
    Device,
    Interface,
    InterfaceTemplate,
    Module,
    ModuleBay,
    ModuleBayTemplate,
    ModuleInterfaceTemplate,
    ModulePowerPortTemplate,
    ModuleType,
    PowerPort,
)
from api.module_fit import BayInfo, TypeInfo, explain_ports, likeliest
from audit.models import ChangeLogEntry
from core.models import Tenant

from . import catalyst_client as cc
from . import catalyst_sync as sync
from .catalyst_apply import NeedsChoice, accept, shown_version
from .catalyst_diagnostics import report
from .catalyst_modules import of_member, part_row, place
from .models import CatalystChange, CatalystConnection, CatalystLink, CatalystParts
from .tests_catalyst_fake import chassis_parts, member, part
from .tests_catalyst_import import Setup

C = CatalystChange
PSU, NM8, NM2, NM8_OLD = "PWR-C1-715WAC-P", "C9300-NM-8X", "C9300-NM-2Q", "C3850-NM-8-10G"
TEN = [f"TenGigabitEthernet1/1/{n}" for n in range(1, 9)]


class Bays(Setup):
    """A C9300-24P as its pack describes it."""

    def make(self):
        super().make()
        self.parts = {}
        for name, ports in ((NM8, ("TenGigabitEthernet", 8)), (NM2, ("FortyGigabitEthernet", 2)),
                            (NM8_OLD, ("TenGigabitEthernet", 8)), (PSU, None),
                            ("PWR-C1-350WAC-P", None), ("FAN-T2", None)):
            t = self.parts[name] = ModuleType.objects.create(
                tenant=self.tenant, name=name, part_number=name, manufacturer=self.maker)
            if ports:
                ModuleInterfaceTemplate.objects.bulk_create([
                    ModuleInterfaceTemplate(module_type=t, name=f"{ports[0]}1/{{module}}/{n}",
                                            type="10gbase-x-sfpp")
                    for n in range(1, ports[1] + 1)])
            elif name != "FAN-T2":
                ModulePowerPortTemplate.objects.create(
                    module_type=t, name="PS-{module}", type="iec-60320-c16")
        for name, position, takes in (
            ("Network Module", "1", [NM8, NM2, NM8_OLD]), ("PS-A", "A", [PSU, "PWR-C1-350WAC-P"]),
            ("PS-B", "B", [PSU, "PWR-C1-350WAC-P"]), ("FAN 1", "1", ["FAN-T2"]),
            ("FAN 2", "2", ["FAN-T2"]), ("FAN 3", "3", ["FAN-T2"]),
        ):
            ModuleBayTemplate.objects.create(
                device_type=self.type, name=name, position=position, suggested_modules=takes)

    def existing(self, name="sw", ports=(), **kw):
        """A device accepted before modules were read: its bays are empty."""
        d = self.device(name, device_type=self.type, **{"serial_number": "S1", **kw})
        for t in self.type.module_bay_templates.all():
            ModuleBay.objects.create(device=d, name=t.name, position=t.position)
        for p in ports:
            Interface.objects.create(device=d, name=p, marker_key=p)
        return d

    def seated(self, device):
        return {m.module_bay.name: (m.module_type.name, m.serial_number)
                for m in Module.objects.filter(device=device).select_related(
                    "module_bay", "module_type")}


FULL = {"Network Module": (NM8, "NS1"), "PS-A": (PSU, "PS10"),
        "FAN 1": ("FAN-T2", ""), "FAN 2": ("FAN-T2", ""), "FAN 3": ("FAN-T2", "")}


class PartTests(SimpleTestCase):
    def info(self, name, parts, kind, position="1", ports=()):
        types = [TypeInfo(p, p, p, "m", tuple(ports), kind == "power") for p in parts]
        return BayInfo(name, "", position, list(parts), kind, types)

    def test_what_is_kept_of_equipment(self):
        self.assertEqual(part_row(part("Switch 1 - Power Supply A", PSU, "S", "PowerSupply")),
                         {"p": PSU, "n": "Switch 1 - Power Supply A", "s": "S", "k": "power"})
        self.assertEqual(part_row({"partNumber": NM8, "name": "module 1"})["k"], "ports")
        self.assertEqual(part_row(part("Switch 1 - FAN 1", "FAN-T2"))["k"], "fan")
        self.assertNotIn("k", part_row(part("Te1/1/1", "SFP-10G-LR", "x", "SFP")))
        for odd in ({}, {"productId": None}, {"productId": {"a": 1}}, {"name": "x"}):
            self.assertIsNone(part_row(odd))

    def test_the_members_of_a_stack(self):
        parts = [part_row(p) for n in (1, 2) for p in chassis_parts(n, f"S{n}") if p["productId"]]
        mine, loose = of_member(parts, 2)
        self.assertEqual({p.get("s") for p in mine} - {None}, {"S2", "NS2", "PS20"})
        self.assertEqual(loose, 2)  # optics name a port, not a member
        self.assertEqual(len(of_member(parts, 0)[0]), len(parts))

    def test_ports_prove_a_module_only_when_they_are_all_of_them(self):
        def kind(name, family, count):
            return TypeInfo(name, name, name, "m", tuple(
                f"{family}1/{{module}}/{n}" for n in range(1, count + 1)))

        eight, two = kind(NM8, "TenGigabitEthernet", 8), kind(NM2, "FortyGigabitEthernet", 2)
        bay = BayInfo("Network Module", "", "1", [NM8, NM2], "ports", [eight, two])
        short = [f"Te1/1/{n}" for n in range(1, 9)]
        other = ["GigabitEthernet1/0/1", "Vlan1"]
        self.assertEqual(explain_ports(bay, [*short, *other]), [eight])
        for names in (short[:4], [*short, "FortyGigabitEthernet1/1/1"], other, [],
                      [*short, "TenGigabitEthernet1/1/9"]):
            self.assertEqual(explain_ports(bay, names), [])
        self.assertEqual(explain_ports(bay, [f"Te2/1/{n}" for n in range(1, 9)],
                                       vc_position=2, token="{position}"), [eight])
        old = kind(NM8_OLD, "TenGigabitEthernet", 8)
        self.assertIs(likeliest([eight, old], "C9300-24P"), eight)
        self.assertIsNone(likeliest([eight, old], "C9500-24Y4C"))
        # A bay nobody said what fits in proves nothing.
        self.assertEqual(explain_ports(
            BayInfo("Network Module", "", "1", [], "ports", [eight]), short), [])

    def test_names_that_do_not_tell_the_bay(self):
        class Catalog:
            def match(self, name):
                return TypeInfo(name, name, name, "m") if name == PSU else None

        bays = [self.info("PS-A", [PSU], "power", "A"), self.info("PS-B", [PSU], "power", "B")]
        supply = {"p": f"{PSU}=", "n": "supply", "s": "X1", "k": "power"}
        self.assertEqual(place([supply], bays, Catalog()), {})
        both = place([{**supply, "p": PSU}, {**supply, "p": PSU, "s": "X2"}], bays, Catalog())
        self.assertEqual({n: (o.type.id, o.serial) for n, o in both.items()},
                         {"PS-A": (PSU, ""), "PS-B": (PSU, "")})
        named = place([{"p": "XYZ", "n": "Power Supply B", "k": "power"}], bays, Catalog())
        self.assertEqual((named["PS-B"].type, named["PS-B"].part), (None, "XYZ"))


class NewDeviceTests(Bays, TestCase):
    def setUp(self):
        self.make()

    def add(self, ports=TEN, parts=None, **kw):
        key = self.fake.add("sw", kw.pop("serial", "S1"), self.floor, ports=list(ports), **kw)
        if parts is not None:
            self.fake.equipment[key] = parts
        return key

    def eight_ports(self, module_type):
        ModuleInterfaceTemplate.objects.filter(module_type=module_type).delete()
        ModuleInterfaceTemplate.objects.bulk_create([
            ModuleInterfaceTemplate(module_type=module_type, type="10gbase-x-sfpp",
                                    name=f"TenGigabitEthernet1/{{module}}/{n}")
            for n in range(1, 9)])

    def test_reported_modules_are_installed_with_their_serials(self):
        self.add([("TenGigabitEthernet1/1/1", {"description": "Core", "adminStatus": "DOWN"}),
                  *TEN[1:]], chassis_parts(1, "S1"))
        self.run_sync()
        self.accept("sw")
        d = Device.objects.get()
        self.assertEqual(self.seated(d), FULL)
        self.assertEqual(d.interfaces.filter(name__startswith="Te").count(), 8)
        port = d.interfaces.get(name=TEN[0])
        self.assertEqual((port.description, port.enabled, port.type, port.module.module_type.name),
                         ("Core", False, "10gbase-x-sfpp", NM8))
        self.assertTrue(PowerPort.objects.filter(device=d, name="PS-A").exists())
        self.run_sync()
        self.assertEqual(self.kinds(), {})

    def test_a_stack(self):
        self.add([f"TenGigabitEthernet{m}/1/{n}" for m in (1, 2) for n in range(1, 9)],
                 [*chassis_parts(1, "A1"), *chassis_parts(2, "B2", psus=(PSU, PSU))],
                 serial="A1,B2", members=[member(1, "A1", role="MASTER"), member(2, "B2")])
        self.run_sync()
        self.accept("sw-1")
        self.accept("sw-2")
        two = Device.objects.get(name="sw-2")
        self.assertEqual(self.seated(two)["Network Module"], (NM8, "NB2"))
        self.assertEqual(self.seated(two)["PS-B"], (PSU, "PB21"))
        self.assertEqual(sorted(two.interfaces.filter(module__isnull=False).values_list(
            "name", flat=True)), [f"TenGigabitEthernet2/1/{n}" for n in range(1, 9)])
        self.assertNotIn("PS-B", self.seated(Device.objects.get(name="sw-1")))
        self.run_sync()
        self.assertEqual(self.kinds(), {})

    def test_nobody_asked_only_what_is_certain(self):
        self.add()  # two types have these ports: likely, not certain
        self.run_sync()
        self.accept("sw")
        d = Device.objects.get()
        self.assertEqual((self.seated(d), d.interfaces.filter(name__startswith="Te").count()),
                         ({}, 8))
        # Another family's module alone is a doubt too, while its own exists.
        Device.objects.all().delete()
        CatalystLink.objects.all().delete()
        self.parts[NM8].interface_templates.last().delete()
        self.run_sync()
        self.accept("sw")
        self.assertEqual(self.seated(Device.objects.get()), {})
        self.eight_ports(self.parts[NM8])
        Device.objects.all().delete()
        CatalystLink.objects.all().delete()
        self.parts[NM8_OLD].delete()
        self.run_sync()
        self.accept("sw")
        self.assertEqual(self.seated(Device.objects.get()), {"Network Module": (NM8, "")})

    def test_picked_for_the_model(self):
        self.add(parts=chassis_parts(1, "S1", uplink="", fans=0))
        self.run_sync()
        other = str(self.parts["PWR-C1-350WAC-P"].pk)
        self.accept("sw", bays={str(self.type.pk): {
            "PS-A": other, "PS-B": other, "FAN 1": str(self.parts["FAN-T2"].pk), "FAN 2": ""}})
        # The controller's power supply stays; the likely uplink was confirmed.
        self.assertEqual(self.seated(Device.objects.get()), {
            "Network Module": (NM8, ""), "PS-A": (PSU, "PS10"),
            "PS-B": ("PWR-C1-350WAC-P", ""), "FAN 1": ("FAN-T2", "")})

    def test_a_module_that_does_not_go_in_never_stops_the_device(self):
        self.add(parts=chassis_parts(1, "S1", fans=0))
        InterfaceTemplate.objects.create(
            device_type=self.type, name="TenGigabitEthernet{position}/1/1", type="1000base-t")
        self.run_sync()
        said = self.accept("sw")
        self.assertIn("Network Module left empty: The device already has", said)
        d = Device.objects.get()
        self.assertEqual(set(self.seated(d)), {"PS-A"})
        self.assertEqual(d.interfaces.filter(name__startswith="Te").count(), 8)

    def test_what_the_type_brings_gives_way_to_what_is_there(self):
        self.type.module_bay_templates.filter(name__startswith="PS").update(
            default_module_type=self.parts["PWR-C1-350WAC-P"])
        self.add(parts=chassis_parts(1, "S1"))
        self.run_sync()
        self.accept("sw")
        seated = self.seated(Device.objects.get())
        self.assertEqual((seated["PS-A"], seated["PS-B"]),
                         ((PSU, "PS10"), ("PWR-C1-350WAC-P", "")))

    def test_an_unknown_part_is_listed_and_leaves_the_bay_empty(self):
        self.add(parts=chassis_parts(1, "S1", psus=("PWR-NEW",)))
        self.run_sync()
        self.assertIn({"kind": "module", "manufacturer": "Cisco", "model": "PWR-NEW", "count": 1},
                      self.conn.unmatched_models)
        self.assertNotIn("SFP-10G-LR", json.dumps(self.conn.unmatched_models))
        self.accept("sw")
        self.assertNotIn("PS-A", self.seated(Device.objects.get()))
        # Once the type is there the next sync proposes it.
        ModuleType.objects.create(tenant=self.tenant, name="PWR-NEW", part_number="PWR-NEW",
                                  manufacturer=self.maker)
        self.run_sync()
        self.accept("sw")
        self.assertEqual(self.seated(Device.objects.get())["PS-A"], ("PWR-NEW", "PS10"))

    def test_automatic(self):
        self.add(parts=[])
        self.run_sync()
        CatalystConnection.objects.update(sync_mode="auto", module_choices={
            str(self.type.pk): {"PS-A": str(self.parts[PSU].pk), "PS-B": ""}})
        C.objects.all().delete()
        self.run_sync()
        # Remembered yes, the likely uplink and the fans wait for a person.
        self.assertEqual(self.seated(Device.objects.get()), {"PS-A": (PSU, "")})
        self.run_sync()
        c = self.change("sw")
        self.assertFalse([e for e in c.detail["entries"] if e["field"] == "modules"][0]["certain"])
        self.assertEqual(set(self.seated(Device.objects.get())), {"PS-A"})


class ExistingDeviceTests(Bays, TestCase):
    def setUp(self):
        self.make()

    def sync_with(self, parts, ports=TEN):
        self.fake.devices.clear()
        self.fake.ports.clear()
        key = self.fake.add("sw", "S1", self.floor, ports=list(ports))
        self.fake.equipment[key] = parts
        CatalystParts.objects.all().delete()
        self.run_sync()
        return key

    def fields(self):
        row = C.objects.filter(name="sw").first()
        return {e["field"]: e for e in row.detail["entries"]} if row else {}

    def test_a_proposal_that_adopts_the_ports_that_are_there(self):
        d = self.existing(ports=[f"Te1/1/{n}" for n in range(1, 9)])
        Interface.objects.filter(device=d, name="Te1/1/3").update(description="Mine")
        before = set(d.interfaces.values_list("pk", flat=True))
        self.sync_with(chassis_parts(1, "S1"))
        self.assertEqual(self.fields()["modules"]["catalyst"]["label"],
                         "FAN 1, FAN 2, FAN 3, Network Module and 1 more")
        ChangeLogEntry.objects.all().delete()
        self.accept("sw")
        self.assertEqual(self.seated(d), FULL)
        self.assertEqual(set(d.interfaces.values_list("pk", flat=True)), before)
        self.assertEqual(d.interfaces.get(name=TEN[2]).description, "Mine")
        module = Module.objects.get(module_bay__name="Network Module")
        self.assertEqual(ChangeLogEntry.objects.filter(
            object_id=str(module.pk)).first().cause, "Catalyst Center sync")
        self.run_sync()
        self.assertEqual(self.kinds(), {})

    def test_what_somebody_put_in_stays(self):
        d = self.existing()
        bay = d.module_bays.get(name="PS-A")
        Module.objects.create(device=d, module_bay=bay,
                              module_type=self.parts["PWR-C1-350WAC-P"])
        self.sync_with(chassis_parts(1, "S1"), ports=())
        self.accept("sw")
        self.assertEqual(self.seated(d)["PS-A"], ("PWR-C1-350WAC-P", ""))
        self.run_sync()
        self.assertEqual(self.kinds(), {})

    def test_a_missing_serial_is_filled_in(self):
        d = self.existing()
        Module.objects.create(device=d, module_bay=d.module_bays.get(name="PS-A"),
                              module_type=self.parts[PSU])
        self.sync_with(chassis_parts(1, "S1"), ports=())
        self.accept("sw")
        self.assertEqual(self.seated(d)["PS-A"], (PSU, "PS10"))

    def test_a_swapped_module_is_asked_about(self):
        d = self.existing()
        self.sync_with(chassis_parts(1, "S1"), ports=())
        self.accept("sw")
        swapped = chassis_parts(1, "S1", psus=("PWR-C1-350WAC-P",))
        next(p for p in swapped if "Power" in p["name"])["serialNumber"] = "NEW9"
        self.sync_with(swapped, ports=())
        entry = self.fields()["module_swap"]
        self.assertEqual((entry["danbyte"]["label"], entry["catalyst"]["label"]),
                         (f"PS-A: {PSU} PS10", "PS-A: PWR-C1-350WAC-P NEW9"))
        with self.assertRaises(NeedsChoice):
            self.accept("sw")
        c = self.change("sw")
        accept(c.pk, tenant=self.tenant, shown=shown_version(c),
               choices={"module_swap": "danbyte"})
        self.run_sync()
        self.assertEqual(self.kinds(), {})  # quiet until it changes again
        CatalystLink.objects.update(kept={})
        self.rule("modules", "catalyst")
        self.run_sync()
        self.accept("sw")
        self.assertEqual(self.seated(d)["PS-A"], ("PWR-C1-350WAC-P", "NEW9"))
        self.run_sync()
        self.assertEqual(self.kinds(), {})

    def test_a_bay_left_empty_is_not_offered_again(self):
        self.existing()
        self.sync_with([], ports=TEN)
        self.assertEqual(set(self.fields()), {"modules"} | (set(self.fields()) - {"modules"}))
        self.accept("sw", bays={str(self.type.pk): {
            "Network Module": "", "FAN 1": "", "FAN 2": "", "FAN 3": ""}})
        self.run_sync()
        self.assertEqual(self.kinds(), {})
        # The controller naming one is news.
        self.sync_with(chassis_parts(1, "S1", fans=0, psus=()))
        self.assertEqual(self.fields()["modules"]["catalyst"]["label"], "Network Module")

    def test_switched_off(self):
        self.existing()
        CatalystConnection.objects.update(read_modules=False)
        self.sync_with(chassis_parts(1, "S1"))
        self.assertNotIn("modules", self.fields())
        self.assertFalse([s for s in self.fake.sent if s.path.endswith("/equipment")])


class ReadingTests(Bays, TestCase):
    def setUp(self):
        self.make()

    def equipment_calls(self):
        return len([s for s in self.fake.sent if s.path.endswith("/equipment")])

    def test_one_call_per_device_with_bays_and_then_none(self):
        for n in range(5):
            key = self.fake.add(f"sw{n}", f"S{n}", self.floor)
            self.fake.equipment[key] = chassis_parts(1, f"S{n}")
        self.fake.add("ap", "AP1", self.floor, model="C9120AXI-E", family="Unified AP")
        self.run_sync()
        self.assertEqual(self.equipment_calls(), 5)
        self.assertFalse(self.fake.called("network-device/module"))
        self.run_sync()
        self.assertEqual(self.equipment_calls(), 0)
        # A changed one, and those not read for a week.
        self.fake.devices[0]["lineCardCount"] = "9"
        self.run_sync()
        self.assertEqual(self.equipment_calls(), 1)
        CatalystParts.objects.update(read_at=timezone.now() - timedelta(days=8))
        self.run_sync()
        self.assertEqual(self.equipment_calls(), 5)
        self.fake.devices.pop(0)
        self.run_sync()
        self.assertEqual(CatalystParts.objects.count(), 4)

    def test_a_run_reads_a_limited_number(self):
        for n in range(5):
            self.fake.add(f"sw{n}", f"S{n}", self.floor)
        with self.settings(), self.subTest():
            real, sync.MODULE_READS = sync.MODULE_READS, 2
            try:
                got = []
                for _ in range(4):
                    self.run_sync()
                    got.append(self.equipment_calls())
            finally:
                sync.MODULE_READS = real
        self.assertEqual(got, [2, 2, 1, 0])

    def test_an_older_release(self):
        self.fake = self.controller(old=True)
        for n in range(2):
            key = self.fake.add(f"sw{n}", f"S{n}", self.floor)
            self.fake.equipment[key] = chassis_parts(1, f"S{n}")
        self.run_sync()
        # Refused once, then by type; the modules are a call of their own.
        self.assertEqual((self.equipment_calls(), len(self.fake.called("network-device/module"))),
                         (5, 2))
        self.accept("sw0")
        self.assertEqual(self.seated(Device.objects.get())["Network Module"], (NM8, "NS0"))

    def test_not_allowed_or_odd_answers(self):
        keys = [self.fake.add(f"sw{n}", f"S{n}", self.floor) for n in range(6)]

        def at(key, answer):
            self.fake.answers[cc.EQUIPMENT.replace("{id}", key)] = answer

        at(keys[0], (500, {}, ""))
        at(keys[1], (200, {}, {"response": [None, "x", {}, {"productId": 5, "name": None}]}))
        at(keys[2], (404, {}, ""))
        out = self.run_sync()
        self.assertEqual((out["not_read"], out["new"], CatalystParts.objects.count()),
                         ({}, 6, 4))
        CatalystParts.objects.all().delete()
        at(keys[0], (403, {}, {"response": {"message": "no"}}))
        out = self.run_sync()
        self.assertEqual((out["not_read"], out["new"]), ({"modules": "forbidden"}, 6))

    def test_a_limited_run_goes_on(self):
        for n in range(6):
            self.fake.add(f"sw{n}", f"S{n}", self.floor)
        self.run_sync()
        CatalystParts.objects.all().delete()
        self.fake.retry_after = "900"
        first = next(i for i, s in enumerate(self.fake.sent, 1) if s.path.endswith("/equipment"))
        self.fake.limits = {first + 3}
        self.assertTrue(self.run_sync()["paused"])
        done = CatalystParts.objects.count()
        self.fake.limits = set()
        self.run_sync()
        self.assertTrue(0 < done < 6)
        self.assertEqual((self.equipment_calls(), CatalystParts.objects.count()), (6 - done, 6))

    def test_nothing_sensitive_in_the_diagnostics(self):
        key = self.fake.add("sw-secret", "FCWSEC1", self.floor)
        self.fake.equipment[key] = chassis_parts(1, "FCWSEC1")
        self.run_sync()
        got = report(self.conn)
        text = json.dumps(got)
        self.assertNotIn("FCWSEC1", text)
        self.assertNotIn("Uplink Module", text)
        self.assertIn("response[].productId",
                      got["run"]["log"]["fields"]["network-device/{id}/equipment"])


class ModelListTests(Bays, APITestCase):
    def setUp(self):
        self.make()
        self.client.force_authenticate(User.objects.create_superuser("root", password="x"))
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.pk)
        s.save()
        for n in range(4):
            key = self.fake.add(f"sw{n}", f"S{n}", self.floor, ports=TEN)
            if n < 2:
                self.fake.equipment[key] = chassis_parts(
                    1, f"S{n}", psus=(PSU,) if n else ("PWR-NEW",))
        self.fake.add("ap", "AP", self.floor, model="C9120AXI-E", family="Unified AP")

    def ask(self):
        ids = [str(pk) for pk in C.objects.values_list("pk", flat=True)]
        return ids, self.client.post("/api/catalyst-changes/module-models/", {"ids": ids},
                                     format="json").json()["models"]

    def accept_all(self, ids, **body):
        return self.client.post("/api/catalyst-changes/accept-selected/",
                                {"ids": ids, **body}, format="json").json()

    def test_asked_once_per_model(self):
        self.run_sync()
        ids, models = self.ask()
        self.assertEqual([(m["device_type"]["name"], m["devices"]) for m in models],
                         [("Catalyst 9300-24P", 4)])
        lines = {b["label"]: b for b in models[0]["bays"]}
        self.assertEqual(list(lines), ["FAN 1-3", "Network Module", "PS-A", "PS-B"])
        fan, nm, a = lines["FAN 1-3"], lines["Network Module"], lines["PS-A"]
        self.assertEqual((fan["bays"], fan["open"], fan["chosen"], fan["source"]),
                         (["FAN 1", "FAN 2", "FAN 3"], 2, str(self.parts["FAN-T2"].pk), "only"))
        self.assertEqual(([(f["name"], f["count"]) for f in nm["found"]],
                          [(f["name"], f["count"]) for f in nm["likely"]], nm["open"]),
                         ([(NM8, 2)], [(NM8, 2)], 2))
        self.assertEqual((a["unknown"], a["open"], a["chosen"]), (["PWR-NEW"], 2, None))
        self.assertEqual({o["name"] for o in a["options"]}, {PSU, "PWR-C1-350WAC-P"})

        supply = str(self.parts[PSU].pk)
        fans = str(self.parts["FAN-T2"].pk)
        got = self.accept_all(ids, modules={str(self.type.pk): {
            "PS-A": supply, "PS-B": "", "FAN 1": fans, "FAN 2": fans, "FAN 3": fans}})
        self.assertEqual((got["accepted"], got["failed"]), (5, []))
        self.assertEqual(self.seated(Device.objects.get(name="sw1")),
                         {**FULL, "Network Module": (NM8, "NS1")})
        self.assertEqual(self.seated(Device.objects.get(name="sw3")), {
            "Network Module": (NM8, ""), "PS-A": (PSU, ""),
            **{f"FAN {n}": ("FAN-T2", "") for n in (1, 2, 3)}})
        self.assertNotIn("PS-A", self.seated(Device.objects.get(name="sw0")))
        # Offered the next time.
        self.fake.add("sw9", "S9", self.floor)
        self.run_sync()
        _ids, models = self.ask()
        a = next(b for b in models[0]["bays"] if b["label"] == "PS-A")
        self.assertEqual((a["chosen"], a["source"]), (supply, "before"))

    def test_the_ones_accepted_earlier_in_one_go(self):
        CatalystConnection.objects.update(read_modules=False)
        self.run_sync()
        ids, models = self.ask()
        self.assertEqual(models, [])
        self.accept_all(ids)
        self.assertFalse(Module.objects.exists())
        CatalystConnection.objects.update(read_modules=True)
        self.run_sync()
        self.assertEqual(self.kinds(), {f"sw{n}": "update" for n in range(4)})
        ids, models = self.ask()
        self.assertEqual(models[0]["devices"], 4)
        self.accept_all(ids, modules={str(self.type.pk): {"PS-A": str(self.parts[PSU].pk)}})
        self.assertEqual(self.seated(Device.objects.get(name="sw2")),
                         {"Network Module": (NM8, ""), "PS-A": (PSU, "")})
        self.assertEqual(Interface.objects.filter(name__startswith="Te").count(), 32)
        self.run_sync()
        self.assertEqual(self.kinds(), {})

    def test_one_row(self):
        self.run_sync()
        c = self.change("sw2")
        one = self.client.get(f"/api/catalyst-changes/{c.pk}/").json()
        bays = {b["bay"]: b for b in one["modules"]}
        self.assertEqual((bays["Network Module"]["source"], bays["PS-A"]["source"],
                          bays["FAN 1"]["source_label"]), ("likely", "", "Only fit"))
        r = self.client.post(f"/api/catalyst-changes/{c.pk}/accept/", {
            "version": one["version"], "modules": {
                "Network Module": str(self.parts[NM8_OLD].pk), "FAN 1": ""}}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(self.seated(Device.objects.get(name="sw2")),
                         {"Network Module": (NM8_OLD, "")})
        self.assertEqual(CatalystConnection.objects.get().module_choices, {})

    def test_types_of_another_tenant(self):
        self.run_sync()
        other = Tenant.objects.create(name="U", slug="u", org=self.tenant.org)
        theirs = ModuleType.objects.create(tenant=other, name="X", part_number=PSU)
        c = self.change("sw2")
        for body in ({"modules": {str(self.type.pk): {"PS-A": str(theirs.pk)}}},
                     {"modules": {str(self.type.pk): {"PS-A": "nonsense"}}},
                     {"modules": {"nonsense": {}}}):
            r = self.client.post("/api/catalyst-changes/accept-selected/",
                                 {"ids": [str(c.pk)], **body}, format="json")
            self.assertEqual(r.status_code, 400, r.data)
        self.assertFalse(Device.objects.exists())

    def test_missing_module_types_are_listed(self):
        self.run_sync()
        url = f"/api/catalyst-connections/{self.conn.pk}/models/"
        got = {(m["kind"], m["model"]) for m in self.client.get(url).json()["results"]}
        self.assertEqual(got, {("device", "C9120AXI-E"), ("module", "PWR-NEW")})
        ModuleType.objects.create(tenant=self.tenant, name="PWR-NEW", part_number="PWR-NEW")
        got = {m["model"] for m in self.client.get(url).json()["results"]}
        self.assertEqual(got, {"C9120AXI-E"})


class DevicePageTests(Bays, APITestCase):
    def test_a_bay_its_own_ports_explain(self):
        self.make()
        self.client.force_authenticate(User.objects.create_superuser("root", password="x"))
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.pk)
        s.save()
        d = self.existing(ports=[f"Te1/1/{n}" for n in range(1, 9)])

        def suggested():
            rows = self.client.get(f"/api/module-bays/?device={d.pk}").json()["results"]
            return {r["name"]: r["suggested_type"]["name"] for r in rows if r["suggested_type"]}

        self.assertEqual(suggested(), {"Network Module": NM8})
        r = self.client.post("/api/modules/", {
            "device_id": str(d.pk), "adopt_components": True,
            "module_bay_id": str(d.module_bays.get(name="Network Module").pk),
            "module_type_id": str(self.parts[NM8].pk)}, format="json")
        self.assertEqual((r.status_code, len(r.data["adopted"])), (201, 8), r.data)
        self.assertEqual(sorted(d.interfaces.values_list("name", flat=True)), TEN)
        self.assertEqual(suggested(), {})


