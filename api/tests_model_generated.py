"""Generated 3D models (#544, api.model_generated): the layout a type
without a model draws - its size, openings, slots and the anchors that make
it behave as an uploaded model - and where it is served and used."""
from __future__ import annotations

import itertools
from unittest import mock

from django.contrib.auth.models import User
from django.test import SimpleTestCase

from auth_api.models import UserProfile

from . import model_generated as gen
from . import port_parts
from .model_generated_cases import PARTS
from .models import (
    Device,
    DeviceType,
    FloorPlan,
    FloorPlanTile,
    FrontPortTemplate,
    InterfaceTemplate,
    Module,
    ModuleBay,
    ModuleBayTemplate,
    ModuleFrontPortTemplate,
    ModuleInterfaceTemplate,
    ModuleRearPortTemplate,
    ModuleType,
    PowerPortTemplate,
    Rack,
    RearPortTemplate,
    materialize_device_components,
)
from .tests_model_anchors import _Base, chassis


def _ports(kind, n, type_, face="front", fmt="{}"):
    return [{"kind": kind, "name": fmt.format(i + 1), "type": type_, "face": face,
             "mgmt": False} for i in range(n)]


def _spec(ports=(), bays=(), **kw):
    spec = {"kind": "device", "u": 1, "rack_width": "full", "width_mm": None,
            "height_mm": None, "depth_mm": None, "ears": None, "ear_mm": None,
            "ports": list(ports), "bays": [{"name": b, "position": p} for b, p in bays]}
    spec.update(kw)
    return spec


def _onto(ports, rear):
    """Front ports mapped to rear ports: ``rear(i)`` is the i-th's rear
    port and position."""
    for i, p in enumerate(ports):
        p["rear"], p["rear_position"] = rear(i)
    return ports


def _module(ports):
    return {"kind": "module", "ports": list(ports), "bays": []}


def _rims(doc, face="front"):
    """Each port's housing as (x0, y0, x1, y1) on ``face``, by name."""
    out = {}
    for name, p in doc["ports"].items():
        if (p["n"][2] < 0) != (face == "front"):
            continue
        w, h = p["s"]
        if p["u"][1]:
            w, h = h, w
        out[name] = (p["p"][0] - w / 2, p["p"][1] - h / 2, p["p"][0] + w / 2, p["p"][1] + h / 2)
    return out


def _overlap(a, b, eps=1e-6):
    return a[0] < b[2] - eps and b[0] < a[2] - eps and a[1] < b[3] - eps and b[1] < a[3] - eps


