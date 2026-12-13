"""A pack's device type brings its DIN rail mounting (din_profiles,
din_rail_mm) and its aux ports (aux-ports): on a new type, and on a matched
one an update from the pack fills them. The checker reads both."""
from __future__ import annotations

from decimal import Decimal
from unittest import mock

import yaml
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from .devicetype_import import import_devicetype_yaml, import_moduletype_yaml
from .model_pack_check import field_findings
from .tests_model_pack_update import _Base


def din_switch(**extra) -> dict:
    doc = {
        "manufacturer": "Cisco", "model": "IE-3100-8P2C-E", "part_number": "IE-3100-8P2C-E",
        "u_height": 0, "is_full_depth": False,
        "width_mm": 76.2, "height_mm": 127.0, "depth_mm": 141.6,
        "din_profiles": ["ts35"], "din_rail_mm": 63.5,
        "interfaces": [{"name": "GigabitEthernet1/1", "type": "1000base-t"}],
    }
    doc.update(extra)
    return doc


def alarm_switch(**extra) -> dict:
    doc = {
        "manufacturer": "Cisco", "model": "IE-9310-16P8S4X-E",
        "part_number": "IE-9310-16P8S4X-E", "u_height": 1,
        "interfaces": [{"name": "GigabitEthernet1/1", "type": "1000base-t"}],
        "aux-ports": [{"name": "Alarm", "type": "other"}],
    }
    doc.update(extra)
    return doc


class DinTests(_Base):
    def test_a_new_type_takes_its_rail(self):
        result = self.run_pack({"IE-3100-8P2C-E": din_switch()})
        dt = self.dt("IE-3100-8P2C-E")
        self.assertEqual(dt.din_profiles, ["ts35"])
        self.assertEqual(dt.din_rail_mm, Decimal("63.5"))
        self.assertIn("din: ts35, rail at 63.5 mm set.",
                      self.row(result, "IE-3100-8P2C-E").notes)

    def test_an_update_fills_a_type_imported_without_it(self):
        self.run_pack({"IE-3100-8P2C-E": din_switch(din_profiles=None, din_rail_mm=None)})
        self.assertEqual(self.dt("IE-3100-8P2C-E").din_profiles, [])
        self.run_pack({"IE-3100-8P2C-E": din_switch()}, version="2.0.0")
        dt = self.dt("IE-3100-8P2C-E")
        self.assertEqual(dt.din_profiles, ["ts35"])
        self.assertEqual(dt.din_rail_mm, Decimal("63.5"))

    def test_a_yaml_without_the_keys_keeps_the_types_own(self):
        self.run_pack({"IE-3100-8P2C-E": din_switch()})
        doc = din_switch()
        del doc["din_profiles"], doc["din_rail_mm"]
        self.run_pack({"IE-3100-8P2C-E": doc}, version="2.0.0")
        self.assertEqual(self.dt("IE-3100-8P2C-E").din_profiles, ["ts35"])

    def test_bad_values_are_skipped_with_a_note(self):
        result = self.run_pack({"IE-3100-8P2C-E": din_switch(
            din_profiles=["ts35", "omega"], din_rail_mm=500)})
        dt = self.dt("IE-3100-8P2C-E")
        self.assertEqual(dt.din_profiles, ["ts35"])
        self.assertIsNone(dt.din_rail_mm)
        notes = self.row(result, "IE-3100-8P2C-E").notes
        self.assertIn("din_profiles: 'omega' is no DIN rail profile - dropped.", notes)
        self.assertIn("din_rail_mm: 500.0 mm is below the body (127.0 mm tall) - skipped.",
                      notes)

    def test_the_siemens_profiles_import(self):
        result = self.run_pack({
            "IE-3100-8P2C-E": din_switch(din_profiles=["s7-1500", "ts35"]),
            "6ES7315": din_switch(model="CPU 315", part_number="6ES7315",
                                  din_profiles=["s7-300", "ts35"]),
        })
        self.assertEqual(self.dt("IE-3100-8P2C-E").din_profiles, ["ts35", "s7-1500"])
        self.assertEqual(self.dt("6ES7315").din_profiles, ["ts35", "s7-300"])
        for model in ("IE-3100-8P2C-E", "6ES7315"):
            notes = self.row(result, model).notes
            self.assertFalse([n for n in notes if "dropped" in n], notes)
        self.assertIn("din: ts35, s7-1500, rail at 63.5 mm set.",
                      self.row(result, "IE-3100-8P2C-E").notes)

    def test_a_rail_type_needs_its_body_size(self):
        result = self.run_pack({"IE-3100-8P2C-E": din_switch(width_mm=None)})
        self.assertEqual(self.dt("IE-3100-8P2C-E").din_profiles, [])
        self.assertIn("din_profiles: a DIN-rail type needs width_mm and height_mm - skipped.",
                      self.row(result, "IE-3100-8P2C-E").notes)

    def test_devices_on_rails_keep_their_profiles(self):
        self.run_pack({"IE-3100-8P2C-E": din_switch()})
        with mock.patch("api.din.check_type_change", side_effect=ValidationError(
                {"din_profiles": ["s1 is on rails of another profile."]})):
            result = self.run_pack({"IE-3100-8P2C-E": din_switch(din_profiles=["ts15"])},
                                   version="2.0.0")
        self.assertEqual(self.dt("IE-3100-8P2C-E").din_profiles, ["ts35"])
        self.assertIn("din_profiles: s1 is on rails of another profile. Kept.",
                      self.row(result, "IE-3100-8P2C-E").notes)


