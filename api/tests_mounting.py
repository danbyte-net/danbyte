"""Devices on a floor plan that hang on a wall, the ceiling or a tray
(api/mounting.py): what may go together, the worked-out height, trays moved
and deleted, copies of the plan, and the cable length at that end."""
from django.contrib.auth import get_user_model

from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant

from . import floor_plan_snapshots as snaps
from .cable_routing import PlanRouter
from .models import (
    Device,
    DeviceRole,
    FloorPlan,
    FloorPlanArea,
    FloorPlanCablePath,
    FloorPlanTile,
    FloorPlanTray,
    FloorTileType,
    Location,
    Room,
    Site,
)
from .mounting import moved_with_tray, nearest_on
from .tests_floorplan_cable_paths import _Plan

User = get_user_model()


class _Mounted(_Plan):
    """An access point on the plan of ``_Plan``, under its overhead tray
    (2700 mm; the ceiling is at 3000)."""

    def setUp(self):
        super().setUp()
        self.ap = Device.objects.create(tenant=self.tenant, name="ap-1", site=self.site)
        self.tile = FloorPlanTile.objects.create(
            floor_plan=self.plan, x=5, y=1, device=self.ap, link_kind="device",
        )

    def patch(self, body, tile=None):
        return self.client.patch(
            f"/api/floor-plan-tiles/{(tile or self.tile).id}/", body, format="json"
        )

    def ok(self, body, tile=None):
        r = self.patch(body, tile)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def refused(self, body, field, tile=None):
        r = self.patch(body, tile)
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn(field, r.json())
        return r.json()[field]

    def on_tray(self, **kw):
        return self.ok({"mount": "tray", "mount_tray_id": str(self.tray.id), **kw})


