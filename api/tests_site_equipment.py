"""The Equipment tab of a site (api.site_equipment, docs/models/site.md)."""
from __future__ import annotations

from datetime import timedelta

from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APITestCase

from api import site_equipment
from api.models import (
    Device,
    DeviceRole,
    DeviceType,
    Interface,
    InterfaceTemplate,
    InventoryItem,
    Manufacturer,
    Rack,
    SearchEntry,
    Site,
    Status,
)
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant


class _Base(APITestCase):
    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name="O", slug="o")
        cls.tenant = t = Tenant.objects.create(org=org, name="T", slug="t")
        cls.other = Tenant.objects.create(org=org, name="T2", slug="t2")
        cls.a = Site.objects.create(tenant=t, name="Aarhus")
        cls.b = Site.objects.create(tenant=t, name="Billund")
        cls.foreign_site = Site.objects.create(tenant=cls.other, name="Far")
        cls.mfr = Manufacturer.objects.create(tenant=t, name="C", slug="c")
        cls.dt = DeviceType.objects.create(tenant=t, manufacturer=cls.mfr, model="X", u_height=2)
        InterfaceTemplate.objects.create(device_type=cls.dt, name="Gi1", type="1000base-t")
        cls.foreign_type = DeviceType.objects.create(tenant=cls.other, model="Y", u_height=1)
        cls.role = DeviceRole.objects.create(tenant=t, name="Core", slug="core")
        cls.rack = Rack.objects.create(tenant=t, site=cls.a, name="R1", u_height=10)
        cls.rack_b = Rack.objects.create(tenant=t, site=cls.b, name="R2", u_height=10)
        both = ["device", "inventoryitem"]
        # Named nothing like the built-ins: flags and choices decide.
        cls.on_order = cls.status(t, "on-order", both, is_planned=True)
        cls.live = cls.status(t, "live", both, default_for=both)
        cls.shelf = cls.status(t, "shelf", both)
        cls.staged = cls.status(t, "staged", ["device"])
        cls.rack_only = cls.status(t, "rack-only", ["rack"])
        cls.foreign_status = cls.status(cls.other, "live", both)
        cls.admin = User.objects.create_superuser("root", password="x")
        UserProfile.objects.create(user=cls.admin).tenants.add(t, cls.other)

    @staticmethod
    def status(tenant, slug, available_to, **kw):
        s, _ = Status.objects.update_or_create(
            tenant=tenant, slug=slug,
            defaults={"name": slug.title(), "available_to": available_to, **kw})
        return s

    def setUp(self):
        cache.clear()
        self.login(self.admin)

    def login(self, user):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def member(self, name, *grants):
        """A user with ``(types, actions, sites)`` grants."""
        user = User.objects.create_user(name)
        UserProfile.objects.create(user=user).tenants.add(self.tenant)
        for i, (types, actions, sites) in enumerate(grants):
            p = ObjectPermission.objects.create(
                name=f"{name}-{i}", object_types=types, actions=actions)
            p.users.add(user)
            p.sites.set(sites)
        self.login(user)
        return user

    def editor(self, *sites, name="local", actions=("view", "add", "change")):
        return self.member(name, (["site", "device", "inventoryitem", "rack"],
                                  list(actions), sites))

    def device(self, name, status=None, site=None, **kw):
        return Device.objects.create(
            tenant=kw.pop("tenant", self.tenant), name=name, site=site or self.a,
            device_type=kw.pop("device_type", self.dt), status=status or self.on_order, **kw)

    def part(self, name, status=None, site=None, **kw):
        home = {} if "device" in kw else {"site": site or self.a}
        return InventoryItem.objects.create(
            name=name, status=status or self.on_order, **home, **kw)

    def url(self, what="", site=None):
        return f"/api/sites/{(site or self.a).pk}/equipment/{what}"

    def post(self, what, body, site=None):
        return self.client.post(self.url(what, site), body, format="json")


