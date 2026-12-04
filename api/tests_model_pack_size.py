"""A pack's device type brings its body size and rack width (width_mm,
height_mm, depth_mm, rack_width): what a desktop or half-width unit is drawn
and framed by. Without them a 1U desktop router was drawn the full rack
width, its ports far too big."""
from __future__ import annotations

from decimal import Decimal

from rest_framework.test import APITestCase

from .models import Device, Rack, Site
from .tests_model_pack_update import _Base


def desktop(**extra) -> dict:
    doc = {
        "manufacturer": "Cisco", "model": "C8231-G2", "part_number": "C8231-G2",
        "u_height": 1, "is_full_depth": False,
        "width_mm": 310.6, "height_mm": 28.9, "depth_mm": 205.7,
        "rack_mount": {"ears": False},
        "interfaces": [{"name": "GigabitEthernet0/0/0", "type": "1000base-t"}],
    }
    doc.update(extra)
    return doc


class BodySizeTests(APITestCase, _Base):
    def test_a_new_type_takes_its_size(self):
        self.run_pack({"C8231-G2": desktop()})
        dt = self.dt("C8231-G2")
        self.assertEqual((dt.width_mm, dt.height_mm, dt.depth_mm),
                         (Decimal("310.6"), Decimal("28.9"), Decimal("205.7")))

    def test_a_matched_type_without_a_size_gets_it(self):
        self.run_pack({"C8231-G2": desktop(width_mm=None, height_mm=None, depth_mm=None)})
        self.assertIsNone(self.dt("C8231-G2").width_mm)
        result = self.run_pack({"C8231-G2": desktop()}, version="2.0.0")
        self.assertEqual(self.dt("C8231-G2").width_mm, Decimal("310.6"))
        self.assertIn("size: width_mm, height_mm, depth_mm set.",
                      self.row(result, "C8231-G2").notes)

    def test_a_half_width_type_turns_half_until_devices_are_racked(self):
        self.run_pack({"C8231-G2": desktop()})
        self.run_pack({"C8231-G2": desktop(rack_width="half")}, version="2.0.0")
        dt = self.dt("C8231-G2")
        self.assertEqual(dt.rack_width, "half")
        site = Site.objects.create(tenant=self.tenant, name="A")
        rack = Rack.objects.create(tenant=self.tenant, site=site, name="R1", u_height=42)
        Device.objects.create(tenant=self.tenant, name="r1", device_type=dt, site=site,
                              rack=rack, position=1, face="front", rack_side="left")
        result = self.run_pack({"C8231-G2": desktop(rack_width="full")}, version="3.0.0")
        self.assertEqual(self.dt("C8231-G2").rack_width, "half")
        self.assertTrue(any(n.startswith("rack_width: full - devices of this type are racked")
                            for n in self.row(result, "C8231-G2").notes))

    def test_a_bad_size_is_skipped_with_a_note(self):
        result = self.run_pack({"C8231-G2": desktop(width_mm="wide", depth_mm=0)})
        dt = self.dt("C8231-G2")
        self.assertIsNone(dt.width_mm)
        self.assertIsNone(dt.depth_mm)
        notes = self.row(result, "C8231-G2").notes
        self.assertIn("width_mm: 'wide' is not a number - skipped.", notes)
        self.assertIn("depth_mm: 0.0 mm is out of range - skipped.", notes)
