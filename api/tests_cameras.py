"""Cameras (api/cameras.py): a type's lenses from its YAML, the joints and
lenses of a 3D model, the aim of one on a floor plan - its limits, bulk saves
and copies - and its pose on the device's page."""
import math

import yaml
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase

from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant

from . import floor_plan_snapshots as snaps
from .cameras import camera_doc, camera_of, normalise
from .device_library import export_bundle
from .devicetype_import import import_devicetype_yaml
from .model_3d import validate_glb
from .model_anchors import far_mismatches, scan
from .model_pack import apply_camera
from .model_pack_check import field_findings
from .models import (
    Device,
    DeviceRole,
    DeviceType,
    FloorPlan,
    FloorPlanTile,
    FloorPlanWall,
    Rack,
    Site,
)
from .tests_model_anchors import OUT_FRONT, model
from .tests_mounting import _Mounted

LENS = {"lenses": [{"name": "1", "fov_h": 130, "fov_v": 72}]}


def joint(name, axis, lo, hi, rest=0.0, *, children, at=(0, 0, 0), **extra):
    return {
        "name": f"joint:{name}", "translation": list(at), "children": children,
        "extras": {"danbyte_axis": axis, "danbyte_min": lo, "danbyte_max": hi,
                   "danbyte_rest": rest, **extra},
    }


def dome(*, pan=True, tilt=60.0, endless=False) -> bytes:
    """A mini dome: a unit body with the joints inside a part that moves, as
    a cover that clips off with the camera in it."""
    nodes = [
        {"name": "body", "mesh": "Metal"},
        {"name": "fov", "translation": [0, 0, 0.1], "rotation": OUT_FRONT,
         "extras": {"danbyte_fov_h": 110.0, "danbyte_fov_v": 60.0}},
        joint("roll", "z", -95.0, 95.0, children=[1]),
        joint("tilt", "x", 0.0, tilt, 45.0, children=[2], at=(0, 0, 0.3)),
        joint("pan", "z", -180.0, 180.0, children=[3], danbyte_endless=endless)
        if pan else {"name": "Yoke", "children": [3]},
        {"name": "part:Camera", "children": [4]},
    ]
    return model(nodes)


def anchors_of(data: bytes) -> tuple[dict, list[str]]:
    return scan(validate_glb(data))


class LensBlockTests(SimpleTestCase):
    def refused(self, raw) -> str:
        with self.assertRaises(ValidationError) as e:
            normalise(raw)
        return " ".join(e.exception.messages)

    def test_the_stored_shape(self):
        self.assertEqual(normalise({"lenses": [{"fov_h": 130.0, "fov_v": 72.04}]}),
                         {"lenses": [{"name": "1", "fov_h": 130, "fov_v": 72}]})
        for empty in (None, {}, {"lenses": []}):
            self.assertIsNone(normalise(empty))
        zoom = {"name": "1", "fov_h": 60, "fov_v": 34, "fov_h_tele": 5, "fov_v_tele": 3}
        self.assertEqual(normalise({"lenses": [zoom]}), {"lenses": [zoom]})

    def test_what_it_refuses(self):
        self.assertIn("zoom", self.refused({"lenses": [], "zoom": 3}))
        self.assertIn("focal", self.refused(
            {"lenses": [{"name": "1", "fov_h": 1, "fov_v": 1, "focal": 2}]}))
        self.assertIn("fov_v", self.refused({"lenses": [{"fov_h": 90}]}))
        for wrong in (0, 361, "90", True, float("nan")):
            self.assertIn("fov_h", self.refused({"lenses": [{"fov_h": wrong, "fov_v": 9}]}))
        self.assertIn("twice", self.refused({"lenses": [
            {"name": "a", "fov_h": 9, "fov_v": 9}, {"name": "a", "fov_h": 9, "fov_v": 9}]}))
        self.assertIn("together", self.refused(
            {"lenses": [{"fov_h": 90, "fov_v": 50, "fov_h_tele": 9}]}))
        self.assertIn("wider", self.refused(
            {"lenses": [{"fov_h": 90, "fov_v": 50, "fov_h_tele": 95, "fov_v_tele": 9}]}))
        self.refused([1])
        self.refused({"lenses": "x"})

    def test_the_pack_checker_reads_it(self):
        self.assertEqual(field_findings("device-type", {"camera": LENS}), [])
        level, message = field_findings("device-type", {"camera": {"lens": 1}})[0]
        self.assertEqual(level, "error")
        self.assertIn("lens", message)
        self.assertEqual(field_findings("module-type", {"camera": LENS})[0][0], "warning")