class LayoutTests(SimpleTestCase):
    def assertNoOverlaps(self, rects):
        for (na, a), (nb, b) in itertools.combinations(rects.items(), 2):
            self.assertFalse(_overlap(a, b), f"{na} overlaps {nb}")

    def assertInside(self, rects, box):
        (x0, y0, _z0), (x1, y1, _z1) = box
        for name, r in rects.items():
            self.assertTrue(x0 - 1e-6 <= r[0] and r[2] <= x1 + 1e-6, name)
            self.assertTrue(y0 - 1e-6 <= r[1] and r[3] <= y1 + 1e-6, name)

    def test_24_port_panel(self):
        spec = _spec(_ports("front-port", 24, "8p8c") + _ports("rear-port", 24, "lc", "rear", "R{}"))
        doc = gen.layout(spec)
        self.assertEqual(doc["finish"], "panel")
        # A 19-inch 1U body with ears across the rack face; a shallow panel.
        self.assertEqual(doc["size"], [0.44, round(44.45 * 1 / 1000 - 0.0008, 6), 0.1])
        self.assertAlmostEqual(doc["box"][1][0] - doc["box"][0][0], 0.4826, places=6)
        front = _rims(doc)
        self.assertEqual(len(front), 24)
        # One row, numbered left to right as seen from the front (-X).
        self.assertEqual(len({round(r[1], 6) for r in front.values()}), 1)
        xs = [front[str(i)][0] for i in range(1, 25)]
        self.assertEqual(xs, sorted(xs, reverse=True))
        self.assertEqual(doc["ports"]["1"]["s"], [0.014, 0.012])
        self.assertNoOverlaps(front)
        self.assertInside(front, doc["box"])
        # Rear ports on the rear face, facing +Z, with LC openings.
        rear = _rims(doc, "rear")
        self.assertEqual(len(rear), 24)
        self.assertEqual(doc["ports"]["R1"]["n"], [0.0, 0.0, 1.0])
        self.assertEqual(doc["ports"]["R1"]["s"], [0.013, 0.009])
        self.assertNoOverlaps(rear)
        # A printed number per front port; a panel has no lights.
        self.assertEqual(sorted(lab[1] for lab in doc["labels"] if lab[0] == "front"),
                         sorted(str(i) for i in range(1, 25)))
        self.assertEqual(doc["leds"], {})
        # The same spec always gives the same model.
        self.assertEqual(gen.layout(spec), doc)
        self.assertEqual(gen.version(gen.layout(spec)), gen.version(doc))

    def test_48_plus_4_switch(self):
        spec = _spec(_ports("interface", 48, "1000base-t", fmt="Gi1/0/{}")
                     + _ports("interface", 4, "10gbase-x-sfpp", fmt="Te1/1/{}")
                     + _ports("console-port", 1, "rj-45", fmt="con{}")
                     + _ports("power-port", 2, "iec-60320-c14", "rear", "PS{}"))
        doc = gen.layout(spec)
        self.assertEqual(doc["finish"], "switch")
        front = _rims(doc)
        self.assertEqual(len(front), 53)
        self.assertNoOverlaps(front)
        self.assertInside(front, doc["box"])
        # Copper pairs up: 1 over 2, 3 over 4, in two rows of 24.
        g1, g2, g3 = (doc["ports"][f"Gi1/0/{i}"]["p"] for i in (1, 2, 3))
        self.assertEqual(g1[0], g2[0])
        self.assertGreater(g1[1], g2[1])
        self.assertGreater(g1[0], g3[0])
        self.assertEqual(len({round(r[1], 6) for n, r in front.items() if n.startswith("Gi")}), 2)
        # Openings by type: RJ45 jacks, SFP+ cages; inlets on the rear.
        self.assertEqual(doc["ports"]["Gi1/0/1"]["s"], [0.014, 0.012])
        self.assertEqual(doc["ports"]["Te1/1/1"]["s"], [0.014, 0.0095])
        self.assertEqual(doc["ports"]["PS1"]["n"], [0.0, 0.0, 1.0])
        self.assertEqual(doc["ports"]["PS1"]["s"], [0.028, 0.02])
        # A light per interface and the system light.
        self.assertIn("SYS", doc["leds"])
        self.assertEqual(sum(k.startswith("port:") for k in doc["leds"]), 52)

    def test_insert_panel_slots(self):
        doc = gen.layout(_spec(bays=[("Slot 1", "1"), ("Slot 2", "2"), ("Slot 3", "3")]))
        # Bays and no port of its own: a modular patch panel, drawn as one.
        self.assertEqual(doc["finish"], "panel")
        self.assertEqual(list(doc["bays"]), ["Slot 1", "Slot 2", "Slot 3"])
        self.assertEqual(list(doc["covers"]), ["Slot 1", "Slot 2", "Slot 3"])
        slots = [doc["bays"][f"Slot {i}"]["slot"] for i in (1, 2, 3)]
        # Three equal slots side by side across the face, left to right.
        self.assertEqual(len({tuple(s) for s in slots}), 1)
        w, h, _d = slots[0]
        self.assertGreater(w, 3 * h)
        xs = [doc["bays"][f"Slot {i}"]["m"][3] for i in (1, 2, 3)]
        self.assertEqual(xs, sorted(xs, reverse=True))
        a = gen.anchors(doc)
        self.assertEqual(set(a["bays"]), {"Slot 1", "Slot 2", "Slot 3"})
        self.assertEqual(set(a["empties"]), {"Slot 1", "Slot 2", "Slot 3"})

    def test_lc_insert_fills_its_slot(self):
        host = gen.layout(_spec(bays=[("Slot 1", "1"), ("Slot 2", "2"), ("Slot 3", "3")]))
        slot = host["bays"]["Slot 2"]["slot"]
        mod = gen.layout(_module(_ports("front-port", 6, "lc", fmt="{{module}}/{}")
                                 + _ports("rear-port", 1, "mpo", "rear", "{{module}}/R")), slot)
        self.assertEqual(mod["finish"], "module")
        self.assertEqual(mod["size"][:2], [round(slot[0] / 1000, 6), round(slot[1] / 1000, 6)])
        front = _rims(mod)
        self.assertEqual(len(front), 6)
        self.assertNoOverlaps(front)
        self.assertInside(front, mod["box"])
        # The origin is the mount point: the face's bottom edge, centred.
        self.assertAlmostEqual(mod["box"][0][1], 0.0)
        self.assertAlmostEqual(mod["box"][0][0], -mod["box"][1][0], places=6)
        self.assertIn("{module}/1", mod["ports"])
        self.assertEqual(mod["ports"]["{module}/R"]["n"], [0.0, 0.0, 1.0])

    def test_modular_switch_with_sfp_module(self):
        host = gen.layout(_spec(_ports("interface", 1, "1000base-t", fmt="mgmt{}"),
                                bays=[(f"NM{i}", str(i)) for i in range(1, 5)], u=2))
        # A management port makes the chassis a switch, not a panel.
        self.assertEqual(host["finish"], "switch")
        slots = {b: v["slot"] for b, v in host["bays"].items()}
        self.assertEqual(len(slots), 4)
        # Four slots in two rows of two in 2U, none overlapping.
        rects = {}
        for b, v in host["bays"].items():
            w, h = slots[b][0] / 1000, slots[b][1] / 1000
            x, y = v["m"][3], v["m"][7]
            rects[b] = (x - w / 2, y, x + w / 2, y + h)
        self.assertNoOverlaps(rects)
        self.assertEqual(len({round(r[1], 4) for r in rects.values()}), 2)
        mod = gen.layout(_module(_ports("interface", 8, "10gbase-x-sfpp",
                                        fmt="Te1/{{module}}/{}")), slots["NM2"])
        front = _rims(mod)
        self.assertEqual(len(front), 8)
        self.assertNoOverlaps(front)
        self.assertInside(front, mod["box"])
        self.assertEqual(mod["ports"]["Te1/{module}/1"]["s"], [0.014, 0.0095])

    def test_desktop_unit_with_its_size(self):
        doc = gen.layout(_spec(_ports("interface", 8, "1000base-t"), u=0, width_mm=250,
                               height_mm=30, depth_mm=150))
        self.assertEqual(doc["size"], [0.25, 0.03, 0.15])
        # No ears: the box is the body plus what stands out of its faces.
        self.assertAlmostEqual(doc["box"][0][0], -0.125)
        self.assertAlmostEqual(doc["box"][1][0], 0.125)
        front = _rims(doc)
        self.assertEqual(len(front), 8)
        self.assertNoOverlaps(front)
        self.assertInside(front, doc["box"])

    def test_half_width_and_tall_strips(self):
        half = gen.layout(_spec(_ports("interface", 8, "1000base-t"), rack_width="half"))
        self.assertEqual(half["size"][0], 0.217)
        strip = gen.layout(_spec(_ports("power-outlet", 24, "iec-60320-c13"), u=0,
                                 width_mm=55, height_mm=1600, depth_mm=60))
        rects = _rims(strip)
        self.assertEqual(len(rects), 24)
        self.assertNoOverlaps(rects)
        self.assertInside(rects, strip["box"])
        # Laid out down the strip, the openings turned with it.
        self.assertEqual(strip["ports"]["1"]["u"], [0.0, 1.0, 0.0])
        self.assertGreater(strip["ports"]["1"]["p"][1], strip["ports"]["2"]["p"][1])

    def test_many_ports_shrink_to_fit(self):
        doc = gen.layout(_spec(_ports("front-port", 96, "8p8c")))
        front = _rims(doc)
        self.assertEqual(len(front), 96)
        self.assertNoOverlaps(front)
        self.assertInside(front, doc["box"])
        self.assertLess(doc["ports"]["1"]["s"][0], 0.014)

    def test_stacking_copper_and_punch_down_openings(self):
        """#562: the reporter's type - no stacking port, StackPower or
        copper jack drawn as an LC adapter; a punch-down rear port is one
        strip as wide as its positions."""
        spec = _spec(
            _ports("interface", 1, "1000base-t", fmt="Gi1/0/{}")
            + _ports("interface", 1, "cisco-stackwise-480", fmt="StackPort{}")
            + _ports("power-port", 1, "cisco-stackpower", "rear", "StackPower{}")
            + _ports("front-port", 1, "8p6c", fmt="F{}")
            + [{"kind": "front-port", "name": "F2", "type": "gg45", "face": "front",
                "mgmt": False},
               {"kind": "front-port", "name": "F3", "type": "mrj21", "face": "front",
                "mgmt": False},
               {"kind": "rear-port", "name": "R1", "type": "110-punch", "face": "rear",
                "mgmt": False, "positions": 24},
               {"kind": "rear-port", "name": "R2", "type": "110-punch", "face": "rear",
                "mgmt": False, "positions": 4}])
        doc = gen.layout(spec)
        boxes = {name: p["box"] for name, p in doc["ports"].items()}
        self.assertEqual(boxes, {"Gi1/0/1": "rj45", "StackPort1": "stack",
                                 "StackPower1": "stack", "F1": "rj45", "F2": "rj45",
                                 "F3": "mrj21", "R1": "punch", "R2": "punch"})
        self.assertEqual(doc["ports"]["F1"]["s"], [0.014, 0.012])
        # Strips: 13 mm a position, the longer one in its own block.
        self.assertEqual(doc["ports"]["R1"]["s"], [0.312, 0.008])
        self.assertEqual(doc["ports"]["R2"]["s"], [0.052, 0.008])
        rear = _rims(doc, "rear")
        self.assertNoOverlaps(rear)
        self.assertInside(rear, doc["box"])
        # A slot drawn per position.
        r1 = doc["ports"]["R1"]
        mouths = [b for b in doc["boxes"] if b[0] == "mouth" and b[3] > 0.0
                  and abs((b[2] + b[5]) / 2 - r1["p"][1]) < 1e-6
                  and r1["p"][0] - 0.156 < b[1] < r1["p"][0] + 0.156]
        self.assertEqual(len(mouths), 24)

    def test_one_port(self):
        doc = gen.layout(_spec(_ports("interface", 1, "1000base-t")))
        self.assertEqual(len(doc["ports"]), 1)

    def test_anchors_are_a_scan(self):
        doc = gen.layout(_spec(_ports("interface", 2, "1000base-t"), bays=[("PS1", "1")]))
        a = gen.anchors(doc)
        self.assertEqual(a["box"], doc["box"])
        self.assertEqual(set(a["ports"]), {"1", "2"})
        port = a["ports"]["1"]
        self.assertEqual(set(port), {"node", "p", "n", "s", "u"})
        self.assertEqual(len(a["bays"]["PS1"]["m"]), 16)
        self.assertTrue(all(v["led_material"] for v in a["leds"].values()))

    def test_box_holds_every_part(self):
        doc = gen.layout(_spec(_ports("interface", 4, "1000base-t")
                               + _ports("power-port", 1, "iec-60320-c14", "rear"),
                               bays=[("NM", "1")]))
        (x0, y0, z0), (x1, y1, z1) = doc["box"]
        parts = list(doc["boxes"]) + [c for cs in doc["covers"].values() for c in cs]
        for _m, a, b, c, d, e, f in parts:
            self.assertTrue(x0 <= a and d <= x1 and y0 <= b and e <= y1 and z0 <= c and f <= z1)


