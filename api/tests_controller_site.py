"""Stations and I/O systems keep their controller's site (#570): when the
controller moves, when it is deleted, and who sees and repairs them then.
Also what a reader who may not view a device or a system is told of it, and
deliveries that would leave a device at another site than its group."""

from __future__ import annotations

import importlib

from django.apps import apps as django_apps
from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext

from audit.models import ChangeLogEntry
from deliveries.models import Delivery

from .models import Device, IoDevice, IoSystem, Rack, SearchEntry, Station, Status
from .tests_io_systems import IoTestCase

CRUD = ["view", "add", "change", "delete"]


class _Base(IoTestCase):
    def setUp(self):
        super().setUp()
        self.st = Station.objects.create(tenant=self.tenant, name="ST-1", controller=self.plc)
        self._seat(self.plc, 1)

    def _seat(self, device, slot, station=None):
        device.refresh_from_db()
        device.station, device.station_slot = station or self.st, slot
        device.save()

    def _admin(self):
        self._login(User.objects.get(username="admin"))

    def _as(self, types, sites=None, name="u", constraints=None):
        u = self._limited_user(name, types, CRUD, sites=sites)
        if constraints:
            u.object_permissions.update(constraints=constraints)
        self._login(u)

    def _sites(self):
        self.sys.refresh_from_db()
        self.st.refresh_from_db()
        return self.sys.site, self.st.site


class ControllerSiteTests(_Base):
    def test_both_start_at_and_follow_the_controller(self):
        self.assertEqual(self._sites(), (self.site, self.site))
        r = self._patch(f"/api/devices/{self.plc.pk}/", {"site_id": str(self.site2.pk)})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self._sites(), (self.site2, self.site2))
        for obj, slug in ((self.sys, "iosystem"), (self.st, "station")):
            entry = ChangeLogEntry.objects.filter(
                object_type=f"api.{slug}", object_id=str(obj.pk)).latest("timestamp")
            self.assertEqual(entry.changes["site"]["new"], str(self.site2.pk))
            self.assertEqual(SearchEntry.objects.get(object_id=obj.pk).site_id, self.site2.pk)

    def test_both_follow_a_rack_move(self):
        rack = Rack.objects.create(tenant=self.tenant, name="R1", site=self.site)
        Device.objects.filter(pk=self.plc.pk).update(rack=rack)
        r = self.client.post(f"/api/racks/{rack.pk}/move/", {"site_id": str(self.site2.pk)},
                             format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self._sites(), (self.site2, self.site2))

    def test_a_rack_move_does_not_split_a_station(self):
        self._seat(self.et1, 2)
        rack = Rack.objects.create(tenant=self.tenant, name="R1", site=self.site)
        Device.objects.filter(pk=self.plc.pk).update(rack=rack)
        r = self.client.post(f"/api/racks/{rack.pk}/move/", {"site_id": str(self.site2.pk)},
                             format="json")
        self.assertEqual([b["code"] for b in r.json()["blockers"]], ["station"])

    def test_deleting_the_controller_leaves_both_at_their_site(self):
        self.assertEqual(SearchEntry.objects.get(object_id=self.sys.pk).subtitle, "plc-1")
        self.plc.delete()
        self.assertEqual(self._sites(), (self.site, self.site))
        for obj in (self.sys, self.st):
            entry = SearchEntry.objects.get(object_id=obj.pk)
            self.assertEqual((entry.site_id, entry.subtitle), (self.site.pk, ""))

    def test_another_site_sees_nothing_of_either_then(self):
        self._add(self.et1, 1, "secret-name")
        self.plc.delete()
        self.et1.delete()
        self._as(["iosystem", "station", "device"], sites=[self.site2])
        for path, obj in (("io-systems", self.sys), ("stations", self.st)):
            self.assertEqual(self.client.get(f"/api/{path}/{obj.pk}/").status_code, 404)
            r = self.client.get(f"/api/changelog/?object_id={obj.pk}")
            self.assertEqual(r.json()["count"], 0)
        self.assertEqual(self.client.get("/api/io-devices/").json()["count"], 0)
        self.assertNotIn("secret-name", self.client.get("/api/changelog/").content.decode())
        self.assertEqual(self.client.get("/api/search/?q=Line 2").json()["hits"], [])

    def test_its_own_site_picks_a_new_controller_there(self):
        self.plc.delete()
        new, far = self._dev("plc-2"), self._dev("far", self.site2)
        self._as(["iosystem", "station", "device"], sites=[self.site])
        for path in (f"/api/io-systems/{self.sys.pk}/", f"/api/stations/{self.st.pk}/"):
            self.assertEqual(self._patch(path, {"controller_id": str(new.pk)}).status_code,
                             200, path)
        self._admin()
        new.delete()
        for path in (f"/api/io-systems/{self.sys.pk}/", f"/api/stations/{self.st.pk}/"):
            r = self._patch(path, {"controller_id": str(far.pk)})
            self.assertEqual(r.status_code, 400)
            self.assertIn("pick a controller there", r.json()["controller_id"][0])

    def test_a_device_of_a_system_without_a_controller_stays_too(self):
        self._add(self.et1, 1)
        self._seat(self.et2, 2)
        self.plc.delete()
        for d in (self.et1, self.et2):
            r = self._patch(f"/api/devices/{d.pk}/", {"site_id": str(self.site2.pk)})
            self.assertEqual(list(r.json()), ["site_id"])

    def test_the_migration_stores_station_sites(self):
        self._seat(self.et1, 2)
        lost = Station.objects.create(tenant=self.tenant, name="Lost")
        self._seat(self._dev("m", self.site2), 0, station=lost)
        Station.objects.update(site=None)
        importlib.import_module("api.migrations.0321_io_systems").store_station_sites(
            django_apps, None)
        self.assertEqual(dict(Station.objects.values_list("name", "site_id")),
                         {"ST-1": self.site.pk, "Lost": self.site2.pk})