class ListTests(_Base):
    def names(self, body, group):
        return [r["name"] for r in body[group]["rows"]]

    def test_groups(self):
        today = timezone.localdate()
        self.device("undated")
        self.device("late", expected_on=today - timedelta(days=1), order_ref="PO-1")
        self.device("due", expected_on=today)
        self.part("optic", expected_on=today + timedelta(days=3))
        self.device("here", self.staged)
        self.part("spare", self.shelf)
        self.device("in-use", self.live)
        Device.objects.create(tenant=self.tenant, name="bare", site=self.a)
        self.device("elsewhere", site=self.b)
        body = self.client.get(self.url()).json()
        self.assertEqual(self.names(body, "arriving"), ["late", "due", "optic", "undated"])
        self.assertEqual((body["arriving"]["count"], body["arriving"]["late"]), (4, 1))
        late = body["arriving"]["rows"][0]
        self.assertEqual((late["arrival"], late["order_ref"], late["can_change"]),
                         ("late", "PO-1", True))
        self.assertEqual(self.names(body, "ready"), ["here", "spare"])
        self.assertEqual(body["installed"],
                         {"count": 2, "statuses": sorted([str(self.live.pk), "__none__"])})
        self.assertEqual(body["ready_statuses"], [str(self.staged.pk)])
        self.assertTrue(body["planned_devices_marked"])

    def test_ready_statuses_are_the_callers_choice(self):
        self.device("box", self.shelf)
        self.device("stage", self.staged)
        body = self.client.get(
            self.url(), {"ready": f"{self.shelf.pk},{self.on_order.pk},junk"}).json()
        self.assertEqual(self.names(body, "ready"), ["box"])
        # A planned status is arriving, whatever the link says.
        self.assertEqual(body["ready_statuses"], [str(self.shelf.pk)])
        body = self.client.get(self.url(), {"ready": ""}).json()
        self.assertEqual((self.names(body, "ready"), body["installed"]["count"]), ([], 2))

    def test_no_status_marked(self):
        Status.objects.filter(tenant=self.tenant).update(is_planned=False)
        self.device("sw")
        body = self.client.get(self.url()).json()
        self.assertFalse(body["planned_devices_marked"])
        self.assertEqual((body["arriving"]["count"], body["installed"]["count"]), (0, 1))

    def test_hides_what_the_reader_may_not_view(self):
        self.device("sw")
        self.part("optic")
        self.member("items", (["site", "inventoryitem"], ["view"], []))
        body = self.client.get(self.url()).json()
        self.assertEqual(self.names(body, "arriving"), ["optic"])
        self.assertIsNone(body["installed"])
        self.assertFalse(body["can_add"])
        self.assertFalse(body["arriving"]["rows"][0]["can_change"])

    def test_other_site_and_tenant_are_404(self):
        self.editor(self.b)
        self.assertEqual(self.client.get(self.url()).status_code, 404)
        self.assertEqual(self.client.get(self.url(site=self.foreign_site)).status_code, 404)

    def test_capped_and_constant_queries(self):
        def fill(n, start):
            for i in range(start, start + n):
                d = self.device(f"sw-{i}", role=self.role, rack=self.rack)
                self.device(f"st-{i}", self.staged)
                self.device(f"in-{i}", self.live)
                self.part(f"p-{i}", self.shelf)
                self.part(f"o-{i}", device=d)

        self.editor(self.a)
        fill(2, 0)
        self.client.get(self.url())
        with CaptureQueriesContext(connection, ) as few:
            self.client.get(self.url())
        fill(12, 2)
        with CaptureQueriesContext(connection) as many:
            body = self.client.get(self.url()).json()
        self.assertEqual(len(few), len(many))
        self.assertEqual(body["installed"]["count"], 14)
        old, site_equipment.LIST_CAP = site_equipment.LIST_CAP, 5
        self.addCleanup(setattr, site_equipment, "LIST_CAP", old)
        body = self.client.get(self.url()).json()
        self.assertEqual((len(body["arriving"]["rows"]), body["arriving"]["count"]), (5, 28))