class RearBehindFrontTests(SimpleTestCase):
    """A rear port sits right behind the front ports that map to it."""

    def x(self, doc, name):
        return (doc["ports"][name].get("c") or doc["ports"][name]["p"])[0]

    def y(self, doc, name):
        return (doc["ports"][name].get("c") or doc["ports"][name]["p"])[1]

    def assertBehind(self, doc, pairs):
        for front, rear in pairs:
            self.assertAlmostEqual(self.x(doc, rear), self.x(doc, front), places=6, msg=rear)
            self.assertAlmostEqual(self.y(doc, rear), self.y(doc, front), places=6, msg=rear)

    def assertNoOverlaps(self, doc, face):
        for (na, a), (nb, b) in itertools.combinations(_rims(doc, face).items(), 2):
            self.assertFalse(_overlap(a, b), f"{na} overlaps {nb}")

    def test_24_port_panel(self):
        doc = gen.layout(_spec(_onto(_ports("front-port", 24, "8p8c"), lambda i: (f"R{i + 1}", 1))
                               + _ports("rear-port", 24, "8p8c", "rear", "R{}")))
        self.assertBehind(doc, [(str(i), f"R{i}") for i in range(1, 25)])
        # Seen from behind, port 1 is on the right.
        self.assertGreater(self.x(doc, "R1"), self.x(doc, "R24"))
        self.assertEqual(sorted(lab[1] for lab in doc["labels"] if lab[0] == "rear"),
                         sorted(str(i) for i in range(1, 25)))

    def test_mixed_copper_and_fibre_panel(self):
        spec = _spec(_onto(_ports("front-port", 12, "8p8c", fmt="C{}"),
                           lambda i: (f"RC{i + 1}", 1))
                     + _onto(_ports("front-port", 12, "lc-duplex", fmt="F{}"),
                             lambda i: (f"RF{i + 1}", 1))
                     + _ports("rear-port", 12, "8p8c", "rear", "RC{}")
                     + _ports("rear-port", 12, "lc-duplex", "rear", "RF{}"))
        pairs = ([(f"C{i}", f"RC{i}") for i in range(1, 13)]
                 + [(f"F{i}", f"RF{i}") for i in range(1, 13)])
        for parts in (None, PARTS):
            doc = gen.layout(spec, None, parts)
            self.assertBehind(doc, pairs)
            self.assertGreater(self.x(doc, "RC1"), 0)
            self.assertLess(self.x(doc, "RF12"), 0)
            self.assertNoOverlaps(doc, "rear")

    def test_a_trunk_is_centred_behind_its_fronts(self):
        spec = _spec(_onto(_ports("front-port", 24, "lc-duplex"),
                           lambda i: (f"T{i // 12 + 1}", i % 12 + 1))
                     + _ports("rear-port", 2, "mpo-12", "rear", "T{}"))
        for parts in (None, PARTS):
            doc = gen.layout(spec, None, parts)
            for t, (a, z) in (("T1", ("1", "12")), ("T2", ("13", "24"))):
                fa, fz = doc["ports"][a], doc["ports"][z]
                lo = min(self.x(doc, a) - fa["s"][0] / 2, self.x(doc, z) - fz["s"][0] / 2)
                hi = max(self.x(doc, a) + fa["s"][0] / 2, self.x(doc, z) + fz["s"][0] / 2)
                self.assertAlmostEqual(self.x(doc, t), (lo + hi) / 2, places=6)
            self.assertNoOverlaps(doc, "rear")

    def test_a_crowded_rear_finds_room_or_falls_back(self):
        # Fronts at tight LC pitch onto wider rear jacks: no rear opening
        # overlaps another.
        doc = gen.layout(_spec(_onto(_ports("front-port", 30, "lc-duplex"),
                                     lambda i: (f"R{i + 1}", 1))
                               + _ports("rear-port", 30, "8p8c", "rear", "R{}")))
        self.assertEqual(len(_rims(doc, "rear")), 30)
        self.assertNoOverlaps(doc, "rear")

    def test_unmapped_rear_ports_share_the_face(self):
        doc = gen.layout(_spec(_onto(_ports("front-port", 6, "8p8c"), lambda i: (f"R{i + 1}", 1))
                               + _ports("rear-port", 6, "8p8c", "rear", "R{}")
                               + _ports("power-port", 1, "iec-60320-c14", "rear", "PS1")))
        self.assertBehind(doc, [(str(i), f"R{i}") for i in range(1, 7)])
        self.assertIn("PS1", doc["ports"])
        self.assertNoOverlaps(doc, "rear")

    def test_a_module_insert(self):
        doc = gen.layout(_module(_onto(_ports("front-port", 6, "lc", fmt="{{module}}/{}"),
                                       lambda i: ("{module}/R", i + 1))
                                 + _ports("rear-port", 1, "mpo", "rear", "{{module}}/R")))
        mid = (self.x(doc, "{module}/1") + self.x(doc, "{module}/6")) / 2
        self.assertAlmostEqual(self.x(doc, "{module}/R"), mid, places=6)

    def test_gear_without_a_mapping_is_unchanged(self):
        switch = _spec(_ports("interface", 24, "1000base-t", fmt="Gi1/0/{}")
                       + _ports("power-port", 2, "iec-60320-c14", "rear", "PS{}"))
        panel = _spec(_ports("front-port", 24, "8p8c")
                      + _ports("rear-port", 24, "8p8c", "rear", "R{}"))
        for spec in (switch, panel):
            for parts in (None, PARTS):
                with mock.patch.object(gen, "_lay_behind", return_value=False):
                    before = gen.layout(spec, None, parts)
                self.assertEqual(gen.layout(spec, None, parts), before)


