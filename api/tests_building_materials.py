"""Building materials (#648): the list, its starter rows, and what walls,
ceilings and the 3D scene take from them."""

from __future__ import annotations

import importlib

from django.apps import apps as django_apps

from audit.models import ChangeLogEntry
from auth_api.object_types import is_registered
from auth_api.site_paths import site_role_catalog_types

from .building_material_seeds import BUILTIN_MATERIALS, seed_builtin_materials
from .models import BuildingMaterial, FloorPlan, FloorPlanStack, FloorPlanWall
from .search_index import SPECS
from .tests_area_types import _Base

SEED = importlib.import_module("api.migrations.0341_seed_building_materials")


class _Materials(_Base):
    def setUp(self):
        super().setUp()
        self.concrete = BuildingMaterial.objects.create(
            tenant=self.tenant, name="Concrete", slug="concrete", texture="concrete",
            color="#a3a3a0", thickness_mm=200,
        )
        self.glass = BuildingMaterial.objects.create(
            tenant=self.tenant, name="Glass", slug="glass", texture="glass", thickness_mm=12,
        )
        self.foreign = BuildingMaterial.objects.create(
            tenant=self.tenant2, name="Concrete", slug="concrete",
        )
        self.stack = FloorPlanStack.objects.create(
            tenant=self.tenant, site=self.site, location=self.loc, name="House")
        self.plan.stack = self.stack
        self.plan.save()
        self.wall = FloorPlanWall.objects.create(
            floor_plan=self.plan, label="North", points=[[0, 0], [10, 0]])

    def _plan(self, **body):
        return self.client.patch(f"/api/floor-plans/{self.plan.id}/", body, format="json")

    def _wall(self, **body):
        return self.client.patch(f"/api/floor-plan-walls/{self.wall.id}/", body, format="json")

    def _scene(self, plan=None):
        r = self.client.get(f"/api/floor-plans/{(plan or self.plan).id}/scene/")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()


class CatalogTests(_Materials):
    def test_create_and_bad_values(self):
        r = self.client.post("/api/building-materials/", {
            "name": "Red brick", "texture": "brick", "color": "#A65A45", "thickness_mm": 110,
        }, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual((r.json()["slug"], r.json()["color"]), ("red-brick", "#a65a45"))
        for bad in ({"texture": "marble"}, {"color": "red"}, {"thickness_mm": 1},
                    {"thickness_mm": 6000}, {"name": "Concrete"}):
            with self.subTest(bad=bad):
                r = self.client.post(
                    "/api/building-materials/", {"name": "X", **bad}, format="json")
                self.assertEqual(r.status_code, 400)
                self.assertIn(next(iter(bad)), r.json())

    def test_tenant_picker_count_and_search(self):
        self.assertEqual(self.client.get(
            f"/api/building-materials/{self.foreign.id}/").status_code, 404)
        self._wall(material_id=str(self.concrete.id))
        rows = {r["name"]: r for r in
                self.client.get("/api/building-materials/").json()["results"]}
        self.assertEqual({k: v["wall_count"] for k, v in rows.items()},
                         {"Concrete": 1, "Glass": 0})
        pick = self.client.get(
            "/api/building-materials/?picker=1&search=gla").json()["results"]
        self.assertEqual([p["name"] for p in pick], ["Glass"])
        self.assertNotIn("wall_count", pick[0])

    def test_registered_and_logged(self):
        self.assertTrue(is_registered("buildingmaterial"))
        self.assertIn("buildingmaterial", SPECS)
        self.assertIn("buildingmaterial", site_role_catalog_types())
        self.client.patch(f"/api/building-materials/{self.glass.id}/",
                          {"thickness_mm": 20}, format="json")
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_type="api.buildingmaterial", object_id=self.glass.id, action="update",
        ).exists())

    def test_view_only_may_not_write(self):
        self._login(self._user("reader", ["buildingmaterial", "floorplan", "floorplanwall"],
                               ["view"]))
        self.assertEqual(self.client.get("/api/building-materials/").status_code, 200)
        self.assertEqual(self.client.post(
            "/api/building-materials/", {"name": "X"}, format="json").status_code, 403)
        self.assertEqual(self._wall(material_id=None).status_code, 403)