class AddTests(_Base):
    def body(self, **kw):
        return {"name": "SW-[01-03]", "device_type_id": str(self.dt.pk),
                "status_id": str(self.on_order.pk), **kw}

    def test_a_role_local_to_another_site_is_refused_under_separation(self):
        from core.models import DeploymentSettings

        dep = DeploymentSettings.load()
        dep.enhanced_site_separation = True
        dep.save()
        role_b = DeviceRole.objects.create(tenant=self.tenant, name="B-role", slug="b-role",
                                           owning_site=self.b)
        r = self.post("add/", self.body(role_id=str(role_b.pk)))
        self.assertEqual(r.status_code, 400, r.content)
        self.assertIn("role_id", r.json())
        self.assertFalse(Device.objects.exists())

    def test_adds_a_range(self):
        r = self.post("add/", self.body(
            role_id=str(self.role.pk), expected_on="2027-01-15", order_ref="PO-7",
            rack_id=str(self.rack.pk), position=3, face="front"))
        self.assertEqual(r.status_code, 201, r.content)
        got = list(Device.objects.order_by("name"))
        self.assertEqual([(d.name, d.position, d.face) for d in got],
                         [("SW-01", 3, "front"), ("SW-02", 5, "front"), ("SW-03", 7, "front")])
        d = got[0]
        self.assertEqual((d.tenant, d.site, d.role, d.status, d.order_ref, str(d.expected_on)),
                         (self.tenant, self.a, self.role, self.on_order, "PO-7", "2027-01-15"))
        self.assertEqual(Interface.objects.filter(device__in=got, name="Gi1").count(), 3)
        self.assertEqual(ChangeLogEntry.objects.filter(
            object_type="api.device", action="create",
            object_id__in=[str(d.pk) for d in got]).count(), 3)
        self.assertEqual(SearchEntry.objects.filter(
            object_type="device", object_id__in=[d.pk for d in got]).count(), 3)

    def test_preview_writes_nothing(self):
        self.device("SW-02", site=self.b)
        r = self.post("add/", self.body(dry_run=True, rack_id=str(self.rack.pk), position=7))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual([(n["name"], n["position"], n["error"]) for n in r.json()["names"]], [
            ("SW-01", 7, None), ("SW-02", 9, "Already exists."),
            ("SW-03", 11, "Doesn't fit at U11 in a 10U rack.")])
        self.assertEqual(Device.objects.count(), 1)

    def test_a_clash_creates_none(self):
        self.device("SW-02")
        r = self.post("add/", self.body())
        self.assertEqual(r.status_code, 400)
        self.assertIn("SW-02: Already exists.", str(r.json()["name"]))
        self.assertEqual(Device.objects.count(), 1)
        self.device("holder", self.live, rack=self.rack, position=4)
        r = self.post("add/", self.body(name="N-[1-2]", rack_id=str(self.rack.pk), position=2))
        self.assertIn("N-2: Overlaps holder at U4.", str(r.json()["name"]))
        self.assertEqual(Device.objects.count(), 2)

    def test_half_width_share_a_unit(self):
        half = DeviceType.objects.create(tenant=self.tenant, name="H", model="H", u_height=1,
                                         rack_width="half")
        r = self.post("add/", self.body(
            device_type_id=str(half.pk), rack_id=str(self.rack.pk), position=1))
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual(list(Device.objects.order_by("name").values_list(
            "position", "rack_side")), [(1, "left"), (1, "right"), (2, "left")])
        r = self.post("add/", self.body(
            name="N-[1-2]", device_type_id=str(half.pk), rack_id=str(self.rack.pk), position=2,
            rack_side="right", dry_run=True))
        self.assertEqual([(n["position"], n["rack_side"], n["error"])
                          for n in r.json()["names"]], [(2, "right", None), (3, "left", None)])

    def test_refuses_bad_input(self):
        for field, body in (
            ("name", {"name": "SW-[1-200]"}), ("name", {"name": ""}),
            ("name", {"name": "SW-{1-3}"}),
            ("device_type_id", {"device_type_id": None}),
            ("device_type_id", {"device_type_id": str(self.foreign_type.pk)}),
            ("status_id", {"status_id": str(self.live.pk)}),
            ("status_id", {"status_id": str(self.foreign_status.pk)}),
            ("status_id", {"status_id": None}),
            ("rack_id", {"rack_id": str(self.rack_b.pk)}),
            ("rack_id", {"position": 3}),
            ("position", {"rack_id": str(self.rack.pk), "position": "x"}),
            ("expected_on", {"expected_on": "soon"}),
        ):
            with self.subTest(body=body):
                r = self.post("add/", self.body(**body))
                self.assertEqual(r.status_code, 400, r.content)
                self.assertIn(field, r.json())
        self.assertEqual(Device.objects.count(), 0)

    def test_site_limited_editor(self):
        self.editor(self.a)
        self.assertEqual(self.post("add/", self.body()).status_code, 201)
        self.assertEqual(self.post("add/", self.body(), self.b).status_code, 404)
        # Sees both sites, may add at one.
        self.member("two", (["site", "device"], ["view"], []),
                    (["device"], ["add", "change"], [self.a]))
        r = self.post("add/", self.body(name="B-[1-2]"), self.b)
        self.assertEqual(r.status_code, 403)
        self.assertFalse(self.client.get(self.url(site=self.b)).json()["can_add"])
        self.assertFalse(Device.objects.filter(site=self.b).exists())

    def test_view_only_and_constrained_grants(self):
        self.editor(name="viewer", actions=("view",))
        self.assertEqual(self.post("add/", self.body()).status_code, 403)
        self.member("narrow", (["site"], ["view"], []))
        p = ObjectPermission.objects.create(
            name="narrow-add", object_types=["device"], actions=["add"],
            constraints={"name__startswith": "AP"})
        p.users.add(User.objects.get(username="narrow"))
        cache.clear()
        self.assertEqual(self.post("add/", self.body()).status_code, 403)
        self.assertEqual(Device.objects.count(), 0)

    def test_another_tenants_site(self):
        self.assertEqual(self.post("add/", self.body(), self.foreign_site).status_code, 404)

    def test_local_catalog_of_another_site(self):
        from core.models import DeploymentSettings

        dep = DeploymentSettings.load()
        dep.enhanced_site_separation = True
        dep.save()
        cache.clear()
        self.dt.owning_site = self.b
        self.dt.save()
        r = self.post("add/", self.body())
        self.assertEqual((r.status_code, r.json()),
                         (400, {"device_type_id": "Belongs to another site."}))


