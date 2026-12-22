"""I/O systems (#570): which I/O devices a controller talks to.

CRUD, one number and one name per device in a system, the PROFINET and
PROFIBUS rules, the site a system shares with its controller, tenant
isolation, site-limited and view-only people, the change log, and what goes
when a controller, an I/O device or a system is deleted."""

from __future__ import annotations

from django.db import IntegrityError, transaction
from django.test import SimpleTestCase

from audit.models import ChangeLogEntry
from auth_api.site_paths import SITE_PATHS

from .io_systems import profinet_name_error
from .models import Device, IoDevice, IoSystem, Rack, Station
from .search_index import SPECS
from .tests_cabinets import CabinetTestCase


class ProfinetNameTests(SimpleTestCase):
    def test_good_names(self):
        for name in ("et200sp-line2", "a", "1", "plc.line-2.cell1", "port-x", "port-1234",
                     "x" * 63, ".".join(["x" * 59] * 4), "1.2.3", "10.0.0.x"):
            self.assertIsNone(profinet_name_error(name), name)

    def test_bad_names(self):
        for name, part in (
            ("ET200", "lowercase"), ("a_b", "lowercase"), ("a b", "lowercase"),
            ("pumpe-ø", "lowercase"), ("²a", "lowercase"),
            ("-a", "hyphen"), ("a-", "hyphen"), ("a.-b", "hyphen"), ("a-.b", "hyphen"),
            ("a..b", "empty"), (".a", "empty"), ("a.", "empty"),
            ("x" * 64, "63"), (".".join(["x" * 60] * 4), "240"),
            ("192.168.0.1", "IP address"), ("999.1.1.1", "IP address"),
            ("port-001", "port"), ("port-001-00002", "port"), ("port-001.plc", "port"),
        ):
            self.assertIn(part, profinet_name_error(name) or "", name)


class IoTestCase(CabinetTestCase):
    def setUp(self):
        super().setUp()
        self.plc = self._dev("plc-1")
        self.et1 = self._dev("et200-1")
        self.et2 = self._dev("et200-2")
        self.sys = IoSystem.objects.create(
            tenant=self.tenant, name="Line 2", controller=self.plc, number=100)

    def _dev(self, name, site=None, tenant=None):
        return Device.objects.create(
            tenant=tenant or self.tenant, name=name, site=site or self.site)

    def _add(self, device, number=None, name="", system=None, **extra):
        return self.client.post("/api/io-devices/", {
            "io_system_id": str((system or self.sys).pk), "device_id": str(device.pk),
            "device_number": number, "device_name": name, **extra}, format="json")

    def _patch(self, path, body):
        return self.client.patch(path, body, format="json")


