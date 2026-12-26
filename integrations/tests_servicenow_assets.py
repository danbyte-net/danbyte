"""ServiceNow hardware assets: planned devices and stock per site. Every read
goes to the scripted instance of ``tests_servicenow``."""
from __future__ import annotations

import datetime
from datetime import timedelta

from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import Device, InventoryItem, Location, Site, Status
from audit.models import ChangeLogEntry
from core.models import Tenant

from . import tests_servicenow_import as imp
from .models import ServiceNowAsset, ServiceNowChange, ServiceNowConnection
from .servicenow_apply import NeedsChoice, Refused, accept, shown_version
from .servicenow_assets import ASSET_TABLE, CATEGORY_TABLE
from .servicenow_sync import apply_unattended
from .tests_servicenow import both
from .tests_servicenow_import import IN_ROOM, NETGEAR, Base, ci, sid

CATEGORY = sid(700)
ON_ORDER, IN_STOCK, IN_USE, RETIRED = (
    both("2", "On order"), both("6", "In stock"), both("1", "In use"), both("7", "Retired"))


def asset(n, *, state=ON_ORDER, tag="", serial="", ci_ref=None, location=IN_ROOM,
          stockroom="", po="", delivery="", category=CATEGORY, model=("", "")):
    return {
        "sys_id": both(sid(n)), "display_name": both(f"{tag} - Catalyst"),
        "asset_tag": both(tag), "serial_number": both(serial),
        "model": both(*model) if model[0] else both("", model[1]),
        "model_category": both(category, "Network Gear"),
        "location": both(*location) if location else both(""),
        "stockroom": both(sid(600), stockroom) if stockroom else both(""),
        "install_status": state, "substatus": both(""),
        "ci": both(*ci_ref) if ci_ref else both(""),
        "po_number": both(po), "delivery_date": both(delivery),
        "sys_updated_on": both("2026-12-20 10:00:00"),
    }


class AssetBase(Base):
    def setUp(self):
        super().setUp()
        self.conn.import_assets = [
            {"sys_id": CATEGORY, "name": "Network Gear", "ci_class": NETGEAR}]
        self.conn.save()
        Status.objects.filter(tenant=self.tenant, slug="planned").update(is_planned=True)
        self.planned = Status.objects.get(tenant=self.tenant, slug="planned")

    def sync(self, *assets, cis=(), **kw):
        return self.run_sync(*cis, tables={ASSET_TABLE: list(assets)}, **kw)

    def shown(self, n=1):
        return shown_version(self.change(n))


