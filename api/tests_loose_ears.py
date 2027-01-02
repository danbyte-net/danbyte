"""Loose rack brackets: a desktop box that hangs in a rack by long brackets
from the carton (``rack_mount.ears_loose``, api.rack_mount)."""
from types import SimpleNamespace

from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from .model_anchors import LOOSE_EARS, scan
from .rack_mount import check_ear_position, mount_of, normalise, positions_of

LOOSE = {"ears": True, "ears_loose": True, "positions": {"front": 0}, "default": "front"}


def _doc(*names, child=None):
    """A model with one 1 m cube per name, the named nodes 2 m apart."""
    nodes = [{"name": n, "mesh": 0, "translation": [2 * i, 0, 0]} for i, n in enumerate(names)]
    if child:
        nodes.append({"name": child})
        nodes[-2]["children"] = [len(nodes) - 1]
    return {"scene": 0, "scenes": [{"nodes": list(range(len(names)))}], "nodes": nodes,
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
            "accessors": [{"min": [0, 0, 0], "max": [1, 1, 1], "count": 8,
                           "componentType": 5126, "type": "VEC3"}]}


class LooseEarsTests(SimpleTestCase):
    def test_the_block(self):
        self.assertTrue(normalise(LOOSE)["ears_loose"])
        self.assertNotIn("ears_loose", normalise({**LOOSE, "ears_loose": False}))
        for bad in ({"ears": False, "ears_loose": True}, {"ears": True, "ears_loose": "yes"}):
            with self.assertRaises(ValidationError):
                normalise(bad)

    def test_a_device_can_leave_them_off(self):
        loose = SimpleNamespace(rack_mount=normalise(LOOSE))
        fixed = SimpleNamespace(rack_mount=normalise({"ears": True}))
        self.assertEqual(positions_of(loose), ["front", "none"])
        self.assertIsNone(check_ear_position(loose, "none"))
        self.assertIsNotNone(check_ear_position(fixed, "none"))
        on, off = mount_of(loose), mount_of(loose, "none")
        self.assertEqual((on["ears"], on["ears_loose"]), (True, True))
        self.assertEqual((off["ears"], off["ears_loose"]), (False, True))
        self.assertNotIn("ears_loose", mount_of(fixed))

    def test_they_are_no_part_of_the_size(self):
        self.assertEqual(scan(_doc("Case", LOOSE_EARS))[0]["box"], [[0, 0, 0], [1, 1, 1]])
        self.assertEqual(scan(_doc("Case", "Rack_Ears"))[0]["box"], [[0, 0, 0], [3, 1, 1]])

    def test_the_pack_check(self):
        from .model_pack_check import Part, _Checker

        def errors(data, doc):
            got = []
            me = SimpleNamespace(add=lambda level, _p, m, _r: got.append((level, m)))
            _Checker.loose_ears(me, "a.glb", data, doc, Part(kind="device-type", path="a", part="A"))
            return [m for level, m in got if level == "error"]

        said = {"rack_mount": LOOSE}
        self.assertEqual(errors(said, _doc("Case", LOOSE_EARS)), [])
        self.assertEqual(errors({}, _doc("Case", "Rack_Ears")), [])
        for data, doc in ((said, _doc("Case")), ({}, _doc("Case", LOOSE_EARS)),
                          (said, _doc(LOOSE_EARS, LOOSE_EARS)),
                          (said, _doc("Case", LOOSE_EARS, child="port:1"))):
            self.assertEqual(len(errors(data, doc)), 1)
