"""Cabinets on floor plans (#277): a tile links to a cabinet like it links to
a rack - overlays, cable routing through it, and a closed box in 3D."""

from __future__ import annotations

from django.db import IntegrityError, transaction

from .models import (
    Cabinet,
    CabinetHole,
    Cable,
    CableTermination,
    Device,
    DeviceType,
    DinRail,
    FloorPlan,
    FloorPlanTile,
    FloorTileType,
    Interface,
    Rack,
)
from .tests_floorplan import _Base


class _CabinetOnPlan(_Base):
    """A plan with cabinet K1 on a tile, rail R1 in it and plc-1 on the rail."""

    def setUp(self):
        super().setUp()
        self.plan = FloorPlan.objects.create(tenant=self.tenant, location=self.loc,
                                             name="Hall A")
        self.tt = FloorTileType.objects.create(tenant=self.tenant, name="Cabinet",
                                               slug="cabinet")
        self.cab = Cabinet.objects.create(tenant=self.tenant, site=self.site, name="K1",
                                          inner_width_mm=500, inner_height_mm=600)
        self.rail = DinRail.objects.create(cabinet=self.cab, label="R1", x_mm=0, y_mm=100,
                                           length_mm=400)
        self.plc_type = DeviceType.objects.create(tenant=self.tenant, name="PLC", width_mm=90,
                                                  height_mm=100, din_profiles=["ts35"])
        self.plc = Device.objects.create(tenant=self.tenant, name="plc-1", site=self.site,
                                         device_type=self.plc_type, cabinet=self.cab,
                                         din_rail=self.rail, din_offset_mm=0)
        self.tile = FloorPlanTile.objects.create(floor_plan=self.plan, tile_type=self.tt,
                                                 x=2, y=2, width=1, height=1,
                                                 link_kind="cabinet", cabinet=self.cab)

    def viewer(self, types):
        from django.contrib.auth.models import User

        from auth_api.models import ObjectPermission, UserProfile

        user = self.reader = User.objects.create_user("viewer", password="x")
        UserProfile.objects.create(user=user).tenants.add(self.tenant)
        perm = ObjectPermission.objects.create(
            name="g", object_types=list(types), actions=["view"])
        perm.users.add(user)
        perm.tenants.add(self.tenant)
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()


