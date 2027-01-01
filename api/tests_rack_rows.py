"""Racks at their real size on a floor plan: the geometry (shared cases with
the editor's twin), the size helper, what a grid plan holds, Back to the
grid, and the overlaps, fit-to-size and line-up calls."""
from __future__ import annotations

import json
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

from . import rack_rows as rows
from .models import (
    Cabinet,
    CabinetType,
    Device,
    DeviceType,
    FloorPlan,
    FloorPlanTile,
    FloorPlanWall,
    FloorTileType,
    Manufacturer,
    Rack,
    RackType,
)
from .real_size import footprint_mm, size_mm
from .tests_floorplan_placement import _Base

CASES = json.loads(
    (Path(settings.BASE_DIR) / "frontend/src/components/floorplan/rack-rows.cases.json")
    .read_text()
)["cases"]


def _item(d):
    return rows.Item(d["id"], d["x"], d["y"], d["w"], d["h"], d["deg"],
                     tuple(d["size"]) if d["size"] else None)


class SharedCases(SimpleTestCase):
    def test_cases(self):
        for c in CASES:
            with self.subTest(c["name"]):
                items = [_item(i) for i in c["items"]]
                want = c["expect"]
                self.assertEqual(
                    [list(o) for o in rows.overlaps(items, c["cell"])], want["overlaps"]
                )
                anchor = next(t for t in items if t.id == c["anchor"])
                row = rows.row_of(anchor, items, c["cell"])
                self.assertEqual([t.id for t in row], want["row"])
                after = rows.line_up(row, c["cell"], c["keep"], c["gap_mm"])
                for got, place in zip(after, want["places"], strict=True):
                    self.assertEqual((got.id, got.deg), (place["id"], place["deg"]))
                    for k in "xywh":
                        self.assertAlmostEqual(getattr(got, k), place[k], delta=0.0011)
                # Side by side, they no longer overlap.
                self.assertEqual(rows.overlaps(after, c["cell"]), [])
                mine = {t.id for t in row}
                others = [t for t in items if t.id not in mine]
                others += [_item(i) for i in c["others"]]
                walls = [rows.Wall(w["id"], w["points"], w["thickness_mm"], w["openings"])
                         for w in c["walls"]]
                self.assertEqual(
                    rows.in_the_way(row, after, others, walls, c["cell"], c["grid"]),
                    want["in_the_way"],
                )
                # Lined up again, nothing moves.
                again = rows.line_up(after, c["cell"], c["keep"], c["gap_mm"])
                self.assertFalse(any(
                    rows.moved(a, b) for a, b in zip(after, again, strict=True)
                ))


class RealSizeBase(_Base):
    def setUp(self):
        super().setUp()
        self.type = RackType.objects.create(
            tenant=self.tenant, name="Wide", u_height=42,
            outer_width_mm=800, outer_depth_mm=1000,
        )
        self.grid = FloorPlan.objects.create(
            tenant=self.tenant, location=self.bldg, name="Hall", grid_width=20, grid_height=10,
            cell_mm=600,
        )
        self.url = f"/api/floor-plans/{self.grid.pk}/"

    def rack(self, name, width=800, depth=1000, **kw):
        return Rack.objects.create(
            tenant=self.tenant, site=kw.pop("site", self.site), name=name, u_height=42,
            outer_width_mm=width, outer_depth_mm=depth, **kw,
        )

    def tile(self, obj=None, x=0, y=0, w=1, h=2, plan=None, **kw):
        if obj is not None:
            kind = type(obj).__name__.lower()
            kw.update({kind: obj, "link_kind": kind})
        return FloorPlanTile.objects.create(
            floor_plan=plan or self.grid, x=x, y=y, width=w, height=h, **kw,
        )

    def row(self, *widths):
        return [self.tile(self.rack(f"R{i + 1}", w), x=5 + i, y=4) for i, w in enumerate(widths)]


