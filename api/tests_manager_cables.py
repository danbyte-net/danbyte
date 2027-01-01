"""The cables in a horizontal cable manager (api.manager_cables): reading
them, choosing openings, ways out and bundles, and who may."""
from __future__ import annotations

from auth_api.models import ObjectPermission

from . import scene_geo
from .models import AccessoryType, Cable, CableWay, Device, RackPathway
from .tests_cable_ways import _WayBase


def opening(side, n, x):
    return {"name": f"pass:{side}:{n}", "kind": "finger", "at": [x, -40.0, 0.0],
            "s": [20.0, 40.0, 1.5], "out": [0.0, 0.0, 1.0 if side == "top" else -1.0]}


MODEL = {"kind": "finger", "inner_w_mm": 80, "inner_d_mm": 50, "passes": [
    *(opening("top", n, x) for n, x in ((1, -150.0), (2, 0.0), (3, 150.0))),
    *(opening("bottom", n, x) for n, x in ((1, -150.0), (2, 150.0))),
    {"name": "pass:end:left", "kind": "hole", "at": [0, 0, 0], "s": [0, 1, 1], "out": [-1, 0, 0]},
]}


class _Manager(_WayBase):
    def setUp(self):
        super().setUp()
        self.model = AccessoryType.objects.create(
            tenant=self.tenant, name="CM", kind="cable-manager", u_height=1, pathway=MODEL)
        self.record_mode()
        self.hm = self.post("/api/rack-pathways/", {
            "rack_id": str(self.rack.pk), "kind": "horizontal", "face": "rear",
            "u_from": 39, "u_to": 39, "accessory_type_id": str(self.model.pk)})
        self.url = f"/api/rack-pathways/{self.hm['id']}/cables/"
        with self.captureOnCommitCallbacks(execute=True):
            self.one = self.cable(self.sw, self.far)
            self.two = self.cable(self.sw, self.far, a_port="eth-r", b_port="eth-r")

    def read(self, code=200):
        r = self.client.get(self.url)
        self.assertEqual(r.status_code, code, r.content)
        return r.json()

    def put(self, body, code=200):
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.put(self.url, body, format="json")
        self.assertEqual(r.status_code, code, r.content)
        return r.json()

    @staticmethod
    def of(doc, cable):
        return next(c for c in doc["cables"] if c["id"] == str(cable.pk))

    def verticals(self, cable):
        w = CableWay.objects.get(cable=cable, rack=self.rack)
        return [h["key"] for h in w.hops if h["kind"] == "vertical"]


class ReadTests(_Manager):
    def test_openings_ways_out_and_cables(self):
        doc = self.read()
        self.assertEqual([(o["name"], o["label"], o["side"]) for o in doc["openings"]], [
            ("top:1", "Top 1", "top"), ("top:2", "Top 2", "top"), ("top:3", "Top 3", "top"),
            ("bottom:1", "Bottom 1", "bottom"), ("bottom:2", "Bottom 2", "bottom")])
        self.assertEqual(doc["openings"][0]["usable_mm2"], 320.0)
        self.assertEqual([(o["way_out"], o["width_mm"], o["height_mm"], o["usable_mm2"])
                          for o in doc["ways_out"]],
                         [("left", 50, 80, 1600.0), ("right", 50, 80, 1600.0)])
        one, two = self.of(doc, self.one), self.of(doc, self.two)
        # eth-l of a rear-facing device is at the rear; its left from there.
        self.assertEqual([(e["end"], e["side"], e["opening"], e["auto_opening"], e["port"])
                          for e in one["ends"]], [("A", "top", None, "top:1", "eth-l")])
        self.assertEqual(two["ends"][0]["auto_opening"], "top:3")
        self.assertLess(one["ends"][0]["x_mm"], two["ends"][0]["x_mm"])
        self.assertFalse(one["ends"][0]["behind"])
        self.assertGreaterEqual(doc["u_height"], 1)
        self.assertEqual({one["way_out"], two["way_out"]}, {"left", "right"})
        self.assertEqual((one["way_out_by_hand"], one["route_by_hand"]), (False, False))
        self.assertEqual((one["from"], one["to"]), ("sw", "far"))
        self.assertEqual(one["group"], two["group"])
        self.assertEqual(doc["bundles"], [])

    def test_one_without_a_model_has_only_ways_out(self):
        RackPathway.objects.filter(pk=self.hm["id"]).update(accessory_type=None)
        doc = self.read()
        self.assertEqual(doc["openings"], [])
        self.assertEqual([o["way_out"] for o in doc["ways_out"]], ["left", "right"])
        self.assertIsNone(self.of(doc, self.one)["ends"][0]["auto_opening"])

    def test_only_a_horizontal_manager(self):
        v = self.post("/api/rack-pathways/", {
            "rack_id": str(self.rack.pk), "key": "path:vertical:left:front"})
        r = self.client.get(f"/api/rack-pathways/{v['id']}/cables/")
        self.assertEqual(r.status_code, 400)