class FloorPlanCabinetTests(_CabinetOnPlan):
    def test_a_tile_links_to_a_cabinet_of_the_tenant(self):
        # Another floor: a cabinet stands once on each.
        hall_b = FloorPlan.objects.create(tenant=self.tenant, location=self.loc,
                                          name="Hall B")
        r = self.client.post("/api/floor-plan-tiles/", {
            "floor_plan_id": str(hall_b.id), "tile_type_id": str(self.tt.id),
            "x": 5, "y": 5, "link_kind": "cabinet", "link_id": str(self.cab.id),
        }, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["linked"]["kind"], "cabinet")
        self.assertEqual(r.json()["linked"]["route"], f"/cabinets/{self.cab.id}")
        theirs = Cabinet.objects.create(tenant=self.other, site=self.other_rack.site, name="X",
                                        inner_width_mm=100, inner_height_mm=100)
        r = self.client.post("/api/floor-plan-tiles/", {
            "floor_plan_id": str(self.plan.id), "tile_type_id": str(self.tt.id),
            "x": 6, "y": 6, "link_kind": "cabinet", "link_id": str(theirs.id),
        }, format="json")
        self.assertEqual(r.status_code, 400)
        listed = self.client.get(f"/api/floor-plan-tiles/?cabinet={self.cab.id}").json()
        self.assertEqual(len(listed["results"]), 2)

    def test_a_tile_links_to_one_thing(self):
        rack = Rack.objects.create(tenant=self.tenant, site=self.site, name="R9")
        with self.assertRaises(IntegrityError), transaction.atomic():
            FloorPlanTile.objects.create(floor_plan=self.plan, tile_type=self.tt, x=0, y=0,
                                         rack=rack, cabinet=self.cab)

    def test_the_overlay_counts_the_cabinets_devices(self):
        r = self.client.get(f"/api/floor-plans/{self.plan.id}/state/")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["tiles"][str(self.tile.id)], {
            "kind": "cabinet", "device_count": 1, "rail_count": 1, "check": None,
        })

    def test_routes_reach_a_device_through_its_cabinet(self):
        FloorPlanTile.objects.create(floor_plan=self.plan, tile_type=self.tt, x=8, y=2,
                                     link_kind="rack", rack=self.rack)
        url = f"/api/floor-plans/{self.plan.id}/route/"
        r = self.client.post(url, {"from": {"kind": "device", "id": str(self.plc.id)},
                                   "to": {"kind": "rack", "id": str(self.rack.id)}},
                             format="json")
        self.assertNotIn(r.status_code, (400, 500), r.content)
        r = self.client.post(url, {"from": {"kind": "cabinet", "id": str(self.cab.id)},
                                   "to": {"kind": "rack", "id": str(self.rack.id)}},
                             format="json")
        self.assertNotIn(r.status_code, (400, 500), r.content)

    def test_a_device_in_neither_is_not_on_the_plan(self):
        # It used to match any tile without a rack - the cabinet's tile here.
        loose = Device.objects.create(tenant=self.tenant, name="loose", site=self.site)
        r = self.client.post(f"/api/floor-plans/{self.plan.id}/route/", {
            "from": {"kind": "device", "id": str(loose.id)},
            "to": {"kind": "cabinet", "id": str(self.cab.id)},
        }, format="json")
        self.assertEqual(r.status_code, 400, r.content)
        self.assertEqual(r.json()["detail"],
                         "That device (or its rack or cabinet) isn't placed on this plan.")
        r = self.client.post(f"/api/floor-plans/{self.plan.id}/route/", {
            "from": {"kind": "device", "id": "nope"},
            "to": {"kind": "cabinet", "id": str(self.cab.id)},
        }, format="json")
        self.assertEqual(r.status_code, 400, r.content)

    def test_a_cable_from_a_cabinet_device_ends_on_the_cabinets_tile(self):
        rack_tile = FloorPlanTile.objects.create(floor_plan=self.plan, tile_type=self.tt,
                                                 x=8, y=2, link_kind="rack", rack=self.rack)
        sw = Device.objects.create(tenant=self.tenant, name="sw-1", site=self.site,
                                   rack=self.rack)
        a = Interface.objects.create(device=self.plc, name="eth0")
        b = Interface.objects.create(device=sw, name="Gi1/0/1")
        cable = Cable.objects.create(tenant=self.tenant)
        CableTermination.objects.create(cable=cable, end="A", interface=a)
        CableTermination.objects.create(cable=cable, end="B", interface=b)
        r = self.client.get(f"/api/floor-plans/{self.plan.id}/cable-paths/")
        self.assertEqual(r.status_code, 200, r.content)
        (row,) = [c for c in r.json()["cables"] if c["id"] == str(cable.id)]
        self.assertEqual((row["a_tiles"], row["b_tiles"]),
                         ([str(self.tile.id)], [str(rack_tile.id)]))

    def test_the_room_draws_the_cabinet_as_a_box(self):
        r = self.client.get(f"/api/floor-plans/{self.plan.id}/scene/")
        self.assertEqual(r.status_code, 200, r.content)
        (tile,) = [t for t in r.json()["tiles"] if t["id"] == str(self.tile.id)]
        self.assertEqual(tile["kind"], "cabinet")
        self.assertEqual(tile["cabinet"], {
            "id": str(self.cab.id), "name": "K1", "outer_width_mm": 550,
            "outer_height_mm": 650, "outer_depth_mm": 200, "device_count": 1,
            "holes": [],
        })

    def test_the_room_draws_its_cable_holes(self):
        CabinetHole.objects.create(
            cabinet=self.cab, label="H1", side="top", along_mm=100, across_mm=60, width_mm=40)
        r = self.client.get(f"/api/floor-plans/{self.plan.id}/scene/")
        (tile,) = [t for t in r.json()["tiles"] if t["id"] == str(self.tile.id)]
        (hole,) = tile["cabinet"]["holes"]
        hole.pop("id")
        self.assertEqual(hole, {
            "label": "H1", "side": "top", "shape": "round", "along_mm": 100.0,
            "across_mm": 60.0, "width_mm": 40.0, "height_mm": None,
        })


class CabinetModelsTests(_CabinetOnPlan):
    """``/api/cabinets/<id>/models/``: the 3D models an opened cabinet draws
    on its rails - the scene's rules for a racked device's model."""

    def setUp(self):
        import shutil
        import tempfile

        from django.core.files.base import ContentFile
        from django.test import override_settings

        from .tests_model_3d import glb

        super().setUp()
        media = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, media, ignore_errors=True)
        over = override_settings(MEDIA_ROOT=media)
        over.enable()
        self.addCleanup(over.disable)
        self.plc_type.model_3d.save("plc.glb", ContentFile(glb()), save=True)
        self.relay_type = DeviceType.objects.create(
            tenant=self.tenant, name="Relay", width_mm=18, height_mm=90,
            din_profiles=["ts35"])
        self.relay = Device.objects.create(
            tenant=self.tenant, name="relay-1", site=self.site, device_type=self.relay_type,
            cabinet=self.cab, din_rail=self.rail, din_offset_mm=120)

    def url(self, cab=None):
        return f"/api/cabinets/{(cab or self.cab).id}/models/"

    def test_a_device_with_a_model_carries_it_and_one_without_is_left_out(self):
        r = self.client.get(self.url())
        self.assertEqual(r.status_code, 200, r.content)
        devices = r.json()["devices"]
        self.assertEqual(set(devices), {str(self.plc.id)})
        model = devices[str(self.plc.id)]
        self.assertEqual(model["source"], "type")
        self.assertTrue(model["url"].startswith(f"/api/device-types/{self.plc_type.id}/model/"))
        self.assertIn("?v=", model["url"])
        for key in ("far_url", "fit", "up", "front", "bays", "empty_mode"):
            self.assertIn(key, model)

    def test_a_generated_type_keeps_its_photo_box(self):
        self.relay_type.model_3d_generate = True
        self.relay_type.save()
        self.assertNotIn(str(self.relay.id), self.client.get(self.url()).json()["devices"])

    def test_the_type_url_only_for_a_reader_who_may_view_the_type(self):
        self.viewer(["cabinet", "device"])
        r = self.client.get(self.url())
        self.assertEqual(r.status_code, 200, r.content)
        model = r.json()["devices"][str(self.plc.id)]
        self.assertTrue(model["url"].startswith(f"/api/devices/{self.plc.id}/model/"))
        self.assertNotIn(str(self.plc_type.id), r.content.decode())

    def test_only_the_devices_the_reader_may_view(self):
        self.viewer(["cabinet"])
        r = self.client.get(self.url())
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json(), {"devices": {}})

    def test_another_tenants_cabinet_is_not_found(self):
        theirs = Cabinet.objects.create(
            tenant=self.other, site=self.other_rack.site, name="X1",
            inner_width_mm=500, inner_height_mm=600)
        self.assertEqual(self.client.get(self.url(theirs)).status_code, 404)


