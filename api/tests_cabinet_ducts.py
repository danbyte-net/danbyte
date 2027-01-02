"""Wiring ducts on a cabinet's mounting plate: written as a set through the
cabinet or its type, on the plate and over no rail or device, copied and
synced from the type, kept clear by devices placed later, and logged."""

from __future__ import annotations

from audit.models import ChangeLogEntry

from .models import Cabinet, CabinetDuct, CabinetDuctTemplate, CabinetType, DeviceType
from .tests_cabinets import CabinetTestCase
from .tests_din_mounting import DinMountingTestCase
from .tests_din_rails import rail


def duct(label, x, y, length, **extra):
    return {"label": label, "x_mm": x, "y_mm": y, "length_mm": length, **extra}


def standing(label, x, y, length, **extra):
    return duct(label, x, y, length, orientation="vertical", **extra)


class CabinetDuctTests(CabinetTestCase):
    def setUp(self):
        super().setUp()
        # A 500 x 600 mm plate with one rail, its band at 182.5-217.5.
        self.cab = self._cabinet(outer_depth_mm=210, rails=[rail("R1", 50, 200, 400)]).json()
        self.url = f"/api/cabinets/{self.cab['id']}/"

    def put(self, ducts, **extra):
        return self.client.patch(self.url, {"ducts": ducts, **extra}, format="json")

    def test_ducts_round_trip_with_their_defaults(self):
        r = self.put([duct("D2", 0, 300.5, 500, width_mm=60, depth_mm=80, slotted=False,
                           lid=False),
                      standing("D1", 0, 0, 600)])
        self.assertEqual(r.status_code, 200, r.content)
        got = [{k: v for k, v in d.items() if k != "id"} for d in r.json()["ducts"]]
        self.assertEqual(got, [
            {"label": "D1", "orientation": "vertical", "x_mm": 0.0, "y_mm": 0.0,
             "length_mm": 600.0, "width_mm": 40.0, "depth_mm": 60.0, "slotted": True,
             "lid": True},
            {"label": "D2", "orientation": "horizontal", "x_mm": 0.0, "y_mm": 300.5,
             "length_mm": 500.0, "width_mm": 60.0, "depth_mm": 80.0, "slotted": False,
             "lid": False},
        ])
        # An item that leaves a field out keeps what the duct has.
        d1, d2 = r.json()["ducts"]
        r = self.put([d1, {"id": d2["id"], **duct("D2", 0, 320, 500)}])
        self.assertEqual(r.status_code, 200, r.content)
        kept = CabinetDuct.objects.get(pk=d2["id"])
        self.assertEqual((kept.width_mm, kept.slotted, kept.lid), (60, False, False))

    def test_a_duct_lies_on_the_plate(self):
        r = self.put([duct("A", 50, 0, 460), duct("B", 0, 570, 100),
                      standing("C", 470, 0, 100), standing("D", 0, 10, 595),
                      duct("E", 300, 300, 100, depth_mm=220), duct("E", 300, 400, 100)])
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["ducts"], {
            "0": {"length_mm": ["Runs past the plate's right edge (500 mm)."]},
            "1": {"y_mm": ["Runs past the plate's bottom edge (600 mm)."]},
            "2": {"x_mm": ["Runs past the plate's right edge (500 mm)."]},
            "3": {"length_mm": ["Runs past the plate's bottom edge (600 mm)."]},
            "4": {"depth_mm": ["Deeper than the cabinet (210 mm)."]},
            "5": {"label": ["Another duct has this label."]},
        })
        self.assertFalse(CabinetDuct.objects.exists())

    def test_a_row_without_its_fields_is_refused(self):
        r = self.put([{"label": "D1"}])
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(set(r.json()["ducts"]["0"]), {"x_mm", "y_mm", "length_mm"})
        r = self.client.patch(self.url, {"rails": [{"label": "R9"}]}, format="json")
        self.assertEqual(r.status_code, 400, r.content)

    def test_ducts_cross_and_touch_but_lie_over_no_rail(self):
        # Touching the rail's band from above, and crossed by an upright one.
        ok = [duct("A", 0, 142.5, 500), standing("B", 0, 0, 600), standing("C", 460, 0, 600)]
        self.assertEqual(self.put(ok).status_code, 200)
        r = self.put([*ok, duct("D", 100, 160, 50)])
        self.assertEqual(r.json()["ducts"]["3"]["y_mm"],
                         ["Overlaps duct A.", "Lies over rail R1."])
        r = self.put([standing("B", 200, 0, 600)])
        self.assertEqual(r.json()["ducts"]["0"], {"x_mm": ["Lies over rail R1."]})

    def test_a_rail_or_plate_change_minds_the_ducts(self):
        self.put([duct("A", 0, 300, 500)])
        mine = self.client.get(self.url).json()["rails"][0]
        r = self.client.patch(self.url, {"rails": [{**mine, "y_mm": 320}]}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["rails"]["0"], {"y_mm": ["Lies over duct A."]})
        r = self.client.patch(self.url, {"inner_width_mm": 460, "inner_height_mm": 330,
                                         "outer_depth_mm": 50}, format="json")
        self.assertEqual(r.json(), {
            "inner_width_mm": ["Duct A: Runs past the plate's right edge (460 mm)."],
            "inner_height_mm": ["Duct A: Runs past the plate's bottom edge (330 mm)."],
            "outer_depth_mm": ["Duct A: Deeper than the cabinet (50 mm)."],
        })
        # Both moved in one write is fine.
        r = self.put([duct("A", 0, 182, 500)], rails=[{**mine, "y_mm": 320}])
        self.assertEqual(r.status_code, 200, r.content)

    def test_ids_must_be_this_cabinets_ducts(self):
        mine = self.put([duct("A", 0, 300, 500)]).json()["ducts"][0]
        other = self._cabinet(name="K2", ducts=[duct("A", 0, 300, 100)]).json()["ducts"][0]
        theirs = CabinetDuct.objects.create(
            cabinet=Cabinet.objects.create(tenant=self.tenant2, site=self.their_site, name="X",
                                           inner_width_mm=500, inner_height_mm=600),
            label="T", x_mm=0, y_mm=0, length_mm=100)
        for wrong in (other["id"], str(theirs.id)):
            r = self.put([{**mine, "id": wrong}])
            self.assertEqual(r.status_code, 400)
            self.assertEqual(r.json()["ducts"]["0"], {"id": ["Not one of these ducts."]})
        r = self.put([mine, {**mine, "label": "B", "y_mm": 400}])
        self.assertEqual(r.json()["ducts"]["1"], {"id": ["This duct is listed twice."]})
        theirs.refresh_from_db()
        self.assertEqual(theirs.label, "T")

    def test_another_tenants_cabinet_is_out_of_reach(self):
        cab = Cabinet.objects.create(tenant=self.tenant2, site=self.their_site, name="X",
                                     inner_width_mm=500, inner_height_mm=600)
        r = self.client.patch(f"/api/cabinets/{cab.id}/", {"ducts": [duct("A", 0, 0, 100)]},
                              format="json")
        self.assertEqual(r.status_code, 404)
        self.assertFalse(cab.ducts.exists())

    def test_ducts_need_change_on_the_cabinet(self):
        self._login(self._limited_user("viewer", ["cabinet"], ["view"]))
        self.assertEqual(self.put([duct("A", 0, 300, 100)]).status_code, 403)
        self.assertEqual(self.client.get(self.url).json()["ducts"], [])

    def test_changes_are_logged_and_go_with_the_cabinet(self):
        self.put([duct("A", 0, 300, 500)])
        self.put([duct("A", 0, 300, 500)])          # no change, no entry
        entry = ChangeLogEntry.objects.get(object_id=self.cab["id"], changes__has_key="ducts")
        self.assertEqual(entry.changes["ducts"], {"old": None, "new": [
            "A: horizontal at 0, 300 mm, 500 mm long, 40 x 60 mm, slotted, lid"]})
        self.assertEqual(self.client.delete(self.url).status_code, 204)
        self.assertFalse(CabinetDuct.objects.exists())


