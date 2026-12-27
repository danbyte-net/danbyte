"""Modules that take more than one bay (api.bay_cover)."""
from __future__ import annotations

from django.test import SimpleTestCase

from .bay_cover import apply_yaml, next_names
from .models import Device, Module, ModuleBay, ModuleInterfaceTemplate, ModuleType
from .tests_modules import _Base


class NameTests(SimpleTestCase):
    def test_the_next_ones_of_the_series(self):
        self.assertEqual(next_names("SM 1", 2), ["SM 2"])
        self.assertEqual(next_names("SM 1", 1), [])
        self.assertEqual(next_names("Slot 0/9", 3), ["Slot 0/10", "Slot 0/11"])
        self.assertEqual(next_names("Bay 09", 2), ["Bay 10"])
        self.assertEqual(next_names("Bay 01 (left)", 2), ["Bay 02 (left)"])
        self.assertEqual(next_names("Uplink", 2), [])


class CoverTests(_Base):
    def setUp(self):
        super().setUp()
        self.dev = Device.objects.create(tenant=self.tenant, name="r1")
        # All of them position 1 or 2: only the name tells the series.
        self.bays = {n: ModuleBay.objects.create(device=self.dev, name=n, position=n[-1])
                     for n in ("PSU1", "NIM 1", "NIM 2", "SM 1", "SM 2")}
        self.wide = ModuleType.objects.create(tenant=self.tenant, name="WIDE", bay_width=2)
        self.slim = ModuleType.objects.create(tenant=self.tenant, name="SLIM")
        ModuleInterfaceTemplate.objects.create(module_type=self.slim, name="Te{module}/1")

    def put(self, bay, kind, want=201):
        r = self.client.post("/api/modules/", {
            "device_id": str(self.dev.pk), "module_bay_id": str(self.bays[bay].pk),
            "module_type_id": str(kind.pk)}, format="json")
        self.assertEqual(r.status_code, want, r.content)
        return r.json()

    def why(self, bay, kind):
        got = self.put(bay, kind, 400)
        self.assertEqual(list(got), ["module_bay_id"])
        return got["module_bay_id"]

    def test_nothing_goes_in_a_covered_bay(self):
        self.put("SM 1", self.wide)
        self.assertEqual(self.why("SM 2", self.slim), "SM 2 is covered by WIDE in SM 1.")
        self.assertFalse(self.dev.interfaces.exists())
        self.put("NIM 1", self.slim)  # the same position, another series

    def test_the_wide_one_needs_the_next_bay_free(self):
        self.put("SM 2", self.slim)
        self.assertEqual(self.why("SM 1", self.wide),
                         "WIDE takes 2 bays. In SM 1 it also needs SM 2, which holds SLIM.")
        self.bays["SM 2"].module.delete()
        self.assertIn("SM 3, which this device doesn't have", self.why("SM 2", self.wide))

    def test_two_wide_ones(self):
        ModuleBay.objects.create(device=self.dev, name="SM 3")
        self.put("SM 2", self.wide)
        self.assertIn("SM 2, which holds WIDE", self.why("SM 1", self.wide))

    def test_a_move_and_another_type(self):
        self.put("SM 1", self.wide)
        slim = self.put("NIM 1", self.slim)["id"]
        r = self.client.patch(f"/api/modules/{slim}/", {
            "module_bay_id": str(self.bays["SM 2"].pk)}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Module.objects.get(pk=slim).module_bay, self.bays["NIM 1"])
        self.put("NIM 2", self.slim)
        r = self.client.patch(f"/api/modules/{slim}/", {
            "module_type_id": str(self.wide.pk)}, format="json")
        self.assertIn("NIM 2, which holds SLIM", r.json()["module_bay_id"])

    def test_an_overlap_that_is_there_can_be_edited_and_taken_out(self):
        self.put("SM 1", self.slim)
        self.put("SM 2", self.slim)
        self.slim.bay_width = 2
        self.slim.save()
        m = self.bays["SM 2"].module
        r = self.client.patch(f"/api/modules/{m.pk}/", {"serial_number": "X"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        rows = {b["name"]: b for b in self.client.get(
            f"/api/module-bays/?device={self.dev.pk}").json()["results"]}
        self.assertEqual(rows["SM 2"]["covered_by"]["bay"], "SM 1")
        self.assertIsNone(rows["SM 1"]["covered_by"])
        self.assertEqual(self.client.delete(f"/api/modules/{m.pk}/").status_code, 204)

    def test_the_width_of_a_pack(self):
        self.assertEqual(apply_yaml(self.slim, {"bay_width": 2}), ["bay_width: 2 set."])
        self.assertEqual(apply_yaml(self.slim, {}), [])
        self.assertIn("kept", apply_yaml(self.slim, {"bay_width": 3})[0])
        for bad in ("2", True, 0, 99, [2]):
            self.assertIn("skipped", apply_yaml(ModuleType(name="x"), {"bay_width": bad})[0])
        r = self.client.post("/api/module-types/", {"name": "Y", "bay_width": 0}, format="json")
        self.assertEqual(r.status_code, 400)