class ModelTests(SimpleTestCase):
    def test_joints_and_lens_inside_a_part(self):
        a, warnings = anchors_of(dome())
        self.assertEqual(warnings, [])
        self.assertEqual(list(a["joints"]), ["roll", "tilt", "pan"])
        tilt = a["joints"]["tilt"]
        self.assertEqual((tilt["p"], tilt["a"], tilt["axis"]), ([0, 0, 0.3], [1, 0, 0], "x"))
        self.assertEqual((tilt["min"], tilt["max"], tilt["rest"]), (0, 60, 45))
        self.assertFalse(a["joints"]["pan"]["endless"])
        lens = a["lenses"]["1"]
        self.assertEqual((lens["p"], lens["h"], lens["v"]), ([0, 0, 0.4], 110, 60))
        self.assertEqual([round(x) for x in lens["n"]], [0, 0, 1])
        self.assertEqual([round(x) for x in lens["u"]], [0, 1, 0])
        self.assertIn("Camera", a["parts"])

    def test_a_model_without_them_has_no_keys(self):
        a, _ = anchors_of(model([{"name": "body", "mesh": "Metal"}]))
        self.assertNotIn("joints", a)
        self.assertNotIn("lenses", a)

    def test_what_it_warns_about(self):
        lens = {"name": "fov", "rotation": OUT_FRONT}
        for nodes, word in (
            ([lens, joint("zoom", "z", 0, 1, children=[0])], "joint:zoom"),
            ([lens, joint("pan", "w", 0, 1, children=[0])], "danbyte_axis"),
            ([lens, joint("pan", "z", 9, 1, children=[0])], "danbyte_min"),
            ([lens, joint("pan", "z", 0, 9, 20, children=[0])], "danbyte_rest"),
            ([lens, joint("pan", "z", 0, 9, children=[])], "fov:1"),
            ([lens, joint("pan", "z", 0, 9, children=[]),
              joint("tilt", "x", 0, 9, children=[0])], "joint:tilt"),
        ):
            warnings = anchors_of(model(nodes))[1]
            self.assertTrue(any(word in w for w in warnings), (word, warnings))

    def test_a_far_model_turns_as_the_full_one(self):
        near, _ = anchors_of(dome())
        self.assertEqual(far_mismatches(near, anchors_of(dome())[0]), [])
        self.assertIn("The far model's joint:tilt turns differently.",
                      far_mismatches(near, anchors_of(dome(tilt=70.0))[0]))
        self.assertIn("The far model has no joint:pan.",
                      far_mismatches(near, anchors_of(dome(pan=False))[0]))

    def test_what_a_view_gets(self):
        dt = DeviceType(name="Dome", camera=LENS, model_3d="x.glb")
        self.assertEqual(camera_doc(dt, None), {
            "bounds": None, "fit": "auto", "joints": [], "lenses": [{
                "name": "1", "h": 130, "v": 72, "h_tele": None, "v_tele": None,
                "p": None, "n": None, "u": None}]})
        dt.model_anchors = anchors_of(dome())[0]
        doc = camera_doc(dt, dt)
        self.assertEqual(doc["bounds"], [1, 1, 1])
        self.assertEqual([j["name"] for j in doc["joints"]], ["pan", "tilt", "roll"])
        # The YAML's degrees, at the model's place; the front is -Z there.
        lens = doc["lenses"][0]
        self.assertEqual((lens["h"], lens["v"]), (130, 72))
        self.assertAlmostEqual(lens["p"][2], 0.1)
        self.assertEqual([round(x) for x in lens["n"]], [0, 0, -1])
        # Without the YAML, the model's own.
        dt.camera = None
        self.assertEqual(camera_doc(dt, dt)["lenses"][0]["h"], 110)
        self.assertIsNone(camera_doc(DeviceType(name="Switch"), None))