class HiddenNameTests(_Base):
    def test_the_change_log_hides_a_device(self):
        self._add(self.et1, 1, "drive-a")
        url = f"/api/changelog/?object_id={self.sys.pk}"
        diff = self.client.get(url).json()["results"][0]["changes"]["devices"]
        self.assertEqual(diff["new"], "1 · et200-1 · drive-a")
        self._as(["iosystem", "station"])
        r = self.client.get(url)
        self.assertEqual(r.json()["results"][0]["changes"]["devices"],
                         {"old": None, "new": "1 · Hidden · drive-a"})
        detail = self.client.get(f"/api/changelog/{r.json()['results'][0]['id']}/")
        for text in (r.content.decode(), detail.content.decode()):
            self.assertNotIn("et200-1", text)

    def test_searches_do_not_answer_for_a_hidden_controller(self):
        for user in (False, True):
            if user:
                self._as(["iosystem", "station"])
            n = 0 if user else 1
            for path in ("io-systems", "stations"):
                r = self.client.get(f"/api/{path}/?search=plc-1").json()
                self.assertEqual(r["count"], n, (path, user))
            hits = {h["type"]: h["subtitle"]
                    for q in ("Line 2", "ST-1")
                    for h in self.client.get(f"/api/search/?q={q}").json()["hits"]
                    if h["type"] in ("iosystem", "station")}
            name = "" if user else "plc-1"
            self.assertEqual(hits, {"iosystem": name, "station": name})

    def test_hidden_and_deleted_controllers_read_apart(self):
        new = self._dev("plc-2")
        self._as(["iosystem", "station", "device"], constraints={"name": "plc-2"})
        # The constraint is the device's; the other two are read in full.
        u = User.objects.get(username="u")
        u.object_permissions.update(object_types=["device"])
        from auth_api.models import ObjectPermission
        ObjectPermission.objects.create(
            name="rest", object_types=["iosystem", "station"], actions=CRUD).users.add(u)
        for path in (f"/api/io-systems/{self.sys.pk}/", f"/api/stations/{self.st.pk}/"):
            body = self.client.get(path).json()
            self.assertEqual((body["controller"], body["controller_hidden"]), (None, True))
            self.assertNotIn("plc-1", str(body))
            r = self._patch(path, {"controller_id": str(new.pk)})
            self.assertIn("may not view", r.json()["controller_id"][0])
            self.assertEqual(self._patch(path, {"description": "x"}).status_code, 200)
        self.assertEqual(self.client.get(f"/api/stations/{self.st.pk}/").json()["members"], [])
        self.plc.delete()
        for path in (f"/api/io-systems/{self.sys.pk}/", f"/api/stations/{self.st.pk}/"):
            body = self.client.get(path).json()
            self.assertEqual((body["controller"], body["controller_hidden"]), (None, False))

    def test_a_refusal_names_no_hidden_system_or_station(self):
        self._add(self.et1, 1)
        self._seat(self.et2, 2)
        self._as(["device", "site"])
        for d in (self.et1, self.et2, self.plc):
            r = self._patch(f"/api/devices/{d.pk}/", {"site_id": str(self.site2.pk)})
            self.assertEqual(r.status_code, 400)
            self.assertNotIn("Line 2", r.content.decode())
            self.assertNotIn("ST-1", r.content.decode())
        r = self._patch(f"/api/devices/{self.et1.pk}/",
                        {"station_id": str(self.st.pk), "station_slot": 0})
        self.assertIn("does not exist", r.json()["station_id"][0])


