"""Module bay labels and the ``label:bay`` anchor (docs/dcim/model-packs.md
→ Bay labels): the bay's ``label`` field (import, stamping, re-import, the
3D payload) and the checks on a module model's printable field."""
from __future__ import annotations

from django.test import SimpleTestCase

from .devicetype_import import import_devicetype_yaml
from .model_anchors import label_findings
from .model_pack import PackFiles
from .model_pack_check import check_pack
from .models import Device, Module, ModuleBay, ModuleBayTemplate, materialize_device_components
from .tests_model_anchors import OUT_FRONT, _Base, chassis, model, module_glb
from .tests_model_pack_install import MODULE, PackDir, module_nodes

#: The ME5 2.5in carrier's printable field (m), turned to face the front.
FIELD = {"name": "label:bay", "translation": [0.0, 0.03, 0.0002], "rotation": OUT_FRONT,
         "extras": {"danbyte_w": 0.013, "danbyte_h": 0.006}}


def _doc(nodes: list[dict]) -> dict:
    from .model_3d import validate_glb

    return validate_glb(model(nodes))


def _body() -> dict:
    return {"name": "Body", "mesh": "Metal", "scale": [0.07, 0.016, 0.1]}


class LabelFindingsTests(SimpleTestCase):
    def test_a_sized_empty_on_a_module_passes(self):
        self.assertEqual(label_findings(_doc([_body(), FIELD]), "module-type"), [])

    def test_a_mesh_on_it_or_under_it_is_an_error(self):
        on = dict(FIELD, mesh="Metal")
        under = dict(FIELD, children=[2])
        for nodes in ([_body(), on], [_body(), under, {"mesh": "Metal"}]):
            found = label_findings(_doc(nodes), "module-type")
            self.assertEqual([lv for lv, _ in found], ["error"], found)
            self.assertIn("has a mesh", found[0][1])

    def test_missing_or_bad_sizes_are_errors(self):
        cases = [
            ({}, 2),
            ({"danbyte_w": 0.013}, 1),
            ({"danbyte_w": -0.013, "danbyte_h": 0.006}, 1),
            ({"danbyte_w": 0, "danbyte_h": 0.006}, 1),
            ({"danbyte_w": "13mm", "danbyte_h": 0.006}, 1),
            ({"danbyte_w": 13, "danbyte_h": 6}, 2),
        ]
        for extras, n in cases:
            found = label_findings(_doc([_body(), dict(FIELD, extras=extras)]), "module-type")
            self.assertEqual([lv for lv, _ in found], ["error"] * n, (extras, found))

    def test_on_a_device_type_it_warns(self):
        found = label_findings(_doc([_body(), FIELD]), "device-type")
        self.assertEqual([lv for lv, _ in found], ["warning"])
        self.assertIn("device type", found[0][1])

    def test_twice_or_another_label_warns(self):
        found = label_findings(_doc([_body(), FIELD, FIELD, dict(FIELD, name="label:slot")]),
                               "module-type")
        self.assertEqual([lv for lv, _ in found], ["warning", "warning"], found)

    def test_a_serial_label_is_for_both_kinds(self):
        serial = dict(FIELD, name="label:serial")
        for kind in ("module-type", "device-type"):
            self.assertEqual(label_findings(_doc([_body(), serial]), kind), [])
        self.assertEqual(label_findings(_doc([_body(), FIELD, serial]), "module-type"), [])
        found = label_findings(_doc([_body(), dict(serial, extras={})]), "device-type")
        self.assertEqual([lv for lv, _ in found], ["error", "error"])

    def test_a_node_outside_the_scene_is_not_read(self):
        found = label_findings(_doc([_body(), dict(FIELD, extras={})]), "module-type")
        self.assertTrue(found)
        doc = _doc([_body(), dict(FIELD, extras={})])
        doc["scenes"][0]["nodes"] = [0]
        self.assertEqual(label_findings(doc, "module-type"), [])