class _Camera(_Mounted):
    def setUp(self):
        super().setUp()
        self.role = DeviceRole.objects.create(
            tenant=self.tenant, name="Camera", slug="camera", has_fov=True)
        self.dt = DeviceType.objects.create(
            tenant=self.tenant, name="Dome", camera=LENS, u_height=0, model_3d="x.glb",
            model_anchors=anchors_of(dome())[0])
        self.ap.role, self.ap.device_type = self.role, self.dt
        self.ap.save()

    def allow(self, user, types):
        """``user`` may view ``types`` and nothing else."""
        ObjectPermission.objects.filter(users=user).delete()
        perm = ObjectPermission.objects.create(name="v", object_types=types, actions=["view"])
        perm.users.add(user)
        perm.tenants.add(self.tenant)


class AimTests(_Camera):
    def test_a_role_and_a_lens_make_a_camera(self):
        r = self.client.get(f"/api/floor-plans/{self.plan.id}/contents/").json()
        linked = next(t for t in r["tiles"] if t["id"] == str(self.tile.id))["linked"]
        self.assertTrue(linked["role"]["has_fov"])
        self.assertEqual(linked["camera"], camera_of(self.ap))
        r = self.client.get(f"/api/floor-plans/{self.plan.id}/scene/").json()
        t = next(t for t in r["tiles"] if t["id"] == str(self.tile.id))
        self.assertTrue(t["has_fov"])
        self.assertEqual(t["device"]["camera"], camera_of(self.ap))
        self.assertIsNone(t["aim_tilt"])

    def test_the_picker_says_what_a_camera_sees(self):
        r = self.client.get(f"/api/floor-plans/{self.plan.id}/placeable/?kind=device").json()
        row = next(d for d in r["results"] if d["id"] == str(self.ap.id))
        self.assertTrue(row["role"]["has_fov"])
        self.assertEqual(row["camera"], camera_of(self.ap))

    def test_a_hidden_device_tells_nothing_of_its_camera(self):
        user = User.objects.create_user("sam", "sam@example.com", "x")
        UserProfile.objects.create(user=user).tenants.add(self.tenant)
        self.allow(user, ["floorplan", "floorplantile"])
        self.login(user)
        r = self.client.get(f"/api/floor-plans/{self.plan.id}/contents/").json()
        linked = next(t for t in r["tiles"] if t["id"] == str(self.tile.id))["linked"]
        self.assertTrue(linked["hidden"])
        self.assertNotIn("camera", linked)

    def test_limits(self):
        row = self.ok({"aim_pan": 12.34, "aim_tilt": 30, "aim_roll": -95})
        self.assertEqual((row["aim_pan"], row["aim_tilt"], row["aim_roll"]), (12.3, 30, -95))
        self.assertIn("0 and 60", str(self.refused({"aim_tilt": 61}, "aim_tilt")))
        self.refused({"aim_pan": 181}, "aim_pan")
        self.refused({"aim_tilt": "x"}, "aim_tilt")
        self.assertIsNone(self.ok({"aim_tilt": None})["aim_tilt"])

    def test_a_camera_put_in_a_rack_leaves_no_aim_behind(self):
        self.tile.tile_type, self.tile.aim_tilt = self.tt, 30
        self.tile.save()
        self.ap.rack = Rack.objects.create(
            tenant=self.tenant, site=self.ap.site, name="R9", u_height=42)
        self.ap.save()
        self.tile.refresh_from_db()
        self.assertIsNone(self.tile.device_id)
        self.assertIsNone(self.tile.aim_tilt)

    def test_an_endless_joint_goes_round(self):
        self.dt.model_anchors = anchors_of(dome(endless=True))[0]
        self.dt.save()
        self.assertEqual(self.ok({"aim_pan": 190})["aim_pan"], -170)

    def test_only_the_joints_the_model_has(self):
        self.dt.model_anchors = anchors_of(dome(pan=False))[0]
        self.dt.save()
        self.refused({"aim_pan": 5}, "aim_pan")
        self.ok({"aim_tilt": 5})
        other = Device.objects.create(tenant=self.tenant, name="ap-2", site=self.site)
        t = FloorPlanTile.objects.create(
            floor_plan=self.plan, x=8, y=8, device=other, link_kind="device")
        self.refused({"aim_tilt": 5}, "aim_tilt", tile=t)

    def test_a_changed_model_does_not_stop_an_edit(self):
        self.ok({"aim_tilt": 60})
        self.dt.model_anchors = anchors_of(dome(tilt=30.0))[0]
        self.dt.save()
        self.assertEqual(self.ok({"aim_tilt": 60, "label": "x"})["aim_tilt"], 60)
        self.refused({"aim_tilt": 59}, "aim_tilt")

    def test_another_device_starts_at_rest(self):
        self.ok({"aim_tilt": 20})
        other = Device.objects.create(tenant=self.tenant, name="ap-2", site=self.site)
        row = self.ok({"link_kind": "device", "link_id": str(other.id)})
        self.assertIsNone(row["aim_tilt"])

    def test_bulk_saves_all_or_none(self):
        update = {"id": str(self.tile.id), "mount": "ceiling", "aim_tilt": 10}
        r = self.bulk({"tiles": {"update": [update]}})
        self.assertEqual(r.status_code, 200, r.content)
        self.tile.refresh_from_db()
        self.assertEqual((self.tile.mount, self.tile.aim_tilt), ("ceiling", 10))
        r = self.bulk({"tiles": {"update": [{**update, "mount": "wall", "aim_tilt": 99}]}})
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn("aim_tilt", r.content.decode())
        self.tile.refresh_from_db()
        self.assertEqual((self.tile.mount, self.tile.aim_tilt), ("ceiling", 10))

    def test_copies_keep_the_aim(self):
        self.ok({"mount": "ceiling", "aim_pan": -30, "aim_tilt": 10, "aim_roll": 5})
        r = self.client.post(f"/api/floor-plans/{self.plan.id}/clone/")
        t = FloorPlanTile.objects.get(floor_plan_id=r.json()["id"], device=self.ap)
        self.assertEqual((t.aim_pan, t.aim_tilt, t.aim_roll), (-30, 10, 5))
        dst = FloorPlan.objects.create(tenant=self.tenant, location=self.loc, name="Copy")
        snaps.copy_contents(self.plan, dst, snaps.Crop(3, 0, 5, 5))
        self.assertEqual(dst.tiles.get(device=self.ap).aim_pan, -30)

    def test_another_tenant_cannot_aim_it(self):
        other = Tenant.objects.create(
            org=Organization.objects.create(name="P", slug="p"), name="U", slug="u")
        tile = FloorPlanTile.objects.create(
            floor_plan=FloorPlan.objects.create(tenant=other, name="Theirs", site=Site.objects.create(
                tenant=other, name="BER")),
            x=1, y=1, device=self.ap, link_kind="device")
        self.assertEqual(self.patch({"aim_tilt": 5}, tile).status_code, 404)