class PanelSpreadTests(SimpleTestCase):
    """A patch panel with room spreads its ports over its face."""

    def span(self, doc, face="front"):
        rims = _rims(doc, face).values()
        return (max(r[2] for r in rims) - min(r[0] for r in rims)) * 1000

    def rows(self, doc, face="front"):
        return sorted({round(p["p"][1] * 1000, 2) for p in doc["ports"].values()
                       if (p["n"][2] < 0) == (face == "front")})

    def panel(self, n, **kw):
        return _spec(_onto(_ports("front-port", n, "8p8c"), lambda i: (f"R{i + 1}", 1))
                     + _ports("rear-port", n, "8p8c", "rear", "R{}"), **kw)

    def test_24_ports_fill_the_face(self):
        for parts in (None, PARTS):
            doc = gen.layout(self.panel(24), None, parts)
            self.assertGreaterEqual(self.span(doc), 380)
            self.assertLessEqual(self.span(doc), 0.9 * 440 + 1e-6)
            self.assertAlmostEqual(self.span(doc, "rear"), self.span(doc), places=6)
            with mock.patch.object(gen, "PANEL_FILL", 0.0):
                tight = gen.layout(self.panel(24), None, parts)
            self.assertEqual(doc["ports"]["1"]["s"], tight["ports"]["1"]["s"])
            self.assertLess(self.span(tight), self.span(doc))

    def test_a_2u_panel_has_a_row_per_unit(self):
        doc = gen.layout(self.panel(48, u=2))
        rows = self.rows(doc)
        self.assertEqual(len(rows), 2)
        self.assertAlmostEqual(rows[1] - rows[0], 44.45, delta=0.02)
        self.assertEqual(self.rows(doc, "rear"), rows)
        # 1U keeps its two rows close.
        one = self.rows(gen.layout(self.panel(48)))
        self.assertLess(one[1] - one[0], 20)

    def test_switches_and_modules_stay_tight(self):
        switch = _spec(_ports("interface", 24, "1000base-t", fmt="Gi1/0/{}"))
        insert = _module(_ports("front-port", 6, "lc", fmt="{{module}}/{}"))
        for spec in (switch, insert):
            with mock.patch.object(gen, "PANEL_FILL", 0.0):
                tight = gen.layout(spec, None, PARTS)
            self.assertEqual(gen.layout(spec, None, PARTS), tight)