class StateTests(AssetBase):
    def test_on_order_becomes_a_planned_device_after_review(self):
        self.sync(asset(1, tag="P100", po="PO-7", delivery="2027-01-15"))
        c = self.change()
        self.assertEqual((c.kind, c.table, c.site), ("new", ASSET_TABLE, self.site))
        self.assertEqual(c.detail["asset"]["action"], "plan")
        self.assertIn("On order in ServiceNow", c.detail["asset"]["summary"])
        self.assertEqual(Device.objects.count(), 0)
        self.assertIn("model_categoryIN" + CATEGORY,
                      next(s.params["sysparm_query"] for s in self.sent.sent
                           if s.path.endswith(ASSET_TABLE)))
        self.assertEqual(self.accept(), "P100 planned.")
        d = Device.objects.get(name="P100")
        self.assertEqual((d.status, d.site, d.order_ref, d.expected_on, d.asset_tag),
                         (self.planned, self.site, "PO-7", datetime.date(2027, 1, 15), "P100"))
        link = ServiceNowAsset.objects.get(sys_id=sid(1))
        self.assertEqual((link.device, link.state), (d, "on_order"))
        entry = ChangeLogEntry.objects.filter(object_id=str(d.pk), action="create").first()
        self.assertEqual(entry.cause, "ServiceNow sync")

    def test_without_a_planned_status_it_is_reported(self):
        Status.objects.filter(tenant=self.tenant).update(is_planned=False)
        self.sync(asset(1, tag="P100"))
        self.assertFalse(ServiceNowChange.objects.exists())
        self.assertEqual(self.conn.last_sync_counts["skipped_by"],
                         {"No device status is marked Planned": 1})

    def test_in_stock_becomes_stock_at_the_site_and_location(self):
        shelf = Location.objects.create(tenant=self.tenant, site=self.site, name="Spares")
        self.sync(asset(1, state=IN_STOCK, tag="P100", serial="FOC1", stockroom="Spares",
                        model=(sid(50), "Catalyst 9300")))
        c = self.change()
        self.assertEqual((c.kind, c.detail["asset"]["action"]), ("new", "stock"))
        self.assertEqual(c.detail["asset"]["location"]["id"], str(shelf.pk))
        self.accept()
        item = InventoryItem.objects.get()
        self.assertEqual((item.site, item.location, item.device, item.status.slug),
                         (self.site, shelf, None, "in_stock"))
        self.assertEqual((item.name, item.serial_number, item.asset_tag),
                         ("Catalyst 9300", "FOC1", "P100"))
        self.assertEqual(ServiceNowAsset.objects.get().item, item)

    def test_an_unknown_location_keeps_it_at_the_site(self):
        self.sync(asset(1, state=IN_STOCK, tag="P100", stockroom="Cage 9"))
        c = self.change()
        self.assertIsNone(c.detail["asset"]["location"])
        self.assertIn("No location Cage 9 at Copenhagen: kept at the site.", c.detail["notes"])

    def test_on_order_then_in_stock_then_in_use(self):
        self.sync(asset(1, tag="P100"))
        self.accept()
        device = Device.objects.get()
        self.sync(asset(1, state=IN_STOCK, tag="P100"))
        c = self.change()
        self.assertEqual((c.kind, c.device, c.detail["asset"]["action"]),
                         ("update", device, "receive"))
        self.assertEqual(self.accept(), "P100 received.")
        device.refresh_from_db()
        self.assertEqual(device.status.slug, "inventory")
        self.assertEqual(InventoryItem.objects.count(), 0)  # a device stays a device
        self.sync(asset(1, state=IN_USE, tag="P100"))
        self.assertEqual(self.change().detail["asset"]["action"], "install")
        self.accept()
        device.refresh_from_db()
        self.assertEqual(device.status.slug, "active")
        self.sync(asset(1, state=IN_USE, tag="P100"))
        self.assertFalse(ServiceNowChange.objects.exists())

    def test_a_device_never_goes_back(self):
        d = self.device("sw-1", asset_tag="P100",
                        status=Status.objects.get(tenant=self.tenant, slug="active"))
        ServiceNowAsset.objects.create(tenant=self.tenant, connection=self.conn,
                                       sys_id=sid(1), device=d)
        self.sync(asset(1, tag="P100"))
        self.assertFalse(ServiceNowChange.objects.exists())
        d.refresh_from_db()
        self.assertEqual(d.status.slug, "active")

    def test_in_use_links_by_its_ci_and_installs_a_planned_device(self):
        d = self.device("sw-1", status=self.planned)
        self.linked(5, d)
        self.sync(asset(1, state=IN_USE, tag="P100", ci_ref=(sid(5), "sw-1")))
        c = self.change()
        self.assertEqual((c.kind, c.device, c.detail["matched_by"]), ("link", d, "ci"))
        self.assertEqual(c.detail["asset"]["action"], "install")
        self.accept()
        d.refresh_from_db()
        self.assertEqual((d.status.slug, d.asset_tag), ("active", "P100"))
        self.assertEqual(ServiceNowAsset.objects.get().device, d)

    def test_in_use_matches_by_serial_then_tag_then_ci_name(self):
        a = self.device("a", serial_number="S1")
        b = self.device("b", asset_tag="T2")
        c = self.device("sw-3")
        self.sync(asset(1, state=IN_USE, serial="s1"), asset(2, state=IN_USE, tag="t2"),
                  asset(3, state=IN_USE, ci_ref=(sid(9), "sw-3")))
        self.assertEqual([(self.change(n).device, self.change(n).detail["matched_by"])
                          for n in (1, 2, 3)], [(a, "serial"), (b, "asset_tag"), (c, "name")])
        self.assertEqual(self.change(1).detail["asset"]["action"], "link")

    def test_in_use_without_a_device_is_reported(self):
        self.sync(asset(1, state=IN_USE, tag="P100"))
        self.assertFalse(ServiceNowChange.objects.exists())
        self.assertEqual(self.conn.last_sync_counts["skipped_by"],
                         {"In use; no device found": 1})

    def test_retired_is_reported_and_nothing_changes(self):
        d = self.device("sw-1", status=self.planned)
        ServiceNowAsset.objects.create(tenant=self.tenant, connection=self.conn,
                                       sys_id=sid(1), device=d)
        self.sync(asset(1, state=RETIRED), asset(2, state=RETIRED, tag="X"))
        self.assertFalse(ServiceNowChange.objects.exists())
        self.assertEqual(self.conn.last_sync_counts["skipped_by"], {
            "Retired in ServiceNow; kept in Danbyte": 1, "Retired in ServiceNow": 1})
        self.assertTrue(Device.objects.filter(pk=d.pk, status=self.planned).exists())

    def test_two_assets_for_one_device_are_unclear(self):
        self.device("a", serial_number="S1")
        self.sync(asset(1, state=IN_USE, serial="S1"), asset(2, state=IN_USE, serial="S1"))
        self.assertEqual([self.change(n).kind for n in (1, 2)], ["ambiguous"] * 2)
        with self.assertRaises(NeedsChoice):
            self.accept(1)

    def test_another_tenants_device_never_matches(self):
        other = Tenant.objects.create(name="U", slug="u", org=self.tenant.org)
        Device.objects.create(tenant=other, name="x", serial_number="S1")
        self.sync(asset(1, state=IN_USE, serial="S1"))
        self.assertFalse(ServiceNowChange.objects.exists())

    def test_without_categories_assets_are_not_read(self):
        self.conn.import_assets = []
        self.conn.save()
        self.sync(asset(1, tag="P100"))
        self.assertFalse(any(s.path.endswith(ASSET_TABLE) for s in self.sent.sent))


