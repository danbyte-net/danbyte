"""Cable holes in a cabinet's sides: written as a set through the cabinet or
its type, inside their side and clear of each other, copied and synced from
the type, and logged."""

from __future__ import annotations

from audit.models import ChangeLogEntry

from .models import Cabinet, CabinetHole, CabinetHoleTemplate
from .tests_cabinets import CabinetTestCase


def hole(label, side, along, across, **extra):
    return {"label": label, "side": side, "along_mm": along, "across_mm": across, **extra}


def box(w, h):
    return {"shape": "rectangular", "width_mm": w, "height_mm": h}


class CabinetHoleTests(CabinetTestCase):
    def setUp(self):
        super().setUp()
        self.cab = self._cabinet(outer_width_mm=600, outer_height_mm=700,
                                 outer_depth_mm=210).json()
        self.url = f"/api/cabinets/{self.cab['id']}/"

    def put(self, *holes, **extra):
        return self.client.patch(self.url, {"holes": list(holes), **extra}, format="json")

    def test_holes_round_trip(self):
        r = self.put(hole("H2", "top", 300, 100), hole("H1", "rear", 300, 650, **box(200, 60)))
        self.assertEqual(r.status_code, 200, r.content)
        got = [{k: v for k, v in h.items() if k != "id"} for h in r.json()["holes"]]
        self.assertEqual(got, [
            {"label": "H1", "side": "rear", "shape": "rectangular", "along_mm": 300.0,
             "across_mm": 650.0, "width_mm": 200.0, "height_mm": 60.0},
            {"label": "H2", "side": "top", "shape": "round", "along_mm": 300.0,
             "across_mm": 100.0, "width_mm": 25.0, "height_mm": None},
        ])
        # A hole made round drops its height.
        r = self.put({**r.json()["holes"][0], "shape": "round", "width_mm": 40})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(CabinetHole.objects.get().height_mm)

    def test_a_hole_is_inside_its_side(self):
        r = self.put(hole("A", "top", 595, 100), hole("B", "left", 695, 100),
                     hole("C", "bottom", 300, 205), hole("D", "rear", 300, 5),
                     hole("E", "right", 300, 100, shape="rectangular"),
                     hole("E", "right", 500, 100))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["holes"], {
            "0": {"along_mm": ["Runs past the edge of the side (600 mm)."]},
            "1": {"along_mm": ["Runs past the edge of the side (700 mm)."]},
            "2": {"across_mm": ["Runs past the edge of the side (210 mm)."]},
            "3": {"across_mm": ["Runs past the edge of the side."]},
            "4": {"height_mm": ["A rectangular hole needs a height."]},
            "5": {"label": ["Another hole has this label."]},
        })

    def test_without_an_outer_size_the_plate_counts(self):
        cab = self._cabinet(name="K2").json()            # 500 x 600, no depth
        url = f"/api/cabinets/{cab['id']}/"
        r = self.client.patch(url, {"holes": [hole("A", "top", 490, 900)]}, format="json")
        self.assertEqual(r.json()["holes"]["0"],
                         {"along_mm": ["Runs past the edge of the side (500 mm)."]})

    def test_holes_in_one_side_do_not_overlap(self):
        big = {"width_mm": 50}
        # Two circles whose squares overlap but which do not meet themselves.
        r = self.put(hole("A", "top", 100, 50, **big), hole("B", "top", 140, 90, **big),
                     # Beside a rectangle's corner, and the same place on another side.
                     hole("C", "top", 240, 90, **box(100, 50)),
                     hole("D", "top", 310, 135, **big),
                     hole("E", "bottom", 100, 50, **big))
        self.assertEqual(r.status_code, 200, r.content)
        for second in (hole("B", "top", 130, 80, **big), hole("B", "top", 130, 50, **box(20, 20))):
            r = self.put(hole("A", "top", 100, 50, **big), second)
            self.assertEqual(r.json()["holes"]["1"], {"along_mm": ["Overlaps hole A."]})

    def test_a_smaller_cabinet_minds_its_holes(self):
        self.put(hole("A", "top", 580, 190))
        r = self.client.patch(self.url, {"outer_width_mm": 550, "outer_depth_mm": 200},
                              format="json")
        self.assertEqual(r.json(), {
            "outer_width_mm": ["Hole A: Runs past the edge of the side (550 mm)."],
            "outer_depth_mm": ["Hole A: Runs past the edge of the side (200 mm)."],
        })

    def test_ids_rights_and_tenants(self):
        theirs = CabinetHole.objects.create(
            cabinet=Cabinet.objects.create(tenant=self.tenant2, site=self.their_site, name="X",
                                           inner_width_mm=500, inner_height_mm=600),
            label="T", along_mm=100, across_mm=50)
        r = self.put({"id": str(theirs.id), **hole("A", "top", 100, 100)})
        self.assertEqual(r.json()["holes"]["0"], {"id": ["Not one of these holes."]})
        r = self.client.patch(f"/api/cabinets/{theirs.cabinet_id}/", {"holes": []}, format="json")
        self.assertEqual(r.status_code, 404)
        self.assertTrue(CabinetHole.objects.filter(pk=theirs.pk).exists())
        r = self.put({"label": "A"})
        self.assertEqual(set(r.json()["holes"]["0"]), {"along_mm", "across_mm"})
        self._login(self._limited_user("viewer", ["cabinet"], ["view"]))
        self.assertEqual(self.put(hole("A", "top", 100, 100)).status_code, 403)

    def test_changes_are_logged(self):
        self.put(hole("A", "top", 100, 100), hole("B", "rear", 100, 100, **box(80, 40)))
        entry = ChangeLogEntry.objects.get(object_id=self.cab["id"], changes__has_key="holes")
        self.assertEqual(entry.changes["holes"], {"old": None, "new": [
            "A: top at 100, 100 mm, round 25 mm", "B: rear at 100, 100 mm, 80 x 40 mm"]})


