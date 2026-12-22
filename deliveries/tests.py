"""Deliveries between sites (docs/features/deliveries.md)."""
from __future__ import annotations

from datetime import timedelta

from django.contrib.auth.models import Group, User
from django.core import mail
from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import (
    Cable,
    CableTermination,
    Device,
    DeviceRole,
    DeviceType,
    Interface,
    InventoryItem,
    IPAddress,
    Location,
    Manufacturer,
    Prefix,
    Rack,
    Site,
    Status,
)
from audit.models import ChangeLogEntry
from auth_api.api import assemble_site_role
from auth_api.models import ObjectPermission, UserProfile
from core.models import (
    DeploymentSettings,
    Notification,
    Organization,
    SiteSettings,
    Tag,
    Tenant,
    TenantSettings,
)

from .models import Delivery, DeliveryItem, DeliveryNotice

URL = "/api/deliveries/"


class _Base(APITestCase):
    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name="O", slug="o")
        cls.tenant = t = Tenant.objects.create(org=org, name="T", slug="t")
        cls.other = Tenant.objects.create(org=org, name="T2", slug="t2")
        cls.hq = Site.objects.create(tenant=t, name="Head office")
        cls.north = Site.objects.create(tenant=t, name="North")
        cls.south = Site.objects.create(tenant=t, name="South")
        cls.far = Site.objects.create(tenant=cls.other, name="Far")
        cls.mfr = Manufacturer.objects.create(tenant=t, name="C", slug="c")
        cls.dt = DeviceType.objects.create(tenant=t, manufacturer=cls.mfr, model="X",
                                           name="X", u_height=1)
        cls.role = DeviceRole.objects.create(tenant=t, name="Core", slug="core")
        cls.rack = Rack.objects.create(tenant=t, site=cls.hq, name="R1", u_height=10)
        both = ["device", "inventoryitem"]
        cls.on_way = cls.status(t, "on-the-way", both, is_planned=True)
        cls.live = cls.status(t, "live", both, default_for=both)
        cls.staged = cls.status(t, "staged", both)
        cls.admin = User.objects.create_superuser("root", password="x", email="root@x.test")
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

    def local_it(self, name, site, *, silo=False, email=True):
        """Today's one-click site editor role at ``site``."""
        user = User.objects.create_user(name, email=f"{name}@x.test" if email else "")
        UserProfile.objects.create(user=user).tenants.add(self.tenant)
        assemble_site_role(self.tenant, "editor", [site], user_ids=[user.pk], group_ids=[],
                           silo=silo, name=name)
        return user

    def device(self, name, site=None, status=None, **kw):
        return Device.objects.create(tenant=self.tenant, name=name, site=site or self.hq,
                                     device_type=self.dt, status=status or self.live, **kw)

    def part(self, name, site=None, status=None, **kw):
        return InventoryItem.objects.create(name=name, site=site or self.hq,
                                            status=status or self.staged, **kw)

    def send(self, devices=(), parts=(), dest=None, **kw):
        body = {"destination_id": str((dest or self.north).pk),
                "devices": [str(d.pk) for d in devices], "parts": [str(p.pk) for p in parts],
                "status_id": str(self.on_way.pk), **kw}
        return self.client.post(URL + "send/", body, format="json")

    def sent(self, devices=(), parts=(), **kw):
        r = self.send(devices, parts, **kw)
        self.assertEqual(r.status_code, 200, r.content)
        return Delivery.objects.get(pk=r.json()["delivery"]["id"])