class StockToDeviceTests(AssetBase):
    def setUp(self):
        super().setUp()
        self.item = InventoryItem.objects.create(
            site=self.site, name="Catalyst", asset_tag="P100",
            status=Status.objects.get(tenant=self.tenant, slug="in_stock"))
        ServiceNowAsset.objects.create(tenant=self.tenant, connection=self.conn,
                                       sys_id=sid(1), item=self.item)
        self.d = self.device("sw-1")
        self.linked(5, self.d)

    def test_in_use_takes_it_out_of_stock_with_a_person_only(self):
        self.sync(asset(1, state=IN_USE, tag="P100", ci_ref=(sid(5), "sw-1")))
        c = self.change()
        self.assertEqual((c.kind, c.detail["asset"]["action"], c.needs_choice, c.site),
                         ("update", "unstock", True, self.site))
        ServiceNowConnection.objects.update(sync_mode="auto")
        ServiceNowChange.objects.update(held=False, needs_choice=False)
        apply_unattended(self.conn)
        self.assertTrue(InventoryItem.objects.filter(pk=self.item.pk).exists())
        with self.assertRaises(NeedsChoice):
            accept(c.pk, tenant=self.tenant)
        self.assertEqual(self.accept(shown=self.shown()), "Catalyst out of stock; sw-1 linked.")
        self.assertFalse(InventoryItem.objects.filter(pk=self.item.pk).exists())
        self.assertEqual(ServiceNowAsset.objects.get().device, self.d)
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_id=str(self.item.pk), action="delete", cause="ServiceNow sync").exists())

    def test_still_in_stock_is_quiet(self):
        self.sync(asset(1, state=IN_STOCK, tag="P100"))
        self.assertFalse(ServiceNowChange.objects.exists())


class AutomaticAndMissingTests(AssetBase):
    def test_automatic_applies_after_the_first_run(self):
        ServiceNowConnection.objects.update(sync_mode="auto")
        self.conn.refresh_from_db()
        self.sync(asset(1, tag="P100"))
        self.assertEqual(Device.objects.count(), 0)  # a first run only proposes
        self.sync(asset(1, tag="P100"), asset(2, tag="P200"))
        self.assertEqual(set(Device.objects.values_list("name", flat=True)), {"P200"})

    def test_a_vanished_asset_is_reported_never_deleted(self):
        d = self.device("sw-1", status=self.planned)
        ServiceNowAsset.objects.create(tenant=self.tenant, connection=self.conn,
                                       sys_id=sid(1), device=d)
        ServiceNowConnection.objects.update(grace_days=0)
        self.conn.refresh_from_db()
        self.sync(asset(2, tag="P200"), cis=[ci(9, "x")])
        c = self.change(1)
        self.assertEqual((c.kind, c.table, c.device), ("missing", ASSET_TABLE, d))
        self.accept(1)
        self.assertTrue(Device.objects.filter(pk=d.pk).exists())
        self.assertFalse(ServiceNowAsset.objects.exists())

    def test_an_empty_category_does_not_hold_back_the_devices(self):
        d = self.device("sw-1")
        self.linked(5, d, last_seen_at=timezone.now() - timedelta(days=30))
        self.sync(cis=[ci(9, "x")])
        self.assertTrue(self.conn.last_sync_counts["complete"])
        self.assertEqual(self.conn.last_sync_counts["missing"], 1)