class SharedCasesTests(SimpleTestCase):
    def test_the_browser_cases_are_current(self):
        import json

        from .model_generated_cases import CASES_PATH, cases

        stored = json.loads(CASES_PATH.read_text())
        self.assertEqual(stored, json.loads(json.dumps(cases())),
                         "Rewrite them: api.model_generated_cases.write()")


class GeneratedTypeTests(_Base):
    """Types without a model, served and drawn."""

    def setUp(self):
        super().setUp()
        self.panel = DeviceType.objects.create(tenant=self.tenant, name="Panel 24",
                                               model_3d_generate=True,
                                               u_height=1, manufacturer=self.mfr)
        for i in range(1, 25):
            rp = RearPortTemplate.objects.create(device_type=self.panel, name=f"R{i}",
                                                 type="8p8c")
            FrontPortTemplate.objects.create(device_type=self.panel, name=str(i), type="8p8c",
                                             rear_port_template=rp)

    def test_the_spec_carries_the_mapping(self):
        ports = {p["name"]: p for p in gen.spec_of(self.panel)["ports"]}
        self.assertEqual((ports["7"]["rear"], ports["7"]["rear_position"]), ("R7", 1))
        self.assertNotIn("rear", ports["R7"])
        doc = gen.layout(gen.spec_of(self.panel))
        self.assertEqual(doc["ports"]["R7"]["p"][0], doc["ports"]["7"]["p"][0])

    def test_type_serves_its_layout(self):
        res = self.client.get(f"/api/device-types/{self.panel.id}/model-generated/")
        self.assertEqual(res.status_code, 200, res.content)
        doc = res.json()
        self.assertTrue(doc["generated"])
        self.assertEqual(len(doc["ports"]), 48)
        detail = self.client.get(f"/api/device-types/{self.panel.id}/").json()
        self.assertTrue(detail["model_3d_generated"]["url"].startswith(
            f"/api/device-types/{self.panel.id}/model-generated/?v="))
        self.assertEqual(len(detail["model_3d_generated"]["model_ports"]["ports"]), 48)
        ports = self.client.get(f"/api/device-types/{self.panel.id}/model-ports/").json()
        self.assertEqual(ports["source"], "anchors")
        self.assertEqual(len(ports["effective"]["ports"]), 48)

    def test_a_type_with_a_model_or_photo_is_untouched(self):
        self._upload(f"/api/device-types/{self.dt.id}/model/", chassis())
        res = self.client.get(f"/api/device-types/{self.dt.id}/model-generated/")
        self.assertEqual(res.status_code, 404)
        self.assertIsNone(self.client.get(
            f"/api/device-types/{self.dt.id}/").json()["model_3d_generated"])
        self.panel.front_image = "devicetype-images/front.png"
        self.panel.save()
        self.assertFalse(gen.generates(self.panel))
        # Faces rendered from the generated model leave it generated.
        self.panel.images_generated = {"front": "abc"}
        self.assertTrue(gen.generates(self.panel))

    def test_other_tenants_type_is_not_served(self):
        theirs = DeviceType.objects.create(tenant=self.other, name="Theirs", u_height=1,
                                           model_3d_generate=True)
        bob = User.objects.create_user("bob", "b@x", "x")
        UserProfile.objects.create(user=bob, role="admin").tenants.add(self.tenant)
        self._login(bob)
        res = self.client.get(f"/api/device-types/{theirs.id}/model-generated/")
        self.assertIn(res.status_code, (403, 404))

    def test_device_draws_it_and_its_ports_are_markers(self):
        dev = Device.objects.create(tenant=self.tenant, name="pp1", device_type=self.panel,
                                    site=self.site)
        materialize_device_components(dev)
        eff = self.client.get(f"/api/devices/{dev.id}/").json()["model_3d_effective"]
        self.assertTrue(eff["generated"])
        self.assertEqual((eff["fit"], eff["up"], eff["front"]), ("native", "y", "-z"))
        # The detail read points at the device's own copy, as for any model.
        self.assertTrue(eff["url"].startswith(f"/api/devices/{dev.id}/model-generated/?v="))
        # A list never pays for the layout.
        rows = self.client.get("/api/devices/").json()["results"]
        row = next(r for r in rows if r["id"] == str(dev.id))
        self.assertIsNone(row["model_3d_effective"])
        fp = self.client.get(f"/api/devices/{dev.id}/face-ports/").json()
        names = {p["name"] for p in fp["model"]}
        self.assertEqual(names, {str(i) for i in range(1, 25)} | {f"R{i}" for i in range(1, 25)})
        # Each marker is the component it names.
        self.assertTrue(all(p["id"] for p in fp["model"]))
        port = next(p for p in fp["model"] if p["name"] == "1")
        self.assertEqual(port["n"], [0.0, 0.0, -1.0])
        self.assertIn("s", port)
        own = self.client.get(f"/api/devices/{dev.id}/model-generated/")
        self.assertEqual(own.status_code, 200)

    def test_template_changes_reach_the_layout(self):
        first = gen.generated(self.panel)["version"]
        InterfaceTemplate.objects.create(device_type=self.panel, name="mgmt",
                                         type="1000base-t")
        self.assertNotEqual(gen.generated(self.panel)["version"], first)

    def test_studio_renders_the_generated_model(self):
        st = self.client.get(f"/api/device-types/{self.panel.id}/studio/").json()
        self.assertTrue(st["model"]["generated"])
        self.assertTrue(st["token"])
        self.assertFalse(st["pending"])


