"""Floor plans, racks on them and cable trays in a blueprint (#645)."""
from __future__ import annotations

from django.test import SimpleTestCase

from api.models import (
    Cable,
    FloorPlan,
    FloorPlanArea,
    FloorPlanStack,
    FloorPlanTile,
    FloorPlanTray,
    Location,
    Rack,
    TrayType,
)
from auth_api.models import ObjectPermission

from . import schema
from .models import Blueprint, BlueprintDeployment
from .tests_engine import EngineBase, render

DEPLOYMENTS = "/api/blueprint-deployments/"

ROOM = """\
parameters:
  racks: {type: integer, default: 2, min: 1, max: 6}
objects:
  - floor_plan: {ref: room, name: Hall 1, grid_width: 20, grid_height: 10}
  - rack: {ref: "r{{ index }}", count: "{{ racks }}", name: "R{{ index }}", u_height: 42}
  - tile: {count: "{{ racks }}", floor_plan: room, rack: "r{{ index }}", x: 3, step_x: 3,
           y: 4, faces: down}
  - tray: {ref: main, floor_plan: room, name: Main, points: "1,4; 19,4"}
"""

TYPED = ROOM.replace("objects:", "  tray: {type: object, object: traytype}\nobjects:").replace(
    "name: Main,", "name: Main, tray_type: '{{ tray }}',")

ROUTED = """\
parameters:
  switch: {type: object, object: devicetype}
objects:
  - floor_plan: {ref: room, name: Hall 1, grid_width: 20, grid_height: 10}
  - rack: {ref: "r{{ index }}", count: 2, name: "R{{ index }}"}
  - device: {ref: "sw{{ index }}", count: 2, name: "SW{{ index }}", device_type: "{{ switch }}",
             role: access, rack: "r{{ index }}", position: 10}
  - tile: {count: 2, floor_plan: room, rack: "r{{ index }}", x: 6, step_x: 6, y: 4}
  - tray: {floor_plan: room, name: Main, points: "1,4; 19,4"}
  - cable: {a: {device: sw1, port: Gi1/0/1}, b: {device: sw2, port: Gi1/0/1}, floor_plan: room}
"""


def messages(found, what="errors"):
    return [e["message"] for e in found[what]]


class FloorSchemaTests(SimpleTestCase):
    def test_points(self):
        line = 'objects:\n  - tray: {floor_plan: {existing: A}, name: T, points: %s}\n'
        steps, errors = render(line % '"1,2; 3.5, 4;"')
        self.assertEqual(errors, [])
        self.assertEqual(steps[0].fields["points"], [[1, 2], [3.5, 4]])
        for bad in ('"1,2"', '"1;2"', '"a,b; 1,2"', "[1, 2]", '"1,nan; 1,2"', '"1,2,3; 1,2"'):
            with self.subTest(bad=bad):
                _, errors = render(line % bad)
                self.assertIn('like "2,4; 10,4"', errors[0]["message"])

    def test_copies_stand_in_a_row(self):
        steps, errors = render(
            "objects:\n  - tile: {count: 3, floor_plan: {existing: A}, rack: {existing: R},"
            " x: 1, step_x: 1.333, y: 9, step_y: -2}\n")
        self.assertEqual(errors, [])
        self.assertEqual([(s.fields["x"], s.fields["y"]) for s in steps],
                         [(1, 9), (2.333, 7), (3.666, 5)])

    def test_faces_is_one_of_four_words(self):
        _, errors = render("objects:\n  - tile: {floor_plan: {existing: A}, rack: {existing: R},"
                           " x: 1, y: 1, faces: north}\n")
        self.assertEqual(messages({"errors": errors}), ["faces is one of up, right, down, left."])

    def test_a_setting_picks_the_floor_plan(self):
        found = schema.analyse(
            "parameters:\n  plan: {type: object, object: floorplan}\n"
            "objects:\n  - tray: {floor_plan: '{{ plan }}', name: T, points: '1,1; 2,1'}\n")
        self.assertEqual((found["errors"], found["warnings"]), ([], []))
        self.assertEqual(found["summary"], {"tray": 1})

    def test_a_place_outside_or_taken_is_a_warning(self):
        found = schema.analyse(
            "objects:\n"
            "  - floor_plan: {ref: p, name: A, grid_width: 10, grid_height: 8}\n"
            "  - rack: {ref: a, name: A}\n"
            "  - rack: {ref: b, name: B}\n"
            "  - rack: {ref: c, name: C}\n"
            "  - tile: {floor_plan: p, rack: a, x: 2, y: 2}\n"
            "  - tile: {floor_plan: p, rack: b, x: 2, y: 2}\n"
            "  - tile: {floor_plan: p, rack: c, x: 10, y: 2}\n"
            "  - tray: {floor_plan: p, name: T, points: '0,0; 10,8'}\n"
            "  - tray: {floor_plan: p, name: U, points: '0,0; 11,8'}\n")
        self.assertEqual(found["errors"], [])
        self.assertEqual([(w["where"], w["message"]) for w in found["warnings"]], [
            ("objects[6] tile", "On top of another rack, at 2, 2."),
            ("objects[7] tile", "Outside the floor plan, which is 10 × 8 cells."),
            ("objects[9] tray", "Outside the floor plan, which is 10 × 8 cells."),
        ])

    def test_no_warning_for_what_is_asked_when_it_is_deployed(self):
        found = schema.analyse(
            "parameters:\n  x: {type: integer}\n  w: {type: integer}\n"
            "objects:\n"
            "  - floor_plan: {ref: p, name: A, grid_width: '{{ w }}', grid_height: 8}\n"
            "  - rack: {ref: a, name: A}\n"
            "  - rack: {ref: b, name: B}\n"
            "  - tile: {floor_plan: p, rack: a, x: '{{ x }}', y: 2}\n"
            "  - tile: {floor_plan: p, rack: b, x: 9, y: 2}\n")
        self.assertEqual((found["errors"], found["warnings"]), ([], []))


