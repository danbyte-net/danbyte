"""An export holds every row or is an error, never a cut-off file, and does not
query once per row (#575)."""
import csv
import io
import json
from unittest import mock

from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APITestCase

from api import io_views
from api.models import (
    Device,
    DeviceRole,
    DeviceType,
    Interface,
    IPAddress,
    Manufacturer,
    Prefix,
    Site,
)
from api.test_utils import status_for
from auth_api.models import UserProfile
from core.models import Organization, Tenant


class WholeExportTests(APITestCase):
    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name="O", slug="o")
        cls.tenant = t = Tenant.objects.create(org=org, name="T", slug="t")
        cls.user = User.objects.create_user("a", password="x", is_superuser=True)
        UserProfile.objects.create(user=cls.user).tenants.add(t)
        cls.st = status_for(t)
        cls.site = Site.objects.create(tenant=t, name="AMS")
        cls.prefix = Prefix.objects.create(tenant=t, cidr="10.0.0.0/24", status=cls.st)
        maker = Manufacturer.objects.create(tenant=t, name="Acme", slug="acme")
        cls.kind = DeviceType.objects.create(
            tenant=t, manufacturer=maker, model="X1")
        cls.role = DeviceRole.objects.create(tenant=t, name="Leaf", slug="leaf")
        cls._add(0, 5)

    @classmethod
    def _add(cls, first, last):
        for n in range(first, last):
            dev = Device.objects.create(
                tenant=cls.tenant, name=f"sw{n}", site=cls.site, status=cls.st,
                device_type=cls.kind, role=cls.role)
            port = Interface.objects.create(device=dev, name="ge-0/0/0")
            IPAddress.objects.create(
                tenant=cls.tenant, prefix=cls.prefix, ip_address=f"10.0.0.{n + 1}",
                status=cls.st, assigned_device=dev, assigned_interface=port)

    def setUp(self):
        self.client.force_login(self.user)
        self.client.post(f"/api/tenants/{self.tenant.id}/switch/")

    def _export(self, slug="ipaddress", fmt="csv"):
        return self.client.get(f"/api/io/{slug}/export/?fmt={fmt}")

    def _body(self, resp):
        self.assertEqual(resp.status_code, 200)
        return b"".join(resp.streaming_content)

    def _queries(self, slug):
        with CaptureQueriesContext(connection) as ctx:
            self._body(self._export(slug))
        return len(ctx)

    def test_references_are_not_read_row_by_row(self):
        self._queries("device")  # warm the per-process caches
        device, ip = self._queries("device"), self._queries("ipaddress")
        self._add(5, 15)
        self.assertLessEqual(self._queries("device"), device + 1)
        # One look per device an address names; none for its "ge-0/0/0",
        # which is unique on the device.
        self.assertLessEqual(self._queries("ipaddress"), ip + 11)

    def test_a_shared_interface_name_still_reads_back(self):
        rows = list(csv.DictReader(io.StringIO(self._body(self._export()).decode())))
        self.assertEqual(len(rows), 5)
        self.assertEqual({r["assigned_interface"] for r in rows}, {"ge-0/0/0"})
        self.assertEqual({r["assigned_device"] for r in rows}, {f"sw{n}" for n in range(5)})

    def test_the_length_is_the_whole_file(self):
        for fmt in ("csv", "json"):
            resp = self._export(fmt=fmt)
            body = self._body(resp)
            self.assertEqual(int(resp["Content-Length"]), len(body))
        self.assertEqual(len(json.loads(body)), 5)

    def test_a_large_file_is_built_on_disk(self):
        with mock.patch.object(io_views, "EXPORT_IN_MEMORY", 10):
            self.assertEqual(len(json.loads(self._body(self._export(fmt="json")))), 5)

    def test_out_of_time_is_an_error_not_a_short_file(self):
        for fmt in ("csv", "json", "xlsx"):
            with mock.patch.object(io_views, "_export_seconds", return_value=-1):
                resp = self._export(fmt=fmt)
            self.assertEqual(resp.status_code, 413, fmt)
            self.assertIn("too long", resp.json()["detail"])

    def test_a_row_that_fails_is_an_error_not_a_short_file(self):
        self.client.raise_request_exception = False
        with mock.patch("api.io.ModelIOHandler.to_row", side_effect=[{"id": "1"}, RuntimeError]):
            self.assertEqual(self._export().status_code, 500)

    def test_excel_refuses_more_rows_than_it_holds(self):
        with mock.patch.object(io_views, "MAX_XLSX_EXPORT_ROWS", 4):
            resp = self._export(fmt="xlsx")
        self.assertEqual(resp.status_code, 413)
        self.assertIn("at most 4 rows", resp.json()["detail"])

    def test_the_time_follows_gunicorns(self):
        for value, want in (("60", 42), ("100", 70), ("0", None), ("x", 42)):
            with mock.patch.dict("os.environ", {"GUNICORN_TIMEOUT": value}):
                self.assertEqual(io_views._export_seconds(), want and float(want))
