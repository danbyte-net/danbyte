"""Zero-U side mounting (vertical PDU strips): the placement rules, the two
rack-rollup fixes the feature owns (0U gear no longer charged a unit; PDU
draw no longer double-counted), and the scene payload that lets the 3D room
draw the strip."""

from django.contrib.auth import get_user_model

from rest_framework.test import APITestCase

from core.models import Organization, Tenant

from .models import (
    Device,
    DeviceType,
    FloorPlan,
    FloorPlanTile,
    FloorTileType,
    Location,
    PowerOutlet,
    PowerPort,
    Rack,
    Site,
)


class ZeroUMountTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="Acme", slug="acme")
        self.tenant = Tenant.objects.create(org=org, name="Acme", slug="acme")
        self.site = Site.objects.create(tenant=self.tenant, name="dc1")
        self.loc = Location.objects.create(
            tenant=self.tenant, site=self.site, name="Hall A", slug="hall-a"
        )
        self.rack = Rack.objects.create(
            tenant=self.tenant, site=self.site, location=self.loc,
            name="rack-01", u_height=42,
        )
        self.dt_pdu = DeviceType.objects.create(
            tenant=self.tenant, name="Vertical PDU", u_height=0
        )
        self.dt_1u = DeviceType.objects.create(
            tenant=self.tenant, name="R650", u_height=1
        )
        user = get_user_model().objects.create_superuser("admin", "a@b.c", "pw")
        self.client.force_login(user)
        sess = self.client.session
        sess["current_tenant_id"] = str(self.tenant.id)
        sess.save()

    def _post(self, name, dt, **extra):
        return self.client.post(
            "/api/devices/",
            {"name": name, "device_type_id": str(dt.id),
             "rack_id": str(self.rack.id), **extra},
            format="json",
        )

    # ── Placement rules ──────────────────────────────────────────────────

    def test_mount_requires_a_rack(self):
        r = self.client.post(
            "/api/devices/",
            {"name": "pdu", "device_type_id": str(self.dt_pdu.id),
             "mount": "side_left"},
            format="json",
        )
        self.assertEqual(r.status_code, 400)
        self.assertIn("mount", r.json())

    def test_mount_requires_a_zero_u_type(self):
        r = self._post("srv", self.dt_1u, mount="side_left")
        self.assertEqual(r.status_code, 400)
        self.assertIn("mount", r.json())

    def test_mount_excludes_u_position(self):
        r = self._post("pdu", self.dt_pdu, mount="side_left", position=5)
        self.assertEqual(r.status_code, 400)
        self.assertIn("position", r.json())

    def test_mount_keeps_face_as_the_channel(self):
        # `face` is NOT exclusive with a mount: on a 0U strip it names which
        # channel the thing bolts into, and the elevation draws it on that
        # face only. (It used to be rejected, which is why every PDU showed
        # up on both the front AND rear elevation.)
        r = self._post("pdu", self.dt_pdu, mount="side_left", face="rear")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["face"], "rear")

    def test_mount_never_keeps_a_half_width_side(self):
        # A 0U strip is not half-width gear, so a stray rack_side is
        # normalised away rather than rejected - the same rule that already
        # keeps stale sides off every full-width device.
        r = self._post("pdu", self.dt_pdu, mount="side_left", rack_side="left")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["rack_side"], "")

    def test_span_longer_than_the_rack_rejected(self):
        r = self._post(
            "pdu", self.dt_pdu, mount="side_left", mount_span_u=50
        )
        self.assertEqual(r.status_code, 400)
        self.assertIn("mount_span_u", r.json())

    def test_offset_without_mount_rejected(self):
        r = self._post("pdu", self.dt_pdu, mount_offset_mm=150)
        self.assertEqual(r.status_code, 400)
        self.assertIn("mount", r.json())

    def test_a_strip_may_start_a_little_below_the_lowest_unit(self):
        r = self._post("pdu", self.dt_pdu, mount="side_left", mount_offset_mm=-4)
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(r.json()["mount_offset_mm"], -4)
        r = self._post("pdu-b", self.dt_pdu, mount="side_right", mount_offset_mm=-201)
        self.assertEqual(r.status_code, 400)
        self.assertIn("mount_offset_mm", r.json())

    def test_valid_mount_roundtrips(self):
        r = self._post(
            "pdu-a", self.dt_pdu,
            mount="side_left", mount_offset_mm=150, mount_span_u=40,
        )
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        self.assertEqual(body["mount"], "side_left")
        self.assertEqual(body["mount_offset_mm"], 150)
        self.assertEqual(body["mount_span_u"], 40)
        self.assertIsNone(body["position"])

    # ── The two rollup fixes ─────────────────────────────────────────────

    def test_zero_u_gear_occupies_no_units(self):
        # A positioned 0U appliance AND a mounted strip: neither counts.
        # (The old `or 1` charged the positioned one a full unit.)
        self.assertEqual(
            self._post("appl", self.dt_pdu, position=5).status_code, 201
        )
        self.assertEqual(
            self._post("pdu", self.dt_pdu, mount="side_right").status_code,
            201,
        )
        self.assertEqual(
            self._post("srv", self.dt_1u, position=10).status_code, 201
        )
        r = self.client.get(f"/api/racks/{self.rack.id}/")
        self.assertEqual(r.json()["used_units"], 1)  # just the 1U server

    def test_rack_power_skips_distributors(self):
        # The PDU's inlet restates its children's draw - counting both
        # doubled the rack. Only the leaf device's draw may count.
        pdu = Device.objects.create(
            tenant=self.tenant, site=self.site, name="pdu",
            device_type=self.dt_pdu, rack=self.rack, mount="side_left",
        )
        PowerPort.objects.create(
            device=pdu, name="inlet", allocated_draw=500, maximum_draw=1000
        )
        PowerOutlet.objects.create(device=pdu, name="out1")
        srv = Device.objects.create(
            tenant=self.tenant, site=self.site, name="srv",
            device_type=self.dt_1u, rack=self.rack, position=10,
        )
        PowerPort.objects.create(
            device=srv, name="psu1", allocated_draw=500, maximum_draw=1000
        )
        p = self.client.get(f"/api/racks/{self.rack.id}/").json()["power"]
        self.assertEqual(p["allocated_w"], 500)
        self.assertEqual(p["maximum_w"], 1000)

    # ── Scene payload ────────────────────────────────────────────────────

    def test_scene_carries_mounted_strips(self):
        plan = FloorPlan.objects.create(
            tenant=self.tenant, location=self.loc, name="Hall A"
        )
        tt = FloorTileType.objects.create(
            tenant=self.tenant, name="Rack", slug="rack"
        )
        FloorPlanTile.objects.create(
            floor_plan=plan, tile_type=tt, x=1, y=1, rack=self.rack
        )
        Device.objects.create(
            tenant=self.tenant, site=self.site, name="pdu",
            device_type=self.dt_pdu, rack=self.rack,
            mount="side_right", mount_offset_mm=100, mount_span_u=38,
        )
        body = self.client.get(f"/api/floor-plans/{plan.id}/scene/").json()
        tile = next(t for t in body["tiles"] if t["rack"])
        dev = next(d for d in tile["rack"]["devices"] if d["name"] == "pdu")
        self.assertIsNone(dev["position"])
        self.assertEqual(dev["mount"], "side_right")
        self.assertEqual(dev["mount_offset_mm"], 100)
        self.assertEqual(dev["mount_span_u"], 38)

    def test_a_strip_without_an_offset_hangs_where_its_type_says(self):
        from .rack_mount import side_offset_mm

        url = f"/api/device-types/{self.dt_pdu.id}/"
        r = self.client.patch(url, {"rack_mount": {"side_offset_mm": 16}}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["rack_mount"]["side_offset_mm"], 16)
        pdu = Device.objects.create(
            tenant=self.tenant, site=self.site, name="pdu", rack=self.rack,
            device_type=DeviceType.objects.get(pk=self.dt_pdu.pk), mount="side_right")
        self.assertEqual(side_offset_mm(pdu), 16)
        # The device's own counts first, 0 too, and the API still says "none".
        self.assertIsNone(
            self.client.get(f"/api/devices/{pdu.id}/").json()["mount_offset_mm"])
        pdu.mount_offset_mm = 0
        self.assertEqual(side_offset_mm(pdu), 0)
        for bad in (-201, 2001, "high", True):
            r = self.client.patch(url, {"rack_mount": {"side_offset_mm": bad}}, format="json")
            self.assertEqual(r.status_code, 400, bad)