class FloorBase(EngineBase):
    def deployed(self, body, values=None, **extra):
        bp = self.bp(body)
        p, target = self.go(bp, values, **extra)
        self.assertTrue(p["ok"], p)
        self.ok(self.apply(bp, p, target), 201)
        return bp, p, BlueprintDeployment.objects.latest("created_at")

    def refused(self, body, values=None, **extra):
        p, _ = self.go(self.bp(body), values, **extra)
        self.assertFalse(p["ok"])
        return [*messages(p), *p["value_errors"].values(),
                *(e for o in p["objects"] for e in o["errors"])]

    def tray_type(self, **kw):
        kw = {"name": "Basket", "kind": "basket", "color": "2563eb", "width_mm": 300,
              "side_height_mm": 60, "level": "overhead", **kw}
        return TrayType.objects.create(tenant=self.tenant, **kw)

    def hall(self, **kw):
        kw = {"name": "Hall 9", "site": self.site_a, "grid_width": 20, "grid_height": 10, **kw}
        return FloorPlan.objects.create(tenant=self.tenant, **kw)

    def compare(self, dep):
        return self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/compare/"))

    def removal(self, dep):
        return self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/removal/"))

    def remove(self, dep, token):
        return self.ok(self.client.post(f"{DEPLOYMENTS}{dep.pk}/remove/", {"token": token},
                                        format="json"))