class DevicePageTests(_Camera):
    def pose(self):
        r = self.client.get(f"/api/devices/{self.ap.id}/")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()["floor_pose"]

    def test_the_pose_is_the_plans(self):
        self.ok({"mount": "ceiling", "mount_drop_mm": 300, "aim_tilt": 10})
        self.assertEqual(self.pose(), {
            "mount": "ceiling", "mount_side": "under", "mount_drop_mm": 300, "mount_tilt": 0,
            "aim_pan": None, "aim_tilt": 10, "aim_roll": None,
            "view": None})
        self.tile.delete()
        self.assertIsNone(self.pose())

    def test_a_view_set_by_hand_is_told_from_the_front(self):
        """Its page has no plan: the direction is from the mounting's front."""
        cell = self.plan.cell_mm
        self.ok({"mount": "ceiling", "orientation": 90, "fov_deg": 60,
                 "fov_direction": 180, "fov_distance": 10})
        view = self.pose()["view"]
        self.assertEqual(view["turn"], 90)
        down = math.degrees(math.atan2(self.plan.ceiling_mm, 5 * cell))
        self.assertAlmostEqual(view["down"], down, places=1)
        # Out of the wall, whichever way its tile was drawn.
        FloorPlanWall.objects.create(floor_plan=self.plan, points=[[0, 1], [12, 1]])
        self.ok({"mount": "wall"})
        self.assertEqual(self.pose()["view"]["turn"], 0)
        # The same place from the tray's two sides.
        turns = {}
        for side in ("left", "right"):
            self.ok({"mount": "tray", "mount_tray_id": str(self.tray.id), "mount_side": side})
            turns[side] = self.pose()["view"]["turn"]
        self.assertEqual(abs(turns["left"] - turns["right"]), 180)
        # All round, or the lens's own view: nothing to turn to.
        self.ok({"fov_ptz": True})
        self.assertIsNone(self.pose()["view"])
        self.ok({"fov_ptz": False, "fov_deg": None})
        self.assertIsNone(self.pose()["view"])

    def test_a_reader_without_the_plan_gets_none(self):
        self.ok({"mount": "ceiling", "aim_tilt": 10})
        user = User.objects.create_user("sam", "sam@example.com", "x")
        UserProfile.objects.create(user=user).tenants.add(self.tenant)
        for types, seen in ((["device"], False), (["device", "floorplantile"], False),
                            (["device", "floorplantile", "floorplan"], True)):
            self.allow(user, types)
            self.login(User.objects.get(pk=user.pk))
            self.assertEqual(self.pose() is not None, seen, types)

    def test_a_list_has_no_pose(self):
        r = self.client.get("/api/devices/").json()
        self.assertTrue(all(d.get("floor_pose") is None for d in r["results"]))