class WriteTests(_Manager):
    def test_an_opening_and_back(self):
        pk = str(self.one.pk)
        doc = self.put({"openings": {pk: {"A": "top:2"}}})
        self.assertEqual(self.of(doc, self.one)["ends"][0]["opening"], "top:2")
        # A part that is not given stays.
        doc = self.put({"bundles": []})
        self.assertEqual(self.of(doc, self.one)["ends"][0]["opening"], "top:2")
        doc = self.put({"openings": {}})
        self.assertIsNone(self.of(doc, self.one)["ends"][0]["opening"])
        self.assertIsNone(RackPathway.objects.get(pk=self.hm["id"]).arrangement)

    def test_what_is_refused(self):
        pk = str(self.one.pk)
        for body, part in (
            ({"openings": {pk: {"A": "top:9"}}}, "openings"),
            ({"openings": {pk: {"A": "bottom:1"}}}, "openings"),
            ({"openings": {pk: {"B": "top:1"}}}, "openings"),
            ({"openings": {pk: {"A": ["top:1"]}}}, "openings"),
            ({"openings": []}, "openings"),
            ({"openings": {str(self.hm["id"]): {"A": "top:1"}}}, "openings"),
            ({"ways_out": {pk: "rear"}}, "ways_out"),
            ({"ways_out": {pk: 3}}, "ways_out"),
            ({"bundles": {}}, "bundles"),
            ({"bundles": [3]}, "bundles"),
            ({"bundles": [{"way_out": "up", "cables": [pk]}]}, "bundles"),
            ({"bundles": [{"way_out": "left", "cables": [pk]},
                          {"way_out": "left", "cables": [pk]}]}, "bundles"),
            ({"bundles": [{"id": "x", "way_out": "left"}]}, "bundles"),
        ):
            with self.subTest(body=body):
                self.assertIn(part, self.put(body, code=400))
        self.assertIsNone(RackPathway.objects.get(pk=self.hm["id"]).arrangement)

    def test_a_way_out_is_the_cables_route(self):
        pk = str(self.one.pk)
        was = self.of(self.read(), self.one)["way_out"]
        other = "left" if was == "right" else "right"
        before = self.verticals(self.two)
        doc = self.put({"ways_out": {pk: other}})
        got = self.of(doc, self.one)
        self.assertEqual((got["way_out"], got["way_out_by_hand"], got["auto_way_out"]),
                         (other, True, was))
        self.assertEqual(self.verticals(self.one), [f"path:vertical:{other}:rear"])
        self.assertEqual(self.verticals(self.two), before)
        # It goes before the manager's own, and lasts when a device moves.
        with self.captureOnCommitCallbacks(execute=True):
            self.client.patch(f"/api/rack-pathways/{self.hm['id']}/", {"way_out": was},
                              format="json")
            d = Device.objects.get(pk=self.sw.pk)
            d.position = 38
            d.save()
        self.assertEqual(self.verticals(self.one), [f"path:vertical:{other}:rear"])
        doc = self.put({"ways_out": {}})
        self.assertEqual(self.of(doc, self.one)["way_out"], was)

    def test_a_route_set_by_hand_stays_until_another_way_out_is_chosen(self):
        pk = str(self.one.pk)
        CableWay.objects.filter(cable=self.one, rack=self.rack).update(source="manual")
        row = self.of(self.read(), self.one)
        self.assertTrue(row["route_by_hand"])
        was = row["way_out"]
        other = "left" if was == "right" else "right"
        # The way out it has already, and back to automatic: nothing changes.
        for body in ({pk: was}, {}):
            self.assertTrue(self.of(self.put({"ways_out": body}), self.one)["route_by_hand"])
        row = self.of(self.put({"ways_out": {pk: other}}), self.one)
        self.assertEqual((row["route_by_hand"], row["way_out"]), (False, other))
        self.assertEqual(self.verticals(self.one), [f"path:vertical:{other}:rear"])

    def test_bundles_follow_the_way_out(self):
        one, two = str(self.one.pk), str(self.two.pk)
        doc = self.put({"ways_out": {one: "left", two: "left"}, "bundles": [
            {"name": "Uplinks", "way_out": "left", "cables": [one, two]},
            {"way_out": "right", "cables": []}]})
        (b,) = doc["bundles"]
        self.assertEqual((b["name"], b["way_out"], b["cables"]), ("Uplinks", "left", [one, two]))
        geo = scene_geo.ways_geo([self.rack], self.admin, self.tenant)
        hop = next(h for w in geo[self.rack.pk] if w["cable_id"] == one
                   for h in w["hops"] if h["kind"] == "horizontal")
        self.assertEqual(hop["bundle"], b["id"])
        doc = self.put({"ways_out": {one: "left", two: "right"}})
        self.assertEqual(doc["bundles"][0]["cables"], [one])

    def test_an_older_read_is_a_conflict(self):
        old = self.read()["version"]
        doc = self.put({"version": old, "openings": {str(self.one.pk): {"A": "top:2"}}})
        self.put({"version": old, "openings": {}}, code=409)
        self.put({"version": doc["version"], "openings": {}})

    def test_it_is_in_the_change_log(self):
        from audit.models import ChangeLogEntry

        self.put({"openings": {str(self.one.pk): {"A": "top:2"}}})
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_id=self.hm["id"], action="update").exists())