class AuxPortTests(_Base):
    def aux(self, dt):
        return dict(dt.aux_port_templates.values_list("name", "type"))

    def test_a_new_type_gets_its_aux_ports(self):
        self.run_pack({"IE-9310-16P8S4X-E": alarm_switch()})
        self.assertEqual(self.aux(self.dt("IE-9310-16P8S4X-E")), {"Alarm": "other"})

    def test_an_update_adds_them_to_a_matched_type(self):
        self.run_pack({"IE-9310-16P8S4X-E": alarm_switch(**{"aux-ports": []})})
        self.assertEqual(self.aux(self.dt("IE-9310-16P8S4X-E")), {})
        result = self.run_pack({"IE-9310-16P8S4X-E": alarm_switch(**{"aux-ports": [
            {"name": "Alarm", "type": "other", "description": "Dry contacts"},
            {"name": "USB", "type": "usb-a"}]})}, version="2.0.0")
        dt = self.dt("IE-9310-16P8S4X-E")
        self.assertEqual(self.aux(dt), {"Alarm": "other", "USB": "usb-a"})
        self.assertEqual(dt.aux_port_templates.get(name="Alarm").description, "Dry contacts")
        self.assertEqual(self.row(result, "IE-9310-16P8S4X-E").changes["added"], 2)

    def test_an_unknown_type_is_left_blank(self):
        self.run_pack({"IE-9310-16P8S4X-E": alarm_switch(**{"aux-ports": [
            {"name": "Alarm", "type": "terminal-block"}]})})
        self.assertEqual(self.aux(self.dt("IE-9310-16P8S4X-E")), {"Alarm": ""})

    def test_the_yaml_import_takes_them(self):
        rep = import_devicetype_yaml(self.tenant, yaml.safe_dump(alarm_switch(**{"aux-ports": [
            {"name": "Alarm", "type": "other"}, {"name": "X", "type": "bogus"}]})))
        self.assertTrue(rep["ok"], rep)
        self.assertEqual(rep["created"]["aux_ports"], 2)
        self.assertIn("aux port X: type 'bogus' not recognised - left blank", rep["skipped"])
        self.assertEqual(self.aux(self.dt("IE-9310-16P8S4X-E")), {"Alarm": "other", "X": ""})

    def test_a_module_type_reports_them_skipped(self):
        rep = import_moduletype_yaml(self.tenant, yaml.safe_dump({
            "manufacturer": "Cisco", "model": "NM", "part_number": "NM",
            "aux-ports": [{"name": "USB", "type": "usb-a"}]}))
        self.assertIn("aux-ports: not modelled on module types - skipped", rep["skipped"])


class FieldFindingTests(SimpleTestCase):
    def test_a_good_type_has_none(self):
        self.assertEqual(field_findings("device-type", {**din_switch(), **alarm_switch()}), [])

    def test_bad_din_values(self):
        got = field_findings("device-type", din_switch(
            din_profiles=["ts35", "omega"], din_rail_mm=200, width_mm=None))
        self.assertEqual(got, [
            ("error", "din_profiles: 'omega' is no DIN rail profile "
                      "(ts35, ts15, g32, s7-1500, s7-300)."),
            ("error", "din_profiles: a DIN-rail type needs width_mm."),
            ("error", "din_rail_mm: 200.0 mm is below the body (127.0 mm tall)."),
        ])
        self.assertIn(("warning", "din_rail_mm without din_profiles does nothing."),
                      field_findings("device-type", din_switch(din_profiles=[])))
        self.assertIn(("error", "din_rail_mm: 'low' is not a length in mm (0-5000)."),
                      field_findings("device-type", din_switch(din_rail_mm="low")))

    def test_the_siemens_profiles_pass(self):
        for profiles in (["s7-1500", "ts35"], ["s7-300", "ts35"]):
            self.assertEqual(field_findings("device-type", din_switch(din_profiles=profiles)),
                             [])

    def test_bad_aux_ports(self):
        got = field_findings("device-type", alarm_switch(**{"aux-ports": [
            {"name": "Alarm", "type": "contacts"}, {"name": "Alarm", "type": "other"},
            {"type": "usb-a"}]}))
        self.assertEqual(got, [
            ("error", "aux-ports: Alarm has type 'contacts', which is no aux port type "
                      "(other fits any)."),
            ("error", "aux-ports: Alarm is listed twice."),
            ("error", "aux-ports: an entry without a name."),
        ])

    def test_a_module_type_warns(self):
        got = field_findings("module-type", {"aux-ports": [{"name": "USB"}],
                                             "din_profiles": ["ts35"]})
        self.assertEqual([lvl for lvl, _m in got], ["warning", "warning"])