class GenerateTickTests(_Base):
    """A generated model is opt-in: only a type with Generate 3D model
    ticked gets one; a 0U type also needs a recorded size."""

    def test_the_tick_decides(self):
        plain = DeviceType.objects.create(tenant=self.tenant, name="SW", u_height=1)
        ticked = DeviceType.objects.create(tenant=self.tenant, name="SW2", u_height=1,
                                           model_3d_generate=True)
        desk = DeviceType.objects.create(tenant=self.tenant, name="Desk router", u_height=0,
                                         width_mm=250, height_mm=40, depth_mm=180,
                                         model_3d_generate=True)
        phone = DeviceType.objects.create(tenant=self.tenant, name="Phone", u_height=0,
                                          model_3d_generate=True)
        self.assertFalse(gen.generates(plain))
        self.assertTrue(gen.generates(ticked))
        self.assertTrue(gen.generates(desk))
        self.assertFalse(gen.generates(phone))


class GeneratedModuleTests(_Base):
    """A 3-slot insert panel with an LC insert in slot 2."""

    def setUp(self):
        super().setUp()
        self.host = DeviceType.objects.create(tenant=self.tenant, name="Insert panel",
                                              model_3d_generate=True,
                                              u_height=1, manufacturer=self.mfr)
        for i in (1, 2, 3):
            ModuleBayTemplate.objects.create(device_type=self.host, name=f"Slot {i}",
                                             position=str(i))
        self.insert = ModuleType.objects.create(tenant=self.tenant, name="LC6",
                                                manufacturer=self.mfr)
        rp = ModuleRearPortTemplate.objects.create(module_type=self.insert, name="{module}/R",
                                                   type="mpo", positions=6)
        for i in range(1, 7):
            ModuleFrontPortTemplate.objects.create(module_type=self.insert,
                                                   name=f"{{module}}/{i}", type="lc",
                                                   rear_port_template=rp, rear_port_position=i)
        self.dev = Device.objects.create(tenant=self.tenant, name="ip1", device_type=self.host,
                                         site=self.site)
        for i in (1, 2, 3):
            ModuleBay.objects.get_or_create(device=self.dev, name=f"Slot {i}",
                                            defaults={"position": str(i)})
        bay = ModuleBay.objects.get(device=self.dev, name="Slot 2")
        Module.objects.create(device=self.dev, module_bay=bay, module_type=self.insert)

    def test_the_insert_is_generated_for_its_slot(self):
        eff = self.client.get(f"/api/devices/{self.dev.id}/").json()["model_3d_effective"]
        bays = {b["name"]: b for b in eff["bays"]}
        self.assertEqual(list(bays), ["Slot 1", "Slot 2", "Slot 3"])
        part = bays["Slot 2"]["part"]
        self.assertIsNone(bays["Slot 1"]["part"])
        self.assertTrue(part["url"].startswith(
            f"/api/module-types/{self.insert.id}/model-generated/?slot="))
        doc = self.client.get(part["url"]).json()
        slot = gen.generated(self.host)["doc"]["bays"]["Slot 2"]["slot"]
        self.assertEqual(doc["size"][:2], [round(slot[0] / 1000, 6), round(slot[1] / 1000, 6)])

    def test_its_ports_land_in_slot_2(self):
        from .model_ports import effective_model_ports

        doc = effective_model_ports(Device.objects.get(pk=self.dev.pk))
        names = {p["name"]: p for p in doc["ports"]}
        self.assertIn("2/1", names)
        self.assertIn("2/R", names)
        # Slot 2 is the middle third of the face.
        x = names["2/1"]["p"][0]
        self.assertTrue(1 / 3 - 0.05 < x < 2 / 3 + 0.05, x)
        self.assertEqual(names["2/R"]["n"], [0.0, 0.0, 1.0])

    def test_the_module_spec_carries_the_mapping(self):
        ports = {p["name"]: p for p in gen.spec_of(self.insert)["ports"]}
        self.assertEqual((ports["{module}/4"]["rear"], ports["{module}/4"]["rear_position"]),
                         ("{module}/R", 4))

    def test_module_type_serves_its_own_layout(self):
        res = self.client.get(f"/api/module-types/{self.insert.id}/model-generated/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()["ports"]), 7)
        detail = self.client.get(f"/api/module-types/{self.insert.id}/").json()
        self.assertTrue(detail["model_3d_generated"]["url"].startswith(
            f"/api/module-types/{self.insert.id}/model-generated/"))

    def test_a_reader_without_the_module_type_gets_it_through_the_device(self):
        mod = Module.objects.get(device=self.dev)
        slot = gen.slot_param(gen.generated(self.host)["doc"]["bays"]["Slot 2"]["slot"])
        res = self.client.get(f"/api/devices/{self.dev.id}/model-generated/",
                              {"module": str(mod.id), "slot": slot})
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.json()["ports"]), 7)
        bad = self.client.get(f"/api/devices/{self.dev.id}/model-generated/",
                              {"module": "00000000-0000-0000-0000-000000000000"})
        self.assertEqual(bad.status_code, 404)

    def test_switch_lights_bind_to_their_ports(self):
        sw = DeviceType.objects.create(tenant=self.tenant, name="SW8", u_height=1,
                                       model_3d_generate=True)
        for i in range(1, 9):
            InterfaceTemplate.objects.create(device_type=sw, name=f"Gi1/0/{i}",
                                             type="1000base-t")
        PowerPortTemplate.objects.create(device_type=sw, name="PS1", type="iec-60320-c14")
        dev = Device.objects.create(tenant=self.tenant, name="sw8", device_type=sw,
                                    site=self.site)
        owner = gen.generated_owner(dev)
        self.assertEqual(owner.model_leds["port:*"]["source"], "interface.oper_status")
        self.assertIn("port:Gi1/0/1", owner.model_anchors["leds"])
        self.assertIn("PS1", owner.model_anchors["ports"])