class CabinetTypeDuctTests(CabinetTestCase):
    def setUp(self):
        super().setUp()
        r = self._type(rail_templates=[rail("R1", 50, 200, 400)],
                       duct_templates=[duct("D1", 0, 100, 525), standing("D2", 0, 0, 625)])
        self.assertEqual(r.status_code, 201, r.content)
        self.type = r.json()

    def cabinet(self, name="K1", **extra):
        return self.client.post("/api/cabinets/", {
            "name": name, "site_id": str(self.site.id), "cabinet_type_id": self.type["id"],
            **extra,
        }, format="json")

    def sync(self, cab, **body):
        return self.client.post(f"/api/cabinets/{cab['id']}/sync-from-type/", body, format="json")

    def test_a_new_cabinet_takes_its_types_ducts(self):
        r = self.cabinet()
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual([d["label"] for d in r.json()["ducts"]], ["D2", "D1"])
        self.assertEqual(self.cabinet("K2", ducts=[]).json()["ducts"], [])
        r = self.cabinet("K3", inner_width_mm=450)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json(), {"inner_width_mm": [
            "Duct D1: Runs past the plate's right edge (450 mm)."]})
        r = self.cabinet("K4", rails=[rail("R1", 50, 120, 400)])
        self.assertEqual(r.json()["rails"]["0"], {"y_mm": ["Lies over duct D1."]})

    def test_type_ducts_are_checked_and_logged_on_the_type(self):
        url = f"/api/cabinet-types/{self.type['id']}/"
        r = self.client.patch(url, {"duct_templates": [duct("D1", 0, 190, 100)]}, format="json")
        self.assertEqual(r.json()["duct_templates"]["0"], {"y_mm": ["Lies over rail R1."]})
        r = self.client.patch(url, {"rail_templates": [rail("R1", 50, 120, 400)]}, format="json")
        self.assertEqual(r.json()["rail_templates"]["0"], {"y_mm": ["Lies over duct D1."]})
        r = self.client.patch(url, {"duct_templates": self.type["duct_templates"][:1]},
                              format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(CabinetDuctTemplate.objects.count(), 1)
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_type="api.cabinettype", changes__has_key="ducts").exists())

    def test_sync_adds_and_moves_ducts_and_removes_none(self):
        cab = self.cabinet(ducts=[duct("D1", 0, 120, 525), duct("X", 0, 500, 100)]).json()
        self.assertEqual(self.sync(cab).json()["diff"], {"ducts": {
            "add": ["D2"], "blocked": [], "extra": ["X"],
            "update": [{"label": "D1",
                        "changes": {"y_mm": {"cabinet": 120.0, "type": 100.0}}}]}})
        self.assertEqual(self.sync(cab, apply=True, ducts=False).status_code, 200)
        self.assertEqual(CabinetDuct.objects.filter(cabinet=cab["id"]).count(), 2)
        r = self.sync(cab, apply=True)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["diff"]["ducts"]["extra"], ["X"])
        self.assertEqual(
            sorted(CabinetDuct.objects.filter(cabinet=cab["id"]).values_list("label", "y_mm")),
            [("D1", 100), ("D2", 0), ("X", 500)])

    def test_a_sync_leaves_out_a_duct_over_a_device(self):
        cab = self.cabinet(ducts=[]).json()
        # 120 mm tall on a rail at 200: its top at 140, where D1 ends. Taller hits it.
        dt = DeviceType.objects.create(tenant=self.tenant, name="PLC", width_mm=90,
                                       height_mm=130, din_profiles=["ts35"])
        r = self.client.post("/api/devices/", {
            "name": "plc-1", "device_type_id": str(dt.id), "din_offset_mm": 100,
            "din_rail_id": cab["rails"][0]["id"]}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        diff = self.sync(cab).json()["diff"]["ducts"]
        self.assertEqual(diff["blocked"],
                         [{"label": "D1", "changes": {}, "reason": "Lies over plc-1."}])
        r = self.sync(cab, apply=True)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual([d.label for d in CabinetDuct.objects.filter(cabinet=cab["id"])], ["D2"])
        self.assertEqual(CabinetType.objects.count(), 1)


class DevicesBesideDuctsTests(DinMountingTestCase):
    """R1 at 100 mm, R2 at 300; a PLC is 90 x 100, a relay 18 x 80."""

    def put(self, **body):
        return self.client.patch(f"/api/cabinets/{self.cab.id}/", body, format="json")

    def ducts(self, *items):
        r = self.put(ducts=list(items))
        self.assertEqual(r.status_code, 200, r.content)

    def test_a_duct_lies_over_no_device(self):
        self.mount("plc-1", self.r1, 0)             # 50-150 down the plate
        r = self.put(ducts=[duct("A", 0, 140, 400)])
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["ducts"]["0"], {"y_mm": ["Lies over plc-1."]})
        self.ducts(duct("A", 0, 150, 400))
        # The rail may not take the device over it either.
        rails = self.client.get(f"/api/cabinets/{self.cab.id}/").json()["rails"]
        rails[0]["y_mm"] = 110
        r = self.put(rails=rails)
        self.assertEqual(r.json(), {"rails": ["plc-1 would lie over duct A."]})

    def test_a_device_goes_beside_a_duct(self):
        self.ducts(standing("A", 100, 0, 70))       # above the rail's band, 100-140 across
        r = self.mount("plc-1", self.r1, 50)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json(), {"din_offset_mm": ["Overlaps duct A at 100-140 mm."]})
        self.assertEqual(self.mount("a", self.r1).json()["din_offset_mm"], 0.0)
        self.assertEqual(self.mount("b", self.r1).json()["din_offset_mm"], 140.0)
        # A device of 80 mm reaches up to 60, and the duct down to 70.
        self.assertEqual(
            self.mount("c", self.r1, 95, dtype=self.relay).json(),
            {"din_offset_mm": ["Overlaps duct A at 100-140 mm."]})

    def test_arranging_minds_the_ducts(self):
        a = self.mount("a", self.r1, 0).json()
        self.ducts(standing("A", 100, 0, 70))
        move = {"device_id": a["id"], "din_rail_id": str(self.r1.id), "din_offset_mm": 60}
        url = f"/api/cabinets/{self.cab.id}/arrange/"
        r = self.client.post(url, {"placements": [move]}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["placements"][0], {"din_offset_mm": ["Overlaps duct A."]})
        r = self.client.post(url, {"placements": [{**move, "din_offset_mm": 140}]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def test_a_type_does_not_grow_over_a_duct(self):
        self.mount("plc-1", self.r1, 0)
        self.ducts(duct("A", 0, 155, 400))
        url = f"/api/device-types/{self.plc.id}/"
        r = self.client.patch(url, {"height_mm": 120}, format="json")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(r.json(), {"height_mm": ["plc-1 would lie over duct A in K1."]})
        r = self.client.patch(url, {"height_mm": 110}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