class DeliveryTests(_Base):
    def setUp(self):
        super().setUp()
        self.way = Status.objects.create(
            tenant=self.tenant, name="On way", slug="on-way", is_planned=True,
            available_to=["device", "inventoryitem"])

    def _send(self, *devices, **extra):
        return self.client.post("/api/deliveries/send/", {
            "devices": [str(d.pk) for d in devices], "parts": [],
            "status_id": str(self.way.pk), "destination_id": str(self.site2.pk), **extra},
            format="json")

    def _back(self, **body):
        d = Delivery.objects.get()
        return self.client.post(f"/api/deliveries/{d.pk}/cancel/", body, format="json").json()

    def _site(self, device):
        device.refresh_from_db()
        return device.site

    def test_a_controller_sent_alone_takes_its_system_along_and_back(self):
        self.assertEqual(self._send(self.plc).status_code, 200)
        self.assertEqual(self._sites(), (self.site2, self.site2))
        self.assertEqual(self._back()["rows"], [])
        self.assertEqual(self._sites(), (self.site, self.site))

    def test_a_station_is_sent_whole(self):
        self._seat(self.et1, 2)
        r = self._send(self.et1, dry_run=True).json()
        self.assertEqual(r["rows"][0]["blocked"],
                         ["In a station. Send all its modules, or take it out first."])
        self.assertEqual(self._send(self.plc, self.et1).json()["blocked"], 0)
        self.assertEqual(self._back()["rows"], [])
        self.assertEqual((self._site(self.et1), self._sites()[1]), (self.site, self.site))

    def test_a_cancel_leaves_what_joined_a_group_there(self):
        self._send(self.et1, self.et2, self._dev("free"))
        far = IoSystem.objects.create(tenant=self.tenant, name="Far",
                                      controller=self._dev("far-plc", self.site2))
        self.assertEqual(self._add(self.et1, 1, system=far).status_code, 201)
        far_st = Station.objects.create(tenant=self.tenant, name="FarST",
                                        controller=far.controller)
        self._seat(self.et2, 3, station=far_st)
        for body in ({"dry_run": True}, {}):
            rows = {r["name"]: r["kept"] for r in self._back(**body)["rows"]}
            self.assertEqual(rows, {
                "et200-1": ["In an I/O system here; left where it is. "
                            "Remove it there to move it."],
                "et200-2": ["In a station here; left where it is. Take it out to move it."]})
        self.assertEqual((self._site(self.et1), self._site(self.et2)),
                         (self.site2, self.site2))
        self.assertEqual(Device.objects.get(name="free").site, self.site)

    def test_a_controller_that_gained_devices_there_stays_with_them(self):
        self._send(self.plc, self.et1)
        self._add(self.et1, 1)
        self._add(self._dev("local", self.site2), 2)
        self.assertEqual(len(self._back()["rows"]), 2)
        self.assertEqual((self._site(self.plc), self._site(self.et1)), (self.site2, self.site2))
        self.assertEqual(self._sites()[0], self.site2)

    def test_a_group_that_was_all_sent_goes_back_together(self):
        self._send(self.plc, self.et1)
        self._add(self.et1, 1)
        self.assertEqual(self._back()["rows"], [])
        self.assertEqual((self._site(self.et1), self._sites()[0]), (self.site, self.site))


class CostAndLockTests(_Base):
    def _fill(self, n):
        for i in range(n):
            IoDevice.objects.create(io_system=self.sys, device=self._dev(f"n{i}"),
                                    device_number=i + 1)

    def test_deleting_a_system_logs_its_devices_in_one_write(self):
        self._fill(10)
        pk = str(self.sys.pk)
        with CaptureQueriesContext(connection) as ctx:
            self.sys.delete()
        inserts = [q for q in ctx.captured_queries
                   if q["sql"].startswith('INSERT INTO "audit_changelogentry"')]
        self.assertEqual(len(inserts), 2)  # the devices, the system
        self.assertLess(len(ctx), 25)
        self.assertEqual(ChangeLogEntry.objects.filter(
            object_id=pk, changes__devices__new=None,
            changes__has_key="devices", object_site_id=self.site.pk).count(), 10)

    def test_writes_hold_the_devices_before_the_system(self):
        def locks(call):
            with CaptureQueriesContext(connection) as ctx:
                self.assertLess(call().status_code, 300)
            return [("device" if 'FROM "api_device"' in q["sql"] else "iosystem")
                    for q in ctx.captured_queries if "FOR UPDATE" in q["sql"]
                    and ('FROM "api_device"' in q["sql"] or 'FROM "api_iosystem"' in q["sql"])]

        self.assertEqual(locks(lambda: self._add(self.et1, 1)), ["device", "iosystem"])
        self.assertIn("device", locks(lambda: self._patch(
            f"/api/devices/{self.et2.pk}/", {"site_id": str(self.site2.pk)})))