class SendTests(_Base):
    def test_send_moves_and_snapshots(self):
        loc = Location.objects.create(tenant=self.tenant, site=self.hq, name="Store",
                                      slug="store")
        sw = self.device("sw1", rack=self.rack, position=3, face="front", location=loc)
        optic = self.part("optic")
        due = timezone.localdate() + timedelta(days=3)
        d = self.sent([sw], [optic], expected_on=due.isoformat(), carrier="DHL",
                      tracking="123")
        sw.refresh_from_db()
        optic.refresh_from_db()
        self.assertEqual((d.state, d.origin, d.destination), ("sent", self.hq, self.north))
        self.assertEqual((sw.site, sw.status, sw.rack, sw.position, sw.location),
                         (self.north, self.on_way, None, None, None))
        self.assertEqual(sw.expected_on, due)
        self.assertEqual((optic.site, optic.status), (self.north, self.on_way))
        item = d.items.get(device=sw)
        self.assertEqual(item.before["rack_id"], str(self.rack.pk))
        self.assertEqual(item.before["position"], 3)
        self.assertEqual(item.after["site_id"], str(self.north.pk))
        # Logged on the device and on the delivery.
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_type="api.device", object_id=str(sw.pk), changes__site__isnull=False
        ).exists())
        self.assertTrue(ChangeLogEntry.objects.filter(object_type="deliveries.delivery",
                                                      object_id=str(d.pk)).exists())
        self.assertIsNotNone(d.numid)

    def test_dry_run_writes_nothing_and_lists_what_is_in_the_way(self):
        sw = self.device("sw1", rack=self.rack, position=1)
        a = Interface.objects.create(device=sw, name="Gi1")
        b = Interface.objects.create(device=self.device("sw2"), name="Gi1")
        cable = Cable.objects.create(tenant=self.tenant)
        CableTermination.objects.create(cable=cable, end="A", interface=a)
        CableTermination.objects.create(cable=cable, end="B", interface=b)
        pfx = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24")
        IPAddress.objects.create(tenant=self.tenant, ip_address="10.0.0.1", prefix=pfx,
                                 assigned_device=sw)
        free = self.device("sw3")
        r = self.send([sw, free], dry_run=True)
        self.assertEqual(r.status_code, 200)
        body = r.json()
        rows = {row["name"]: row for row in body["rows"]}
        self.assertEqual(rows["sw1"]["blocked"], ["Cabled. Remove its cables first."])
        self.assertIn("Leaves rack R1 U1", rows["sw1"]["notes"])
        self.assertIn("Keeps 1 address", rows["sw1"]["notes"])
        self.assertEqual(rows["sw3"]["blocked"], [])
        self.assertEqual(body["blocked"], 1)
        self.assertFalse(Delivery.objects.exists())
        sw.refresh_from_db()
        self.assertEqual(sw.site, self.hq)
        # The real send refuses, all or nothing.
        r = self.send([sw, free])
        self.assertEqual(r.status_code, 400)
        self.assertFalse(Delivery.objects.exists())
        free.refresh_from_db()
        self.assertEqual(free.site, self.hq)

    def test_rows_from_two_sites_and_already_there(self):
        a, b = self.device("a"), self.device("b", site=self.south)
        r = self.send([a, b], dry_run=True)
        self.assertTrue(all("Pick rows from one site." in row["blocked"]
                            for row in r.json()["rows"]))
        r = self.send([self.device("n", site=self.north)])
        self.assertEqual(r.status_code, 400)

    def test_double_send_is_refused_by_the_service_and_the_database(self):
        sw = self.device("sw1")
        self.sent([sw])
        r = self.send([sw], dest=self.south)
        self.assertEqual(r.status_code, 400)
        self.assertIn("On its way in another delivery.",
                      r.json()["rows"][0]["blocked"])
        d2 = Delivery.objects.create(tenant=self.tenant, destination=self.south)
        with self.assertRaises(IntegrityError), transaction.atomic():
            DeliveryItem.objects.create(delivery=d2, kind="device", device=sw)

    def test_without_a_planned_status_a_device_keeps_its_own(self):
        Status.objects.filter(tenant=self.tenant).update(is_planned=False)
        Status.objects.create(tenant=self.tenant, name="Planned run", slug="planned-run",
                              is_planned=True, available_to=["cable"])
        sw = self.device("sw")
        d = self.sent([sw], status_id=None)
        sw.refresh_from_db()
        self.assertEqual((sw.site_id, sw.status_id), (self.north.pk, self.live.pk))
        self.assertEqual(d.state, Delivery.SENT)

    def test_keep_status_sends_an_active_device_as_it_is(self):
        sw = self.device("sw")
        r = self.send([sw], status_id=None, keep_status=True)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["status"])
        self.assertTrue(r.json()["checks_keep_running"])
        d = Delivery.objects.get(pk=r.json()["delivery"]["id"])
        sw.refresh_from_db()
        self.assertEqual((sw.site_id, sw.status_id), (self.north.pk, self.live.pk))
        row = self.client.get(f"{URL}{d.pk}/").json()["items"][0]
        self.assertTrue(row["keeps_status"])
        # Confirming leaves its status, serial and asset tag alone.
        r = self.client.post(f"{URL}{d.pk}/confirm/", {
            "rows": [{"id": str(sw.pk), "kind": "device", "serial_number": "NEW"}],
            "status_id": str(self.staged.pk)}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        sw.refresh_from_db()
        self.assertEqual((sw.status_id, sw.serial_number), (self.live.pk, ""))
        d.refresh_from_db()
        self.assertEqual(d.state, Delivery.DELIVERED)

    def test_keep_status_cancel_puts_it_back(self):
        sw = self.device("sw", rack=self.rack, position=3, face="front")
        d = self.sent([sw], status_id=None, keep_status=True)
        r = self.client.post(f"{URL}{d.pk}/cancel/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        sw.refresh_from_db()
        self.assertEqual((sw.site_id, sw.status_id, sw.rack_id), (self.hq.pk, self.live.pk,
                                                                   self.rack.pk))

    def test_default_status_when_only_one_is_planned(self):
        r = self.send([self.device("sw")], status_id=None)
        self.assertEqual(r.status_code, 200, r.content)

    def test_prepare_then_send(self):
        sw = self.device("sw")
        r = self.send([sw], prepare=True)
        d = Delivery.objects.get(pk=r.json()["delivery"]["id"])
        sw.refresh_from_db()
        self.assertEqual((d.state, sw.site), ("preparing", self.hq))
        r = self.client.post(f"{URL}{d.pk}/send/", {"status_id": str(self.on_way.pk)},
                             format="json")
        self.assertEqual(r.status_code, 200, r.content)
        sw.refresh_from_db()
        self.assertEqual(sw.site, self.north)

    def test_supplier_delivery_holds_equipment_planned_at_the_destination(self):
        planned = self.device("new", site=self.north, status=self.on_way)
        d = self.sent([planned], supplier="Acme")
        self.assertEqual((d.origin, d.supplier, d.from_name), (None, "Acme", "Acme"))
        here = self.device("here")
        r = self.send([here], supplier="Acme")
        self.assertEqual(r.status_code, 400)

    def test_constant_queries(self):
        def run(n, start):
            devices = [self.device(f"sw-{i}", rack=self.rack, position=i + 1)
                       for i in range(start, start + n)]
            parts = [self.part(f"p-{i}") for i in range(start, start + n)]
            with CaptureQueriesContext(connection) as ctx:
                r = self.send(devices, parts, dest=self.south if start == 2 else self.north)
            self.assertEqual(r.status_code, 200, r.content)
            return len(ctx)

        run(1, 100)
        few = run(2, 0)
        many = run(8, 2)
        self.assertEqual(few, many)


class SeparationTests(_Base):
    """Catalog locality with enhanced site separation on."""

    def setUp(self):
        super().setUp()
        TenantSettings.objects.update_or_create(
            tenant=self.tenant,
            defaults={"override_separation": True, "enhanced_site_separation": True})
        cache.clear()

    def test_local_type_blocks_and_local_tags_are_dropped_then_restored(self):
        local_type = DeviceType.objects.create(tenant=self.tenant, model="L", name="L", u_height=1,
                                               owning_site=self.hq)
        blocked = Device.objects.create(tenant=self.tenant, name="lt", site=self.hq,
                                        device_type=local_type, status=self.live)
        r = self.send([blocked], dry_run=True)
        self.assertIn("is local to another site", r.json()["rows"][0]["blocked"][0])
        tag = Tag.objects.create(tenant=self.tenant, name="hq-only", slug="hq-only",
                                 owning_site=self.hq)
        sw = self.device("sw")
        sw.tags.add(tag)
        r = self.send([sw], dry_run=True)
        self.assertIn("Drops local tag hq-only", r.json()["rows"][0]["notes"])
        d = self.sent([sw])
        self.assertFalse(sw.tags.exists())
        r = self.client.post(f"{URL}{d.pk}/cancel/", {}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(list(sw.tags.all()), [tag])

    def test_a_status_local_to_another_site_is_refused(self):
        local = self.status(self.tenant, "hq-planned", ["device"], is_planned=True,
                            owning_site=self.hq)
        r = self.send([self.device("sw")], status_id=str(local.pk))
        self.assertEqual(r.status_code, 400)
        self.assertIn("local to another site", str(r.json()["status_id"]))


class RightsTests(_Base):
    def test_local_it_sends_without_rights_at_the_destination(self):
        hq_it = self.local_it("hq-it", self.hq, silo=True)
        sw = self.device("sw")
        self.login(hq_it)
        d = self.sent([sw])
        self.assertEqual(d.sent_by, hq_it)
        # Out of their device list, but the delivery stays theirs to read
        # and cancel, and the device is named for them.
        self.assertEqual(self.client.get(f"/api/devices/{sw.pk}/").status_code, 404)
        body = self.client.get(f"{URL}{d.pk}/").json()
        self.assertEqual(body["items"][0]["name"], "sw")
        self.assertTrue(body["can"]["cancel"])
        self.assertFalse(body["can"]["confirm"])

    def test_strict_own_site_people(self):
        """A silo editor sees only their own site; they send and confirm."""
        hq_it = self.local_it("hq-it", self.hq, silo=True)
        north_it = self.local_it("north-it", self.north, silo=True)
        sw = self.device("sw")
        self.login(hq_it)
        names = [s["name"] for s in self.client.get(URL + "destinations/").json()["results"]]
        self.assertEqual(names, ["Head office", "North", "South"])
        d = self.sent([sw])
        self.login(north_it)
        body = self.client.get(f"{URL}{d.pk}/").json()
        self.assertTrue(body["can"]["confirm"])
        self.assertFalse(body["can"]["cancel"])
        self.assertTrue(body["items"][0]["can_change"])
        r = self.client.post(f"{URL}{d.pk}/confirm/", {
            "rows": [{"id": str(sw.pk), "kind": "device", "outcome": "delivered",
                      "serial_number": "SN1"}],
            "status_id": str(self.staged.pk)}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        sw.refresh_from_db()
        d.refresh_from_db()
        self.assertEqual((sw.status, sw.serial_number, d.state),
                         (self.staged, "SN1", "delivered"))
        # Not the sender's to cancel or the receiver's to cancel.
        r = self.client.post(f"{URL}{d.pk}/cancel/", {}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_a_third_site_sees_nothing(self):
        south_it = self.local_it("south-it", self.south, silo=True)
        d = self.sent([self.device("sw")])
        self.login(south_it)
        self.assertEqual(self.client.get(f"{URL}{d.pk}/").status_code, 404)
        self.assertEqual(self.client.get(URL).json()["count"], 0)
        r = self.client.post(f"{URL}{d.pk}/confirm/", {"rows": []}, format="json")
        self.assertEqual(r.status_code, 404)

    def test_send_needs_change_on_the_device_where_it_is(self):
        north_it = self.local_it("north-it", self.north)
        sw = self.device("sw")
        self.login(north_it)
        r = self.send([sw], dest=self.south)
        # North may not change it at head office: refused, on its row.
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.json()["rows"][0]["blocked"],
                         ["Not found, or you may not change it."])
        sw.refresh_from_db()
        self.assertEqual(sw.site_id, self.hq.pk)
        viewer = User.objects.create_user("viewer")
        UserProfile.objects.create(user=viewer).tenants.add(self.tenant)
        assemble_site_role(self.tenant, "viewer", [self.hq], user_ids=[viewer.pk],
                           group_ids=[], silo=False, name="viewer")
        self.login(viewer)
        self.assertEqual(self.send([sw]).status_code, 403)

    def test_the_tenant_switch(self):
        TenantSettings.objects.update_or_create(tenant=self.tenant,
                                                defaults={"sites_may_send": False})
        hq_it = self.local_it("hq-it", self.hq)
        self.login(hq_it)
        names = [s["name"] for s in self.client.get(URL + "destinations/").json()["results"]]
        self.assertEqual(names, ["Head office"])
        r = self.send([self.device("sw")])
        self.assertEqual(r.status_code, 403)
        both = self.local_it("both", self.north)
        assemble_site_role(self.tenant, "editor", [self.hq], user_ids=[both.pk], group_ids=[],
                           silo=False, name="both-hq")
        self.login(both)
        self.assertEqual(self.send([self.device("sw2")]).status_code, 200)

    def test_other_tenant(self):
        foreign = Device.objects.create(tenant=self.other, name="f", site=self.far)
        r = self.send([foreign], dry_run=True)
        self.assertEqual(r.json()["rows"][0]["blocked"],
                         ["Not found, or you may not change it."])
        r = self.send([self.device("sw")], dest=self.far)
        self.assertEqual(r.status_code, 400)
        d = self.sent([self.device("sw2")])
        s = self.client.session
        s["current_tenant_id"] = str(self.other.id)
        s.save()
        self.assertEqual(self.client.get(f"{URL}{d.pk}/").status_code, 404)
        self.assertEqual(self.client.post(f"{URL}{d.pk}/cancel/", {}, format="json")
                         .status_code, 404)

    def test_api_token_behaves_the_same(self):
        import hashlib

        from auth_api.models import ApiToken, generate_api_key

        hq_it = self.local_it("hq-it", self.hq)
        raw = generate_api_key()
        ApiToken.objects.create(user=hq_it, tenant=self.tenant, name="t", prefix=raw[:8],
                                key_hash=hashlib.sha256(raw.encode()).hexdigest())
        self.client.logout()
        self.client.credentials(HTTP_AUTHORIZATION=f"Token {raw}")
        r = self.send([self.device("sw")])
        self.assertEqual(r.status_code, 200, r.content)
        n = self.device("n", site=self.north)
        r = self.send([n], dest=self.south)
        self.assertEqual(r.status_code, 400)
        n.refresh_from_db()
        self.assertEqual(n.site_id, self.north.pk)

    def test_rows_of_others_are_counted_not_named(self):
        sw = self.device("sw")
        d = self.sent([sw])
        # Moved on to a third site behind the delivery's back: North may
        # no longer view it, and never saw it at head office.
        north_it = self.local_it("north-it", self.north, silo=True)
        self.login(north_it)
        Device.objects.filter(pk=sw.pk).update(site=self.south)
        body = self.client.get(f"{URL}{d.pk}/").json()
        self.assertEqual((body["items"], body["hidden"]), ([], 1))
        # Head office's own people still read the name it had.
        hq_it = self.local_it("hq-it", self.hq, silo=True)
        self.login(hq_it)
        body = self.client.get(f"{URL}{d.pk}/").json()
        self.assertEqual((body["items"][0]["name"], body["items"][0]["object_id"]),
                         ("sw", None))


class OnTheWayTests(_Base):
    def test_the_built_in_on_the_way_is_planned_and_pauses_checks(self):
        from api.status_registry import seed_builtin_statuses

        seed_builtin_statuses(self.tenant)
        s = Status.objects.get(tenant=self.tenant, slug="on_the_way")
        self.assertEqual((s.name, s.is_planned, s.pauses_checks), ("On the way", True, True))
        self.assertTrue({"device", "inventoryitem"} <= set(s.available_to))
        # With another planned status beside it, sending picks it.
        self.status(self.tenant, "planned", ["device"], is_planned=True)
        sw = self.device("sw")
        self.sent([sw], status_id=None)
        sw.refresh_from_db()
        self.assertEqual(sw.status_id, s.pk)

    def test_two_pausing_statuses_keep_the_rows_own(self):
        self.status(self.tenant, "a", ["device", "inventoryitem"], is_planned=True,
                    pauses_checks=True)
        self.status(self.tenant, "b", ["device", "inventoryitem"], is_planned=True,
                    pauses_checks=True)
        sw = self.device("sw")
        r = self.send([sw], status_id=None)
        self.assertEqual(r.status_code, 400, r.content)


class OnTheWayMapTests(_Base):
    def test_the_map_names_devices_on_their_way_the_reader_may_see(self):
        sw, other = self.device("sw"), self.device("other")
        d = self.sent([sw])
        r = self.client.get(URL + "on-the-way/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(set(r.json()), {str(sw.pk)})
        self.assertEqual(r.json()[str(sw.pk)]["id"], str(d.pk))
        # Strict South IT sees neither the device nor the delivery.
        self.login(self.local_it("sit", self.south, silo=True))
        self.assertEqual(self.client.get(URL + "on-the-way/").json(), {})
        self.login(self.admin)
        self.client.post(f"{URL}{d.pk}/cancel/", {}, format="json")
        self.assertEqual(self.client.get(URL + "on-the-way/").json(), {})


class UnchangeableRowTests(_Base):
    def test_a_row_one_may_not_change_is_named_not_the_destination(self):
        north_it = self.local_it("nit", self.north)
        far = self.device("hq-sw", site=self.hq)
        self.login(north_it)
        r = self.send([far], dest=self.south, dry_run=True)
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["rows"][0]["blocked"],
                         ["Not found, or you may not change it."])
        r = self.send([far], dest=self.south)
        self.assertEqual(r.status_code, 400, r.content)
        far.refresh_from_db()
        self.assertEqual(far.site_id, self.hq.pk)


class FlowTests(_Base):
    def test_cancel_puts_back(self):
        sw = self.device("sw", rack=self.rack, position=4, face="front")
        d = self.sent([sw])
        r = self.client.post(f"{URL}{d.pk}/cancel/", {"reason": "Wrong box"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["rows"], [])
        sw.refresh_from_db()
        d.refresh_from_db()
        self.assertEqual((sw.site, sw.rack, sw.position, sw.status, sw.face),
                         (self.hq, self.rack, 4, self.live, "front"))
        self.assertEqual((d.state, d.reason, d.declined), ("cancelled", "Wrong box", False))
        self.assertEqual(d.items.get().state, "returned")

    def test_cancel_with_conflicts(self):
        sw = self.device("sw", rack=self.rack, position=4)
        other = self.device("other", rack=self.rack, position=8)
        d = self.sent([sw, other])
        # Its place is taken meanwhile, and the other changed status.
        self.device("squatter", rack=self.rack, position=4)
        Device.objects.filter(pk=other.pk).update(status=self.staged)
        r = self.client.post(f"{URL}{d.pk}/cancel/", {"dry_run": True}, format="json")
        kept = {row["name"]: row["kept"] for row in r.json()["rows"]}
        self.assertEqual(kept["sw"], ["Its place in R1 is taken; not racked."])
        self.assertEqual(kept["other"], ["Status changed since; kept."])
        r = self.client.post(f"{URL}{d.pk}/cancel/", {}, format="json")
        sw.refresh_from_db()
        other.refresh_from_db()
        self.assertEqual((sw.site, sw.rack, sw.status), (self.hq, None, self.live))
        self.assertEqual((other.site, other.status, other.rack), (self.hq, self.staged, self.rack))

    def test_decline_by_the_destination(self):
        north_it = self.local_it("north-it", self.north)
        sw = self.device("sw")
        d = self.sent([sw])
        self.login(north_it)
        r = self.client.post(f"{URL}{d.pk}/decline/", {"reason": "Not ours"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        d.refresh_from_db()
        sw.refresh_from_db()
        self.assertEqual((d.state, d.declined, sw.site), ("cancelled", True, self.hq))

    def test_partly_delivered_then_declined(self):
        a, b, c = self.device("a"), self.device("b"), self.device("c")
        d = self.sent([a, b, c])
        r = self.client.post(f"{URL}{d.pk}/confirm/", {
            "rows": [{"id": str(a.pk), "kind": "device", "outcome": "delivered"},
                     {"id": str(b.pk), "kind": "device", "outcome": "missing"},
                     {"id": str(c.pk), "kind": "device", "outcome": "damaged",
                      "note": "Bent ear"}],
            "status_id": str(self.staged.pk)}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        d.refresh_from_db()
        self.assertEqual(d.state, "partly_delivered")
        states = dict(d.items.values_list("device__name", "state"))
        self.assertEqual(states, {"a": "delivered", "b": "missing", "c": "damaged"})
        b.refresh_from_db()
        self.assertEqual(b.status, self.on_way)
        # The sender may no longer cancel; the destination declines the rest.
        r = self.client.post(f"{URL}{d.pk}/cancel/", {}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.client.post(f"{URL}{d.pk}/decline/", {}, format="json")
        d.refresh_from_db()
        b.refresh_from_db()
        a.refresh_from_db()
        self.assertEqual((d.state, b.site, a.site), ("delivered", self.hq, self.north))

    def test_double_confirm(self):
        sw = self.device("sw")
        d = self.sent([sw])
        body = {"rows": [{"id": str(sw.pk), "kind": "device"}],
                "status_id": str(self.staged.pk)}
        self.assertEqual(self.client.post(f"{URL}{d.pk}/confirm/", body, format="json")
                         .status_code, 200)
        r = self.client.post(f"{URL}{d.pk}/confirm/", body, format="json")
        self.assertEqual(r.status_code, 400)

    def test_confirm_checks_duplicate_serials(self):
        self.device("old", serial_number="SN1")
        sw = self.device("sw")
        d = self.sent([sw])
        r = self.client.post(f"{URL}{d.pk}/confirm/", {
            "rows": [{"id": str(sw.pk), "kind": "device", "serial_number": "sn1"}],
            "status_id": str(self.staged.pk)}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("serial_number", r.json()["rows"][str(sw.pk)])
        d.refresh_from_db()
        self.assertEqual(d.state, "sent")

    def test_equipment_received_confirms_the_delivery(self):
        sw = self.device("sw")
        d = self.sent([sw])
        r = self.client.post(f"/api/sites/{self.north.pk}/equipment/receive/", {
            "rows": [{"id": str(sw.pk), "kind": "device"}],
            "status_id": str(self.staged.pk)}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        d.refresh_from_db()
        self.assertEqual((d.state, d.items.get().state), ("delivered", "delivered"))
        rows = self.client.get(f"/api/sites/{self.north.pk}/equipment/").json()
        self.assertEqual(rows["arriving"]["rows"], [])

    def test_equipment_tab_shows_the_delivery(self):
        sw = self.device("sw")
        d = self.sent([sw], expected_on=(timezone.localdate() - timedelta(days=1)).isoformat())
        rows = self.client.get(f"/api/sites/{self.north.pk}/equipment/").json()
        badge = rows["arriving"]["rows"][0]["delivery"]
        self.assertEqual((badge["id"], badge["from"], badge["late"]),
                         (str(d.pk), "Head office", True))

    def test_by_hand_changes_settle_the_delivery(self):
        a, b = self.device("a"), self.device("b")
        d = self.sent([a, b])
        # Moved somewhere else by hand: it leaves the delivery.
        r = self.client.patch(f"/api/devices/{a.pk}/", {"site_id": str(self.south.pk)},
                              format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(d.items.get(device=a).state, "removed")
        # Given a real status at the destination: delivered.
        r = self.client.patch(f"/api/devices/{b.pk}/", {"status_id": str(self.staged.pk)},
                              format="json")
        self.assertEqual(r.status_code, 200, r.content)
        d.refresh_from_db()
        self.assertEqual((d.items.get(device=b).state, d.state), ("delivered", "delivered"))

    def test_deleting_a_device_or_a_site(self):
        a, b = self.device("a"), self.device("b")
        d = self.sent([a, b])
        with self.captureOnCommitCallbacks(execute=True):
            a.delete()
        item = d.items.get(name="a")
        self.assertEqual((item.state, item.device), ("removed", None))
        d.refresh_from_db()
        self.assertEqual(d.state, "sent")
        # A site with an open delivery is not deleted; with it closed it is,
        # and the delivery keeps its name.
        r = self.client.delete(f"/api/sites/{self.north.pk}/")
        self.assertGreaterEqual(r.status_code, 400)
        self.assertTrue(Site.objects.filter(pk=self.north.pk).exists())
        with self.captureOnCommitCallbacks(execute=True):
            b.delete()
        d.refresh_from_db()
        self.assertEqual(d.state, "cancelled")
        Site.objects.get(pk=self.north.pk).delete()
        d.refresh_from_db()
        self.assertEqual((d.destination, d.to_name), (None, "North"))

    def test_the_whole_tenant_still_goes(self):
        self.sent([self.device("sw")])
        from core.tenant_delete import force_delete_tenant

        force_delete_tenant(self.tenant)
        self.assertFalse(Delivery.objects.exists())

    def test_update_date_and_tracking(self):
        sw = self.device("sw")
        d = self.sent([sw])
        due = timezone.localdate() + timedelta(days=9)
        r = self.client.patch(f"{URL}{d.pk}/", {"expected_on": due.isoformat(),
                                                "tracking": "https://x/1"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        sw.refresh_from_db()
        self.assertEqual((sw.expected_on, r.json()["tracking"]), (due, "https://x/1"))
        north_it = self.local_it("north-it", self.north)
        self.login(north_it)
        r = self.client.patch(f"{URL}{d.pk}/", {"tracking": "x"}, format="json")
        self.assertEqual(r.status_code, 403)


class TellTests(_Base):
    def setUp(self):
        super().setUp()
        mail.outbox = []

    def test_the_sender_picks_more_people_and_groups(self):
        boss = User.objects.create_user("boss", email="boss@x.test", first_name="Bo",
                                        last_name="Ss")
        UserProfile.objects.create(user=boss).tenants.add(self.tenant)
        admins = Group.objects.create(name="Network admins")
        netadmin = User.objects.create_user("na", email="na@x.test")
        UserProfile.objects.create(user=netadmin).tenants.add(self.tenant)
        netadmin.groups.add(admins)
        ro = ObjectPermission.objects.create(name="ro", object_types=["delivery"],
                                             actions=["view"])
        ro.users.add(boss)
        ro.groups.add(admins)
        ro.tenants.add(self.tenant)
        body = {"tell_user_ids": [boss.pk], "tell_group_ids": [admins.pk]}
        preview = self.send([self.device("sw")], dry_run=True, **body).json()["told"]
        self.assertEqual(preview["people"], 2)
        with self.captureOnCommitCallbacks(execute=True):
            d = self.sent([self.device("sw2")], **body)
        self.assertEqual(set(d.tell_users.all()), {boss})
        belled = set(Notification.objects.filter(kind="delivery_sent")
                     .values_list("user__username", flat=True))
        self.assertEqual(belled, {"boss", "na"})
        sent_to = {m.to[0] for m in mail.outbox}
        self.assertEqual(sent_to, {"boss@x.test", "na@x.test"})
        self.assertIn("root sent 1 device your way", mail.outbox[0].body)

    def test_only_people_who_see_deliveries_there_can_be_picked(self):
        stranger = User.objects.create_user("stranger")
        UserProfile.objects.create(user=stranger).tenants.add(self.other)
        south_it = self.local_it("south-it", self.south, silo=True)
        north_it = self.local_it("north-it", self.north, silo=True)
        r = self.client.get(URL + "recipients/", {"site": str(self.north.pk)})
        names = {p["name"] for p in r.json()["people"]}
        self.assertIn("north-it", names)
        self.assertNotIn("south-it", names)
        # People who see deliveries there through a group are offered too.
        member = User.objects.create_user("member", email="m@x.test")
        UserProfile.objects.create(user=member).tenants.add(self.tenant)
        north_group = Group.objects.create(name="North admins")
        member.groups.add(north_group)
        assemble_site_role(self.tenant, "viewer", [self.north], group_ids=[north_group.pk],
                           name="North admins")
        r = self.client.get(URL + "recipients/", {"site": str(self.north.pk)}).json()
        self.assertIn("member", {p["name"] for p in r["people"]})
        self.assertIn("North admins", {g["name"] for g in r["groups"]})
        for who in (stranger, south_it):
            r = self.send([self.device(f"sw-{who.pk}")], tell_user_ids=[who.pk])
            self.assertEqual(r.status_code, 400)
            self.assertIn("tell_user_ids", r.json())
        self.assertEqual(
            self.send([self.device("ok")], tell_user_ids=[north_it.pk]).status_code, 200)
        r = self.client.get(URL + "recipients/", {"site": str(self.far.pk)})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.client.get(URL + "recipients/", {"site": "x"}).status_code, 400)

    def test_who_is_told(self):
        north_it = self.local_it("north-it", self.north)
        quiet = self.local_it("quiet", self.north)
        quiet.profile.prefs = {"notify_deliveries": False}
        quiet.profile.save()
        hq_it = self.local_it("hq-it", self.hq)
        # Everybody with rights everywhere is not local IT.
        everywhere = User.objects.create_user("ops", email="ops@x.test")
        UserProfile.objects.create(user=everywhere).tenants.add(self.tenant)
        grant = ObjectPermission.objects.create(name="ops", object_types=["device"],
                                                actions=["view", "change"])
        grant.users.add(everywhere)
        # A site's extra group, and one who may not view deliveries.
        stores = Group.objects.create(name="Stores")
        keeper = User.objects.create_user("keeper", email="keeper@x.test")
        UserProfile.objects.create(user=keeper).tenants.add(self.tenant)
        keeper.groups.add(stores)
        blind = User.objects.create_user("blind", email="blind@x.test")
        UserProfile.objects.create(user=blind).tenants.add(self.tenant)
        settings = SiteSettings.for_site(self.north)
        settings.delivery_groups.add(stores)
        settings.delivery_users.add(blind)
        settings.delivery_mailbox = "north-goods@x.test"
        settings.save()
        view_all = ObjectPermission.objects.create(name="ro", object_types=["delivery"],
                                                   actions=["view"])
        view_all.users.add(keeper)

        self.login(hq_it)
        preview = self.send([self.device("sw")], dry_run=True).json()["told"]
        self.assertEqual(preview, {"people": 4, "mailbox": True})
        with self.captureOnCommitCallbacks(execute=True):
            d = self.sent([self.device("sw2", serial_number="SECRET-SN")])
        belled = set(Notification.objects.filter(kind="delivery_sent")
                     .values_list("user__username", flat=True))
        self.assertEqual(belled, {"north-it", "quiet", "keeper"})
        mailed = sorted(m.to[0] for m in mail.outbox)
        self.assertEqual(mailed, ["keeper@x.test", "north-goods@x.test", "north-it@x.test"])
        box = next(m for m in mail.outbox if m.to == ["north-goods@x.test"])
        whole = box.body + box.alternatives[0][0]
        self.assertNotIn("SECRET-SN", whole)
        self.assertNotIn("/deliveries/", whole)
        # One card for the destination's people.
        self.assertEqual(set(DeliveryNotice.objects.values_list("user__username", flat=True)),
                         {"north-it", "quiet", "keeper"})
        # The sender hears the result.
        self.login(north_it)
        self.assertEqual(self.client.get(URL + "card/").json()["deliveries"], 1)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(f"{URL}{d.pk}/confirm/", {
                "rows": [{"id": str(d.items.get().device_id), "kind": "device"}],
                "status_id": str(self.staged.pk)}, format="json")
        self.assertTrue(Notification.objects.filter(user=hq_it, kind="delivery_result")
                        .exists())

    def test_nobody_to_tell_is_shown_before_send(self):
        preview = self.send([self.device("sw")], dry_run=True).json()["told"]
        self.assertEqual(preview, {"people": 0, "mailbox": False})

    def test_card_once_until_opened_or_closed(self):
        north_it = self.local_it("north-it", self.north)
        with self.captureOnCommitCallbacks(execute=True):
            d1 = self.sent([self.device("a")])
            self.sent([self.device("b")])
        self.login(north_it)
        card = self.client.get(URL + "card/").json()
        self.assertEqual((card["deliveries"], card["devices"], card["first"]), (2, 2, None))
        self.client.get(f"{URL}{d1.pk}/")
        self.assertEqual(self.client.get(URL + "card/").json()["deliveries"], 1)
        self.client.post(URL + "card/close/")
        self.assertEqual(self.client.get(URL + "card/").json()["deliveries"], 0)

    def test_late_told_once_then_in_the_daily_mail(self):
        from deliveries.notify import tell_late
        from planning.notifications import send_due_reminders

        north_it = self.local_it("north-it", self.north)
        hq_it = self.local_it("hq-it", self.hq)
        self.login(hq_it)
        d = self.sent([self.device("sw")],
                      expected_on=(timezone.localdate() - timedelta(days=2)).isoformat())
        mail.outbox = []
        self.assertEqual(tell_late(), 1)
        self.assertEqual(tell_late(), 0)
        late = set(Notification.objects.filter(kind="delivery_late")
                   .values_list("user__username", flat=True))
        self.assertEqual(late, {"north-it", "hq-it"})
        mail.outbox = []
        send_due_reminders()
        self.assertEqual(sorted(m.to[0] for m in mail.outbox),
                         sorted([north_it.email, hq_it.email]))
        self.assertIn(str(d), mail.outbox[0].body)

    def test_a_damaged_one_says_which_and_where(self):
        from deliveries import notify

        hq_it = self.local_it("hq-it", self.hq)
        hq_it.profile.prefs = {"date_format": "DD.MM.YYYY"}
        hq_it.profile.save()
        dep = DeploymentSettings.load()
        dep.public_base_url = "https://d.example"
        dep.save()
        self.login(hq_it)
        due = timezone.localdate() + timedelta(days=3)
        d = self.sent([self.device(f"sw{n}") for n in range(3)], expected_on=due.isoformat())
        item = d.items.order_by("name").first()
        d.items.exclude(pk=item.pk).update(state=DeliveryItem.DELIVERED)
        type(item).objects.filter(pk=item.pk).update(state=DeliveryItem.DAMAGED)
        mail.outbox = []
        notify.result(str(d.pk), None)
        [m] = mail.outbox
        self.assertEqual(m.subject, f"Damaged: 1 of 3 devices, {d.from_name} to {d.to_name}")
        for part in (m.body, m.alternatives[0][0]):
            self.assertIn(item.name, part)
            self.assertIn(due.strftime("%d.%m.%Y"), part)
            self.assertIn(f"https://d.example/deliveries/{d.pk}", part)
        # Somebody who may view neither the device nor its site reads no name.
        blind = User.objects.create_user("blind", email="blind@x.test")
        UserProfile.objects.create(user=blind).tenants.add(self.tenant)
        got = notify.delivery_mail(d, blind, notify.result_words(
            d, list(d.items.values_list("state", flat=True))))
        self.assertNotIn(item.name, got.html + got.text)

    def test_the_mailbox_gets_no_link_and_no_reason(self):
        from deliveries import notify

        dep = DeploymentSettings.load()
        dep.public_base_url = "https://d.example"
        dep.save()
        d = self.sent([self.device("sw")], tracking="https://track.example/1")
        Delivery.objects.filter(pk=d.pk).update(reason="Not for outside")
        d.refresh_from_db()
        got = notify.mailbox_mail(d, notify.cancelled_words(d))
        self.assertNotIn("://", got.html.split("<body")[1] + got.text)
        self.assertNotIn("Not for outside", got.html + got.text)

    def test_email_text_is_escaped(self):
        self.local_it("north-it", self.north)
        mail.outbox = []
        with self.captureOnCommitCallbacks(execute=True):
            self.sent([self.device("sw")], carrier="<b>evil</b>")
        html = mail.outbox[0].alternatives[0][0]
        self.assertNotIn("<b>evil</b>", html)
        self.assertIn("&lt;b&gt;evil&lt;/b&gt;", html)


class MonitoringTests(_Base):
    def test_pauses_checks_needs_planned(self):
        r = self.client.patch(f"/api/statuses/{self.live.pk}/", {"pauses_checks": True},
                              format="json")
        self.assertEqual(r.status_code, 400)
        r = self.client.patch(f"/api/statuses/{self.on_way.pk}/", {"pauses_checks": True},
                              format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def test_paused_addresses(self):
        from monitoring.exclusion import paused_ip_ids

        Status.objects.filter(pk=self.on_way.pk).update(pauses_checks=True)
        sw = self.device("sw")
        pfx = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24")
        ip = IPAddress.objects.create(tenant=self.tenant, ip_address="10.0.0.9", prefix=pfx,
                                      assigned_device=sw)
        self.assertEqual(paused_ip_ids([ip.pk]), set())
        r = self.send([sw], dry_run=True)
        self.assertFalse(r.json()["checks_keep_running"])
        self.sent([sw])
        self.assertEqual(paused_ip_ids([ip.pk]), {ip.pk})

    def test_checks_keep_running_is_said(self):
        sw = self.device("sw")
        r = self.send([sw], dry_run=True)
        self.assertTrue(r.json()["checks_keep_running"])
