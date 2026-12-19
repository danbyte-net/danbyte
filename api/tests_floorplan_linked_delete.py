"""Deleting an object placed on a floor plan (#573): its bare tiles (no type,
no role) go with it, typed tiles stay unlinked, on every delete path."""

from __future__ import annotations

from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from audit.models import ChangeLogEntry
from core.models import Organization, Tenant

from .models import (
    Cabinet,
    CoolingSource,
    Device,
    FloorPlan,
    FloorPlanTile,
    FloorTileType,
    Location,
    PowerPanel,
    Rack,
    Site,
)


class LinkedObjectDeleteTests(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="Acme", slug="acme")
        self.tenant = Tenant.objects.create(org=org, name="Acme", slug="acme")
        self.site = Site.objects.create(tenant=self.tenant, name="HQ")
        self.loc = Location.objects.create(
            tenant=self.tenant, site=self.site, name="Building A", slug="building-a"
        )
        self.plan = FloorPlan.objects.create(
            tenant=self.tenant, location=self.loc, name="Ground",
            grid_width=20, grid_height=10,
        )
        self.tt = FloorTileType.objects.create(tenant=self.tenant, name="Box", slug="box")
        admin = get_user_model().objects.create_superuser("admin", "a@b.c", "pw")
        self.client.force_login(admin)
        sess = self.client.session
        sess["current_tenant_id"] = str(self.tenant.id)
        sess.save()

    def _tile(self, x, **link):
        """A bare placed tile: no type, no role, only the link."""
        return FloorPlanTile.objects.create(floor_plan=self.plan, x=x, y=0, **link)

    def test_placed_rack_delete_removes_bare_tile(self):
        rack = Rack.objects.create(tenant=self.tenant, site=self.site, name="R1")
        tile = self._tile(1, rack=rack)
        r = self.client.delete(f"/api/racks/{rack.id}/")
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(FloorPlanTile.objects.filter(pk=tile.pk).exists())
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_type="api.floorplantile", object_id=str(tile.pk), action="delete",
        ).exists())

    def test_placed_device_delete_removes_bare_tile(self):
        dev = Device.objects.create(tenant=self.tenant, name="sw1", site=self.site)
        tile = self._tile(1, device=dev)
        r = self.client.delete(f"/api/devices/{dev.id}/")
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(FloorPlanTile.objects.filter(pk=tile.pk).exists())

    def test_typed_tile_survives_unlinked(self):
        rack = Rack.objects.create(tenant=self.tenant, site=self.site, name="R1")
        bare = self._tile(1, rack=rack)
        typed = FloorPlanTile.objects.create(
            floor_plan=self.plan, x=2, y=0, link_kind="rack", rack=rack, tile_type=self.tt,
        )
        r = self.client.delete(f"/api/racks/{rack.id}/")
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(FloorPlanTile.objects.filter(pk=bare.pk).exists())
        typed.refresh_from_db()
        self.assertIsNone(typed.rack_id)
        self.assertEqual(typed.tile_type_id, self.tt.id)

    def test_bulk_delete_of_placed_devices(self):
        devs = [Device.objects.create(tenant=self.tenant, name=f"sw{i}", site=self.site)
                for i in range(3)]
        tiles = [self._tile(i, device=d) for i, d in enumerate(devs)]
        r = self.client.post("/api/devices/bulk-delete/",
                             {"ids": [str(d.id) for d in devs]}, format="json")
        self.assertIn(r.status_code, (200, 204), r.content)
        self.assertFalse(Device.objects.filter(pk__in=[d.pk for d in devs]).exists())
        self.assertFalse(FloorPlanTile.objects.filter(pk__in=[t.pk for t in tiles]).exists())

    def test_placed_cabinet_and_power_panel(self):
        cab = Cabinet.objects.create(tenant=self.tenant, site=self.site, name="K1",
                                     inner_width_mm=500, inner_height_mm=600)
        panel = PowerPanel.objects.create(tenant=self.tenant, site=self.site, name="MDB-1")
        t_cab = self._tile(1, cabinet=cab)
        t_panel = self._tile(2, power_panel=panel)
        self.assertEqual(self.client.delete(f"/api/cabinets/{cab.id}/").status_code, 204)
        self.assertEqual(self.client.delete(f"/api/power-panels/{panel.id}/").status_code, 204)
        self.assertFalse(FloorPlanTile.objects.filter(pk__in=[t_cab.pk, t_panel.pk]).exists())

    def test_linked_floor_plan_and_cooling_source(self):
        other = FloorPlan.objects.create(
            tenant=self.tenant, location=self.loc, name="First",
            grid_width=20, grid_height=10,
        )
        t_plan = self._tile(1, linked_floor_plan=other)
        other.delete()
        self.assertFalse(FloorPlanTile.objects.filter(pk=t_plan.pk).exists())
        cool = CoolingSource.objects.create(tenant=self.tenant, site=self.site, name="CRAC-1")
        t_cool = self._tile(2, cooling_source=cool)
        cool.delete()
        self.assertFalse(FloorPlanTile.objects.filter(pk=t_cool.pk).exists())

    def test_tenant_cascade_with_placed_objects(self):
        rack = Rack.objects.create(tenant=self.tenant, site=self.site, name="R1")
        dev = Device.objects.create(tenant=self.tenant, name="sw1", site=self.site)
        tiles = [self._tile(1, rack=rack), self._tile(2, device=dev)]
        # The tiles are reached through their plan and through their links.
        r = self.client.delete(f"/api/tenants/{self.tenant.id}/")
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(FloorPlanTile.objects.filter(pk__in=[t.pk for t in tiles]).exists())