class PackCheckTests(SimpleTestCase):
    def _check(self, nodes, *, device_label=False):
        p = PackDir()
        try:
            p.write("models/Acme/NM-9.glb", model(nodes))
            if device_label:
                from .tests_model_pack_install import chassis_nodes

                p.glb = model(chassis_nodes() + [FIELD])
                p.write("models/Acme/X1.glb", p.glb)
                p.write("models/Acme/X1.far.glb", p.glb)
                p.device()
            files = PackFiles(p.root)
            try:
                return check_pack(files)
            finally:
                files.close()
        finally:
            p.cleanup()

    def _label(self, rep, level):
        return [f.message for f in rep.findings if f.level == level and "label" in f.message]

    def test_a_module_with_the_field_checks_clean(self):
        rep = self._check(module_nodes() + [FIELD])
        self.assertEqual(self._label(rep, "error"), [])
        self.assertEqual(self._label(rep, "warning"), [])
        self.assertEqual([f.message for f in rep.findings if f.level == "error"], [])

    def test_a_field_with_a_mesh_fails_the_pack(self):
        rep = self._check(module_nodes() + [dict(FIELD, mesh="Metal")])
        self.assertEqual(len(self._label(rep, "error")), 1)
        self.assertFalse(rep.ok)

    def test_a_field_without_sizes_fails_the_pack(self):
        rep = self._check(module_nodes() + [dict(FIELD, extras={"danbyte_w": 0.01})])
        self.assertEqual(len(self._label(rep, "error")), 1)

    def test_a_field_on_a_chassis_warns(self):
        rep = self._check(module_nodes(), device_label=True)
        self.assertEqual(self._label(rep, "error"), [])
        self.assertEqual(len(self._label(rep, "warning")), 1)


DEVICE_YAML = """\
manufacturer: Dell
model: ME5024
module-bays:
  - name: Drive 0
    label: '00'
    position: '0'
  - name: Drive 1
    position: '1'
"""


class BayLabelFieldTests(_Base):
    def test_import_reads_the_label_and_stamping_copies_it(self):
        rep = import_devicetype_yaml(self.tenant, DEVICE_YAML)
        self.assertTrue(rep["ok"], rep)
        tmpl = {t.name: t.label for t in ModuleBayTemplate.objects.filter(
            device_type__name="ME5024")}
        self.assertEqual(tmpl, {"Drive 0": "00", "Drive 1": ""})
        dev = Device.objects.create(tenant=self.tenant, name="me5", site=self.site,
                                    device_type=ModuleBayTemplate.objects.get(
                                        name="Drive 0").device_type)
        materialize_device_components(dev)
        self.assertEqual(dev.module_bays.get(name="Drive 0").label, "00")

    def test_the_api_reads_and_writes_the_label(self):
        bay = ModuleBay.objects.create(device=Device.objects.create(
            tenant=self.tenant, name="d1", site=self.site, device_type=self.dt),
            name="Drive 3", position="3")
        res = self.client.patch(f"/api/module-bays/{bay.id}/", {"label": "03"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["label"], "03")
        t = ModuleBayTemplate.objects.filter(device_type=self.dt).first()
        res = self.client.patch(f"/api/module-bay-templates/{t.id}/", {"label": "A"},
                                format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["label"], "A")

    def test_the_3d_payload_carries_the_label(self):
        self._upload(f"/api/device-types/{self.dt.id}/model/", chassis())
        self._upload(f"/api/module-types/{self.mt.id}/model/", module_glb())
        dev = Device.objects.create(tenant=self.tenant, name="sw9", site=self.site,
                                    device_type=self.dt)
        bay = ModuleBay.objects.create(device=dev, name="PS-0", label="PSU A", position="0")
        Module.objects.create(device=dev, module_bay=bay, module_type=self.mt)
        eff = self.client.get(f"/api/devices/{dev.id}/").json()["model_3d_effective"]
        bays = {b["name"]: b for b in eff["bays"]}
        self.assertEqual(bays["PS-0"]["label"], "PSU A")

    def test_an_uploaded_module_model_reports_a_bad_field(self):
        res = self._upload(f"/api/module-types/{self.mt.id}/model/", model([
            _body(), dict(FIELD, extras={})]))
        self.assertEqual(res.status_code, 200, res.content)
        warnings = res.json()["model_scan"]["warnings"]
        self.assertEqual(sum("label:bay" in w for w in warnings), 2, warnings)