class RackFitTests(SimpleTestCase):
    """#560: rack gear never draws taller than its units or wider than the
    rack face, whatever size its type records."""

    def test_a_height_over_its_units_is_drawn_at_its_units(self):
        one_u = round((44.45 - 0.8) / 1000, 6)
        doc = gen.layout(_spec(_ports("interface", 8, "1000base-t"), height_mm=445))
        self.assertEqual(doc["size"][1], one_u)
        self.assertLessEqual(doc["box"][1][1], 0.04445)
        two_u = gen.layout(_spec(u=2, height_mm=4445))
        self.assertEqual(two_u["size"][1], round((2 * 44.45 - 0.8) / 1000, 6))
        # A smaller body keeps its own height.
        low = gen.layout(_spec(height_mm=28.9))
        self.assertEqual(low["size"][1], 0.0289)
        # 0U gear is drawn at its size.
        strip = gen.layout(_spec(u=0, width_mm=55, height_mm=1600, depth_mm=60))
        self.assertEqual(strip["size"][1], 1.6)
        # So is DIN-rail gear left at the default 1 U: not racked by units.
        din = gen.layout(_spec(din=True, width_mm=60, height_mm=147, depth_mm=100))
        self.assertEqual(din["size"][1], 0.147)

    def test_a_width_over_the_rack_face_is_clamped(self):
        wide = gen.layout(_spec(width_mm=600))
        # Read as across the ears: the frame is the rack face at most.
        self.assertEqual(wide["size"][0], 0.44)
        self.assertAlmostEqual(wide["box"][1][0] - wide["box"][0][0], 0.4826, places=6)
        between = gen.layout(_spec(width_mm=465))
        self.assertEqual(between["size"][0], 0.45)
        half = gen.layout(_spec(width_mm=400, rack_width="half"))
        self.assertEqual(half["size"][0], 0.225)
        # A desktop unit is as wide as it is recorded.
        desk = gen.layout(_spec(u=0, width_mm=500, height_mm=40, depth_mm=300))
        self.assertEqual(desk["size"][0], 0.5)


class BodyHeightRuleTests(_Base):
    """#560: a rack-mounted type's height fits its units."""

    def post(self, **fields):
        return self.client.post("/api/device-types/", {
            "name": f"T {len(fields)} {fields}", "manufacturer_id": str(self.mfr.id),
            **fields}, format="json")

    def test_a_height_over_its_units_is_refused(self):
        r = self.post(u_height=1, height_mm=445)
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn("1 U", str(r.json()["height_mm"]))
        r = self.client.patch(f"/api/device-types/{self.dt.id}/", {"height_mm": 4445},
                              format="json")
        self.assertEqual(r.status_code, 400, r.content)
        # Fewer units under a recorded height.
        two = DeviceType.objects.create(tenant=self.tenant, name="2U", u_height=2,
                                        height_mm=88)
        r = self.client.patch(f"/api/device-types/{two.id}/", {"u_height": 1},
                              format="json")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn("height_mm", r.json())

    def test_heights_that_fit_are_taken(self):
        for fields in ({"u_height": 1, "height_mm": 44.5}, {"u_height": 1, "height_mm": 28.9},
                       {"u_height": 3, "height_mm": 133.5},
                       {"u_height": 0, "height_mm": 1800, "width_mm": 55}):
            r = self.post(**fields)
            self.assertEqual(r.status_code, 201, (fields, r.content))

    def test_din_rail_gear_is_not_judged_by_its_units(self):
        r = self.post(u_height=1, height_mm=147, width_mm=60, din_profiles=["ts35"])
        self.assertEqual(r.status_code, 201, r.content)
        # Taking it off the rails makes it rack gear again.
        r = self.client.patch(f"/api/device-types/{r.json()['id']}/",
                              {"din_profiles": []}, format="json")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn("height_mm", r.json())
        din = DeviceType.objects.create(tenant=self.tenant, name="Relay", u_height=1,
                                        din_profiles=["ts35"])
        from .model_pack import apply_body_size

        apply_body_size(din, {"height_mm": 147})
        din.refresh_from_db()
        self.assertEqual(float(din.height_mm), 147.0)

    def test_a_stored_height_does_not_block_other_edits(self):
        DeviceType.objects.filter(pk=self.dt.pk).update(height_mm=445)
        r = self.client.patch(f"/api/device-types/{self.dt.id}/",
                              {"description": "x", "height_mm": 445}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def test_a_pack_skips_a_height_over_its_units(self):
        from .model_pack import apply_body_size

        notes = apply_body_size(self.dt, {"height_mm": 445, "depth_mm": 300})
        self.dt.refresh_from_db()
        self.assertIsNone(self.dt.height_mm)
        self.assertEqual(float(self.dt.depth_mm), 300.0)
        self.assertTrue(any(n.startswith("height_mm: 445") for n in notes), notes)


class SharedRevisionTests(_Base):
    """#561: every worker serves a type's new layout as soon as a change
    commits, and a versioned URL never answers with another version for
    the browser to keep."""

    def setUp(self):
        super().setUp()
        self.sw = DeviceType.objects.create(tenant=self.tenant, name="SW", u_height=1,
                                            manufacturer=self.mfr, model_3d_generate=True)
        for i in range(1, 5):
            InterfaceTemplate.objects.create(device_type=self.sw, name=f"Gi1/0/{i}",
                                             type="1000base-t")

    def test_another_worker_sees_a_change_at_once(self):
        from unittest import mock

        old = gen.generated(self.sw)
        # A second worker that laid the type out before the change.
        other_worker = dict(gen._MEMO)
        with self.captureOnCommitCallbacks(execute=True):
            InterfaceTemplate.objects.create(device_type=self.sw, name="Gi1/0/5",
                                             type="1000base-t")
        with mock.patch.object(gen, "_MEMO", other_worker):
            new = gen.generated(self.sw)
        self.assertNotEqual(new["version"], old["version"])
        self.assertEqual(len(new["doc"]["ports"]), 5)

    def test_a_versioned_url_returns_its_version(self):
        url = self.client.get(f"/api/device-types/{self.sw.id}/").json()[
            "model_3d_generated"]["url"]
        res = self.client.get(url)
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res["Cache-Control"], "private, max-age=86400, immutable")
        old = url.rsplit("v=", 1)[1]
        self.assertEqual(gen.version(res.json()), old)
        # A write that sends no signal: this worker's memo still holds the
        # old layout under the current revision.
        InterfaceTemplate.objects.filter(device_type=self.sw).update(type="10gbase-x-sfpp")
        new = gen.version(gen.layout(gen.spec_of(self.sw)))
        self.assertNotEqual(new, old)
        base = f"/api/device-types/{self.sw.id}/model-generated/"
        res = self.client.get(f"{base}?v={new}")
        self.assertEqual(gen.version(res.json()), new)
        self.assertEqual(res["Cache-Control"], "private, max-age=86400, immutable")
        # The old version is gone: the current layout, never kept.
        res = self.client.get(f"{base}?v={old}")
        self.assertEqual(gen.version(res.json()), new)
        self.assertEqual(res["Cache-Control"], "no-store")
        self.assertEqual(self.client.get(f"{base}?v=bogus")["Cache-Control"], "no-store")
        self.assertEqual(self.client.get(base)["Cache-Control"], "private, no-cache")
        dev = Device.objects.create(tenant=self.tenant, name="sw1", device_type=self.sw,
                                    site=self.site)
        res = self.client.get(f"/api/devices/{dev.id}/model-generated/?v={new}")
        self.assertEqual(res["Cache-Control"], "private, max-age=86400, immutable")
        res = self.client.get(f"/api/devices/{dev.id}/model-generated/?v={old}")
        self.assertEqual(res["Cache-Control"], "no-store")

    def test_without_the_shared_cache_nothing_is_memoised(self):
        from unittest import mock

        with mock.patch.object(gen, "revision", return_value=None):
            first = gen.generated(self.sw)
            InterfaceTemplate.objects.filter(device_type=self.sw).update(type="10gbase-x-sfpp")
            self.assertNotEqual(gen.generated(self.sw)["version"], first["version"])


