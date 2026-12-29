"""Lanes of a tray laid out (api/tray_lay.py), with the cases the editor's
twin is tested with. ``WRITE_TRAY_CASES=1`` writes the expected places anew
after a change on purpose; then run the frontend's test too."""
import json
import os
from pathlib import Path

from django.test import SimpleTestCase

from . import tray_lay as lay

CASES = (
    Path(__file__).resolve().parent.parent
    / "frontend/src/components/floorplan/tray-lanes.cases.json"
)


def lane(id, **kw):
    return {"id": id, "name": id, "width_mm": None, "takes": [], "tag": None, "lay": "side",
            "bundle_size": 24, "divider": False, "optional": False, "bundles": [], **kw}


def cable(id, kind="copper", d=6.1, *tags):
    return {"id": id, "kind": kind, "diameter_mm": d, "tags": list(tags)}


def some(n, prefix="c", kind="copper", d=6.1):
    return [cable(f"{prefix}{i}", kind, d) for i in range(n)]


def tray(id, cables, width=300, height=60, lanes=()):
    return {"id": id, "width": width, "height": height, "lanes": list(lanes),
            "cables": [c["id"] if isinstance(c, dict) else c for c in cables]}


def hand(cable, lane, bundle=None, tray=None):
    return {"cable": cable, "tray": tray, "lane": lane, "bundle": bundle}


def cases():
    power, copper, fiber = (some(9, "p", "power", 9.5), some(52), some(18, "f", "fiber", 3))
    three = [
        lane("P", takes=["power"], width_mm=85),
        lane("IT", takes=["copper"], width_mm=150, lay="round"),
        lane("F", takes=["fiber"], width_mm=65, lay="loose"),
    ]
    mixed = [cable("a", "copper", 5), cable("b", "copper", 9), cable("c", "power", 14),
             cable("d", "fiber", 2.2, "t1"), cable("e", "copper", 7.3, "t1")]
    bundles = [lane("L", takes=["others"], lay="round", bundle_size=7, bundles=[
        {"id": "b1", "name": "Uplinks", "fill": False}, {"id": "b2", "name": "", "fill": True}])]
    return [
        ("three lanes", three, [tray("t", power + copper + fiber)], power + copper + fiber, []),
        ("a narrower tray and a branch without a lane", three, [
            tray("t", power + copper + fiber, 150, 50),
            tray("b", copper[:20] + fiber, 100, 60, [
                {"id": "IT", "width_mm": None}, {"id": "F", "width_mm": 30}]),
        ], power + copper + fiber, []),
        ("mixed sizes, tags and an equal share", [
            lane("one", takes=["power"]), lane("two", tag="t1", lay="loose"),
            lane("three", lay="round", bundle_size=2),
        ], [tray("t", mixed, 200, 40)], mixed, []),
        ("bundles by hand, for the run and for one tray", bundles, [
            tray("t", some(25)), tray("u", some(12), 120),
        ], some(25), [
            hand("c3", "L", "b1"), hand("c9", "L", "b1"), hand("c20", "L", "b2"),
            hand("c1", "L", "b1", "u"), hand("c5", None, None, "u"),
        ]),
        ("too full", [lane("only", takes=["others"])], [tray("t", some(90), 100, 30)],
         some(90), []),
        ("nothing", three, [tray("t", [])], [], []),
    ]


def solve(lanes, trays, cables, placed):
    held = lay.arrange(lanes, trays, cables, placed)
    by_id = {c["id"]: c for c in cables}
    return [
        [
            {
                "lane": x["lane"], "x": round(x["x"], 4), "width": round(x["width"], 4),
                "full": round(x["full"], 4), "too_full": x["too_full"],
                "cables": [[c, round(a, 4), round(b, 4)] for c, a, b, _r in x["cables"]],
                "rings": [[r["number"], r["id"], round(r["x"], 4), round(r["y"], 4),
                           round(r["r"], 4)] for r in x["rings"]],
            }
            for x in lay.section(t["width"], t["height"], lay.lanes_on(lanes, t["lanes"]),
                                 held[t["id"]], by_id)
        ]
        for t in trays
    ]


class TrayLayTests(SimpleTestCase):
    def test_the_shared_cases(self):
        made = [
            {"name": name, "lanes": lanes, "trays": trays, "cables": cables,
             "placed": placed, "want": solve(lanes, trays, cables, placed)}
            for name, lanes, trays, cables, placed in cases()
        ]
        if os.environ.get("WRITE_TRAY_CASES"):
            CASES.write_text(json.dumps(made, separators=(",", ":")) + "\n")
        if not CASES.exists():
            self.skipTest("no frontend here")
        self.assertEqual(json.loads(json.dumps(made)), json.loads(CASES.read_text()))

    def test_no_two_cables_share_a_place(self):
        for name, lanes, trays, cables, placed in cases():
            for t in solve(lanes, trays, cables, placed):
                for x in t:
                    r = {c["id"]: c["diameter_mm"] / 2 for c in cables}
                    for i, (a, ax, ay) in enumerate(x["cables"]):
                        self.assertGreaterEqual(ax - r[a], x["x"] - 0.01, name)
                        self.assertGreaterEqual(ay - r[a], -0.01, name)
                        for b, bx, by in x["cables"][:i]:
                            self.assertGreaterEqual(
                                ((ax - bx) ** 2 + (ay - by) ** 2) ** 0.5,
                                r[a] + r[b] - 0.002, f"{name}: {a} in {b}")

    def test_lane_for(self):
        lanes = [lane("p", takes=["power"]), lane("o", takes=["others"]), lane("t", tag="x")]
        pick = lambda c: lay.lane_for(c, lanes)["id"]  # noqa: E731
        self.assertEqual(pick(cable("a", "power")), "p")
        self.assertEqual(pick(cable("a", "power", 5, "x")), "t")
        self.assertEqual(pick(cable("a", "fiber")), "o")
        self.assertEqual(lay.lane_for(cable("a"), lanes[:1])["id"], "p")

    def test_widths(self):
        w = lambda *x: [{"width_mm": v} for v in x]  # noqa: E731
        self.assertEqual(lay.widths(300, w(100, 200), [500, 0]), [100, 200])
        self.assertEqual(lay.widths(150, w(100, 200), [0, 0]), [50, 100])
        self.assertEqual(lay.widths(300, w(None, 100, None), [0] * 3), [100, 100, 100])
        # A share goes under no bundle while there is room.
        self.assertEqual(lay.widths(150, w(100, 200), [60, 0]), [60, 90])
        self.assertEqual(lay.widths(150, w(100, 200), [90, 90]), [90, 60])

    def test_a_bundle_keeps_its_cables_where_others_turn_off(self):
        lanes = [lane("L", takes=["others"], lay="round", bundle_size=5)]
        cables = some(12)
        held = lay.arrange(lanes, [tray("t", cables), tray("u", cables[3:8])], cables, [])
        self.assertEqual([len(b["cables"]) for b in held["t"]["L"]], [5, 5, 2])
        self.assertEqual([(b["number"], b["cables"]) for b in held["u"]["L"]],
                         [(1, ["c3", "c4"]), (2, ["c5", "c6", "c7"])])

    def test_kinds(self):
        self.assertEqual([lay.kind_of(t) for t in ("cat6a", "smf-os2", "power", "", None, "aoc")],
                         ["copper", "fiber", "power", "copper", "copper", "fiber"])

    def test_a_big_loose_lane_is_quick(self):
        import time

        t = time.perf_counter()
        lay.place(150, "loose", [[(f"c{i}", 6.1) for i in range(400)]])
        self.assertLess(time.perf_counter() - t, 2)
