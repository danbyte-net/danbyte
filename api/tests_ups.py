"""UPS units: what a type states, the strings and the load of one device, the
runtime from the maker's table, and when a battery is due (api.ups)."""
from __future__ import annotations

from datetime import date, timedelta

import yaml
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from core.models import Organization, Tenant

from . import ups
from .models import (
    Cable,
    CableTermination,
    Device,
    DeviceType,
    Manufacturer,
    Module,
    ModuleBay,
    ModuleBayTemplate,
    ModuleType,
    PowerFeed,
    PowerOutlet,
    PowerPanel,
    PowerPort,
    Site,
)

TABLE = [{"strings": 1, "points": [[5, 40], [10, 16]]},
         {"strings": 2, "points": [[5, 90], [10, 40]]}]


class BlockTests(SimpleTestCase):
    def test_a_ups_keeps_its_numbers_and_sorts_its_table(self):
        got = ups.normalise({
            "kind": "ups", "kw": 30.0, "kva": "", "phases_in": 3, "voltage_in": " 400 V ",
            "battery": {"wh": 500, "chemistry": "vrla"},
            "runtime": [{"strings": 2, "points": [[10, 40], [5, 90]]},
                        {"strings": 1, "points": [[10, 16]]}]}, "device")
        self.assertEqual(got, {
            "kind": "ups", "kw": 30, "phases_in": 3, "voltage_in": "400 V",
            "battery": {"wh": 500, "chemistry": "vrla"},
            "runtime": [{"strings": 1, "points": [[10, 16]]},
                        {"strings": 2, "points": [[5, 90], [10, 40]]}]})

    def test_empty_is_none(self):
        for raw in (None, "", {}):
            self.assertIsNone(ups.normalise(raw, "device"))

    def test_what_is_refused(self):
        bad = [
            ("device", {"kind": "power"}), ("module", {"kind": "ups"}), ("device", []),
            ("device", {"kind": "ups", "watts": 5}),
            ("device", {"kind": "ups", "kw": 0}), ("device", {"kind": "ups", "kw": True}),
            ("device", {"kind": "ups", "phases_in": 2}),
            ("device", {"kind": "ups", "battery": [1]}),
            ("device", {"kind": "battery", "kw": 5}),
            ("device", {"kind": "ups", "runtime": [{"strings": 1, "points": []}]}),
            ("device", {"kind": "ups", "runtime": [{"strings": 1, "points": [[5, 9], [5, 8]]}]}),
            ("device", {"kind": "ups", "runtime": [{"strings": 1, "points": [[5, 9], [6, 10]]}]}),
            ("device", {"kind": "ups", "runtime": [{"strings": 1, "points": [[5, 9]]}] * 2}),
            ("device", {"kind": "ups", "runtime": [{"strings": 1, "points": [[5, "x"]]}]}),
            ("device", {"kind": "ups", "runtime": ["x"]}),
            ("module", {"kind": "battery", "chemistry": "soap"}),
            ("module", {"kind": "power", "wh": 5}),
        ]
        for owner, raw in bad:
            with self.subTest(raw=raw), self.assertRaises(ValidationError):
                ups.normalise(raw, owner)

    def test_runtime_between_and_outside_the_points(self):
        points = [[5, 40], [10, 16]]
        self.assertEqual(ups.runtime_at(points, 5), {"minutes": 40, "at_least": False})
        self.assertEqual(ups.runtime_at(points, 10), {"minutes": 16, "at_least": False})
        self.assertEqual(ups.runtime_at(points, 2), {"minutes": 40, "at_least": True})
        self.assertIsNone(ups.runtime_at(points, 10.1))
        self.assertIsNone(ups.runtime_at(points, 0))
        middle = ups.runtime_at(points, 7.5)["minutes"]
        self.assertTrue(16 < middle < 28, middle)  # less than a straight line

    def test_replace_by(self):
        mt = ModuleType(ups={"kind": "battery", "life_years": 5})
        self.assertEqual(ups.replace_by(mt, date(2024, 2, 29)), date(2029, 2, 28))
        mt.ups["life_years"] = 2.5
        self.assertEqual(ups.replace_by(mt, date(2024, 1, 1)).year, 2026)
        self.assertIsNone(ups.replace_by(ModuleType(ups={"kind": "power"}), date(2024, 1, 1)))
        self.assertIsNone(ups.replace_by(mt, None))


class DeviceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name="O", slug="o-ups")
        cls.tenant = Tenant.objects.create(org=org, name="T", slug="t-ups")
        cls.site = Site.objects.create(tenant=cls.tenant, name="S")
        cls.mfr = Manufacturer.objects.create(tenant=cls.tenant, name="M", slug="m-ups")
        cls.root = get_user_model().objects.create_superuser("root-ups", password="x")
        cls.frame = cls.type("Frame", {"kind": "ups", "kw": 20, "runtime": TABLE})
        cls.cabinet = cls.type("Cabinet", {"kind": "battery", "battery": {"wh": 4000}})
        cls.plain = cls.type("Server", None)
        cls.power = cls.module_type("PM10", {"kind": "power", "kw": 10})
        cls.battery = cls.module_type("BM", {"kind": "battery", "wh": 500, "life_years": 5})

    @classmethod
    def type(cls, name, block):
        return DeviceType.objects.create(
            tenant=cls.tenant, manufacturer=cls.mfr, name=name, ups=block)

    @classmethod
    def module_type(cls, name, block):
        return ModuleType.objects.create(
            tenant=cls.tenant, manufacturer=cls.mfr, name=name, ups=block)

    def setUp(self):
        self.client.force_login(self.root)
        session = self.client.session
        session["current_tenant_id"] = str(self.tenant.pk)
        session.save()

    def device(self, name, dt, site=None):
        return Device.objects.create(
            tenant=self.tenant, site=site or self.site, name=name, device_type=dt)

    def fit(self, device, mt, name, group="", **kw):
        bay = ModuleBay.objects.create(device=device, name=name, group=group)
        return Module.objects.create(device=device, module_bay=bay, module_type=mt, **kw)

    def cable(self, **ends):
        c = Cable.objects.create(tenant=self.tenant)
        for end, (field, obj) in zip("AB", ends.items(), strict=True):
            CableTermination.objects.create(cable=c, end=end, **{field.rstrip("2"): obj})

    def figures(self, device):
        return ups.summary(device, self.root, self.tenant)

    def test_other_devices_have_none(self):
        self.assertIsNone(self.figures(self.device("srv", self.plain)))
        r = self.client.get(f"/api/devices/{self.device('srv2', self.plain).pk}/ups/")
        self.assertEqual(r.json(), {"ups": None})

    def test_rating_and_one_module_lost(self):
        u = self.device("ups", self.frame)
        self.assertEqual(self.figures(u)["rated_kw"], 20)
        self.fit(u, self.power, "P1")
        got = self.figures(u)
        self.assertEqual((got["rated_kw"], got["one_lost_kw"]), (10, None))
        for n in (2, 3):
            self.fit(u, self.power, f"P{n}")
        got = self.figures(u)
        self.assertEqual((got["rated_kw"], got["one_lost_kw"], got["power_modules"]), (20, 20, 3))

    def test_a_string_counts_when_all_its_bays_are_fitted(self):
        u = self.device("ups", self.frame)
        self.fit(u, self.battery, "B1", "String 1")
        empty = ModuleBay.objects.create(device=u, name="B2", group="String 1")
        got = self.figures(u)
        self.assertEqual(got["strings"], 0)
        self.assertEqual(got["batteries"][0]["incomplete"],
                         [{"group": "String 1", "fitted": 1, "bays": 2}])
        Module.objects.create(device=u, module_bay=empty, module_type=self.battery)
        self.fit(u, self.battery, "B3")
        got = self.figures(u)
        self.assertEqual((got["strings"], got["wh"]), (2, 1500))

    def test_cabinets_join_through_the_dc_cable_one_behind_the_other(self):
        u = self.device("ups", self.frame)
        a, b = self.device("bat-a", self.cabinet), self.device("bat-b", self.cabinet)
        other = self.device("ups-2", self.frame)
        dc = {d.name: [PowerPort.objects.create(device=d, name=f"DC{i}", type="dc-terminal")
                       for i in (1, 2)] for d in (u, a, b, other)}
        self.cable(power_port=dc["ups"][0], power_port2=dc["bat-a"][0])
        self.cable(power_port=dc["bat-a"][1], power_port2=dc["bat-b"][0])
        self.cable(power_port=dc["bat-b"][1], power_port2=dc["ups-2"][0])
        got = self.figures(u)
        self.assertEqual((got["strings"], got["wh"]), (2, 8000))
        self.assertEqual([s["device"]["name"] for s in got["batteries"]],
                         ["ups", "bat-a", "bat-b"])

    def test_load_through_a_pdu_and_a_panel(self):
        u = self.device("ups", self.frame)
        self.fit(u, self.battery, "B1")
        out = PowerOutlet.objects.create(device=u, name="O1")
        pdu = self.device("pdu", self.plain)
        inlet = PowerPort.objects.create(device=pdu, name="In", allocated_draw=9999)
        strip = PowerOutlet.objects.create(device=pdu, name="1", power_port=inlet)
        srv = self.device("srv", self.plain)
        psu = PowerPort.objects.create(device=srv, name="PSU1", allocated_draw=3000,
                                       maximum_draw=4000)
        self.cable(power_outlet=out, power_port=inlet)
        self.cable(power_outlet=strip, power_port=psu)
        panel = PowerPanel.objects.create(tenant=self.tenant, site=self.site, name="P", ups=u)
        feed = PowerFeed.objects.create(tenant=self.tenant, power_panel=panel, name="F1")
        PowerFeed.objects.create(tenant=self.tenant, power_panel=panel, name="F2")
        srv2 = self.device("srv2", self.plain)
        self.cable(power_feed=feed, power_port=PowerPort.objects.create(
            device=srv2, name="PSU1", allocated_draw=2000))
        PowerPort.objects.create(device=srv2, name="PSU2", allocated_draw=700)
        got = self.figures(u)
        self.assertEqual(got["load"], {"allocated_w": 5000, "maximum_w": 6000, "devices": 2,
                                       "no_draw": 0, "open_feeds": 1})
        self.assertEqual(got["load_pct"], 25)
        self.assertEqual(got["runtime"], {"minutes": 40, "at_least": False})
        # The table ends at 10 kW, the frame is rated 20.
        self.assertIsNone(got["runtime_full"])
        self.assertEqual([p["name"] for p in got["panels"]], ["P"])

    def test_no_runtime_without_a_table_for_the_strings(self):
        u = self.device("ups", self.frame)
        for n in range(3):
            self.fit(u, self.battery, f"B{n}")
        got = self.figures(u)
        self.assertFalse(got["has_table"])
        self.assertIsNone(got["runtime"])

    def test_a_loop_of_pdus_ends(self):
        u = self.device("ups", self.frame)
        out = PowerOutlet.objects.create(device=u, name="O1")
        a, b = self.device("a", self.plain), self.device("b", self.plain)
        ins = [PowerPort.objects.create(device=d, name="In") for d in (a, b)]
        a2 = PowerPort.objects.create(device=a, name="In2")
        outs = [PowerOutlet.objects.create(device=d, name="1") for d in (a, b)]
        self.cable(power_outlet=out, power_port=ins[0])
        self.cable(power_outlet=outs[0], power_port=ins[1])
        self.cable(power_outlet=outs[1], power_port=a2)
        self.assertEqual(self.figures(u)["load"]["devices"], 0)

    def test_a_cabinet_the_caller_may_not_view_has_no_name(self):
        from auth_api import rbac

        u, hidden = self.device("ups", self.frame), self.device("secret", self.cabinet)
        self.cable(**{
            "power_port": PowerPort.objects.create(device=u, name="DC", type="dc-terminal"),
            "power_port2": PowerPort.objects.create(device=hidden, name="DC",
                                                    type="dc-terminal")})
        nobody = get_user_model().objects.create_user("nobody-ups", password="x")
        self.assertFalse(rbac.has_action(nobody, self.tenant, "device", "view"))
        got = ups.summary(u, nobody, self.tenant)
        self.assertEqual(got["strings"], 1)
        self.assertEqual([s["device"] for s in got["batteries"]][1:], [None])

    # ── over the API ────────────────────────────────────────────────────
    def post(self, url, body, method="post"):
        return getattr(self.client, method)(url, body, content_type="application/json")

    def test_types_take_the_block(self):
        r = self.post(f"/api/device-types/{self.plain.pk}/", {"ups": {"kind": "ups", "kw": 5}},
                      "patch")
        self.assertEqual((r.status_code, r.json()["ups"]), (200, {"kind": "ups", "kw": 5}))
        r = self.post(f"/api/device-types/{self.plain.pk}/", {"ups": {"kind": "ups", "kw": -5}},
                      "patch")
        self.assertIn("ups", r.json())
        r = self.post(f"/api/module-types/{self.power.pk}/", {"ups": {"kind": "ups"}}, "patch")
        self.assertEqual(r.status_code, 400)

    def test_the_replace_date_follows_the_installed_date(self):
        u = self.device("ups", self.frame)
        bay = ModuleBay.objects.create(device=u, name="B1")
        r = self.post("/api/modules/", {
            "device_id": str(u.pk), "module_bay_id": str(bay.pk),
            "module_type_id": str(self.battery.pk), "installed_on": "2026-03-01"})
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["replace_by"], "2031-03-01")
        url = f"/api/modules/{r.json()['id']}/"
        r = self.post(url, {"installed_on": "2027-03-01"}, "patch")
        self.assertEqual(r.json()["replace_by"], "2032-03-01")
        r = self.post(url, {"description": "x"}, "patch")
        self.assertEqual(r.json()["replace_by"], "2032-03-01")
        # Entered by hand: kept when the installed date changes.
        self.post(url, {"replace_by": "2030-01-01"}, "patch")
        r = self.post(url, {"installed_on": "2026-03-01"}, "patch")
        self.assertEqual(r.json()["replace_by"], "2030-01-01")
        # Emptied: worked out again.
        r = self.post(url, {"replace_by": None}, "patch")
        self.assertEqual(r.json()["replace_by"], "2031-03-01")

    def test_a_due_module_is_on_the_lifecycle_list(self):
        u = self.device("ups", self.frame)
        today = timezone.localdate()
        self.fit(u, self.battery, "B1", replace_by=today - timedelta(days=1))
        self.fit(u, self.battery, "B2", replace_by=today + timedelta(days=3000))
        self.fit(u, self.battery, "B3")
        rows = self.client.get("/api/lifecycle/?source=module").json()["results"]
        self.assertEqual([(r["item"]["bay"], r["status"], r["window"]) for r in rows],
                         [("B1", "due", "past"), ("B2", "fitted", "later")])

    def test_a_panel_names_its_ups(self):
        u = self.device("ups", self.frame)
        panel = PowerPanel.objects.create(tenant=self.tenant, site=self.site, name="P")
        r = self.post(f"/api/power-panels/{panel.pk}/", {"ups_id": str(u.pk)}, "patch")
        self.assertEqual(r.json()["ups"], {"id": str(u.pk), "name": "ups"})
        got = self.client.get(f"/api/power-panels/?ups={u.pk}").json()
        self.assertEqual([p["name"] for p in got["results"]], ["P"])

    def test_a_new_device_has_the_groups_of_its_type(self):
        from .models import materialize_device_components

        ModuleBayTemplate.objects.create(device_type=self.frame, name="B1", group="String 1")
        u = self.device("ups-new", self.frame)
        materialize_device_components(u)
        self.assertEqual(u.module_bays.get(name="B1").group, "String 1")

    def test_yaml_brings_the_block_and_the_groups(self):
        from .devicetype_import import import_devicetype_yaml, import_moduletype_yaml

        r = import_devicetype_yaml(self.tenant, yaml.safe_dump({
            "manufacturer": "M", "model": "Y1", "ups": {"kind": "ups", "kw": 3},
            "module-bays": [{"name": "B1", "group": "String 1"}]}))
        dt = DeviceType.objects.get(tenant=self.tenant, name="Y1")
        self.assertEqual(dt.ups, {"kind": "ups", "kw": 3}, r)
        self.assertEqual(dt.module_bay_templates.get().group, "String 1")
        r = import_moduletype_yaml(self.tenant, yaml.safe_dump({
            "manufacturer": "M", "model": "Y2", "ups": {"kind": "ups"}}))
        self.assertIsNone(ModuleType.objects.get(tenant=self.tenant, name="Y2").ups)
        self.assertTrue(any("ups:" in n for n in r["skipped"]), r)