class MakeTests(FloorBase):
    def test_a_new_plan_with_racks_and_a_tray(self):
        room = Location.objects.create(tenant=self.tenant, site=self.site_a, name="Room", slug="room")
        bp, p, dep = self.deployed(ROOM, location_id=str(room.pk))
        self.assertEqual(p["summary_text"],
                         "2 racks · 1 floor plan · 2 racks on a floor plan · 1 cable tray")
        self.assertEqual([o["name"] for o in p["objects"]],
                         ["Hall 1", "R1", "R2", "R1 on Hall 1", "R2 on Hall 1", "Main"])
        self.assertEqual([c for c in p["checks"] if c["kind"] == "floor_plan"], [])
        plan = FloorPlan.objects.get(name="Hall 1")
        self.assertEqual((plan.site, plan.location, plan.grid_width, plan.stack.name),
                         (self.site_a, room, 20, "Hall 1"))
        tile = plan.tiles.get(rack__name="R2")
        self.assertEqual((tile.x, tile.y, tile.width, tile.orientation), (6, 4, 1, 180))
        self.assertEqual(plan.trays.get().points, [[1, 4], [19, 4]])
        self.assertFalse(self.compare(dep)["differs"])

    def test_a_review_writes_nothing(self):
        p, _ = self.go(self.bp(ROOM))
        self.assertTrue(p["ok"], p)
        self.assertEqual((FloorPlan.objects.count(), FloorPlanStack.objects.count(),
                          FloorPlanTile.objects.count(), FloorPlanTray.objects.count()),
                         (0, 0, 0, 0))

    def test_a_rack_stands_at_its_real_size(self):
        body = ROOM.replace("u_height: 42", "rack_type: Wide")
        from api.models import RackType

        RackType.objects.create(tenant=self.tenant, name="Wide", u_height=42,
                                manufacturer=self.dt.manufacturer, outer_width_mm=800,
                                outer_depth_mm=1200)
        self.deployed(body)
        tile = FloorPlanTile.objects.get(rack__name="R1")
        self.assertEqual((tile.width, tile.height), (1.333, 2))
        self.assertEqual(self.refused(body.replace("faces: down", "faces: left").replace(
            "Hall 1", "Hall 2").replace('name: "R{{', 'name: "Q{{').replace("y: 4", "y: 9")),
            ["Q1 at 3, 9, 2 × 1.333 cells, is outside the floor plan: Hall 2 is 20 × 10 "
             "cells.", "Q2 at 6, 9, 2 × 1.333 cells, is outside the floor plan: Hall 2 is "
             "20 × 10 cells."])

    def test_an_existing_plan_from_a_setting_or_by_name(self):
        hall = self.hall()
        line = ("parameters:\n  plan: {type: object, object: floorplan}\n"
                "objects:\n  - rack: {ref: r, name: %s}\n"
                "  - tile: {floor_plan: %s, rack: r, x: %d, y: 1}\n"
                "  - tray: {floor_plan: %s, name: %s, points: '1,1; 5,1'}\n")
        for n, plan in enumerate(('"{{ plan }}"', "{existing: Hall 9}"), 1):
            _, p, _ = self.deployed(line % (f"R{n}", plan, n * 4, plan, f"T{n}"),
                                    {"plan": str(hall.pk)})
            row = next(o for o in p["objects"] if o["kind"] == "floor_plan")
            self.assertEqual((row["role"], row["notes"]),
                             ("existing", [f"R{n} placed on it", f"Holds T{n}"]))
        self.assertEqual((hall.tiles.count(), hall.trays.count()), (2, 2))

    def test_an_existing_rack_is_placed(self):
        hall = self.hall()
        rack = Rack.objects.create(site=self.site_a, tenant=self.tenant, name="OLD")
        _, _, dep = self.deployed("objects:\n  - tile: {floor_plan: {existing: Hall 9},"
                                  " rack: {existing: OLD}, x: 2, y: 2}\n")
        self.assertEqual(hall.tiles.get().rack, rack)
        review = self.removal(dep)
        self.assertEqual([e["name"] for e in review["delete"]], ["OLD on Hall 9"])
        again = self.refused("objects:\n  - tile: {floor_plan: {existing: Hall 9},"
                             " rack: {existing: OLD}, x: 8, y: 2}\n")
        self.assertIn("already on this floor", again[0])

    def test_the_type_gives_the_tray_its_values_and_lanes(self):
        lanes = self.ok(self.client.post("/api/tray-types/", {
            "name": "Two lanes", "width_mm": 400, "kind": "ladder",
            "lanes": [{"name": "Copper", "width_mm": 200, "takes": ["copper"]},
                      {"name": "Fiber", "width_mm": 200, "takes": ["fiber"]}],
        }, format="json"), 201)
        _, p, dep = self.deployed(TYPED.replace("name: Main,", "name: Main, color: ff0000,"),
                                  {"tray": lanes["id"]})
        tray = FloorPlanTray.objects.get()
        self.assertEqual((tray.tray_type.name, tray.kind, tray.width_mm), ("Two lanes",
                                                                          "ladder", 400))
        self.assertIn("ff0000", tray.color)
        self.assertEqual([x["name"] for x in tray.lane_set.lanes], ["Copper", "Fiber"])
        self.assertIn(["Lanes", "Copper, Fiber"], p["objects"][-1]["detail"])
        self.assertFalse(self.compare(dep)["differs"])

    def test_without_a_type_the_sites_default_is_used(self):
        self.tray_type(name="Everywhere", is_default=True)
        mine = self.tray_type(name="Here", is_default=True, owning_site=self.site_a)
        self.tray_type(name="There", is_default=True, owning_site=self.site_b)
        self.deployed(ROOM)
        self.assertEqual(FloorPlanTray.objects.get().tray_type, mine)
        r = self.refused(ROOM.replace("name: Main", "name: Main, tray_type: There").replace(
            "Hall 1", "Hall 2"))
        self.assertIn("tray_type: No tray type There that you can use here.", r)

    def test_outside_the_plan_is_refused(self):
        self.assertEqual(self.refused(ROOM.replace("19,4", "21,4")), [
            "The point 21,4 is outside the floor plan: Hall 1 is 20 × 10 cells."])
        got = self.refused(ROOM.replace("y: 4,", "y: 9.5,"), {"racks": 1})
        self.assertEqual(got, ["R1 at 3, 9.5, 1 × 1 cells, is outside the floor plan: "
                               "Hall 1 is 20 × 10 cells."])

    def test_on_top_of_something_is_a_check(self):
        hall = self.hall()
        old = Rack.objects.create(site=self.site_a, tenant=self.tenant, name="OLD")
        FloorPlanTile.objects.create(floor_plan=hall, rack=old, x=3, y=4)
        body = ("objects:\n  - rack: {ref: r, name: NEW}\n"
                "  - tile: {floor_plan: {existing: Hall 9}, rack: r, x: 3.5, y: 4}\n")
        p, _ = self.go(self.bp(body))
        self.assertTrue(p["ok"], p)
        found = [c for c in p["checks"] if c["kind"] == "floor_plan"]
        self.assertEqual([(c["rack"], c["level"], c["text"]) for c in found],
                         [({"id": None, "name": "NEW"}, "warning", "On top of OLD on Hall 9")])

    def test_adopt(self):
        _, _, first = self.deployed(ROOM)
        again = ROOM
        for kind in ("floor_plan", "rack", "tile", "tray"):
            again = again.replace(f"  - {kind}: {{", f"  - {kind}: {{adopt: true, ")
        _, p, dep = self.deployed(again)
        self.assertEqual({o["role"] for o in p["objects"]}, {"adopted"})
        self.assertEqual(self.removal(dep)["delete"], [])
        p, _ = self.go(self.bp(ROOM))
        self.assertTrue(p["objects"][0]["adoptable"])