class SizeTests(RealSizeBase):
    def test_own_size_then_the_types(self):
        r = self.rack("R1", None, None, rack_type=self.type)
        self.assertEqual(footprint_mm("rack", r), (800, 1000))
        r.outer_width_mm = 600
        self.assertEqual(footprint_mm("rack", r), (600, 1000))
        self.assertIsNone(footprint_mm("rack", self.rack("R2", 600, None)))
        self.assertIsNone(size_mm("rack", self.rack("R3", None, None)))
        ct = CabinetType.objects.create(
            tenant=self.tenant, name="Box", inner_width_mm=500, inner_height_mm=500,
            outer_width_mm=600, outer_height_mm=700, outer_depth_mm=250,
        )
        c = Cabinet.objects.create(
            tenant=self.tenant, site=self.site, name="C1", cabinet_type=ct,
            inner_width_mm=500, inner_height_mm=500,
        )
        self.assertEqual(
            size_mm("cabinet", c), {"width_mm": 600.0, "height_mm": 700.0, "depth_mm": 250.0}
        )

    def test_the_plan_the_picker_and_the_room_name_it(self):
        r = self.rack("R1", None, None, rack_type=self.type)
        size = {"width_mm": 800.0, "height_mm": None, "depth_mm": 1000.0}
        got = self.client.get(self.url + "placeable/?q=R1").json()["results"]
        self.assertEqual(got[0]["size_mm"], size)
        self.tile(r)
        tile = self.client.get(self.url + "contents/").json()["tiles"][0]
        self.assertEqual(tile["linked"]["size_mm"], size)
        drawn = self.client.get(self.url + "scene/").json()["tiles"][0]["rack"]
        self.assertEqual((drawn["outer_width_mm"], drawn["outer_depth_mm"]), (800, 1000))

    def test_queries_do_not_grow_with_the_tiles(self):
        for i in range(2):
            self.tile(self.rack(f"R{i}", None, None, rack_type=self.type), x=i)
        self.client.get(self.url + "contents/")
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        with CaptureQueriesContext(connection) as few:
            self.client.get(self.url + "contents/")
        for i in range(2, 8):
            self.tile(self.rack(f"R{i}", None, None, rack_type=self.type), x=i)
        with CaptureQueriesContext(connection) as many:
            self.client.get(self.url + "contents/")
        self.assertEqual(len(few), len(many))