class SeedTests(_Materials):
    def test_the_migration_and_the_seeder_hold_the_same_rows(self):
        self.assertEqual(SEED.MATERIALS, BUILTIN_MATERIALS)
        keys = {k for k, _ in BuildingMaterial.TEXTURES}
        self.assertLessEqual({m[2] for m in BUILTIN_MATERIALS}, keys)

    def test_seeded_once(self):
        self.assertEqual(seed_builtin_materials(self.tenant), 0)
        BuildingMaterial.objects.filter(tenant=self.tenant).delete()
        SEED.forwards(django_apps, None)
        mine = BuildingMaterial.objects.filter(tenant=self.tenant)
        self.assertEqual(mine.count(), len(BUILTIN_MATERIALS))
        mine.filter(slug="wood").delete()
        SEED.forwards(django_apps, None)
        self.assertEqual(seed_builtin_materials(self.tenant), 0)
        self.assertFalse(mine.filter(slug="wood").exists())

    def test_a_new_tenant_gets_them(self):
        r = self.client.post("/api/tenants/", {
            "name": "New", "slug": "new", "org_id": str(self.tenant.org_id)}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(BuildingMaterial.objects.filter(tenant_id=r.json()["id"]).count(),
                         len(BUILTIN_MATERIALS))


class UseTests(_Materials):
    def test_wall_material_and_the_plans(self):
        self.assertIsNone(self._scene()["walls"][0]["material"])
        r = self._plan(wall_material_id=str(self.concrete.id))
        self.assertEqual(r.json()["wall_material"]["name"], "Concrete")
        wall = self._scene()["walls"][0]
        self.assertEqual((wall["material"]["texture"], wall["thickness_mm"]), ("concrete", 200))
        r = self._wall(material_id=str(self.glass.id))
        self.assertEqual(r.json()["material"], {
            "id": str(self.glass.id), "name": "Glass", "texture": "glass", "color": "",
            "thickness_mm": 12})
        self.assertEqual(self._scene()["walls"][0]["material"]["name"], "Glass")
        # Gone: the wall stands, made of what the plan says.
        self.client.delete(f"/api/building-materials/{self.glass.id}/")
        self.assertEqual(self._scene()["walls"][0]["material"]["name"], "Concrete")

    def test_ceiling(self):
        r = self._plan(ceiling_material_id=str(self.concrete.id), ceiling_color="#FFFFFF",
                       ceiling_thickness_mm=250)
        self.assertEqual(r.status_code, 200, r.content)
        plan = self._scene()["plan"]
        self.assertEqual(
            (plan["ceiling_material"]["name"], plan["ceiling_color"],
             plan["ceiling_thickness_mm"]), ("Concrete", "#ffffff", 250))
        for bad in ({"ceiling_color": "white"}, {"ceiling_thickness_mm": 2}):
            with self.subTest(bad=bad):
                self.assertEqual(self._plan(**bad).status_code, 400)

    def test_another_tenants_material_is_refused(self):
        theirs = str(self.foreign.id)
        self.assertIn("material_id", self._wall(material_id=theirs).json())
        for key in ("wall_material_id", "ceiling_material_id"):
            r = self._plan(**{key: theirs})
            self.assertEqual(r.status_code, 400)
            self.assertIn(key, r.json())

    def test_the_editors_save(self):
        r = self.client.post(f"/api/floor-plans/{self.plan.id}/bulk/", {"walls": {
            "create": [{"points": [[0, 2], [4, 2]], "material_id": str(self.glass.id)}],
            "update": [{"id": str(self.wall.id), "material_id": str(self.concrete.id)}],
        }}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual({w["material"]["name"] for w in r.json()["walls"]},
                         {"Concrete", "Glass"})

    def test_thickness_falls_back(self):
        from .mounting import wall_thickness_mm

        self.assertEqual(wall_thickness_mm(self.wall, self.plan), 100)
        self.plan.wall_material = self.concrete
        self.assertEqual(wall_thickness_mm(self.wall, self.plan), 200)
        self.wall.material = self.glass
        self.assertEqual(wall_thickness_mm(self.wall, self.plan), 12)
        self.wall.thickness_mm = 150
        self.assertEqual(wall_thickness_mm(self.wall, self.plan), 150)

    def test_copies_and_views_keep_them(self):
        from . import floor_plan_snapshots as snaps

        self._plan(wall_material_id=str(self.concrete.id), ceiling_color="#ffffff")
        self._wall(material_id=str(self.glass.id))
        r = self.client.post(f"/api/floor-plans/{self.plan.id}/clone/", {}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        copy = FloorPlan.objects.get(pk=r.json()["id"])
        self.assertEqual(copy.wall_material, self.concrete)
        self.assertEqual(copy.walls.get().material, self.glass)

        self.plan.refresh_from_db()
        view, _ = snaps.make_snapshot(
            self.plan, snaps.Crop(0, 0, 10, 10), name="Part", mode="view")
        self._plan(wall_material_id=str(self.glass.id))
        got = self.client.get(f"/api/floor-plans/{view.id}/").json()
        self.assertEqual(got["wall_material"]["name"], "Glass")
        r = self.client.patch(f"/api/floor-plans/{view.id}/",
                              {"wall_material_id": str(self.concrete.id)}, format="json")
        self.assertIn("wall_material_id", r.json())
        # Sent as it is, it is no change.
        r = self.client.patch(f"/api/floor-plans/{view.id}/",
                              {"wall_material_id": str(self.glass.id)}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def test_contents_reads_the_materials_at_once(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        def count():
            with CaptureQueriesContext(connection, ) as q:
                self.client.get(f"/api/floor-plans/{self.plan.id}/contents/")
                self._scene()
            return len(q)

        self._wall(material_id=str(self.concrete.id))
        count()
        one = count()
        for i in range(5):
            FloorPlanWall.objects.create(
                floor_plan=self.plan, points=[[0, i], [5, i]], material=self.glass)
        self.assertEqual(count(), one)