class MountingFieldTests(_Mounted):
    def test_a_tile_stands_on_the_floor(self):
        row = self.client.get(f"/api/floor-plan-tiles/{self.tile.id}/").json()
        self.assertEqual(row["mount"], "floor")
        self.assertIsNone(row["height_above_floor_mm"])

    def test_heights(self):
        self.assertEqual(self.ok({"mount": "ceiling"})["height_above_floor_mm"], 3000)
        self.assertEqual(self.ok({"mount_drop_mm": 500})["height_above_floor_mm"], 2500)
        row = self.on_tray()
        # The drop stays from the ceiling to the tray; the tray is 2700 up.
        self.assertEqual((row["mount_drop_mm"], row["height_above_floor_mm"]), (500, 2200))
        self.assertEqual(row["mount_tray"], str(self.tray.id))
        row = self.ok({"mount_side": "left"})
        self.assertEqual((row["mount_drop_mm"], row["height_above_floor_mm"]), (None, 2700))
        row = self.ok({"mount": "wall"})
        self.assertEqual((row["mount_tray"], row["mount_side"]), (None, "under"))
        self.assertEqual(row["height_above_floor_mm"], 2400)
        self.assertEqual(self.ok({"mount_height_mm": 1800})["height_above_floor_mm"], 1800)
        row = self.ok({"mount": "floor"})
        self.assertIsNone(row["mount_height_mm"])

    def test_it_follows_the_ceiling_and_the_tray(self):
        self.ok({"mount": "ceiling", "mount_drop_mm": 500})
        self.plan.ceiling_mm = 4000
        self.plan.save()
        self.assertEqual(self.ok({})["height_above_floor_mm"], 3500)
        self.on_tray()
        self.tray.elevation_mm = 2000
        self.tray.save()
        self.assertEqual(self.ok({})["height_above_floor_mm"], 1500)

    def test_only_what_fits_goes_together(self):
        self.refused({"mount": "wall", "mount_drop_mm": 100}, "mount_drop_mm")
        self.refused({"mount": "ceiling", "mount_height_mm": 100}, "mount_height_mm")
        self.refused({"mount": "ceiling", "mount_tray_id": str(self.tray.id)}, "mount_tray_id")
        self.refused({"mount": "ceiling", "mount_side": "left"}, "mount_side")
        self.refused({"mount": "tray"}, "mount_tray_id")
        self.refused({"mount_tilt": 10}, "mount_tilt")
        self.refused({
            "mount": "tray", "mount_tray_id": str(self.tray.id),
            "mount_side": "left", "mount_drop_mm": 100,
        }, "mount_drop_mm")

    def test_never_through_the_floor(self):
        self.assertIn("3000", str(self.refused(
            {"mount": "ceiling", "mount_drop_mm": 3001}, "mount_drop_mm")))
        self.refused({
            "mount": "tray", "mount_tray_id": str(self.tray.id), "mount_drop_mm": 2701,
        }, "mount_drop_mm")
        self.refused({"mount": "wall", "mount_height_mm": 3001}, "mount_height_mm")
        under = FloorPlanTray.objects.create(
            floor_plan=self.plan, name="UF", level="underfloor", points=[[0, 1], [9, 1]])
        self.refused({"mount": "tray", "mount_tray_id": str(under.id)}, "mount_tray_id")

    def test_a_tray_lowered_since_does_not_stop_an_edit(self):
        self.on_tray(mount_drop_mm=2000)
        self.tray.elevation_mm = 1000
        self.tray.save()
        row = self.ok({"label": "AP", "mount": "tray", "mount_tray_id": str(self.tray.id),
                       "mount_drop_mm": 2000})
        self.assertEqual(row["height_above_floor_mm"], 0)

    def test_racks_and_zones_stand_on_the_floor(self):
        self.refused({"mount": "ceiling"}, "mount", self.tile_a)
        zone = FloorTileType.objects.create(
            tenant=self.tenant, name="Aisle", slug="aisle", is_zone=True)
        t = FloorPlanTile.objects.create(floor_plan=self.plan, tile_type=zone, x=20, y=2)
        self.refused({"mount": "ceiling"}, "mount", t)

    def test_the_tray_is_on_the_same_plan_and_in_the_tenant(self):
        other = FloorPlan.objects.create(tenant=self.tenant, location=self.loc, name="Other")
        t = FloorPlanTray.objects.create(floor_plan=other, name="T", points=[[0, 0], [1, 0]])
        self.refused({"mount": "tray", "mount_tray_id": str(t.id)}, "mount_tray_id")
        b = Tenant.objects.create(org=Organization.objects.create(name="B", slug="b"),
                                  name="B", slug="b")
        site = Site.objects.create(tenant=b, name="S")
        loc = Location.objects.create(tenant=b, site=site, name="L", slug="l")
        plan = FloorPlan.objects.create(tenant=b, location=loc, name="P")
        t = FloorPlanTray.objects.create(floor_plan=plan, name="T", points=[[0, 0], [1, 0]])
        self.assertIn("does not exist", str(
            self.refused({"mount": "tray", "mount_tray_id": str(t.id)}, "mount_tray_id")))
        # A mounted tile cannot leave for another plan without its tray.
        self.on_tray()
        self.refused({"floor_plan_id": str(other.id)}, "mount_tray_id")

    def test_a_role_and_a_tile_type_suggest_a_mounting(self):
        r = self.client.post("/api/device-roles/", {
            "name": "Access point", "slug": "ap", "default_mount": "ceiling",
        }, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["default_mount"], "ceiling")
        self.ap.role = DeviceRole.objects.get(slug="ap")
        self.ap.save()
        rows = self.client.get(
            f"/api/floor-plans/{self.plan.id}/placeable/?include_here=1&q=ap-1").json()
        rows = rows.get("results", rows) if isinstance(rows, dict) else rows
        self.assertEqual(rows[0]["role"]["default_mount"], "ceiling")
        r = self.client.post("/api/floor-tile-types/", {
            "name": "Camera", "slug": "camera", "default_mount": "tray",
        }, format="json")
        self.assertEqual(r.status_code, 400)