class IoSystemCrudTests(IoTestCase):
    def test_create_reads_back_the_controllers_site(self):
        r = self.client.post("/api/io-systems/", {
            "name": "DP", "controller_id": str(self.plc.pk), "protocol": "profibus",
            "number": 1, "description": "Press"}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        self.assertEqual(body["controller"], {"id": str(self.plc.pk), "name": "plc-1"})
        self.assertEqual(body["site"], {"id": str(self.site.pk), "name": "plant-1"})
        self.assertEqual((body["protocol_display"], body["device_count"]), ("PROFIBUS", 0))

    def test_a_controller_and_a_known_protocol_are_needed(self):
        r = self.client.post("/api/io-systems/", {"name": "x"}, format="json")
        self.assertEqual(r.json(), {"controller_id": ["Pick the controller."]})
        r = self._patch(f"/api/io-systems/{self.sys.pk}/", {"protocol": "canopen"})
        self.assertEqual(list(r.json()), ["protocol"])
        r = self._patch(f"/api/io-systems/{self.sys.pk}/", {"controller_id": None})
        self.assertEqual(list(r.json()), ["controller_id"])

    def test_filters(self):
        st = Station.objects.create(tenant=self.tenant, name="ST", controller=self.plc)
        Device.objects.filter(pk=self.plc.pk).update(station=st, station_slot=1)
        far = self._dev("far", site=self.site2)
        IoSystem.objects.create(tenant=self.tenant, name="Far", controller=far,
                                protocol="profibus")
        for q, names in ((f"station={st.pk}", ["Line 2"]), (f"controller={far.pk}", ["Far"]),
                         (f"site={self.site2.pk}", ["Far"]), ("protocol=profibus", ["Far"]),
                         ("search=plc-1", ["Line 2"])):
            rows = self.client.get(f"/api/io-systems/?{q}").json()["results"]
            self.assertEqual([r["name"] for r in rows], names, q)

    def test_a_new_controller_fits_the_devices(self):
        self._add(self.et1, 1)
        url = f"/api/io-systems/{self.sys.pk}/"
        r = self._patch(url, {"controller_id": str(self.et1.pk)})
        self.assertEqual(r.json(), {
            "controller_id": ["et200-1 is an I/O device here: remove it first."]})
        r = self._patch(url, {"controller_id": str(self._dev("far", self.site2).pk)})
        self.assertEqual(r.json(), {
            "controller_id": ["far is at another site than the I/O devices."]})
        self.assertEqual(
            self._patch(url, {"controller_id": str(self.et2.pk)}).status_code, 200)

    def test_a_new_protocol_fits_the_devices(self):
        self._add(self.et1, 200)
        url = f"/api/io-systems/{self.sys.pk}/"
        r = self._patch(url, {"protocol": "profibus"})
        self.assertEqual(r.json(), {
            "protocol": ["et200-1: PROFIBUS addresses are 0 to 126."]})
        self.assertEqual(self._patch(url, {"protocol": "modbus_tcp"}).status_code, 200)


class IoDeviceRuleTests(IoTestCase):
    def test_add_reads_back_what_the_table_shows(self):
        r = self._add(self.et1, 3, "et200-1.line2")
        self.assertEqual(r.status_code, 201, r.content)
        body = r.json()
        self.assertEqual(body["io_system"], {
            "id": str(self.sys.pk), "name": "Line 2", "protocol": "profinet",
            "controller": {"id": str(self.plc.pk), "name": "plc-1"}})
        self.assertEqual(body["device"]["name"], "et200-1")
        self.assertEqual((body["device_number"], body["device_name"]), (3, "et200-1.line2"))
        rows = self.client.get(f"/api/io-devices/?device={self.et1.pk}").json()["results"]
        self.assertEqual([r["id"] for r in rows], [body["id"]])

    def test_each_is_unique_in_its_system(self):
        self._add(self.et1, 1, "et-1")
        r = self._add(self.et1, 2)
        self.assertEqual(r.json(), {"device_id": ["et200-1 is in Line 2 already."]})
        r = self._add(self.et2, 1, "et-1")
        self.assertEqual(r.json(), {
            "device_number": ["1 is taken by et200-1; the next free one is 2."],
            "device_name": ["et-1 is taken by et200-1."]})
        # Names compare without case where the protocol allows capitals.
        IoSystem.objects.filter(pk=self.sys.pk).update(protocol="ethernet_ip")
        self.assertEqual(list(self._add(self.et2, 2, "ET-1").json()), ["device_name"])
        # Another system has its own numbers; blanks never clash.
        other = IoSystem.objects.create(tenant=self.tenant, name="B", controller=self.plc)
        self.assertEqual(self._add(self.et1, 1, "et-1", system=other).status_code, 201)
        self.assertEqual(self._add(self.et2, system=other).status_code, 201)
        self.assertEqual(self._add(self._dev("et3"), system=other).status_code, 201)

    def test_the_database_holds_the_uniques(self):
        IoDevice.objects.create(io_system=self.sys, device=self.et1, device_number=1,
                                device_name="abc")
        for kw in ({"device": self.et1}, {"device": self.et2, "device_number": 1},
                   {"device": self.et2, "device_name": "ABC"}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                IoDevice.objects.create(io_system=self.sys, **kw)

    def test_an_edit_keeps_its_own_number_and_name(self):
        pk = self._add(self.et1, 1, "et-1").json()["id"]
        r = self._patch(f"/api/io-devices/{pk}/", {
            "io_system_id": str(self.sys.pk), "device_id": str(self.et1.pk),
            "device_number": 1, "device_name": "et-1", "description": "Press"})
        self.assertEqual(r.status_code, 200, r.content)

    def test_an_io_device_stays_in_its_system(self):
        pk = self._add(self.et1, 1).json()["id"]
        other = IoSystem.objects.create(tenant=self.tenant, name="B", controller=self.plc)
        r = self._patch(f"/api/io-devices/{pk}/", {"io_system_id": str(other.pk)})
        self.assertEqual(list(r.json()), ["io_system_id"])

    def test_the_controller_is_no_io_device_of_its_own(self):
        r = self._add(self.plc, 1)
        self.assertEqual(r.json(), {"device_id": ["plc-1 is the controller of Line 2."]})

    def test_profinet_name_is_a_field_error(self):
        r = self._add(self.et1, 1, "ET200")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(list(r.json()), ["device_name"])

    def test_profibus_addresses(self):
        IoSystem.objects.filter(pk=self.sys.pk).update(protocol="profibus")
        r = self._add(self.et1, 127)
        self.assertEqual(r.json(), {"device_number": ["PROFIBUS addresses are 0 to 126."]})
        self.assertEqual(list(self._add(self.et1, -1).json()), ["device_number"])
        self.assertEqual(self._add(self.et1, 0, "Any Name_1").status_code, 201)
        self.assertEqual(self._add(self.et2, 126).status_code, 201)

    def test_io_devices_are_at_the_controllers_site(self):
        r = self._add(self._dev("far", self.site2), 1)
        self.assertEqual(r.json(), {
            "device_id": ["Line 2 is at plant-1; its I/O devices must be too."]})

    def test_a_system_without_a_controller_takes_no_devices(self):
        self.plc.delete()
        self.assertEqual(list(self._add(self.et1, 1).json()), ["io_system_id"])

    def test_neither_end_moves_site_alone(self):
        self._add(self.et1, 1)
        for d in (self.et1, self.plc):
            r = self._patch(f"/api/devices/{d.pk}/", {"site_id": str(self.site2.pk)})
            self.assertEqual(r.status_code, 400)
            self.assertIn("Line 2", r.json()["site_id"][0])
        IoDevice.objects.all().delete()
        r = self._patch(f"/api/devices/{self.et1.pk}/", {"site_id": str(self.site2.pk)})
        self.assertEqual(r.status_code, 200, r.content)

    def test_a_rack_move_keeps_the_system_together(self):
        rack = Rack.objects.create(tenant=self.tenant, name="R1", site=self.site)
        Device.objects.filter(pk=self.et1.pk).update(rack=rack)
        self._add(self.et1, 1)

        def codes():
            r = self.client.post(f"/api/racks/{rack.pk}/move/?dry_run=1",
                                 {"site_id": str(self.site2.pk)}, format="json")
            return [b["code"] for b in r.json()["blockers"]]

        self.assertIn("io_system", codes())
        Device.objects.filter(pk=self.plc.pk).update(rack=rack)
        self.assertNotIn("io_system", codes())

    def test_a_delivery_takes_neither_end(self):
        from deliveries.services import _device_report

        self._add(self.et1, 1)
        out = _device_report([self.et1, self.plc, self.et2], self.site2, self.site.pk,
                             False, self.tenant)
        self.assertEqual(out[self.et1.pk][0], ["In an I/O system. Remove it there first."])
        self.assertEqual(out[self.plc.pk][0], ["Controls I/O devices. Remove them first."])
        self.assertEqual(out[self.et2.pk][0], [])


class IoDeleteTests(IoTestCase):
    def test_deleting_the_controller_keeps_the_system_and_its_devices(self):
        self._add(self.et1, 1)
        r = self.client.delete(f"/api/devices/{self.plc.pk}/")
        self.assertEqual(r.status_code, 204, r.content)
        body = self.client.get(f"/api/io-systems/{self.sys.pk}/").json()
        self.assertEqual((body["controller"], body["site"]["name"], body["device_count"]),
                         (None, "plant-1", 1))
        # Its replacement takes the list over.
        new = self._dev("plc-2")
        r = self._patch(f"/api/io-systems/{self.sys.pk}/", {"controller_id": str(new.pk)})
        self.assertEqual(r.status_code, 200, r.content)

    def test_deleting_a_device_takes_it_out_and_says_so(self):
        self._add(self.et1, 1, "et-1")
        self.client.delete(f"/api/devices/{self.et1.pk}/")
        self.assertFalse(IoDevice.objects.exists())
        entry = ChangeLogEntry.objects.filter(
            object_type="api.iosystem", object_id=str(self.sys.pk)).latest("timestamp")
        diff = entry.changes["devices"]
        self.assertEqual((diff["old"], diff["new"]), ("1 · et200-1 · et-1", None))

    def test_removing_and_deleting_keep_the_devices(self):
        pk = self._add(self.et1, 1).json()["id"]
        self._add(self.et2, 2)
        self.assertEqual(self.client.delete(f"/api/io-devices/{pk}/").status_code, 204)
        r = self.client.post("/api/io-systems/bulk-delete/", {"ids": [str(self.sys.pk)]},
                             format="json")
        self.assertEqual(r.json()["deleted"], 1, r.content)
        self.assertFalse(IoDevice.objects.exists())
        self.assertEqual(Device.objects.filter(pk__in=[self.et1.pk, self.et2.pk]).count(), 2)

    def test_the_tenant_goes_with_its_systems(self):
        self._add(self.et1, 1)
        r = self.client.delete(f"/api/tenants/{self.tenant.pk}/")
        self.assertEqual(r.status_code, 204, r.content)
        self.assertFalse(IoSystem.objects.filter(pk=self.sys.pk).exists())


class IoAuditTests(IoTestCase):
    def test_a_system_and_its_devices_share_a_change_log(self):
        sid = self.client.post("/api/io-systems/", {
            "name": "DP", "controller_id": str(self.plc.pk)}, format="json").json()["id"]
        system = IoSystem.objects.get(pk=sid)
        pk = self._add(self.et1, 1, "et-1", system=system).json()["id"]
        self._patch(f"/api/io-devices/{pk}/", {"device_number": 4})
        self._patch(f"/api/io-devices/{pk}/", {"device_number": 4})  # no change, no entry
        self.client.delete(f"/api/io-devices/{pk}/")
        self.client.delete(f"/api/io-systems/{sid}/")
        rows = list(ChangeLogEntry.objects.filter(
            object_type="api.iosystem", object_id=sid).order_by("timestamp"))
        self.assertEqual([e.action for e in rows],
                         ["create", "update", "update", "update", "delete"])
        diffs = [e.changes["devices"] for e in rows[1:4]]
        self.assertEqual([(d["old"], d["new"]) for d in diffs], [
            (None, "1 · et200-1 · et-1"),
            ("1 · et200-1 · et-1", "4 · et200-1 · et-1"),
            ("4 · et200-1 · et-1", None)])
        self.assertEqual({e.object_site_id for e in rows}, {self.site.pk})


class IoIsolationTests(IoTestCase):
    def setUp(self):
        super().setUp()
        self.their_dev = self._dev("their-et", self.their_site, self.tenant2)
        their_plc = self._dev("their-plc", self.their_site, self.tenant2)
        self.theirs = IoSystem.objects.create(tenant=self.tenant2, name="Theirs",
                                              controller=their_plc)
        self.their_row = IoDevice.objects.create(io_system=self.theirs, device=self.their_dev,
                                                 device_number=1)

    def test_another_tenants_rows_are_not_there(self):
        for path in (f"io-systems/{self.theirs.pk}", f"io-devices/{self.their_row.pk}"):
            self.assertEqual(self.client.get(f"/api/{path}/").status_code, 404)
            self.assertEqual(self.client.delete(f"/api/{path}/").status_code, 404)
        self.assertEqual(self.client.get("/api/io-devices/").json()["results"], [])
        for kind, pk in (("io-systems", self.theirs.pk), ("io-devices", self.their_row.pk)):
            r = self.client.post(f"/api/{kind}/bulk-delete/", {"ids": [str(pk)]}, format="json")
            self.assertEqual(r.json()["deleted"], 0)

    def test_another_tenants_ids_are_refused(self):
        r = self.client.post("/api/io-systems/", {
            "name": "x", "controller_id": str(self.their_dev.pk)}, format="json")
        self.assertEqual(list(r.json()), ["controller_id"])
        self.assertEqual(list(self._add(self.their_dev, 1).json()), ["device_id"])
        self.assertEqual(list(self._add(self.et1, 2, system=self.theirs).json()),
                         ["io_system_id"])


class IoSiteScopeTests(IoTestCase):
    CRUD = ["view", "add", "change", "delete"]

    def setUp(self):
        super().setUp()
        self.row = IoDevice.objects.create(io_system=self.sys, device=self.et1, device_number=1)
        self.far_plc = self._dev("far-plc", self.site2)
        self.far_et = self._dev("far-et", self.site2)
        self.far = IoSystem.objects.create(tenant=self.tenant, name="Far",
                                           controller=self.far_plc)
        self.far_row = IoDevice.objects.create(io_system=self.far, device=self.far_et,
                                               device_number=1)

    def _as(self, types, actions):
        self._login(self._limited_user("u", types, actions, sites=[self.site]))

    def test_a_site_editor_works_at_their_site_only(self):
        self._as(["iosystem", "device"], self.CRUD)
        names = [s["name"] for s in self.client.get("/api/io-systems/").json()["results"]]
        self.assertEqual(names, ["Line 2"])
        rows = self.client.get("/api/io-devices/").json()["results"]
        self.assertEqual([r["id"] for r in rows], [str(self.row.pk)])
        self.assertEqual(self._add(self.et2, 2).status_code, 201)
        self.assertEqual(self._patch(f"/api/io-devices/{self.row.pk}/",
                                     {"device_number": 5}).status_code, 200)
        self.assertEqual(self.client.delete(f"/api/io-devices/{self.row.pk}/").status_code, 204)
        # The other site's system, its rows and its devices.
        self.assertEqual(list(self._add(self.et1, 2, system=self.far).json()), ["io_system_id"])
        self.assertEqual(list(self._add(self.far_et, 9).json()), ["device_id"])
        for path in (f"io-devices/{self.far_row.pk}", f"io-systems/{self.far.pk}"):
            self.assertEqual(self._patch(f"/api/{path}/", {"description": "x"}).status_code, 404)
            self.assertEqual(self.client.delete(f"/api/{path}/").status_code, 404)
        r = self.client.post("/api/io-systems/", {
            "name": "x", "controller_id": str(self.far_plc.pk)}, format="json")
        self.assertEqual(r.status_code, 400)

    def test_reading_everywhere_writes_only_at_the_granted_site(self):
        self._as(["iosystem"], self.CRUD)
        from django.contrib.auth.models import User

        from auth_api.models import ObjectPermission
        perm = ObjectPermission.objects.create(
            name="read all", object_types=["device", "iosystem"], actions=["view"])
        perm.users.add(User.objects.get(username="u"))
        self.assertEqual(len(self.client.get("/api/io-systems/").json()["results"]), 2)
        self.assertEqual(self.client.delete(
            f"/api/io-devices/{self.far_row.pk}/").status_code, 404)
        self.assertEqual(list(self._add(self._dev("far-2", self.site2), 2,
                                        system=self.far).json()), ["io_system_id"])
        r = self.client.post("/api/io-systems/", {
            "name": "x", "controller_id": str(self.far_plc.pk)}, format="json")
        self.assertEqual(r.status_code, 403)
        r = self.client.post("/api/io-devices/bulk-delete/", {
            "ids": [str(self.row.pk), str(self.far_row.pk)]}, format="json")
        self.assertEqual(r.json()["deleted_ids"], [str(self.row.pk)])

    def test_io_devices_need_change_on_the_system(self):
        # add and delete on the system are not enough, change alone is.
        self._as(["iosystem", "device"], ["view", "add", "delete"])
        self.assertEqual(self._add(self.et2, 2).status_code, 403)
        self.assertEqual(self.client.delete(f"/api/io-devices/{self.row.pk}/").status_code, 403)

    def test_change_alone_writes_io_devices(self):
        self._as(["iosystem", "device"], ["view", "change"])
        self.assertEqual(self._add(self.et2, 2).status_code, 201)
        self.assertEqual(self.client.delete(f"/api/io-devices/{self.row.pk}/").status_code, 204)
        self.assertEqual(self.client.delete(f"/api/io-systems/{self.sys.pk}/").status_code, 403)

    def test_a_viewer_reads_and_writes_nothing(self):
        self._as(["iosystem", "device"], ["view"])
        self.assertEqual(self.client.get(f"/api/io-devices/{self.row.pk}/").status_code, 200)
        body = self.client.get(f"/api/io-systems/{self.sys.pk}/").json()
        self.assertEqual(body["permissions"], {"change": False, "delete": False})
        self.assertEqual(self._add(self.et2, 2).status_code, 403)
        for path in (f"io-devices/{self.row.pk}", f"io-systems/{self.sys.pk}"):
            self.assertEqual(self._patch(f"/api/{path}/", {"description": "x"}).status_code, 403)
            self.assertEqual(self.client.delete(f"/api/{path}/").status_code, 403)
        for kind, pk in (("io-devices", self.row.pk), ("io-systems", self.sys.pk)):
            r = self.client.post(f"/api/{kind}/bulk-delete/", {"ids": [str(pk)]}, format="json")
            self.assertEqual(r.status_code, 403)

    def test_without_a_grant_there_is_nothing(self):
        self._as(["device"], self.CRUD)
        for kind in ("io-systems", "io-devices"):
            self.assertEqual(self.client.get(f"/api/{kind}/").status_code, 403)

    def test_a_device_the_caller_may_not_view_is_not_named(self):
        self._as(["iosystem"], self.CRUD)
        row = self.client.get(f"/api/io-devices/{self.row.pk}/").json()
        self.assertIsNone(row["device"])
        self.assertIsNone(row["io_system"]["controller"])
        self.assertNotIn("et200-1", str(self.client.get("/api/io-devices/").json()))
        self.assertEqual(list(self._add(self.et2, 1).json()), ["device_id"])


class IoRegistryTests(IoTestCase):
    def test_the_registries_know_the_system(self):
        from customization.object_registry import _REFERENCE

        self.assertEqual(SITE_PATHS["iosystem"], "site")
        self.assertIn("iosystem", SPECS)
        self.assertEqual(_REFERENCE["iosystem"].app_model, "api.IoSystem")

    def test_lists_take_the_same_queries_for_more_rows(self):
        from django.db import connection
        from django.test.utils import CaptureQueriesContext

        self._add(self.et1, 1)

        def count(path):
            with CaptureQueriesContext(connection) as ctx:
                self.client.get(path)
            return len(ctx)

        paths = ("/api/io-devices/", "/api/io-systems/")
        for p in paths:
            count(p)
        before = [count(p) for p in paths]
        for i in range(3):
            self._add(self._dev(f"et-{i}"), 10 + i)
            IoSystem.objects.create(tenant=self.tenant, name=f"S{i}", controller=self.plc)
        self.assertEqual([count(p) for p in paths], before)