class CableTests(FloorBase):
    def test_a_cable_runs_over_the_trays(self):
        _, p, dep = self.deployed(ROUTED, {"switch": str(self.dt.pk)})
        cable = Cable.objects.get()
        self.assertEqual([t.name for t in cable.trays.all()], ["Main"])
        self.assertTrue(cable.floor_plan_paths.exists())
        self.assertIsNotNone(cable.length)
        self.assertIn(["Trays", "Main"], p["objects"][-1]["detail"])
        self.assertFalse(self.compare(dep)["differs"])
        cable.floor_plan_paths.all().delete()
        changed = [o for o in self.compare(dep)["objects"] if o["changes"]]
        self.assertEqual([(c["label"], c["expected"], c["actual"])
                          for o in changed for c in o["changes"]],
                         [("Floor plan", "Hall 1", "No route")])
        review = self.removal(dep)
        self.assertEqual(review["keep"], [])
        self.remove(dep, review["token"])
        self.assertEqual((FloorPlan.objects.count(), Cable.objects.count()), (0, 0))

    def test_why_a_cable_has_no_route(self):
        v = {"switch": str(self.dt.pk)}
        self.assertEqual(
            self.refused("".join(x for x in ROUTED.splitlines(True) if "- tray" not in x), v),
            ["floor_plan: No tray path connects the two ends on this plan (Hall 1)."])
        self.assertEqual(
            self.refused("".join(x for x in ROUTED.splitlines(True) if "- tile" not in x), v),
            ["floor_plan: Both cable ends must terminate on a device placed on this plan "
             "(Hall 1)."])


