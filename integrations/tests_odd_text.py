"""A character no column can hold, from any system Danbyte reads (#609): taken
out where the answer is read, and a record that still can't be stored is left
out and named. The run goes on."""
from __future__ import annotations

import ast
import json
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from rest_framework.test import APITestCase

from auth_api.models import UserProfile
from core.models import Organization, Tag, Tenant
from core.storable import UNSTORABLE, loads, storable, store_each
from customization.models import CustomField

from . import tests_catalyst_import as catalyst
from . import tests_servicenow_import as imported
from . import tests_virt_sync as virt
from . import virt_sync
from .models import CatalystChange, ServiceNowChange, ServiceNowColumnMap, VirtGuest
from .tests_servicenow_fields import gear

ODD = ("ab\x00cd", "ab\ud800cd")


class ReadTests(SimpleTestCase):
    def test_what_is_taken_out(self):
        for raw in ('{"a\\u0000":["x\\ud800y",1,null,{"b":"\\u0000"}],"smile":"\\ud83d\\ude00"}',):
            want = {"a": ["xy", 1, None, {"b": ""}], "smile": "\U0001f600"}
            self.assertEqual(loads(raw), want)
            self.assertEqual(loads(raw.encode()), want)
        self.assertEqual(loads('["a\x00b"]', strict=False), ["ab"])
        self.assertEqual(storable([("k\x00", "v")]), [("k", "v")])
        self.assertEqual(loads('{"æ": "ø\\n"}'), {"æ": "ø\n"})

    def test_every_client_reads_that_way(self):
        """Reads an answer, or somebody forgot. Its own words for an error may
        be read plainly: they are stored nowhere as they are."""
        plain = {"integrations/servicenow_client.py": 1, "integrations/catalyst_client.py": 1,
                 # A session's ticket, and the list of versions.
                 "integrations/virt_client.py": 1, "integrations/vcloud_client.py": 1}
        for name in ("integrations/servicenow_client.py", "integrations/catalyst_client.py",
                     "integrations/datalix_client.py", "integrations/virt_client.py",
                     "integrations/vcloud_client.py", "integrations/winrm_client.py",
                     "integrations/management/commands/import_netbox.py", "prtg/client.py",
                     "prtg/client_v2.py", "zabbix/client.py", "oxidized/client.py"):
            tree, found, inside = ast.parse((Path(settings.BASE_DIR) / name).read_text()), 0, set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and ast.unparse(node.func) == "storable":
                    inside |= {id(n) for n in ast.walk(node)}
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and (
                        node.func.attr == "json" and not node.args
                        or ast.unparse(node.func) == "json.loads"):
                    found += id(node) not in inside
            self.assertEqual(found, plain.get(name, 0), name)


class StoreTests(TestCase):
    def test_one_that_cannot_be_stored_is_named(self):
        left = []

        def store(names):
            Tag.objects.bulk_create([Tag(name=n, slug=n[:20]) for n in names])

        store_each(store, ["a", "b" * 200, "c", "d\x00"], left.append)
        self.assertEqual(set(Tag.objects.values_list("name", flat=True)), {"a", "c"})
        self.assertEqual(left, ["b" * 200, "d\x00"])


class TypedTests(APITestCase):
    def test_in_a_custom_field(self):
        """A person's or a file's: an answer at the field, not a 500."""
        org = Organization.objects.create(name="O", slug="o")
        tenant = Tenant.objects.create(org=org, name="T", slug="t")
        user = User.objects.create_superuser("root", password="x")
        UserProfile.objects.get_or_create(user=user)[0].tenants.add(tenant)
        self.client.force_login(user)
        self.client.post(f"/api/tenants/{tenant.id}/switch/")
        for key, kind in (("t", "text"), ("d", "decimal")):
            CustomField.objects.create(tenant=tenant, key=key, label=key, type=kind,
                                       applies_to=["site"])
        for value in ({"t": "a\x00b"}, {"t": "a\ud800"}, {"d": "nan"}, {"d": "inf"}):
            r = self.client.post("/api/sites/", json.dumps(
                {"name": "S", "custom_fields": value}), content_type="application/json")
            self.assertEqual(r.status_code, 400, r.content)
            self.assertIn("custom_fields", r.json())