class AssetApiTests(APITestCase):
    as_, member, call, draft, rows = (
        imp.ImportApiTests.as_, imp.ImportApiTests.member, imp.ImportApiTests.call, imp.ImportApiTests.draft,
        imp.ImportApiTests.rows)
    device, fake, linked, change, run_sync = (
        Base.device, Base.fake, Base.linked, Base.change, Base.run_sync)

    def setUp(self):
        imp.ImportApiTests.setUp(self)
        self.conn.import_assets = [
            {"sys_id": CATEGORY, "name": "Network Gear", "ci_class": NETGEAR}]
        self.conn.save()
        Status.objects.filter(tenant=self.tenant, slug="planned").update(is_planned=True)

    def categories(self):
        return {CATEGORY_TABLE: [
            {"sys_id": both(CATEGORY), "name": both("Network Gear"),
             "cmdb_ci_class": both(NETGEAR)},
            {"sys_id": both(sid(701)), "name": both("Computer"),
             "cmdb_ci_class": both("cmdb_ci_computer")}]}

    def test_categories_are_offered_with_the_tables_ones_ticked(self):
        r = self.call(self.fake(tables=self.categories()), "get",
                      f"asset-categories/?table={NETGEAR}")
        rows = {c["name"]: c["suggested"] for c in r.json()["categories"]}
        self.assertEqual(rows, {"Network Gear": True, "Computer": False})

    def test_categories_take_the_right_to_change_the_connection(self):
        self.as_(self.member("viewer", {"view": ["servicenowconnection"]}))
        r = self.call(self.fake(tables=self.categories()), "get", "asset-categories/")
        self.assertEqual(r.status_code, 403)

    def test_unreadable_categories_fall_back_to_the_assets(self):
        r = self.call(self.fake(tables={ASSET_TABLE: [asset(1)]}), "get",
                      f"asset-categories/?table={NETGEAR}")
        data = r.json()
        self.assertFalse(data["readable"])
        self.assertEqual([c["sys_id"] for c in data["categories"]], [CATEGORY])

    def test_setup_stores_the_categories(self):
        r = self.call(self.fake(), "put", "setup/", self.draft(
            assets=[{"sys_id": CATEGORY, "name": "Network Gear", "ci_class": NETGEAR}]))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["assets"][0]["sys_id"], CATEGORY)
        bad = self.call(self.fake(), "put", "setup/", self.draft(
            assets=[{"sys_id": "x", "name": "N"}]))
        self.assertEqual(bad.status_code, 400)

    def test_preview_and_review_say_what_will_happen(self):
        fake = self.fake(tables={ASSET_TABLE: [asset(1, tag="P100")]})
        r = self.call(fake, "post", "preview/", self.draft(
            assets=[{"sys_id": CATEGORY, "name": "Network Gear"}]))
        row = next(x for x in r.json()["rows"] if x["sys_id"] == sid(1))
        self.assertEqual(row["asset"]["label"], "Planned device")
        self.run_sync(fake=self.fake(tables={ASSET_TABLE: [asset(1, tag="P100")]}))
        listed = next(x for x in self.rows() if x["sys_id"] == sid(1))
        self.assertEqual(listed["asset"]["action"], "plan")

    def test_a_site_limited_user_neither_sees_nor_accepts_another_sites_asset(self):
        aarhus = Site.objects.create(tenant=self.tenant, name="Aarhus")
        self.run_sync(fake=self.fake(tables={ASSET_TABLE: [asset(1, tag="P100")]}))
        user = self.member("local", {
            "view": ["servicenowchange", "device"], "change": ["servicenowchange"],
            "add": ["device"]}, sites=[aarhus])
        self.as_(user)
        self.assertEqual(self.rows(), [])
        c = self.change()
        with self.assertRaises(Refused):
            accept(c.pk, tenant=self.tenant, user=user, shown=shown_version(c))
        self.assertEqual(Device.objects.count(), 0)

    def test_accept_needs_the_right_to_add_stock(self):
        self.run_sync(fake=self.fake(tables={ASSET_TABLE: [asset(1, state=IN_STOCK,
                                                                 tag="P100")]}))
        user = self.member("viewer", {"view": ["servicenowchange", "inventoryitem"],
                                      "change": ["servicenowchange"]})
        c = self.change()
        with self.assertRaises(Refused):
            accept(c.pk, tenant=self.tenant, user=user, shown=shown_version(c))
        self.assertFalse(InventoryItem.objects.exists())