class GridPlanTests(RealSizeBase):
    def save(self, **ops):
        return self.client.post(self.url + "bulk/", {"tiles": ops}, format="json")

    def test_a_rack_stands_at_its_real_size(self):
        r = self.rack("R1")
        body = {"x": 1.3333, "y": 2, "width": 1.33333, "height": 1.6667,
                "link_kind": "rack", "link_id": str(r.pk)}
        got = self.save(create=[body])
        self.assertEqual(got.status_code, 200, got.content)
        t = self.grid.tiles.get()
        self.assertEqual((t.x, t.width, t.height), (1.333, 1.333, 1.667))
        # Quarter turns only, and nothing but racks and cabinets off the cells.
        self.assertEqual(
            self.save(update=[{"id": str(t.pk), "orientation": 30}]).status_code, 400
        )
        d = Device.objects.create(tenant=self.tenant, name="sw", site=self.site)
        body.update(link_kind="device", link_id=str(d.pk))
        self.assertIn("Whole cells", self.save(create=[body]).content.decode())

    def test_a_tile_that_lost_its_rack_still_saves(self):
        tt = FloorTileType.objects.create(tenant=self.tenant, name="Rack", slug="rack")
        t = self.tile(self.rack("R1"), x=1.333, w=1.333, h=1.667, tile_type=tt)
        t.rack.delete()
        t.refresh_from_db()
        same = {"id": str(t.pk), "x": 1.333, "width": 1.333, "height": 1.667}
        self.assertEqual(self.save(update=[{**same, "label": "Old"}]).status_code, 200)
        self.assertEqual(self.save(update=[{**same, "x": 3}]).status_code, 200)
        self.assertEqual(self.save(update=[{**same, "x": 3.2}]).status_code, 400)

    def test_racks_do_not_keep_a_free_plan_free(self):
        self.grid.layout_mode = "free"
        self.grid.save()
        self.tile(self.rack("R1"), x=1.333, w=1.333, h=1.667)
        r = self.client.patch(self.url, {"layout_mode": "grid"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.client.patch(self.url, {"layout_mode": "free"}, format="json")
        tt = FloorTileType.objects.create(tenant=self.tenant, name="Desk", slug="desk")
        self.tile(x=8.5, tile_type=tt)
        r = self.client.patch(self.url, {"layout_mode": "grid"}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_back_to_the_grid_keeps_real_racks(self):
        self.grid.layout_mode = "free"
        self.grid.save()
        real = self.tile(self.rack("R1"), x=1.333, w=1.333, h=1.667)
        next_to = self.tile(self.rack("R2"), x=2.666, w=1.333, h=1.667)
        odd = self.tile(self.rack("R3"), x=8.4, w=1.2, h=2.2)
        r = self.client.post(self.url + "snap-all/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["moved"], r.json()["collisions"]), (1, []))
        for t in (real, next_to, odd):
            t.refresh_from_db()
        self.assertEqual((real.x, real.width, next_to.x), (1.333, 1.333, 2.666))
        self.assertEqual((odd.x, odd.width, odd.height), (8, 1, 2))

    def test_a_snapshot_keeps_the_real_size(self):
        self.tile(self.rack("R1"), x=5.333, y=4, w=1.333, h=1.667)
        r = self.client.post(self.url + "snapshot/", {
            "name": "Part", "mode": "copy", "crop": {"x": 4, "y": 3, "w": 6, "h": 5},
        }, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        t = FloorPlanTile.objects.get(floor_plan_id=r.json()["id"])
        self.assertEqual([round(v, 3) for v in (t.x, t.y, t.width, t.height)],
                         [1.333, 1, 1.333, 1.667])


class CallTests(RealSizeBase):
    def post(self, what, **body):
        return self.client.post(self.url + what + "/", body, format="json")

    def test_overlaps(self):
        a, b, _c = self.row(600, 800, None)
        got = self.client.get(self.url + "overlaps/").json()
        self.assertEqual(got["overlaps"], [{
            "tiles": [{"id": str(a.pk), "name": "R1"}, {"id": str(b.pk), "name": "R2"}],
            "overlap_mm": 100,
        }])
        self.assertEqual([t["name"] for t in got["other_size"]], ["R1", "R2"])
        self.assertEqual(
            [got["other_size"][1][k] for k in ("width", "real_width", "real_height")],
            [1, 1.333, 1.667],
        )

    def test_fit_to_size(self):
        t = self.row(800)[0]
        r = self.post("fit-to-size", tiles=[str(t.pk)], dry_run=True)
        self.assertEqual(r.json()["tiles"][0]["x"], 4.834)
        t.refresh_from_db()
        self.assertEqual(t.x, 5)
        self.assertEqual(self.post("fit-to-size", tiles=[str(t.pk)]).status_code, 200)
        t.refresh_from_db()
        self.assertEqual((t.x, t.y, t.width, t.height), (4.834, 4.167, 1.333, 1.667))
        plain = self.tile(self.rack("R9", None, None), x=12)
        self.assertEqual(self.post("fit-to-size", tiles=[str(plain.pk)]).status_code, 400)

    def test_line_up_the_row_of_one(self):
        a, b, c = self.row(600, 800, 800)
        far = self.tile(self.rack("FAR"), x=12, y=4)
        r = self.post("line-up", tiles=[str(b.pk)], dry_run=True)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual([t["name"] for t in r.json()["tiles"]], ["R1", "R2", "R3"])
        b.refresh_from_db()
        self.assertEqual(b.x, 6)
        self.assertEqual(self.post("line-up", tiles=[str(b.pk)], gap_mm=60).status_code, 200)
        for t in (a, b, c, far):
            t.refresh_from_db()
        self.assertEqual([t.x for t in (a, b, c, far)], [5, 6.1, 7.533, 12])
        self.assertEqual(self.client.get(self.url + "overlaps/").json()["overlaps"], [])

    def test_line_up_says_what_is_in_the_way(self):
        row = self.row(800, 800, 800)
        tt = FloorTileType.objects.create(tenant=self.tenant, name="CRAH", slug="crah")
        unit = self.tile(x=8, y=4, h=1, tile_type=tt, label="CRAH-1")
        FloorPlanWall.objects.create(
            floor_plan=self.grid, label="North", points=[[0, 0], [20, 0]]
        )
        r = self.post("line-up", tiles=[str(row[0].pk)], dry_run=True).json()
        self.assertEqual(r["in_the_way"], [{
            "kind": "tile", "id": str(unit.pk), "tile": str(row[2].pk), "name": "CRAH-1",
        }])
        # Nothing is written onto it, or past the plan's edge.
        r = self.post("line-up", tiles=[str(row[0].pk)])
        self.assertIn("CRAH-1 is in the way", r.content.decode())
        edge = [self.tile(self.rack(f"E{i}"), x=18 + i, y=0) for i in range(2)]
        r = self.post("line-up", tiles=[str(t.pk) for t in edge])
        self.assertEqual(r.status_code, 400)
        self.assertEqual(
            self.post("line-up", tiles=[str(t.pk) for t in edge], keep="end").status_code, 200
        )

    def test_bad_calls(self):
        a, b = self.row(800, 800)
        up = self.tile(self.rack("UP"), x=9, y=4, orientation=180)
        d = self.tile(Device.objects.create(tenant=self.tenant, name="sw", site=self.site), x=1)
        ids = [str(a.pk), str(b.pk)]
        for body in (
            {}, {"tiles": []}, {"tiles": ["nope"]}, {"tiles": [str(d.pk)]},
            {"tiles": ids, "keep": "left"}, {"tiles": ids, "gap_mm": -1},
            {"tiles": ids, "gap_mm": True}, {"tiles": [ids[0], str(up.pk)]},
        ):
            self.assertEqual(self.post("line-up", **body).status_code, 400, body)

    def test_devices_on_a_free_plan(self):
        mk = Manufacturer.objects.create(tenant=self.tenant, name="Example", slug="example")
        dt = DeviceType.objects.create(
            tenant=self.tenant, manufacturer=mk, model="Box", u_height=0,
            width_mm=900, depth_mm=600,
        )
        self.grid.layout_mode = "free"
        self.grid.save()
        made = [self.tile(Device.objects.create(
            tenant=self.tenant, name=f"D{i}", site=self.site, device_type=dt), x=2 + i, h=1)
            for i in range(2)]
        r = self.post("line-up", tiles=[str(made[0].pk)])
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual([t["x"] for t in r.json()["tiles"]], [2, 3.5])

    def test_rights_and_tenants(self):
        a, _b = self.row(800, 800)
        viewer = self._user("viewer", ["floorplan", "floorplantile", "rack"], ["view"])
        self._login(viewer)
        self.assertEqual(self.client.get(self.url + "overlaps/").status_code, 200)
        for call in ("line-up", "fit-to-size"):
            self.assertEqual(self.post(call, tiles=[str(a.pk)]).status_code, 403)
        editor = self._user("editor", ["floorplan"], ["view", "change"])
        self._grant(editor, ["floorplantile", "rack"], ["view"])
        self._login(editor)
        self.assertEqual(self.post("line-up", tiles=[str(a.pk)]).status_code, 200)
        theirs = FloorPlan.objects.create(
            tenant=self.tenant2, site=self.their_dev.site, name="Theirs",
            grid_width=5, grid_height=5,
        )
        for call in ("line-up", "fit-to-size"):
            r = self.client.post(f"/api/floor-plans/{theirs.pk}/{call}/", {}, format="json")
            self.assertEqual(r.status_code, 404)
        self.assertEqual(
            self.client.get(f"/api/floor-plans/{theirs.pk}/overlaps/").status_code, 404
        )
        other = self.tile(x=0, plan=theirs, link_kind="device", device=self.their_dev)
        self.assertEqual(self.post("line-up", tiles=[str(other.pk)]).status_code, 400)

    def test_a_hidden_rack_keeps_its_size_to_itself(self):
        """A rack of a site the editor may not view counts with its tile."""
        a, b = self.row(800, 800)
        hidden = self.tile(self.rack("SECRET", 1100, site=self.other_site), x=7, y=4)
        u = self._user("here", ["floorplan", "floorplantile"], ["view", "change"])
        perm = self._user("x", ["rack"], ["view"], sites=[self.site]).object_permissions.first()
        perm.users.add(u)
        self._login(u)
        got = self.client.get(self.url + "overlaps/").json()
        self.assertEqual([o["overlap_mm"] for o in got["overlaps"]], [200])
        self.assertNotIn("SECRET", json.dumps(got))
        r = self.post("line-up", tiles=[str(a.pk), str(b.pk), str(hidden.pk)]).json()
        self.assertEqual([t["width"] for t in r["tiles"]], [1.333, 1.333, 1])
        self.assertNotIn("SECRET", json.dumps(r))
        self.assertEqual(self.post("fit-to-size", tiles=[str(hidden.pk)]).status_code, 400)