class TrayTests(_Mounted):
    def test_the_device_moves_with_its_tray(self):
        self.on_tray()
        r = self.client.patch(f"/api/floor-plan-trays/{self.tray.id}/",
                              {"points": [[0, 4], [11, 4]]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.tile.refresh_from_db()
        self.assertEqual((self.tile.x, self.tile.y), (5, 4))

    def test_a_save_that_places_the_tile_itself_does_not_move_it_twice(self):
        self.on_tray()
        r = self.bulk({
            "tiles": {"update": [{"id": str(self.tile.id), "y": 4}]},
            "trays": {"update": [{"id": str(self.tray.id), "points": [[0, 4], [11, 4]]}]},
        })
        self.assertEqual(r.status_code, 200, r.content)
        self.tile.refresh_from_db()
        self.assertEqual(self.tile.y, 4)

    def test_along_the_tray(self):
        self.assertEqual(nearest_on([[0, 0], [10, 0]], (4, 3)), (0, 0.4, (4.0, 0.0)))
        # Stretched: the same share of the segment, as far off it as before.
        self.assertEqual(moved_with_tray([[0, 0], [10, 0]], [[0, 0], [20, 0]], (4, 1)), (8, 1))
        # A bend added: the nearest place on the tray as it is now.
        self.assertEqual(
            moved_with_tray([[0, 0], [10, 0]], [[0, 0], [5, 0], [5, 9]], (4, 0)), (4, 0))

    def test_a_deleted_tray_leaves_its_devices_up(self):
        self.on_tray(mount_drop_mm=200)
        r = self.client.delete(f"/api/floor-plan-trays/{self.tray.id}/")
        self.assertEqual(r.status_code, 204)
        row = self.ok({})
        self.assertEqual(
            (row["mount"], row["mount_tray"], row["mount_drop_mm"], row["height_above_floor_mm"]),
            ("ceiling", None, 500, 2500),
        )

    def test_a_deleted_plan_takes_both(self):
        self.on_tray()
        self.plan.delete()
        self.assertFalse(FloorPlanTile.objects.filter(pk=self.tile.pk).exists())

    def test_one_save_makes_a_tray_and_hangs_a_device_on_it(self):
        r = self.bulk({
            "tiles": {"create": [{"x": 7, "y": 6, "tile_type_id": str(self.tt.id),
                                  "mount": "tray", "mount_tray_id": "new-1"}]},
            "trays": {"create": [{"key": "new-1", "name": "New", "points": [[6, 6], [9, 6]]}]},
        })
        self.assertEqual(r.status_code, 200, r.content)
        tray = FloorPlanTray.objects.get(name="New")
        self.assertEqual(tray.mounted_tiles.count(), 1)

    def test_one_save_deletes_a_tray_its_device_leaves(self):
        self.on_tray()
        r = self.bulk({
            "tiles": {"update": [{"id": str(self.tile.id), "mount": "wall"}]},
            "trays": {"delete": [str(self.tray.id)]},
        })
        self.assertEqual(r.status_code, 200, r.content)
        self.tile.refresh_from_db()
        self.assertEqual((self.tile.mount, self.tile.mount_tray_id), ("wall", None))


class CopyTests(_Mounted):
    def test_a_copied_plan_hangs_the_device_on_its_own_tray(self):
        self.on_tray(mount_drop_mm=200, mount_tilt=15)
        r = self.client.post(f"/api/floor-plans/{self.plan.id}/clone/")
        self.assertEqual(r.status_code, 201, r.content)
        t = FloorPlanTile.objects.get(floor_plan_id=r.json()["id"], device=self.ap)
        self.assertEqual((t.mount, t.mount_drop_mm, t.mount_tilt), ("tray", 200, 15))
        self.assertEqual(str(t.mount_tray.floor_plan_id), r.json()["id"])

    def copy(self, *crop):
        dst = FloorPlan.objects.create(tenant=self.tenant, location=self.loc, name="Copy")
        snaps.copy_contents(self.plan, dst, snaps.Crop(*crop))
        return dst.tiles.get(device=self.ap)

    def test_a_cropped_copy(self):
        self.on_tray(mount_drop_mm=200)
        t = self.copy(3, 0, 5, 5)
        self.assertEqual(t.mount_tray.name, "OH-1")
        self.assertNotEqual(t.mount_tray_id, self.tray.pk)

    def test_a_cropped_copy_without_the_tray(self):
        self.on_tray(mount_drop_mm=200)
        FloorPlanTile.objects.filter(pk=self.tile.pk).update(y=8)
        t = self.copy(3, 6, 5, 5)
        self.assertEqual((t.mount, t.mount_tray_id, t.mount_drop_mm), ("ceiling", None, 500))


class PlanTests(_Mounted):
    def test_the_scene_carries_the_mounting(self):
        self.on_tray(mount_drop_mm=200)
        r = self.client.get(f"/api/floor-plans/{self.plan.id}/scene/").json()
        t = next(t for t in r["tiles"] if t["id"] == str(self.tile.id))
        self.assertEqual(
            (t["mount"], t["mount_tray"], t["mount_drop_mm"], t["height_above_floor_mm"]),
            ("tray", str(self.tray.id), 200, 2500),
        )

    def test_the_scene_names_a_camera_by_its_role(self):
        def camera():
            r = self.client.get(f"/api/floor-plans/{self.plan.id}/scene/").json()
            return next(t for t in r["tiles"] if t["id"] == str(self.tile.id))["has_fov"]

        self.assertFalse(camera())
        self.ap.role = DeviceRole.objects.create(
            tenant=self.ap.tenant, name="Camera", slug="camera", has_fov=True)
        self.ap.save()
        self.assertTrue(camera())

    def test_a_hanging_device_never_overlaps(self):
        FloorPlanTile.objects.filter(pk=self.tile.pk).update(x=10, y=2)
        r = self.client.post(f"/api/floor-plans/{self.plan.id}/snap-all/",
                             {"dry_run": True}, format="json").json()
        self.assertEqual(len(r["collisions"]), 2)
        self.ok({"mount": "ceiling"})
        r = self.client.post(f"/api/floor-plans/{self.plan.id}/snap-all/",
                             {"dry_run": True}, format="json").json()
        self.assertEqual(r["collisions"], [])

    def test_the_cable_runs_along_the_pole(self):
        cable = self._cable("C-ap", self.ap, self.dev_b)

        def drop(**kw):
            return PlanRouter(self.plan, **kw).route(cable)["drop_a_mm"]

        self.ok({"mount": "ceiling"})
        self.assertEqual(drop(), 300)  # ceiling 3000 down to the tray at 2700
        self.ok({"mount_drop_mm": 500})
        self.assertEqual(drop(), 800)  # and up the pole first
        self.on_tray()
        self.assertEqual(drop(), 500)
        self.ok({"mount_side": "right"})
        self.assertEqual(drop(), 0)
        # A draft's mounting, not saved yet.
        self.assertEqual(drop(positions={str(self.tile.id): {
            "mount": "ceiling", "mount_side": "under", "mount_drop_mm": 100,
            "mount_tray_id": None,
        }}), 400)

    def test_a_new_height_makes_the_route_out_of_date(self):
        cable = self._cable("C-ap", self.ap, self.dev_b)
        self.on_tray()
        path = self.store(cable)
        self.ok({"label": "x"})
        path.refresh_from_db()
        self.assertFalse(path.stale)
        self.ok({"mount_drop_mm": 500})
        path.refresh_from_db()
        self.assertTrue(path.stale)
        FloorPlanCablePath.objects.filter(pk=path.pk).update(stale=False, tray_order=[])
        self.tray.elevation_mm = 2000
        self.tray.save()
        path.refresh_from_db()
        self.assertTrue(path.stale)

    def test_the_report_says_where_it_hangs(self):
        from .floor_plan_report import _mounting

        self.on_tray(mount_drop_mm=200)
        self.tile.refresh_from_db()
        self.assertEqual(_mounting(self.tile), "OH-1, 2500 mm")


class DeviceFormMountingTests(_Mounted):
    """What the device form asks and writes: where the device is placed, its
    mounting through the plan, and the tile once it goes into a rack."""

    def as_user(self, *grants):
        user = User.objects.create_user("eve", password="x")
        UserProfile.objects.create(user=user).tenants.add(self.tenant)
        for slug, actions, sites in grants:
            perm = ObjectPermission.objects.create(
                name=f"{slug}-{'-'.join(actions)}", object_types=[slug], actions=list(actions),
            )
            perm.users.add(user)
            perm.tenants.add(self.tenant)
            perm.sites.set(sites)
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def placed(self):
        r = self.client.get(f"/api/floor-plan-tiles/?device={self.ap.id}")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["results"]

    def save(self, **body):
        return self.client.post(
            f"/api/floor-plans/{self.plan.id}/bulk/",
            {"tiles": {"update": [{"id": str(self.tile.id), **body}]}}, format="json",
        )

    def test_a_refusal_names_the_field(self):
        r = self.save(mount="ceiling", mount_drop_mm=3500)
        self.assertEqual(r.status_code, 400)
        self.assertIn("mount_drop_mm", r.json())

    def test_changing_the_plan_is_what_it_takes(self):
        view = ("view",)
        self.as_user(("device", ("view", "change"), []), ("floorplan", view, []),
                     ("floorplantile", view, []))
        self.assertEqual(len(self.placed()), 1)
        self.assertEqual(self.save(mount="ceiling").status_code, 403)
        plan = self.client.get(f"/api/floor-plans/{self.plan.id}/").json()
        self.assertFalse(plan["permissions"]["change"])
        # The device itself still saves.
        r = self.client.patch(f"/api/devices/{self.ap.id}/", {"serial_number": "S1"},
                              format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.tile.refresh_from_db()
        self.assertEqual(self.tile.mount, "floor")

    def test_with_the_plan_it_is_written_and_logged(self):
        from audit.models import ChangeLogEntry

        self.as_user(("floorplan", ("view", "change"), []), ("floorplantile", ("view",), []))
        self.assertEqual(self.save(mount="ceiling").status_code, 200)
        self.tile.refresh_from_db()
        self.assertEqual(self.tile.mount, "ceiling")
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_id=str(self.tile.pk), user_name="eve").exists())

    def test_a_plan_at_another_site_or_tenant_is_out_of_reach(self):
        other = Site.objects.create(tenant=self.tenant, name="RTM")
        self.as_user(("floorplan", ("view", "change"), [other]), ("device", ("view",), []),
                     ("floorplantile", ("view",), []))
        self.assertEqual(self.save(mount="ceiling").status_code, 404)
        t2 = Tenant.objects.create(org=self.org, name="T2", slug="t2")
        self.plan.tenant = t2
        self.plan.save()
        User.objects.filter(username="eve").update(is_superuser=True)
        self.assertEqual(self.save(mount="ceiling").status_code, 404)
        self.assertEqual(self.placed(), [])

    def test_a_tray_of_another_plan_or_tenant_is_refused(self):
        t2 = Tenant.objects.create(org=self.org, name="T2", slug="t2")
        away = Site.objects.create(tenant=t2, name="S")
        for tenant, loc in (
            (self.tenant, self.loc),
            (t2, Location.objects.create(tenant=t2, site=away, name="L", slug="l")),
        ):
            plan = FloorPlan.objects.create(tenant=tenant, location=loc, name="Other")
            tray = FloorPlanTray.objects.create(
                floor_plan=plan, name="T", points=[[0, 0], [1, 0]])
            r = self.save(mount="tray", mount_tray_id=str(tray.id))
            self.assertEqual(r.status_code, 400, r.content)
            self.assertIn("mount_tray_id", r.json())
        self.tile.refresh_from_db()
        self.assertEqual((self.tile.mount, self.tile.mount_tray_id), ("floor", None))

    def test_the_location_and_room_are_the_sites_own(self):
        t2 = Tenant.objects.create(org=self.org, name="T2", slug="t2")
        url = f"/api/devices/{self.ap.id}/"
        for tenant in (self.tenant, t2):
            site = Site.objects.create(tenant=tenant, name="RTM")
            loc = Location.objects.create(tenant=tenant, site=site, name="L", slug="l")
            room = Room.objects.create(tenant=tenant, location=loc, name="R", slug="r")
            for body in ({"location_id": str(loc.id)}, {"room_id": str(room.id)}):
                r = self.client.patch(url, body, format="json")
                self.assertEqual(r.status_code, 400, (tenant.name, body, r.content))
                self.assertEqual(list(r.json()), list(body))
                new = self.client.post("/api/devices/", {
                    "name": "ap-2", "site_id": str(self.site.id), **body}, format="json")
                self.assertEqual(new.status_code, 400, (tenant.name, body, new.content))
        self.ap.refresh_from_db()
        self.assertEqual((self.ap.location_id, self.ap.room_id), (None, None))

    def test_a_tray_outside_the_room_is_allowed(self):
        """The room narrows the list on the form. It is no rule."""
        room = Room.objects.create(
            tenant=self.tenant, location=self.loc, name="R", slug="r")
        FloorPlanArea.objects.create(
            floor_plan=self.plan, room=room, x=20, y=10, width=4, height=4)
        self.ap.location, self.ap.room = self.loc, room
        self.ap.save()
        r = self.save(mount="tray", mount_tray_id=str(self.tray.id))
        self.assertEqual(r.status_code, 200, r.content)

    def test_the_plan_picker_says_the_location(self):
        FloorPlan.objects.create(tenant=self.tenant, site=self.site, name="Whole site")
        r = self.client.get(f"/api/floor-plans/?picker=1&site={self.site.id}")
        self.assertEqual({p["name"]: p["location_id"] for p in r.json()["results"]},
                         {"Hall A": str(self.loc.id), "Whole site": None})

    def test_a_plan_the_reader_may_not_view_is_not_named(self):
        self.as_user(("device", ("view",), []), ("floorplantile", ("view",), []))
        self.assertEqual(self.placed(), [])

    def test_a_device_put_in_a_rack_leaves_the_plan(self):
        from audit.models import ChangeLogEntry

        self.as_user(("device", ("view", "change"), []), ("rack", ("view",), []))
        r = self.client.patch(f"/api/devices/{self.ap.id}/",
                              {"rack_id": str(self.rack_a.id)}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(self.ap.floor_tiles.exists())
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_id=str(self.tile.pk), action="delete").exists())

    def test_a_tile_with_a_type_stays_without_its_device(self):
        kind = FloorTileType.objects.create(tenant=self.tenant, name="AP", slug="ap")
        self.tile.tile_type = kind
        self.tile.save()
        self.ap.rack = self.rack_a
        self.ap.save()
        self.tile.refresh_from_db()
        self.assertEqual((self.tile.device_id, self.tile.link_kind), (None, ""))

    def test_other_edits_leave_the_tile_alone(self):
        self.ap.serial_number = "S2"
        self.ap.save()
        self.assertTrue(self.ap.floor_tiles.exists())
        # Drawn on its own although it is in a rack: an edit keeps it.
        self.ap.rack = self.rack_a
        self.ap.save()
        FloorPlanTile.objects.create(
            floor_plan=self.plan, x=8, y=8, device=self.ap, link_kind="device")
        self.ap.position = 3
        self.ap.save()
        self.assertTrue(self.ap.floor_tiles.exists())