class TypeTests(_Camera):
    def yaml(self, **extra):
        return {"manufacturer": "ACME", "model": "Dome 2", "u_height": 0, "camera": LENS, **extra}

    def test_the_yaml_sets_and_updates_it(self):
        rep = import_devicetype_yaml(self.tenant, yaml.safe_dump(self.yaml()))
        dt = DeviceType.objects.get(pk=rep["id"])
        self.assertEqual(dt.camera, LENS)
        new = {"lenses": [{"name": "1", "fov_h": 90, "fov_v": 50}]}
        self.assertEqual(apply_camera(dt, self.yaml(camera=new)), ["camera: set."])
        dt.refresh_from_db()
        self.assertEqual(dt.camera, new)
        # A key it does not know: nothing changes, and the report says why.
        self.assertIn("zoom", apply_camera(dt, self.yaml(camera={"zoom": 1}))[0])
        self.assertEqual(apply_camera(dt, {"model": "Dome 2"}), [])
        dt.refresh_from_db()
        self.assertEqual(dt.camera, new)

    def test_the_api_and_the_export(self):
        url = f"/api/device-types/{self.dt.id}/"
        new = {"lenses": [{"name": "1", "fov_h": 90, "fov_v": 50}]}
        r = self.client.patch(url, {"camera": new}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["camera"], new)
        r = self.client.patch(url, {"camera": {"lenses": [{"fov": 3}]}}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("camera", r.json())
        self.dt.refresh_from_db()
        self.assertEqual(export_bundle(self.dt)["camera"], new)
        self.assertIsNone(self.client.patch(url, {"camera": None}, format="json").json()["camera"])
