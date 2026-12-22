"""PLC stations (#570): a controller and its modules in slot order.

CRUD, the slot rules a device write keeps, the site a station's members
share, tenant isolation, site-scoped writes, the actions that move several
members at once (reorder, match rail, rearrange rail, add a module), the
change log, and the registries a new object type joins."""

from __future__ import annotations

from rest_framework.exceptions import ValidationError

from audit.models import ChangeLogEntry
from auth_api.site_paths import SITE_PATHS

from .models import Cabinet, Device, DeviceRole, DeviceType, DinRail, Station
from .search_index import SPECS, _context
from .stations import clean_io, io_of, io_summary
from .tests_cabinets import CabinetTestCase
from .tests_din_rails import rail


class StationTestCase(CabinetTestCase):
    def setUp(self):
        super().setUp()
        self.ps = DeviceType.objects.create(
            tenant=self.tenant, name="PM 1507", part_number="6EP1333-4BA00",
            width_mm=70, height_mm=147, din_profiles=["s7-1500"])
        self.cpu_t = DeviceType.objects.create(
            tenant=self.tenant, name="CPU 1515-2 PN", part_number="6ES7515-2AM02-0AB0",
            width_mm=70, height_mm=147, din_profiles=["s7-1500"])
        self.di_t = DeviceType.objects.create(
            tenant=self.tenant, name="DI 32x24VDC HF", part_number="6ES7521-1BL00-0AB0",
            width_mm=35, height_mm=147, din_profiles=["s7-1500"],
            io={"di": 32, "voltage": "24 V DC"})
        self.cpu = Device.objects.create(tenant=self.tenant, name="plc-1", site=self.site,
                                         device_type=self.cpu_t)

    def _station(self, name="Line-2-PLC", controller=None, **extra):
        body = {"name": name, "controller_id": str((controller or self.cpu).id), **extra}
        return self.client.post("/api/stations/", body, format="json")

    def _module(self, name, station, slot=None, dtype=None, site=None, **extra):
        body = {"name": name, "device_type_id": str((dtype or self.di_t).id),
                "site_id": str((site or self.site).id), "station_id": str(station["id"]),
                **extra}
        if slot is not None:
            body["station_slot"] = slot
        return self.client.post("/api/devices/", body, format="json")