class ReceiveTests(_Base):
    def row(self, obj, kind="device", **kw):
        return {"id": str(obj.pk), "kind": kind, **kw}

    def body(self, *rows, **kw):
        return {"rows": list(rows), "status_id": str(self.staged.pk),
                "part_status_id": str(self.shelf.pk), **kw}

    def test_receives_devices_and_parts(self):
        d, e = self.device("sw-1"), self.device("sw-2", serial_number="KEEP")
        p = self.part("optic")
        r = self.post("receive/", self.body(
            self.row(d, serial_number=" S1 ", asset_tag="A1"), self.row(e),
            self.row(p, "part", serial_number="S1")))
        self.assertEqual(r.status_code, 200, r.content)
        for o in (d, e, p):
            o.refresh_from_db()
        self.assertEqual((d.status, d.serial_number, d.asset_tag), (self.staged, "S1", "A1"))
        self.assertEqual((e.status, e.serial_number), (self.staged, "KEEP"))
        # In stock at the site it was ordered for.
        self.assertEqual((p.status, p.serial_number, p.site), (self.shelf, "S1", self.a))
        entries = ChangeLogEntry.objects.filter(action="update", access=False)
        self.assertEqual(entries.count(), 3)
        self.assertEqual(set(entries.get(object_id=str(d.pk)).changes),
                         {"status", "serial_number", "asset_tag"})
        self.assertEqual(entries.get(object_id=str(d.pk)).user, self.admin)
        self.assertIn("s1", SearchEntry.objects.get(
            object_type="device", object_id=d.pk).body.lower())

    def test_duplicates_are_named_per_row_and_nothing_is_saved(self):
        self.device("old", self.live, site=self.b, serial_number="s1", asset_tag="T9")
        self.part("card", self.shelf, asset_tag="T8")
        a, b, c, d = (self.device(f"n{i}") for i in range(4))
        r = self.post("receive/", self.body(
            self.row(a, serial_number="S1"), self.row(b, serial_number="X", asset_tag="t8"),
            self.row(c, serial_number="x"), self.row(d, serial_number="fine")))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["rows"], {
            str(a.pk): {"serial_number": "Already on old."},
            str(b.pk): {"serial_number": "Entered twice.", "asset_tag": "Already on card."},
            str(c.pk): {"serial_number": "Entered twice."}})
        self.assertIn("3 of 4", str(r.json()["detail"]))
        d.refresh_from_db()
        self.assertEqual((d.status, d.serial_number), (self.on_order, ""))

    def test_a_duplicate_out_of_sight_is_not_named(self):
        self.device("secret", self.live, site=self.b, serial_number="S1")
        d = self.device("sw")
        self.editor(self.a)
        r = self.post("receive/", self.body(self.row(d, serial_number="S1")))
        self.assertEqual(r.json()["rows"], {str(d.pk): {"serial_number": "Already in use."}})

    def test_status_choices(self):
        d = self.device("sw")
        for status in (None, self.on_order, self.rack_only, self.foreign_status):
            with self.subTest(status=status):
                r = self.post("receive/", self.body(
                    self.row(d), status_id=str(status.pk) if status else None))
                self.assertEqual(r.status_code, 400, r.content)
                self.assertIn("status_id", r.json())
        r = self.post("receive/", self.body(
            self.row(self.part("p"), "part"), part_status_id=str(self.staged.pk)))
        self.assertIn("part_status_id", r.json())

    def test_site_limited_editor(self):
        mine, theirs = self.device("mine"), self.device("theirs", site=self.b)
        self.editor(self.a)
        r = self.post("receive/", self.body(self.row(mine), self.row(theirs)))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["rows"], {str(theirs.pk): {"detail": site_equipment.NOT_HERE}})
        mine.refresh_from_db()
        self.assertEqual(mine.status, self.on_order)
        self.assertEqual(self.post("receive/", self.body(self.row(mine))).status_code, 200)

    def test_each_type_needs_its_own_grant(self):
        d, p = self.device("sw"), self.part("optic")
        self.member("devs", (["site", "device", "inventoryitem"], ["view"], []),
                    (["device"], ["change"], []))
        r = self.post("receive/", self.body(self.row(d), self.row(p, "part")))
        self.assertEqual(r.status_code, 403)
        d.refresh_from_db()
        self.assertEqual(d.status, self.on_order)

    def test_a_grant_that_ends_at_the_new_status_rolls_back(self):
        d = self.device("sw")
        user = self.member("narrow", (["site"], ["view"], []))
        p = ObjectPermission.objects.create(
            name="planned-only", object_types=["device"], actions=["view", "change"],
            constraints={"status__slug": "on-order"})
        p.users.add(user)
        cache.clear()
        self.assertEqual(self.post("receive/", self.body(self.row(d))).status_code, 403)
        d.refresh_from_db()
        self.assertEqual(d.status, self.on_order)

    def test_stale_and_malformed_rows(self):
        done = self.device("done", self.staged)
        r = self.post("receive/", self.body(self.row(done)))
        self.assertEqual(r.json()["rows"], {str(done.pk): {"detail": "Already received."}})
        d = self.device("sw")
        for rows in ([], "x", [1], [{"id": "x"}], [self.row(d)] * 2,
                     [self.row(d, serial_number="x" * 256)]):
            with self.subTest(rows=str(rows)[:40]):
                self.assertEqual(self.post("receive/", {
                    **self.body(), "rows": rows}).status_code, 400)
        far = Device.objects.create(tenant=self.other, name="far", site=self.foreign_site,
                                    status=self.foreign_status)
        r = self.post("receive/", self.body(self.row(far)))
        self.assertEqual(r.json()["rows"], {str(far.pk): {"detail": site_equipment.NOT_HERE}})

    def test_constant_queries(self):
        def run(names):
            rows = [self.row(self.device(n), serial_number=f"S-{n}") for n in names]
            rows += [self.row(self.part(f"p{n}"), "part", serial_number=f"P-{n}") for n in names]
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.post("receive/", self.body(*rows)).status_code, 200)
            return len(ctx)

        self.editor(self.a)
        run(["warm"])
        few = run(["a", "b"])
        self.assertEqual(run([f"c{i}" for i in range(15)]), few)