class RightsTests(FloorBase):
    ALL = ["rack", "floorplan", "floorplantile", "floorplantray", "site", "blueprint",
           "traytype"]

    def member_go(self, makes, body=ROOM, sites=None, view=None, values=None):
        user = self.member(f"m{ObjectPermission.objects.count()}", [
            (["blueprint"], ["view", "deploy"]), (makes, ["add"]),
            (view or self.ALL, ["view"])], sites=sites)
        self.login(user)
        out = self.go(self.bp(body), values)[0]
        self.login(self.admin)
        return out

    def test_each_kind_needs_its_own_right(self):
        kinds = ["rack", "floorplan", "floorplantile", "floorplantray"]
        self.assertTrue(self.member_go(kinds, sites=[self.site_a])["ok"])
        for slug, said in (("floorplan", "floor plans"), ("floorplantile", "racks on a floor plan"),
                           ("floorplantray", "cable trays")):
            with self.subTest(slug=slug):
                p = self.member_go([k for k in kinds if k != slug])
                self.assertIn(f"You don't have permission to add {said}.",
                              [e for o in p["objects"] for e in o["errors"]])

    def test_plans_of_others_are_not_found(self):
        there = self.hall(name="There", site=self.site_b)
        view = self.hall(name="View", kind="view", source=self.hall())
        other = FloorPlan.objects.create(tenant=self.other, site=self.site_x, name="Theirs")
        body = ("parameters:\n  plan: {type: object, object: floorplan}\n"
                "objects:\n  - tray: {floor_plan: '{{ plan }}', name: T, points: '1,1; 5,1'}\n")
        for plan in (there, view, other):
            with self.subTest(plan=plan.name):
                p, _ = self.go(self.bp(body), {"plan": str(plan.pk)})
                self.assertFalse(p["ok"])
                self.assertIn("No floor plan", p["value_errors"]["plan"])
        p = self.member_go(["floorplantray"], body, view=["site"],
                           values={"plan": str(FloorPlan.objects.get(name="Hall 9").pk)})
        self.assertIn("No floor plan", p["value_errors"]["plan"])

    def test_a_hidden_rack_is_not_named_by_its_tile(self):
        _, _, dep = self.deployed(ROOM)
        self.login(self.member("viewer", [
            (["blueprint", "blueprintdeployment", "floorplan", "floorplantile",
              "floorplantray", "site"], ["view"])]))
        d = self.ok(self.client.get(f"{DEPLOYMENTS}{dep.pk}/"))
        self.assertEqual([o["name"] for o in d["objects"] if o["kind"] in ("rack", "tile")],
                         [""] * 4)
        names = str(self.compare(dep)["objects"])
        self.assertNotIn("R1", names)