class ServiceNowTests(imported.Base):
    def setUp(self):
        super().setUp()
        field = CustomField.objects.create(tenant=self.tenant, key="owner", label="Owner",
                                           type="text", applies_to=["device"])
        ServiceNowColumnMap.objects.create(
            tenant=self.tenant, connection=self.conn, column="u_owner", label="Owner",
            custom_field=field)

    def rows(self, odd):
        return [gear(1, "sw-1"), gear(2, "sw-2", u_owner=odd), gear(3, "sw-3")]

    def test_in_an_extra_column(self):
        for odd in ODD:
            with self.subTest(odd=ascii(odd)):
                ServiceNowChange.objects.all().delete()
                self.run_sync(*self.rows(odd))
                self.assertEqual(self.conn.last_sync_status, "ok", self.conn.last_sync_error)
                self.assertEqual(ServiceNowChange.objects.count(), 3)
                self.assertIn("abcd", json.dumps(self.change(2).detail))

    def test_in_a_column_that_becomes_a_tag(self):
        ServiceNowColumnMap.objects.update(custom_field=None)
        for odd in ODD:
            ServiceNowChange.objects.all().delete()
            self.run_sync(*self.rows(odd))
            self.assertEqual(self.conn.last_sync_status, "ok", self.conn.last_sync_error)
            self.assertEqual(ServiceNowChange.objects.count(), 3)

    def test_one_the_database_refuses_ends_no_run(self):
        with mock.patch("integrations.servicenow_client.loads", json.loads), \
                mock.patch("integrations.servicenow_plan.storable", lambda v: v):
            self.run_sync(*self.rows(ODD[0]))
        self.assertEqual(self.conn.last_sync_status, "ok", self.conn.last_sync_error)
        self.assertEqual(set(ServiceNowChange.objects.values_list("name", flat=True)),
                         {"sw-1", "sw-3"})
        self.assertIn(f"sw-2: {UNSTORABLE}", json.dumps(self.conn.last_sync_skipped))


class CatalystTests(catalyst.Base):
    def test_one_the_database_refuses_ends_no_run(self):
        for n, name in enumerate(("sw-1", "sw-2", "sw-3"), 1):
            self.fake.add(name, f"FOC{n}", self.floor)
        from . import catalyst_sync

        real = catalyst_sync.store_changes

        def store(conn, outcomes, **kw):
            for o in outcomes:
                if o.unit.name == "sw-2":
                    o.detail = {**o.detail, "odd": "\x00"}
            real(conn, outcomes, **kw)

        with mock.patch.object(catalyst_sync, "store_changes", store):
            self.run_sync()
        self.assertEqual(self.conn.last_sync_status, "ok", self.conn.last_sync_error)
        self.assertEqual(set(CatalystChange.objects.values_list("name", flat=True)),
                         {"sw-1", "sw-3"})
        self.assertIn(f"sw-2: {UNSTORABLE}", json.dumps(self.conn.last_sync_skipped))


class GuestTests(virt.ProxmoxSyncTests):
    def test_one_the_database_refuses_ends_no_pass(self):
        rows = [{**virt.RESOURCES[0], "name": "router\x00vm"}, virt.RESOURCES[1]]
        with mock.patch.object(virt, "RESOURCES", rows), mock.patch.object(
                virt_sync, "proxmox_get", side_effect=virt.fake_get):
            virt_sync.sync_proxmox(self.source)
        self.assertEqual(VirtGuest.objects.filter(vm__isnull=False).count(), 1)
        self.source.refresh_from_db()
        self.assertIn(UNSTORABLE, json.dumps(self.source.last_sync_skipped))


for _name in [n for n in dir(virt.ProxmoxSyncTests) if n.startswith("test_")]:
    setattr(GuestTests, _name, None)