class RightsTests(_Manager):
    def only(self, *types, change=()):
        user = self.user_with(types)
        if change:
            p = ObjectPermission.objects.create(
                name="change", object_types=list(change), actions=["change"])
            p.users.add(user)
            p.tenants.add(self.tenant)
        self.login(user)

    def test_needs_routes_to_look_and_change_to_write(self):
        self.only("rackpathway", "rack")
        self.read(code=403)

    def test_view_does_not_write(self):
        self.only("rackpathway", "rack", "cableway", "cable", "device")
        self.read()
        self.put({"openings": {}}, code=403)

    def test_hidden_cables_have_no_name_and_stay(self):
        one = str(self.one.pk)
        self.put({"openings": {one: {"A": "top:2"}}})
        self.only("rackpathway", "rack", "cableway", change=["rackpathway"])
        doc = self.read()
        self.assertEqual({c["id"] for c in doc["cables"]}, {"hidden-1", "hidden-2"})
        self.assertNotIn(one, str(doc))
        self.assertNotIn("eth-", str(doc["cables"]))
        self.put({"openings": {"hidden-1": {"A": "top:3"}, "hidden-2": {"A": "top:3"}}})
        self.assertEqual(RackPathway.objects.get(pk=self.hm["id"]).arrangement["openings"],
                         {one: {"A": "top:2"}})
        self.assertTrue(Cable.objects.filter(pk=one).exists())


class RoundTheSideTests(_Manager):
    """A cable whose two ports are at the manager: inside it, or out by a side
    and back."""

    def setUp(self):
        super().setUp()
        low = self.device("low", self.rack, 38)
        with self.captureOnCommitCallbacks(execute=True):
            self.near = self.cable(self.sw, low, a_port="eth-l2", b_port="eth-l2")

    def kinds(self):
        w = CableWay.objects.get(cable=self.near, rack=self.rack)
        return [h["kind"] for h in w.hops]

    def test_out_by_a_side_and_back_inside(self):
        pk = str(self.near.pk)
        row = self.of(self.read(), self.near)
        self.assertEqual((self.kinds(), row["way_out"]), (["horizontal"], ""))
        self.assertEqual([(e["end"], e["side"], e["through"]) for e in row["ends"]],
                         [("A", "top", True), ("B", "bottom", True)])
        for out in ("left", "right"):
            row = self.of(self.put({"ways_out": {pk: out}}), self.near)
            self.assertEqual((self.kinds(), row["way_out"]), (["horizontal", "vertical"], out))
            # Its other port is still shown, for the way back in.
            self.assertEqual([(e["end"], e["through"]) for e in row["ends"]],
                             [("A", True), ("B", False)])
        row = self.of(self.put({"ways_out": {}}), self.near)
        self.assertEqual((self.kinds(), row["way_out_by_hand"]), (["horizontal"], False))

    def test_told_to_stay_inside(self):
        # Another manager is nearer to the lower port: round the side by itself.
        pk = str(self.near.pk)
        self.post("/api/rack-pathways/", {
            "rack_id": str(self.rack.pk), "kind": "horizontal", "face": "rear",
            "u_from": 38, "u_to": 38})
        row = self.of(self.put({"ways_out": {pk: "left"}}), self.near)
        self.assertEqual(self.kinds(), ["horizontal", "vertical", "horizontal"])
        row = self.of(self.put({"ways_out": {pk: "in"}, "openings": {pk: {"B": "bottom:1"}}}),
                      self.near)
        self.assertEqual((self.kinds(), row["way_out"], row["way_out_by_hand"]),
                         (["horizontal"], "", True))
        self.assertEqual(row["ends"][1]["opening"], "bottom:1")

    def test_one_that_goes_on_cannot_stay(self):
        self.put({"ways_out": {str(self.one.pk): "in"}}, code=400)