class CabinetTypeHoleTests(CabinetTestCase):
    def test_a_cabinet_takes_and_syncs_its_types_holes(self):
        r = self._type(hole_templates=[hole("H1", "top", 100, 100), hole("H2", "top", 590, 100,
                                                                         width_mm=10)])
        self.assertEqual(r.status_code, 201, r.content)
        t = r.json()
        body = {"name": "K1", "site_id": str(self.site.id), "cabinet_type_id": t["id"]}
        cab = self.client.post("/api/cabinets/", body, format="json").json()
        self.assertEqual([h["label"] for h in cab["holes"]], ["H1", "H2"])
        r = self.client.post("/api/cabinets/", {**body, "name": "K2", "outer_width_mm": 560},
                             format="json")
        self.assertEqual(r.json(), {"outer_width_mm": [
            "Hole H2: Runs past the edge of the side (560 mm)."]})
        # The cabinet's own holes, one of them moved.
        h1 = {**cab["holes"][0], "along_mm": 200}
        self.client.patch(f"/api/cabinets/{cab['id']}/",
                          {"holes": [h1, hole("X", "left", 100, 100)]}, format="json")
        url = f"/api/cabinets/{cab['id']}/sync-from-type/"
        r = self.client.post(url, {}, format="json")
        self.assertEqual(r.json()["diff"], {"holes": {
            "add": ["H2"], "blocked": [], "extra": ["X"],
            "update": [{"label": "H1",
                        "changes": {"along_mm": {"cabinet": 200.0, "type": 100.0}}}]}})
        r = self.client.post(url, {"apply": True}, format="json")
        self.assertEqual(r.json()["diff"]["holes"]["extra"], ["X"])
        self.assertEqual(CabinetHole.objects.filter(cabinet=cab["id"]).count(), 3)

    def test_type_holes_are_checked_on_the_type(self):
        t = self._type(hole_templates=[hole("H1", "top", 100, 100)]).json()
        url = f"/api/cabinet-types/{t['id']}/"
        r = self.client.patch(url, {"hole_templates": [hole("H1", "top", 700, 100)]},
                              format="json")
        self.assertEqual(r.json()["hole_templates"]["0"],
                         {"along_mm": ["Runs past the edge of the side (600 mm)."]})
        r = self.client.patch(url, {"hole_templates": []}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(CabinetHoleTemplate.objects.exists())