class SceneRevisionReadTests(_Base):
    """#571: a room's scene reads each revision once, however many racked
    devices draw generated models, and a shared-cache outage costs one
    failed read per request."""

    def setUp(self):
        super().setUp()
        self.sw = DeviceType.objects.create(tenant=self.tenant, name="SW", u_height=1,
                                            manufacturer=self.mfr, model_3d_generate=True)
        for i in range(1, 5):
            InterfaceTemplate.objects.create(device_type=self.sw, name=f"Gi1/0/{i}",
                                             type="1000base-t")
        self.panel = DeviceType.objects.create(tenant=self.tenant, name="PP", u_height=1,
                                               manufacturer=self.mfr, model_3d_generate=True)
        rp = RearPortTemplate.objects.create(device_type=self.panel, name="R1", type="8p8c")
        FrontPortTemplate.objects.create(device_type=self.panel, name="1", type="8p8c",
                                         rear_port_template=rp)
        self.rack = Rack.objects.create(tenant=self.tenant, site=self.site, name="r1",
                                        u_height=42)
        self.plan = FloorPlan.objects.create(tenant=self.tenant, site=self.site, name="Hall")
        FloorPlanTile.objects.create(floor_plan=self.plan, x=1, y=1, rack=self.rack)
        self.racked = 0

    def _rack_to(self, n):
        while self.racked < n:
            self.racked += 1
            Device.objects.create(tenant=self.tenant, site=self.site, rack=self.rack,
                                  name=f"d{self.racked}", face="front",
                                  position=self.racked,
                                  device_type=(self.sw, self.panel)[self.racked % 2])

    def _reads(self, url, down=False):
        """The scene's revision reads, through the shared cache or with it
        failing."""
        read_gen, read_parts = gen._read_revision, port_parts._read_revision
        calls = []

        def counted(real):
            def read(name):
                calls.append(name)
                return None if down else real(name)
            return read

        with mock.patch.object(gen, "_read_revision", counted(read_gen)), \
                mock.patch.object(port_parts, "_read_revision", counted(read_parts)):
            res = self.client.get(url)
        self.assertEqual(res.status_code, 200, res.content)
        return calls, res.json()

    def test_reads_do_not_grow_with_the_racked_devices(self):
        for url in (f"/api/floor-plans/{self.plan.id}/scene/",
                    f"/api/racks/{self.rack.id}/scene/"):
            with self.subTest(url=url):
                self._rack_to(2)
                two, _ = self._reads(url)
                self._rack_to(10)
                ten, body = self._reads(url)
                # One per type and one for the tenant's parts.
                self.assertEqual(sorted(two), sorted(ten))
                self.assertEqual(len(ten), 3)
                devices = (body["tiles"][0]["rack"] if "tiles" in body else body)["devices"]
                self.assertTrue(all(d["model"]["generated"] for d in devices))

    def test_an_outage_costs_one_failed_read(self):
        self._rack_to(10)
        calls, body = self._reads(f"/api/floor-plans/{self.plan.id}/scene/", down=True)
        self.assertEqual(len(calls), 1)
        devices = body["tiles"][0]["rack"]["devices"]
        self.assertEqual(len(devices), 10)
        self.assertTrue(all(d["model"]["generated"] for d in devices))

    def test_outside_a_scope_every_call_reads(self):
        with mock.patch.object(gen, "_read_revision", wraps=gen._read_revision) as read:
            gen.generated(self.sw)
            gen.generated(self.sw)
        self.assertEqual(read.call_count, 2)