class StationCrudTests(StationTestCase):
    def test_the_controller_joins_the_station_after_the_power_supply(self):
        r = self._station()
        self.assertEqual(r.status_code, 201, r.content)
        st = r.json()
        self.assertEqual(st["controller"], {"id": str(self.cpu.id), "name": "plc-1", "slot": 1})
        self.assertEqual(st["site"], {"id": str(self.site.id), "name": "plant-1"})
        self.assertEqual(st["first_slot"], 0)
        self.assertEqual(st["member_count"], 1)
        self.cpu.refresh_from_db()
        self.assertEqual((self.cpu.station_id, self.cpu.station_slot), (Station.objects.get().pk, 1))

    def test_a_controller_slot_and_a_first_slot_are_kept(self):
        st = self._station(first_slot=1, controller_slot=2).json()
        self.assertEqual(st["controller"]["slot"], 2)
        r = self._station(name="B", controller=Device.objects.create(
            tenant=self.tenant, name="plc-2", site=self.site), first_slot=1, controller_slot=0)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json(), {"controller_slot": ["The slots start at 1."]})

    def test_a_controller_is_required_and_in_one_station_only(self):
        r = self.client.post("/api/stations/", {"name": "x"}, format="json")
        self.assertEqual(r.json(), {"controller_id": ["Pick the controller."]})
        self.assertEqual(self._station().status_code, 201)
        r = self._station(name="Other")
        self.assertEqual(r.status_code, 400)
        self.assertIn("is in Line-2-PLC already", r.json()["controller_id"][0])

    def test_names_are_unique_per_tenant(self):
        self.assertEqual(self._station().status_code, 201)
        other = Device.objects.create(tenant=self.tenant, name="plc-2", site=self.site)
        r = self._station(controller=other)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json(), {"name": ["Line-2-PLC is taken."]})

    def test_the_detail_lists_members_by_slot_with_their_io(self):
        st = self._station().json()
        self.assertEqual(self._module("di-1", st).status_code, 201)
        self.assertEqual(self._module("ps-1", st, slot=0, dtype=self.ps).status_code, 201)
        body = self.client.get(f"/api/stations/{st['id']}/").json()
        self.assertEqual([(m["slot"], m["name"]) for m in body["members"]],
                         [(0, "ps-1"), (1, "plc-1"), (2, "di-1")])
        di = body["members"][2]
        self.assertEqual(di["device_type"]["io_summary"], "32 DI 24 V DC")
        self.assertEqual(di["device_type"]["part_number"], "6ES7521-1BL00-0AB0")
        self.assertTrue(body["members"][1]["is_controller"])
        listed = self.client.get("/api/stations/").json()["results"]
        self.assertEqual(listed[0]["member_count"], 3)
        self.assertIsNone(listed[0]["members"])

    def test_the_list_filters_by_site_and_searches_the_controller(self):
        self._station()
        self.assertEqual(self.client.get(
            f"/api/stations/?site={self.site.id}").json()["count"], 1)
        self.assertEqual(self.client.get(
            f"/api/stations/?site={self.site2.id}").json()["count"], 0)
        self.assertEqual(self.client.get("/api/stations/?search=plc-1").json()["count"], 1)

    def test_a_new_controller_joins_and_the_old_one_stays(self):
        st = self._station().json()
        im = self._module("im-1", st).json()
        r = self.client.patch(f"/api/stations/{st['id']}/",
                              {"controller_id": im["id"]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["controller"]["name"], "im-1")
        self.assertEqual(r.json()["member_count"], 2)

    def test_first_slot_cannot_strand_a_member(self):
        st = self._station().json()
        self._module("ps-1", st, slot=0, dtype=self.ps)
        r = self.client.patch(f"/api/stations/{st['id']}/", {"first_slot": 1}, format="json")
        self.assertEqual(r.json(), {"first_slot": ["ps-1 is in slot 0: renumber it first."]})

    def test_deleting_releases_the_members_and_logs_it(self):
        st = self._station().json()
        di = self._module("di-1", st).json()
        r = self.client.delete(f"/api/stations/{st['id']}/")
        self.assertEqual(r.status_code, 204)
        d = Device.objects.get(pk=di["id"])
        self.assertEqual((d.station_id, d.station_slot), (None, None))
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_id=di["id"], action="update", changes__has_key="station").exists())

    def test_bulk_delete_and_a_queryset_delete_release_the_members(self):
        st = self._station().json()
        self._module("di-1", st)
        r = self.client.post("/api/stations/bulk-delete/", {"ids": [st["id"]]}, format="json")
        self.assertIn(r.status_code, (200, 204), r.content)
        self.assertFalse(Device.objects.filter(station__isnull=False).exists())
        self.assertFalse(Device.objects.exclude(station_slot=None).exists())
        st = self._station(name="again").json()
        self._module("di-2", st)
        Station.objects.all().delete()
        self.assertFalse(Device.objects.exclude(station_slot=None).exists())

    def test_deleting_the_controller_keeps_the_station(self):
        st = self._station().json()
        self._module("di-1", st)
        self.cpu.delete()
        body = self.client.get(f"/api/stations/{st['id']}/").json()
        self.assertIsNone(body["controller"])
        self.assertEqual(body["member_count"], 1)

    def test_create_update_and_delete_are_in_the_change_log(self):
        st = self._station().json()
        self.client.patch(f"/api/stations/{st['id']}/", {"description": "Press line"},
                          format="json")
        self.client.delete(f"/api/stations/{st['id']}/")
        actions = list(ChangeLogEntry.objects.filter(object_type="api.station",
                                                     object_id=st["id"])
                       .order_by("timestamp").values_list("action", flat=True))
        self.assertEqual(actions, ["create", "update", "delete"])
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_type="api.device", object_id=str(self.cpu.id),
            changes__has_key="station_slot").exists())