class CabinetCablesTests(_CabinetOnPlan):
    """``/api/cabinets/<id>/cables/``: what an opened cabinet draws between
    its ports and its cable holes."""

    def setUp(self):
        super().setUp()
        self.io = Device.objects.create(
            tenant=self.tenant, name="io-1", site=self.site, device_type=self.plc_type,
            cabinet=self.cab, din_rail=self.rail, din_offset_mm=100)
        self.sw = Device.objects.create(
            tenant=self.tenant, name="sw-1", site=self.site, rack=self.rack)
        self.short = self.cable(self.plc, "eth1", self.io, "eth0", color="#22c55e",
                                outer_diameter_mm=5)
        self.out = self.cable(self.sw, "Gi1/0/1", self.plc, "eth0")

    def cable(self, a, a_port, b, b_port, **kw):
        cable = Cable.objects.create(tenant=self.tenant, **kw)
        for end, device, name in (("A", a, a_port), ("B", b, b_port)):
            CableTermination.objects.create(
                cable=cable, end=end,
                interface=Interface.objects.create(device=device, name=name))
        return cable

    def get(self, cab=None):
        r = self.client.get(f"/api/cabinets/{(cab or self.cab).id}/cables/")
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_the_cables_at_its_devices_with_both_ends(self):
        self.cable(self.sw, "Gi1/0/2", self.sw, "Gi1/0/3")
        body = self.get()
        self.assertEqual([c["id"] for c in body["cables"]],
                         [str(self.short.id), str(self.out.id)])
        self.assertEqual(body["hidden_count"], 0)
        short, out = body["cables"]
        self.assertEqual((short["color"], short["outer_diameter_mm"]), ("#22c55e", 5.0))
        self.assertEqual([e["inside"] for e in short["ends"]], [True, True])
        self.assertEqual(
            sorted(out["ends"], key=lambda e: e["end"]),
            [{"end": "A", "inside": False, "device": str(self.sw.id),
              "device_name": "sw-1", "port": "Gi1/0/1"},
             {"end": "B", "inside": True, "device": str(self.plc.id),
              "device_name": "plc-1", "port": "eth0"}])

    def test_an_end_the_reader_may_not_view_has_no_names(self):
        from auth_api.models import ObjectPermission

        self.viewer(["cabinet", "cable"])
        perm = ObjectPermission.objects.create(
            name="d", object_types=["device"], actions=["view"],
            constraints={"name": "plc-1"})
        perm.users.add(self.reader)
        perm.tenants.add(self.tenant)
        out = self.get()["cables"][1]
        far = next(e for e in out["ends"] if not e["inside"])
        self.assertEqual(far, {"end": "A", "inside": False, "device": None,
                               "device_name": "", "port": "", "hidden": True})

    def test_cables_the_reader_may_not_view_are_only_counted(self):
        self.viewer(["cabinet", "device"])
        body = self.get()
        self.assertEqual((body["cables"], body["hidden_count"]), ([], 2))

    def test_another_tenants_cabinet_is_not_found(self):
        theirs = Cabinet.objects.create(
            tenant=self.other, site=self.other_rack.site, name="X1",
            inner_width_mm=500, inner_height_mm=600)
        r = self.client.get(f"/api/cabinets/{theirs.id}/cables/")
        self.assertEqual(r.status_code, 404)

    def test_an_empty_cabinet_has_none(self):
        empty = Cabinet.objects.create(
            tenant=self.tenant, site=self.site, name="K2",
            inner_width_mm=500, inner_height_mm=600)
        self.assertEqual(self.get(empty),
                         {"cables": [], "hidden_count": 0, "model_ports": {}})

    def test_more_cables_ask_the_database_no_more(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self.get()
        with CaptureQueriesContext(connection) as few:
            self.get()
        for i in range(6):
            self.cable(self.plc, f"p{i}", self.io, f"q{i}")
        with CaptureQueriesContext(connection) as many:
            self.get()
        self.assertEqual(len(many), len(few))