class StripPortTests(APITestCase):
    """Where a hung strip's model has its outlets (api.scene_geo.strip_ports)."""

    def _strip(self, anchors):
        from types import SimpleNamespace as NS

        named = lambda *names: NS(all=lambda: [NS(name=n) for n in names])  # noqa: E731
        return (NS(power_ports=named("Input"), power_outlets=named("1", "2")),
                NS(model_anchors=anchors))

    def _ports(self, anchors):
        from unittest import mock

        from .scene_geo import strip_ports

        d, owner = self._strip(anchors)
        found = {"Network": ("interface", "Network")}
        with mock.patch("api.model_3d.drawn_owner", return_value=owner), \
                mock.patch("api.anchor_names.chassis_component",
                           side_effect=lambda _d, name: found.get(name)):
            return strip_ports(d)

    def test_its_own_outlets_and_inlets_in_the_models_frame(self):
        got = self._ports({"ports": {
            "1": {"p": [0.01, 1.28, 0.05], "n": [0, 0, 1], "s": [0.03, 0.02]},
            "Input": {"p": [0, 1.9, 0.02]},
            # Its network port, one its type does not have, and a broken one.
            "Network": {"p": [0, 0.8, 0.05]},
            "Spare": {"p": [0, 0.7, 0.05]},
            "2": {"p": [1]},
        }})
        self.assertEqual(got, ({
            "1": [0.01, 1.28, 0.05, 0, 0, 1, 0.03, 0.02],
            "Input": [0, 1.9, 0.02, 0, 0, 1, 0, 0],
            "Network": [0, 0.8, 0.05, 0, 0, 1, 0, 0],
        }, {"Network": "interface"}))

    def test_a_model_without_anchors_gives_none(self):
        self.assertEqual(self._ports(None), ({}, {}))
        self.assertEqual(self._ports({"ports": {}}), ({}, {}))