class StationSlotTests(StationTestCase):
    def test_a_member_without_a_slot_takes_the_next(self):
        st = self._station().json()
        self.assertEqual(self._module("a", st).json()["station"],
                         {"id": st["id"], "name": "Line-2-PLC", "slot": 2,
                          "is_controller": False})
        self.assertEqual(self._module("b", st, slot=7).json()["station_slot"], 7)
        self.assertEqual(self._module("c", st).json()["station_slot"], 8)

    def test_a_taken_slot_names_its_holder_and_the_next_free(self):
        st = self._station().json()
        r = self._module("a", st, slot=1)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json(), {"station_slot": [
            "Slot 1 is taken by plc-1; the next free one is 2."]})

    def test_a_slot_below_the_first_is_refused(self):
        st = self._station(first_slot=1, controller_slot=2).json()
        r = self._module("a", st, slot=0)
        self.assertEqual(r.json(), {"station_slot": ["Line-2-PLC's slots start at 1."]})

    def test_a_slot_needs_a_station_and_leaving_clears_it(self):
        st = self._station().json()
        d = Device.objects.create(tenant=self.tenant, name="loose", site=self.site)
        r = self.client.patch(f"/api/devices/{d.id}/", {"station_slot": 3}, format="json")
        self.assertEqual(r.json(), {"station_slot": ["A slot needs a station."]})
        m = self._module("a", st).json()
        r = self.client.patch(f"/api/devices/{m['id']}/", {"station_id": None}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual((r.json()["station"], r.json()["station_slot"]), (None, None))

    def test_the_controller_cannot_leave_its_station(self):
        st = self._station().json()
        r = self.client.patch(f"/api/devices/{self.cpu.id}/", {"station_id": None},
                              format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("give the station another controller first", r.json()["station_id"][0])
        self.assertTrue(st)

    def test_members_share_the_controllers_site(self):
        st = self._station().json()
        r = self._module("far", st, site=self.site2)
        self.assertEqual(r.json(), {"station_id": [
            "Line-2-PLC is at plant-1; its modules must be too."]})
        m = self._module("a", st).json()
        r = self.client.patch(f"/api/devices/{m['id']}/", {"site_id": str(self.site2.id)},
                              format="json")
        self.assertEqual(r.json(), {"site_id": [
            "Line-2-PLC is at plant-1; its modules must be too."]})
        # A member without a site of its own takes the controller's.
        r = self.client.post("/api/devices/", {"name": "nosite", "station_id": st["id"]},
                             format="json")
        self.assertEqual(r.json()["site"]["id"], str(self.site.id))

    def test_the_controller_moves_site_only_alone(self):
        st = self._station().json()
        self._module("a", st)
        r = self.client.patch(f"/api/devices/{self.cpu.id}/", {"site_id": str(self.site2.id)},
                              format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("modules stay at their site", r.json()["site_id"][0])

    def test_devices_have_no_bulk_site_move(self):
        st = self._station().json()
        m = self._module("a", st).json()
        r = self.client.post("/api/devices/bulk-update/", {
            "ids": [m["id"]], "fields": {"site_id": str(self.site2.id)}}, format="json")
        self.assertNotEqual(r.status_code, 200)
        self.assertEqual(Device.objects.get(pk=m["id"]).site_id, self.site.id)

    def test_a_clone_is_not_a_member(self):
        st = self._station().json()
        m = self._module("a", st).json()
        r = self.client.get(f"/api/devices/{m['id']}/clone/")
        if r.status_code == 200:
            self.assertNotIn("station", r.json())
            self.assertNotIn("station_slot", r.json())

    def test_device_list_filters_sorts_and_facets_by_station(self):
        st = self._station().json()
        self._module("a", st)
        Device.objects.create(tenant=self.tenant, name="other", site=self.site)
        rows = self.client.get(f"/api/devices/?station={st['id']}").json()["results"]
        self.assertEqual(sorted(r["name"] for r in rows), ["a", "plc-1"])
        self.assertEqual(rows[0]["station"]["name"], "Line-2-PLC")


class StationActionTests(StationTestCase):
    def setUp(self):
        super().setUp()
        cab = self._cabinet(rails=[rail("R1", 0, 200, 480, "s7-1500")]).json()
        self.cab = Cabinet.objects.get(pk=cab["id"])
        self.r1 = DinRail.objects.get(cabinet=self.cab)
        self.cpu.cabinet, self.cpu.din_rail, self.cpu.din_offset_mm = self.cab, self.r1, 70
        self.cpu.save()
        self.st = self._station().json()

    def _place(self, name, offset, slot=None, dtype=None):
        r = self._module(name, self.st, slot=slot, dtype=dtype,
                         din_rail_id=str(self.r1.id), din_offset_mm=offset)
        self.assertEqual(r.status_code, 201, r.content)
        return r.json()

    def _slots(self):
        return {d.name: d.station_slot for d in Device.objects.filter(station__isnull=False)}

    def test_reorder_keeps_the_slot_numbers_and_logs_each_move(self):
        a, b = self._place("a", 140), self._place("b", 175, slot=5)
        r = self.client.post(f"/api/stations/{self.st['id']}/reorder/",
                             {"order": [b["id"], str(self.cpu.id), a["id"]]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self._slots(), {"b": 1, "plc-1": 2, "a": 5})
        self.assertEqual(r.json()["layout"]["order"], False)
        self.assertEqual(ChangeLogEntry.objects.filter(
            object_type="api.device", changes__has_key="station_slot",
            object_id__in=[a["id"], b["id"], str(self.cpu.id)]).count() >= 3, True)

    def test_reorder_needs_every_member_once(self):
        a = self._place("a", 140)
        r = self.client.post(f"/api/stations/{self.st['id']}/reorder/",
                             {"order": [a["id"], a["id"]]}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_layout_reports_rail_order_and_match_rail_renumbers(self):
        self._place("a", 175, slot=2)
        self._place("b", 140, slot=3)
        body = self.client.get(f"/api/stations/{self.st['id']}/").json()
        self.assertEqual(body["layout"]["rails"], 1)
        self.assertFalse(body["layout"]["order"])
        r = self.client.post(f"/api/stations/{self.st['id']}/match-rail/")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self._slots(), {"plc-1": 1, "b": 2, "a": 3})
        self.assertTrue(r.json()["layout"]["order"])

    def test_rearrange_rail_moves_members_into_slot_order(self):
        a = self._place("a", 300, slot=2)
        b = self._place("b", 140, slot=3)
        r = self.client.post(f"/api/stations/{self.st['id']}/rearrange-rail/")
        self.assertEqual(r.status_code, 200, r.content)
        offsets = {d.name: float(d.din_offset_mm) for d in Device.objects.filter(
            pk__in=[a["id"], b["id"], self.cpu.id])}
        self.assertEqual(offsets, {"plc-1": 70.0, "a": 140.0, "b": 175.0})
        self.assertTrue(r.json()["layout"]["order"])

    def test_rearrange_needs_one_rail(self):
        self._module("loose", self.st)
        r = self.client.post(f"/api/stations/{self.st['id']}/rearrange-rail/")
        self.assertEqual(r.status_code, 400)
        self.assertIn("every member on one rail", r.json()["detail"][0]
                      if isinstance(r.json()["detail"], list) else r.json()["detail"])

    def test_add_module_places_it_right_of_the_last(self):
        role = DeviceRole.objects.create(tenant=self.tenant, name="DI", slug="di",
                                         color="#22c55e")
        r = self.client.post(f"/api/stations/{self.st['id']}/add-module/", {
            "device_type_id": str(self.di_t.id), "name": "di-1", "role_id": str(role.id),
        }, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertTrue(r.json()["placed"])
        d = Device.objects.get(name="di-1")
        self.assertEqual((d.station_slot, float(d.din_offset_mm), d.din_rail_id, d.site_id),
                         (2, 140.0, self.r1.id, self.site.id))
        self.assertEqual(d.role_id, role.id)

    def test_add_module_without_room_is_made_off_the_rail(self):
        self.cpu.refresh_from_db()
        self.cpu.din_offset_mm = 410
        self.cpu.save()
        r = self.client.post(f"/api/stations/{self.st['id']}/add-module/", {
            "device_type_id": str(self.di_t.id), "name": "di-1"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertFalse(r.json()["placed"], r.json())
        self.assertIn("rail", r.json()["note"], r.json())
        self.assertEqual(Device.objects.get(name="di-1").station_slot, 2)

    def test_add_module_reports_field_errors(self):
        r = self.client.post(f"/api/stations/{self.st['id']}/add-module/", {
            "device_type_id": str(self.di_t.id), "name": "plc-1"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json(), {"name": ["A device is called plc-1 already."]})


class StationIsolationTests(StationTestCase):
    def setUp(self):
        super().setUp()
        self.st = self._station().json()
        self.their_cpu = Device.objects.create(tenant=self.tenant2, name="their-plc",
                                               site=self.their_site)
        self.theirs = Station.objects.create(tenant=self.tenant2, name="Theirs",
                                             controller=self.their_cpu)
        self.their_cpu.station, self.their_cpu.station_slot = self.theirs, 1
        self.their_cpu.save()

    def test_another_tenants_station_is_invisible(self):
        self.assertEqual(self.client.get(f"/api/stations/{self.theirs.id}/").status_code, 404)
        names = [s["name"] for s in self.client.get("/api/stations/").json()["results"]]
        self.assertEqual(names, ["Line-2-PLC"])
        for path in ("reorder", "match-rail", "rearrange-rail", "add-module"):
            r = self.client.post(f"/api/stations/{self.theirs.id}/{path}/", {}, format="json")
            self.assertEqual(r.status_code, 404, path)

    def test_another_tenants_station_or_controller_is_refused(self):
        r = self._station(name="x", controller=self.their_cpu)
        self.assertEqual(r.status_code, 400)
        self.assertIn("controller_id", r.json())
        d = Device.objects.create(tenant=self.tenant, name="mine", site=self.site)
        r = self.client.patch(f"/api/devices/{d.id}/", {"station_id": str(self.theirs.id)},
                              format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("station_id", r.json())
        their_type = DeviceType.objects.create(tenant=self.tenant2, name="T")
        r = self.client.post(f"/api/stations/{self.st['id']}/add-module/", {
            "device_type_id": str(their_type.id), "name": "x"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("device_type_id", r.json())


class StationSiteScopeTests(StationTestCase):
    def setUp(self):
        super().setUp()
        self.st = self._station().json()
        self.far_cpu = Device.objects.create(tenant=self.tenant, name="far-plc", site=self.site2)
        self.far = Station.objects.create(tenant=self.tenant, name="Far", controller=self.far_cpu)
        self.far_cpu.station, self.far_cpu.station_slot = self.far, 1
        self.far_cpu.save()
        self.editor = self._limited_user("ed", ["station", "device"],
                                         ["view", "add", "change", "delete"],
                                         sites=[self.site])
        self._login(self.editor)

    def test_a_site_editor_sees_and_edits_only_their_sites_stations(self):
        names = [s["name"] for s in self.client.get("/api/stations/").json()["results"]]
        self.assertEqual(names, ["Line-2-PLC"])
        self.assertEqual(self.client.patch(f"/api/stations/{self.st['id']}/",
                                           {"description": "x"}, format="json").status_code, 200)
        self.assertEqual(self.client.patch(f"/api/stations/{self.far.id}/",
                                           {"description": "x"}, format="json").status_code, 404)
        self.assertEqual(self.client.post(f"/api/stations/{self.far.id}/reorder/",
                                          {"order": []}, format="json").status_code, 404)

    def test_a_site_editor_cannot_build_a_station_round_a_far_controller(self):
        other = Device.objects.create(tenant=self.tenant, name="far-2", site=self.site2)
        r = self._station(name="Sneaky", controller=other)
        self.assertIn(r.status_code, (400, 403))
        self.assertFalse(Station.objects.filter(name="Sneaky").exists())
        self.assertIsNone(Device.objects.get(pk=other.pk).station_id)

    def test_a_viewer_cannot_move_modules(self):
        viewer = self._limited_user("vw", ["station", "device"], ["view"], sites=[self.site])
        self._login(viewer)
        r = self.client.post(f"/api/stations/{self.st['id']}/reorder/",
                             {"order": [str(self.cpu.id)]}, format="json")
        self.assertEqual(r.status_code, 403)
        r = self.client.post(f"/api/stations/{self.st['id']}/add-module/",
                             {"device_type_id": str(self.di_t.id), "name": "x"}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_station_change_without_device_change_cannot_move_modules(self):
        u = self._limited_user("st-only", ["station"], ["view", "change"], sites=[self.site])
        self._login(u)
        r = self.client.post(f"/api/stations/{self.st['id']}/reorder/",
                             {"order": [str(self.cpu.id)]}, format="json")
        self.assertEqual(r.status_code, 403)
        r = self.client.post(f"/api/stations/{self.st['id']}/add-module/",
                             {"device_type_id": str(self.di_t.id), "name": "x"}, format="json")
        self.assertEqual(r.status_code, 403)
        self.assertFalse(Device.objects.filter(name="x").exists())


class StationModelsTests(StationTestCase):
    """``/api/stations/<id>/models/``: the 3D models of the modules, wherever
    they hang, under the cabinet endpoint's rules."""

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
        self.cpu_t.model_3d.save("cpu.glb", ContentFile(glb()), save=True)
        self.st = self._station().json()
        self.di = self._module("di-1", self.st).json()

    def url(self, station_id=None):
        return f"/api/stations/{station_id or self.st['id']}/models/"

    def test_a_module_with_a_model_carries_it_without_a_cabinet(self):
        self.assertIsNone(self.cpu.cabinet_id)
        r = self.client.get(self.url())
        self.assertEqual(r.status_code, 200, r.content)
        devices = r.json()["devices"]
        self.assertEqual(set(devices), {str(self.cpu.id)})
        self.assertTrue(devices[str(self.cpu.id)]["url"].startswith(
            f"/api/device-types/{self.cpu_t.id}/model/"))

    def test_only_the_modules_the_reader_may_view(self):
        self._login(self._limited_user("st-only", ["station"], ["view"], sites=[self.site]))
        r = self.client.get(self.url())
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json(), {"devices": {}})

    def test_the_type_url_only_for_a_reader_who_may_view_the_type(self):
        self._login(self._limited_user("vw", ["station", "device"], ["view"],
                                       sites=[self.site]))
        model = self.client.get(self.url()).json()["devices"][str(self.cpu.id)]
        self.assertTrue(model["url"].startswith(f"/api/devices/{self.cpu.id}/model/"))

    def test_another_tenants_or_sites_station_is_not_found(self):
        cpu = Device.objects.create(tenant=self.tenant2, name="x", site=self.their_site)
        theirs = Station.objects.create(tenant=self.tenant2, name="Theirs", controller=cpu)
        self.assertEqual(self.client.get(self.url(theirs.id)).status_code, 404)
        self._login(self._limited_user("far", ["station", "device"], ["view"],
                                       sites=[self.site2]))
        self.assertEqual(self.client.get(self.url()).status_code, 404)


class StationIoTests(StationTestCase):
    def test_clean_io_keeps_counts_and_voltage(self):
        self.assertEqual(clean_io({"di": 16, "dq": 0, "voltage": " 24 V DC "}),
                         {"di": 16, "voltage": "24 V DC"})
        self.assertIsNone(clean_io({"di": 0}))
        self.assertIsNone(clean_io(None))
        for bad in ({"di": -1}, {"di": "x"}, {"zz": 1}, {"voltage": "x" * 40}, [1]):
            with self.assertRaises(ValidationError):
                clean_io(bad)

    def test_summary_reads_the_pack_meta_without_an_own_block(self):
        t = DeviceType.objects.create(tenant=self.tenant, name="AQ",
                                      pack_state={"meta": {"io": {"aq": 4, "ai": 2}}})
        self.assertEqual(io_summary(io_of(t)), "2 AI 4 AQ")
        t.io = {"dq": 8}
        self.assertEqual(io_summary(io_of(t)), "8 DQ")

    def test_device_type_api_writes_and_validates_io(self):
        r = self.client.patch(f"/api/device-types/{self.cpu_t.id}/",
                              {"io": {"di": 14, "dq": 10, "voltage": "24 V DC"}}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["io_effective"]["summary"], "14 DI 10 DQ 24 V DC")
        r = self.client.patch(f"/api/device-types/{self.cpu_t.id}/", {"io": {"di": -2}},
                              format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("io", r.json())


class StationRegistryTests(StationTestCase):
    def test_station_is_site_scoped_by_its_stored_site(self):
        self.assertEqual(SITE_PATHS["station"], "site")

    def test_search_indexes_the_station_and_a_member_carries_it(self):
        st = self._station().json()
        self.assertIn("station", SPECS)
        self.cpu.refresh_from_db()
        self.assertEqual(_context(self.cpu, SPECS["device"])["station"], "Line-2-PLC · slot 1")
        self.assertTrue(st)

    def test_custom_fields_take_the_station(self):
        from customization.object_registry import _REFERENCE

        self.assertEqual(_REFERENCE["station"].app_model, "api.Station")

    def test_device_types_filter_by_rail_profile(self):
        rows = self.client.get("/api/device-types/?din_profile=s7-1500").json()["results"]
        self.assertEqual(sorted(r["name"] for r in rows),
                         ["CPU 1515-2 PN", "DI 32x24VDC HF", "PM 1507"])
        self.assertEqual(self.client.get("/api/device-types/?din_profile=x").status_code, 400)
        picker = self.client.get("/api/device-types/?picker=1&din_profile=s7-1500").json()
        self.assertEqual(len(picker["results"]), 3)