class LifeTests(FloorBase):
    def test_compare_says_what_moved(self):
        _, _, dep = self.deployed(ROOM)
        FloorPlanTile.objects.filter(rack__name="R1").update(x=9, orientation=90)
        FloorPlanTray.objects.update(points=[[1, 4], [5.5, 4]])
        rows = {o["name"]: [(c["label"], c["expected"], c["actual"]) for c in o["changes"]]
                for o in self.compare(dep)["objects"]}
        self.assertEqual(rows["R1 on Hall 1"], [("X", "3", "9"),
                                                ("Front faces", "down", "right")])
        self.assertEqual(rows["Main"], [("Points", "1,4; 19,4", "1,4; 5.5,4")])

    def test_remove_takes_all_of_it(self):
        _, _, dep = self.deployed(ROOM)
        review = self.removal(dep)
        self.assertEqual([e["kind"] for e in review["delete"]],
                         ["tray", "tile", "tile", "rack", "rack", "floor_plan"])
        self.remove(dep, review["token"])
        self.assertEqual((FloorPlan.objects.count(), FloorPlanStack.objects.count(),
                          FloorPlanTile.objects.count(), Rack.objects.count()), (0, 0, 0, 0))

    def test_a_plan_somebody_drew_on_stays(self):
        _, _, dep = self.deployed(ROOM)
        plan = FloorPlan.objects.get()
        FloorPlanArea.objects.create(floor_plan=plan, width=2, height=2)
        cable = Cable.objects.create(tenant=self.tenant)
        cable.trays.add(plan.trays.get())
        FloorPlan.objects.create(tenant=self.tenant, site=self.site_a, name="V", kind="view",
                                 source=plan)
        review = self.removal(dep)
        kept = {e["name"]: e["reasons"] for e in review["keep"]}
        self.assertEqual(kept["Hall 1"],
                         ["Has 1 area, 1 live view, which the blueprint did not make."])
        self.assertEqual(kept["Main"], ["Has 1 cable, which the blueprint did not make."])
        self.remove(dep, review["token"])
        self.assertEqual((FloorPlan.objects.filter(kind="plan").count(), Rack.objects.count(),
                          FloorPlanTray.objects.count(), FloorPlanTile.objects.count()),
                         (1, 0, 1, 0))

    def test_a_rack_that_stays_keeps_its_place(self):
        _, _, dep = self.deployed(ROOM)
        self.core.rack = Rack.objects.get(name="R1")
        self.core.save()
        review = self.removal(dep)
        self.assertEqual({e["name"] for e in review["keep"]}, {"R1", "R1 on Hall 1", "Hall 1"})

    def upgraded(self, bp, dep, body):
        self.ok(self.client.patch(f"/api/blueprints/{bp.pk}/", {"body": body}, format="json"))
        p = self.ok(self.client.post(f"{DEPLOYMENTS}{dep.pk}/upgrade-plan/", {}, format="json"))
        return p, f"{DEPLOYMENTS}{dep.pk}/upgrade/"

    def test_upgrade_moves_turns_and_removes(self):
        bp, _, dep = self.deployed(ROOM)
        new = (ROOM.replace("grid_width: 20", "grid_width: 24").replace("y: 4,", "y: 5,")
               .replace("faces: down", "faces: right").replace("1,4; 19,4", "1,4; 23,4"))
        p, url = self.upgraded(bp, dep, new)
        self.assertTrue(p["ok"], p)
        self.assertEqual(p["counts"], {"changed": 4, "same": 2})
        r = self.client.post(url, {"token": p["token"]}, format="json")
        self.assertIn(r.status_code, (200, 201), r.content)
        tile = FloorPlanTile.objects.get(rack__name="R1")
        self.assertEqual((tile.x, tile.y, tile.orientation), (3, 5, 90))
        self.assertEqual(FloorPlanTray.objects.get().points, [[1, 4], [23, 4]])
        dep.refresh_from_db()
        self.assertFalse(self.compare(dep)["differs"])

        p, _ = self.upgraded(bp, dep, new.replace("23,4", "30,4").replace("y: 5,", "y: 12,"))
        self.assertFalse(p["ok"])
        self.assertEqual(sum(len(x["errors"]) for x in p["rows"]), 3)

        p, _ = self.upgraded(bp, dep, "".join(
            x for x in new.splitlines(True) if "- tray" not in x))
        gone = next(x for x in p["rows"] if x["state"] == "gone")
        self.assertEqual((gone["name"], gone["removable"]), ("Main", True))

    def test_upgrade_to_another_type_keeps_what_was_set(self):
        a, b = self.tray_type(), self.tray_type(name="Ladder", kind="ladder", width_mm=600,
                                                side_height_mm=100)
        body = TYPED.replace("name: Main,", "name: Main, width_mm: 450,")
        bp, _, dep = self.deployed(body, {"tray": str(a.pk)})
        FloorPlanTray.objects.update(side_height_mm=75)
        p, url = self.upgraded(bp, dep, body.replace("'{{ tray }}'", "Ladder"))
        self.assertTrue(p["ok"], p)
        self.client.post(url, {"token": p["token"]}, format="json")
        tray = FloorPlanTray.objects.get()
        self.assertEqual((tray.tray_type, tray.kind, tray.width_mm, tray.side_height_mm),
                         (b, "ladder", 450, 75))

    def test_a_smaller_plan_is_a_check(self):
        bp, _, dep = self.deployed(ROOM.replace("19,4", "5,4"))
        p, _ = self.upgraded(bp, dep, ROOM.replace("19,4", "5,4").replace(
            "grid_width: 20", "grid_width: 5"))
        self.assertTrue(p["ok"], p)
        self.assertEqual([(c["rack"]["name"], c["text"]) for c in p["checks"]
                          if c["kind"] == "floor_plan"],
                         [("R2", "Outside the floor plan Hall 1")])

    def test_it_can_be_staged(self):
        bp = self.bp(ROOM)
        p, target = self.go(bp)
        r = self.ok(self.client.post(f"/api/blueprints/{bp.pk}/stage/",
                                     {**target, "token": p["token"]}, format="json"), 201)
        self.assertEqual(FloorPlan.objects.count(), 0)
        self.ok(self.client.post(
            f"/api/planning/planned-changes/{r['planned_change']['id']}/apply/", {},
            format="json"))
        self.assertEqual(FloorPlan.objects.get().tiles.count(), 2)

    def test_an_include_makes_a_plan_to_draw_on(self):
        child = self.bp(ROOM, name="Room")
        body = (f"objects:\n  - include: {{blueprint: {child.slug}, as: a,"
                " values: {racks: 1}}\n"
                "  - tray: {floor_plan: a.room, name: Second, points: '1,6; 9,6'}\n")
        outer = Blueprint.objects.create(tenant=self.tenant, name="Outer", slug="outer",
                                         body=body, parameters=[], summary={})
        p, target = self.go(outer)
        self.assertTrue(p["ok"], p)
        self.ok(self.apply(outer, p, target), 201)
        self.assertEqual(FloorPlan.objects.get().trays.count(), 2)