class InstallTests(_Base):
    def test_installs_with_and_without_a_position(self):
        a, b, c = (self.device(n, self.staged) for n in ("a", "b", "c"))
        r = self.post("install/", {"status_id": str(self.live.pk), "rows": [
            {"id": str(a.pk), "rack_id": str(self.rack.pk), "position": 1},
            {"id": str(b.pk), "rack_id": str(self.rack.pk), "position": 3, "face": "rear"},
            {"id": str(c.pk)}]})
        self.assertEqual(r.status_code, 200, r.content)
        for d in (a, b, c):
            d.refresh_from_db()
            self.assertEqual(d.status, self.live)
        self.assertEqual((a.rack, a.position, b.face, c.rack), (self.rack, 1, "rear", None))
        entries = ChangeLogEntry.objects.filter(action="update", object_type="api.device")
        self.assertEqual(entries.count(), 3)
        self.assertLessEqual({"status", "rack", "position"},
                             set(entries.get(object_id=str(a.pk)).changes))

    def test_two_rows_in_one_unit_save_none(self):
        a, b, c = (self.device(n, self.staged) for n in ("a", "b", "c"))
        r = self.post("install/", {"status_id": str(self.live.pk), "rows": [
            {"id": str(a.pk), "rack_id": str(self.rack.pk), "position": 1},
            {"id": str(b.pk), "rack_id": str(self.rack.pk), "position": 2},
            {"id": str(c.pk), "position": 2}]})
        self.assertEqual(r.status_code, 400)
        self.assertTrue(r.json()["rows"][str(b.pk)]["position"].startswith("Overlaps a at U1"))
        self.assertEqual(r.json()["rows"][str(c.pk)], {"rack_id": "Pick a rack."})
        self.assertFalse(Device.objects.filter(rack=self.rack).exists())
        self.assertFalse(Device.objects.filter(status=self.live).exists())

    def test_a_rack_at_another_site_is_refused(self):
        d = self.device("a", self.staged)
        r = self.post("install/", {"status_id": str(self.live.pk), "rows": [
            {"id": str(d.pk), "rack_id": str(self.rack_b.pk), "position": 1}]})
        self.assertIn("rack_id", r.json()["rows"][str(d.pk)])

    def test_permissions_and_status(self):
        mine, theirs = self.device("mine", self.staged), self.device("x", self.staged, self.b)
        part = self.part("optic")
        self.editor(self.a)

        def go(*rows, status=None):
            return self.post("install/", {
                "status_id": str((status or self.live).pk), "rows": list(rows)})

        self.assertEqual(go({"id": str(theirs.pk)}).status_code, 400)
        self.assertEqual(go({"id": str(part.pk), "kind": "part"}).status_code, 400)
        self.assertIn("status_id", go({"id": str(mine.pk)}, status=self.on_order).json())
        self.assertEqual(go({"id": str(mine.pk)}).status_code, 200)
        self.editor(self.a, name="viewer", actions=("view",))
        self.assertEqual(go({"id": str(mine.pk)}).status_code, 403)

    def test_constant_queries_without_a_position(self):
        def run(names):
            rows = [{"id": str(self.device(n, self.staged).pk)} for n in names]
            with CaptureQueriesContext(connection) as ctx:
                self.assertEqual(self.post("install/", {
                    "status_id": str(self.live.pk), "rows": rows}).status_code, 200)
            return len(ctx)

        run(["warm"])
        few = run(["a", "b"])
        self.assertEqual(run([f"c{i}" for i in range(15)]), few)
