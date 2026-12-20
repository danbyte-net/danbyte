"""Expected on and order reference on devices and parts, and the lists'
arrival filter (api.arrival)."""
from __future__ import annotations

import csv
import io
from datetime import timedelta

from django.contrib.auth.models import User
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import (
    Device,
    DeviceRole,
    DeviceType,
    InventoryItem,
    Manufacturer,
    Module,
    ModuleBay,
    ModuleType,
    Site,
)
from api.test_utils import status_for
from audit.models import ChangeLogEntry
from auth_api.models import UserProfile
from core.models import Organization, Tenant


class ArrivalFieldTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name="O", slug="o")
        cls.tenant = t = Tenant.objects.create(org=org, name="T", slug="t")
        cls.site = Site.objects.create(tenant=t, name="Aarhus")
        mfr = Manufacturer.objects.create(tenant=t, name="C", slug="c")
        cls.dt = DeviceType.objects.create(tenant=t, manufacturer=mfr, model="X")
        cls.role = DeviceRole.objects.create(tenant=t, name="Core", slug="core")
        cls.active = status_for(t)
        # Renamed on purpose: the flag decides, not the name.
        cls.planned = status_for(t, "on-order")
        cls.planned.is_planned = True
        cls.planned.save()
        cls.today = timezone.localdate()
        cls.past = cls.today - timedelta(days=3)
        cls.soon = cls.today + timedelta(days=3)
        cls.d_active = cls.device("active", cls.active, expected_on=cls.past)
        cls.d_none = cls.device("bare", None)
        cls.d_due = cls.device("due", cls.planned, expected_on=cls.soon, order_ref="PO-1")
        cls.d_open = cls.device("open", cls.planned)
        cls.d_late = cls.device("late", cls.planned, expected_on=cls.past)
        cls.item = InventoryItem.objects.create(
            site=cls.site, name="SFP", status=cls.planned, expected_on=cls.past,
            order_ref="PO-7")
        cls.spare = InventoryItem.objects.create(site=cls.site, name="Fan")
        bay = ModuleBay.objects.create(device=cls.d_active, name="Bay 1")
        mt = ModuleType.objects.create(tenant=t, manufacturer=mfr, name="LC")
        cls.module = Module.objects.create(
            device=cls.d_active, module_bay=bay, module_type=mt, status=cls.active)
        cls.admin = User.objects.create_superuser("root", password="x")
        UserProfile.objects.create(user=cls.admin).tenants.add(t)

    @classmethod
    def device(cls, name, status, **kw):
        return Device.objects.create(tenant=cls.tenant, name=name, device_type=cls.dt,
                                     role=cls.role, site=cls.site, status=status, **kw)

    def setUp(self):
        self.client.force_login(self.admin)
        self.client.post(f"/api/tenants/{self.tenant.id}/switch/")

    def names(self, url, **params):
        res = self.client.get(url, params)
        self.assertEqual(res.status_code, 200, res.content)
        return {r["name"] for r in res.json()["results"]}

    def test_device_reads_writes_and_logs(self):
        url = f"/api/devices/{self.d_active.pk}/"
        res = self.client.patch(
            url, {"expected_on": "2030-01-02", "order_ref": "PO-9"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        got = self.client.get(url).json()
        self.assertEqual((got["expected_on"], got["order_ref"], got["arrival"]),
                         ("2030-01-02", "PO-9", None))
        entry = ChangeLogEntry.objects.filter(object_id=str(self.d_active.pk)).latest("timestamp")
        self.assertIn("expected_on", entry.changes)
        self.assertIn("order_ref", entry.changes)
        self.assertEqual(self.client.patch(url, {"expected_on": "soon"}, format="json")
                         .status_code, 400)

    def test_device_list_filter_and_row(self):
        url = "/api/devices/"
        self.assertEqual(self.names(url, view="table", f_expected_on="due"), {"due", "open"})
        self.assertEqual(self.names(url, view="table", f_expected_on="late"), {"late"})
        self.assertEqual(self.names(url, view="table", f_expected_on="__none__"),
                         {"active", "bare"})
        self.assertEqual(self.names(url, search="PO-1"), {"due"})
        rows = {r["name"]: r for r in
                self.client.get(url, {"view": "table", "ordering": "-expected_on",
                                      "include": "order_ref"}).json()["results"]}
        self.assertEqual(rows["late"]["arrival"], "late")
        self.assertEqual(rows["due"]["order_ref"], "PO-1")
        facets = self.client.get("/api/devices/facets/").json()["facets"]["expected_on"]
        facets = facets["options"] if isinstance(facets, dict) else facets
        self.assertEqual({f["value"]: f["count"] for f in facets},
                         {"due": 2, "late": 1, "__none__": 2})

    def test_inventory_list(self):
        url = "/api/inventory/"
        rows = {r["name"]: r for r in self.client.get(url).json()["results"]}
        self.assertEqual((rows["SFP"]["arrival"], rows["SFP"]["order_ref"],
                          rows["SFP"]["expected_on"]),
                         ("late", "PO-7", self.past.isoformat()))
        self.assertEqual((rows["LC"]["arrival"], rows["LC"]["order_ref"],
                          rows["LC"]["expected_on"]), (None, "", None))
        self.assertEqual(self.names(url, f_expected_on="late"), {"SFP"})
        self.assertEqual(self.names(url, f_expected_on="__none__"), {"Fan", "LC"})
        self.assertEqual(self.names(url, search="po-7"), {"SFP"})
        self.assertEqual(self.names(url, ordering="expected_on"), {"SFP", "Fan", "LC"})

    def bulk(self, **fields):
        return self.client.post("/api/inventory-items/bulk-update/", {
            "ids": [str(self.item.pk), str(self.spare.pk)], "fields": fields}, format="json")

    def test_bulk_edit_sets_and_clears(self):
        res = self.bulk(expected_on="2031-05-06", order_ref="PO-8")
        self.assertEqual(res.status_code, 200, res.content)
        self.spare.refresh_from_db()
        self.assertEqual((str(self.spare.expected_on), self.spare.order_ref),
                         ("2031-05-06", "PO-8"))
        self.assertEqual(self.bulk(expected_on=None).status_code, 200)
        self.spare.refresh_from_db()
        self.assertIsNone(self.spare.expected_on)
        self.assertEqual(self.bulk(expected_on="31/12").status_code, 400)

    def test_planned_change_metadata(self):
        fields = {f["key"]: f for f in
                  self.client.get("/api/editable-fields/?model=device").json()["fields"]}
        self.assertEqual(fields["expected_on"]["kind"], "date")
        self.assertEqual(fields["order_ref"]["kind"], "text")

    def test_csv_round_trip(self):
        res = self.client.get("/api/io/device/export/", {"fmt": "csv"})
        self.assertEqual(res.status_code, 200)
        body = b"".join(res.streaming_content) if res.streaming else res.content
        rows = {r["name"]: r for r in csv.DictReader(io.StringIO(body.decode("utf-8-sig")))}
        self.assertEqual((rows["due"]["expected_on"], rows["due"]["order_ref"]),
                         (self.soon.isoformat(), "PO-1"))
        content = f"id,name,expected_on,order_ref\n{rows['due']['id']},due,2032-01-01,PO-2\n"
        res = self.client.post("/api/io/device/import/",
                               {"format": "csv", "content": content}, format="json")
        self.assertEqual((res.status_code, res.json().get("updated")), (200, 1), res.content)
        self.d_due.refresh_from_db()
        self.assertEqual((str(self.d_due.expected_on), self.d_due.order_ref),
                         ("2032-01-01", "PO-2"))
