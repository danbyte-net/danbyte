"""The ServiceNow import: matching, proposals, review, schedule. Every read
goes to the scripted instance of ``tests_servicenow``."""
from __future__ import annotations

import io
from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import connection as db
from django.test import SimpleTestCase, TestCase, TransactionTestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import VRF, Device, DeviceRole, DeviceType, IPAddress, Manufacturer, Prefix, Site
from api.status_registry import seed_builtin_statuses
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant
from core.tests_sync_lanes import lanes

from . import servicenow_sync as sync
from .models import (
    IntegrationSettings,
    ServiceNowChange,
    ServiceNowConnection,
    ServiceNowFieldMap,
    ServiceNowLink,
    ServiceNowLocationMap,
)
from .servicenow_apply import Gone, Moved, NeedsChoice, Refused, accept, ignore, restore
from .servicenow_client import record_url
from .servicenow_fields import Record, clean, identity
from .tests_servicenow import HOST, PUBLIC_IP, SECRET, FakeInstance, both, resolves_to

NETGEAR, SERVER = "cmdb_ci_netgear", "cmdb_ci_server"
NOW = "2026-12-20 10:00:00"


def sid(n: int) -> str:
    return f"{n:032x}"


def ci(n, name="", *, serial="", tag="", model="", maker="", location="", ip="", text="",
       updated=NOW, **extra):
    """One CI row as the Table API answers it. ``model`` and ``location`` are
    ``(sys_id, shown)``."""
    def ref(value):
        return both(*value) if value else both("", "")

    return {
        "sys_id": both(sid(n)), "sys_class_name": both("cmdb_ci_netgear", "Network Gear"),
        "name": both(name), "serial_number": both(serial), "asset_tag": both(tag),
        "model_id": ref(model), "manufacturer": both(sid(900), maker) if maker else both(""),
        "location": ref(location), "ip_address": both(ip), "short_description": both(text),
        "install_status": both("1", "Installed"), "sys_updated_on": both(updated),
        **{k: v if isinstance(v, dict) else both(v) for k, v in extra.items()},
    }


def place(n, name, parent=None, **extra):
    return {"sys_id": both(sid(n)), "name": both(name),
            "parent": both(sid(parent), "x") if parent else both(""),
            **{k: both(v) for k, v in extra.items()}}


COUNTRY, CITY, ROOM = 800, 801, 802
LOCATIONS = [place(COUNTRY, "Denmark"), place(CITY, "Copenhagen", COUNTRY, street="Main 1"),
             place(ROOM, "Room 4", CITY)]
IN_ROOM = (sid(ROOM), "Room 4")


class Base(TestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(
            name="T", slug="t", org=Organization.objects.create(name="O", slug="o"))
        seed_builtin_statuses(self.tenant)
        self.switch = IntegrationSettings.objects.create(
            tenant=self.tenant, servicenow_enabled=True)
        self.site = Site.objects.create(tenant=self.tenant, name="Copenhagen")
        self.maker = Manufacturer.objects.create(
            tenant=self.tenant, name="Cisco Systems", slug="cisco")
        self.type = DeviceType.objects.create(
            tenant=self.tenant, name="Catalyst 9300", model="Catalyst 9300",
            part_number="C9300-48P", manufacturer=self.maker)
        self.conn = ServiceNowConnection.objects.create(
            tenant=self.tenant, name="SN", instance=HOST,
            credentials={"client_id": "cid", "client_secret": SECRET},
            setup_at=timezone.now(),
            import_tables=[{"table": NETGEAR, "label": "Network gear", "role": None}])
        ServiceNowLocationMap.objects.create(
            tenant=self.tenant, connection=self.conn, sys_id=sid(CITY), name="Copenhagen",
            site=self.site)

    def device(self, name, **kw):
        return Device.objects.create(
            tenant=self.tenant, name=name, **{"site": self.site, **kw})

    def rule(self, field, rule):
        ServiceNowFieldMap.objects.update_or_create(
            connection=self.conn, field=field, defaults={"tenant": self.tenant, "rule": rule})

    def fake(self, *rows, tables=None, **kw):
        return FakeInstance({
            NETGEAR: list(rows), "cmn_location": LOCATIONS, "cmdb_model": [],
            **(tables or {})}, **kw)

    def run_sync(self, *rows, full=True, fake=None, **kw):
        self.sent = fake = fake or self.fake(*rows, **kw)
        with resolves_to(PUBLIC_IP), fake.patch():
            result = sync.run_sync(str(self.conn.pk), full)
        self.conn.refresh_from_db()
        for s in fake.sent:
            self.assertIn((s.request.method, s.path), {
                ("GET", s.path), ("POST", "/oauth_token.do")})
        return result

    def change(self, n=1):
        return ServiceNowChange.objects.get(connection=self.conn, sys_id=sid(n))

    def accept(self, n=1, **kw):
        return accept(self.change(n).pk, tenant=self.tenant, **kw)

    def linked(self, n, device, **kw):
        return ServiceNowLink.objects.create(
            tenant=self.tenant, connection=self.conn, sys_id=sid(n), table=NETGEAR,
            name=device.name, device=device, **kw)


class TextTests(SimpleTestCase):
    def test_placeholders_are_no_identity(self):
        for text in ("", " ", "N/A", "n.a.", "0", "0000", "None", "unknown", "xxx", "11111",
                     "To be filled by O.E.M.", "Default string", "-", "Not Specified"):
            with self.subTest(text=text):
                self.assertEqual(identity(text), "")
        self.assertEqual(identity(" FOC1234X1 "), "foc1234x1")
        self.assertEqual(identity("111"), "111")

    def test_text_is_stripped_and_bounded(self):
        self.assertEqual(clean("<b>a</b><script>x</script>\x00\u202e  b\n c"), "ax b c")
        self.assertEqual(len(clean("a" * 9999)), 255)
        r = Record(ci(1, "n" * 300, serial="s"), NETGEAR)
        self.assertEqual((r.name, r.too_long), ("", "Name"))

    def test_record_link_only_to_the_connections_host(self):
        self.assertEqual(
            record_url(HOST, NETGEAR, sid(1)),
            f"https://{HOST}/nav_to.do?uri={NETGEAR}.do%3Fsys_id%3D{sid(1)}")
        for host, table, key in (("evil/x", NETGEAR, sid(1)), (HOST, "a/b", sid(1)),
                                 (HOST, NETGEAR, "javascript:x")):
            self.assertEqual(record_url(host, table, key), "")


class MatchTests(Base):
    def test_new_record_waits_for_review_in_every_mode(self):
        for mode in ("review", "auto", "manual"):
            with self.subTest(mode=mode):
                ServiceNowChange.objects.all().delete()
                ServiceNowConnection.objects.update(sync_mode=mode, last_full_at=None)
                self.run_sync(ci(1, "sw-1", location=IN_ROOM))
                self.assertEqual(Device.objects.count(), 0)
                self.assertEqual(self.change().kind, "new")
                self.assertEqual(self.change().site, self.site)

    def test_serial_then_asset_tag_then_name_at_the_site(self):
        a = self.device("a", serial_number="FOC-1", asset_tag="T9")
        b = self.device("b", asset_tag="T2")
        c = self.device("sw-3")
        self.run_sync(
            ci(1, "x1", serial="foc-1", tag="T2"), ci(2, "x2", tag="t2"),
            ci(3, "sw-3", location=IN_ROOM))
        self.assertEqual(self.change(1).device, a)
        self.assertEqual(self.change(1).detail["matched_by"], "serial")
        self.assertEqual(self.change(2).device, b)
        self.assertEqual(self.change(2).detail["matched_by"], "asset_tag")
        self.assertEqual(self.change(3).device, c)
        self.assertEqual(self.change(3).detail["matched_by"], "name")

    def test_blank_and_placeholder_serials_never_match(self):
        self.device("a")
        self.device("b", serial_number="N/A", asset_tag="0")
        self.run_sync(ci(1, "x1"), ci(2, "x2", serial="N/A", tag="0"), ci(3, "x3"))
        self.assertEqual({c.kind for c in ServiceNowChange.objects.all()}, {"new"})
        self.assertNotIn("serial_number", self.change(2).detail["values"])

    def test_several_hits_are_reported_not_guessed(self):
        a, b = self.device("a", serial_number="S1"), self.device("b", serial_number="s1")
        self.run_sync(ci(1, "x", serial="S1"))
        c = self.change()
        self.assertEqual((c.kind, c.needs_choice), ("ambiguous", True))
        self.assertEqual(set(c.detail["candidates"]), {str(a.pk), str(b.pk)})
        with self.assertRaises(NeedsChoice):
            self.accept()

    def test_contradicting_identity_is_reported(self):
        self.device("a", serial_number="S1", asset_tag="T1")
        self.run_sync(ci(1, "x", serial="S2", tag="T1"))
        self.assertIn("another serial number", self.change().detail["reason"])

    def test_name_elsewhere_is_reported(self):
        self.device("sw-1", site=Site.objects.create(tenant=self.tenant, name="Aarhus"))
        self.device("sw-2")
        self.run_sync(ci(1, "sw-1", location=IN_ROOM), ci(2, "sw-2"),
                      ci(3, "SW-2", location=IN_ROOM))
        for n in (1, 2, 3):
            self.assertEqual(self.change(n).kind, "ambiguous")

    def test_two_records_for_one_device_within_and_across_pages(self):
        self.device("a", serial_number="S1")
        rows = [ci(1, "x", serial="S1"), ci(2, "y", serial="S1")]
        self.run_sync(*rows)
        self.assertEqual([self.change(n).kind for n in (1, 2)], ["ambiguous"] * 2)
        ServiceNowChange.objects.all().delete()
        with mock.patch("integrations.servicenow_client.PAGE_SIZE", 1):
            self.run_sync(*rows)
        self.assertEqual([self.change(n).kind for n in (1, 2)], ["ambiguous"] * 2)
        self.assertEqual(self.conn.last_sync_counts["ambiguous"], 2)

    def test_an_incremental_run_knows_what_is_queued(self):
        self.device("a", serial_number="S1")
        self.run_sync(ci(1, "x", serial="S1", updated="2020-01-01 00:00:00"))
        self.run_sync(ci(1, "x", serial="S1", updated="2020-01-01 00:00:00"),
                      ci(2, "y", serial="S1", updated="2099-01-01 00:00:00"), full=False)
        self.assertEqual([self.change(n).kind for n in (1, 2)], ["ambiguous"] * 2)

    def test_same_name_twice_in_servicenow(self):
        self.run_sync(ci(1, "sw"), ci(2, "SW"))
        self.assertEqual([self.change(n).kind for n in (1, 2)], ["ambiguous"] * 2)

    def test_another_tenants_device_never_matches(self):
        other = Tenant.objects.create(name="U", slug="u", org=self.tenant.org)
        Device.objects.create(tenant=other, name="x", serial_number="S1")
        self.run_sync(ci(1, "x", serial="S1"))
        self.assertEqual(self.change().kind, "new")

    def test_skipped_with_a_reason(self):
        self.run_sync(
            ci(1, ""), ci(2, "vm", virtual="true"),
            ci(3, "old", install_status=both("7", "Retired")), ci(4, "n" * 300))
        self.assertEqual(ServiceNowChange.objects.count(), 0)
        self.assertEqual(self.conn.last_sync_counts["skipped_by"], {
            "No name": 1, "Virtual server": 1, "Retired in ServiceNow": 1,
            "Name is too long": 1})
        self.assertIn("vm: Virtual server", self.conn.last_sync_skipped)

    def test_a_record_read_through_two_tables_counts_once(self):
        self.conn.import_tables.append({"table": SERVER, "label": "Servers", "role": None})
        self.conn.save()
        row = ci(1, "x")
        self.run_sync(row, tables={SERVER: [row]})
        self.assertEqual(self.conn.last_sync_counts["read"], 1)


class DeviceTypeTests(Base):
    def typed(self, n=1):
        return (self.change(n).detail["values"].get("device_type") or {}).get("value")

    def test_part_number_then_model_name(self):
        models = [
            {"sys_id": both(sid(50)), "name": both("Some switch"),
             "model_number": both("c9300-48p"), "manufacturer": both(sid(900), "Cisco")},
            {"sys_id": both(sid(51)), "name": both("Catalyst 9300"),
             "model_number": both(""), "manufacturer": both(sid(900), "Cisco Systems, Inc.")},
        ]
        self.run_sync(ci(1, "a", model=(sid(50), "Some switch")),
                      ci(2, "b", model=(sid(51), "Catalyst 9300")),
                      tables={"cmdb_model": models})
        self.assertEqual([self.typed(1), self.typed(2)], [str(self.type.pk)] * 2)

    def test_a_hidden_model_uses_its_shown_name(self):
        hidden = {"sys_id": both(sid(50)), "name": both("Catalyst 9300"),
                  "model_number": both(""), "manufacturer": both("")}
        for kw in ({"tables": {"cmdb_model": [hidden]}, "hidden": [sid(50)]},
                   {"answers": {"/api/now/table/cmdb_model": (
                       403, {}, {"error": {"message": "no"}})}}):
            ServiceNowChange.objects.all().delete()
            self.run_sync(ci(1, "a", model=(sid(50), "Cisco Catalyst 9300"), maker="Cisco"),
                          **kw)
            self.assertEqual(self.typed(), str(self.type.pk))

    def test_no_match_stays_empty_and_is_listed(self):
        self.run_sync(*(ci(n, f"d{n}", model=(sid(60), "PowerEdge R650"), maker="Dell")
                        for n in (1, 2)), ci(3, "x", model=(sid(61), "Catalyst 9300"),
                                             maker="Juniper"))
        self.assertIsNone(self.typed())
        self.assertIn({"manufacturer": "Dell", "model": "PowerEdge R650", "count": 2},
                      self.conn.unmatched_models)
        self.assertIsNone(self.typed(3))  # another maker's model of that name
        self.accept(1, picks={"site": self.site.pk})
        self.assertIsNone(Device.objects.get(name="d1").device_type)
        self.assertEqual(DeviceType.objects.count(), 1)


class ReviewTests(Base):
    def test_accepting_a_new_device(self):
        role = DeviceRole.objects.create(tenant=self.tenant, name="Switch", slug="switch")
        self.conn.import_tables[0]["role"] = str(role.pk)
        self.conn.save()
        Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24")
        self.run_sync(ci(1, "sw-1", serial="S1", tag="T1", location=IN_ROOM, ip="10.0.0.5",
                         model=(sid(50), "Catalyst 9300"), maker="Cisco", text="Core\nswitch"))
        ChangeLogEntry.objects.all().delete()
        self.accept()
        d = Device.objects.get()
        self.assertEqual(
            (d.name, d.serial_number, d.asset_tag, d.site, d.role, d.device_type, d.description),
            ("sw-1", "S1", "T1", self.site, role, self.type, "Core\nswitch"))
        self.assertEqual(d.status.slug, "active")
        self.assertEqual(str(d.primary_ip.ip_address).split("/")[0], "10.0.0.5")
        self.assertEqual(d.primary_ip.assigned_device, d)
        self.assertEqual(ServiceNowLink.objects.get().device, d)
        self.assertFalse(ServiceNowChange.objects.exists())
        entries = ChangeLogEntry.objects.filter(object_id=str(d.pk))
        self.assertEqual([e.cause for e in entries], ["ServiceNow sync"])

    def test_accepting_twice_changes_things_once(self):
        self.run_sync(ci(1, "sw-1", location=IN_ROOM))
        pk = self.change().pk
        accept(pk, tenant=self.tenant)
        with self.assertRaises(Gone):
            accept(pk, tenant=self.tenant)
        self.assertEqual(Device.objects.count(), 1)

    def test_no_site_needs_a_person(self):
        self.run_sync(ci(1, "sw-1"))
        self.assertTrue(self.change().needs_choice)
        with self.assertRaises(NeedsChoice):
            self.accept()
        self.accept(picks={"site": None})
        self.assertIsNone(Device.objects.get().site)

    def test_a_taken_name_is_refused(self):
        self.run_sync(ci(1, "sw-1", location=IN_ROOM))
        self.device("sw-1")
        with self.assertRaisesMessage(Refused, "already exists"):
            self.accept()

    def test_two_runs_of_the_same_data_queue_nothing_new(self):
        self.device("a", serial_number="S1")
        rows = [ci(1, "x", serial="S1", tag="T1"), ci(2, "y"), ci(3, "y")]
        self.run_sync(*rows)
        before = list(ServiceNowChange.objects.order_by("pk").values_list("pk", "kind", "detail"))
        self.run_sync(*rows)
        self.assertEqual(before, list(
            ServiceNowChange.objects.order_by("pk").values_list("pk", "kind", "detail")))
        self.accept(1)
        self.run_sync(*rows)
        self.assertEqual(ServiceNowChange.objects.count(), 2)

    def test_blank_fields_fill_and_different_values_stay(self):
        d = self.device("a", serial_number="OURS", description="")
        self.linked(1, d)
        self.run_sync(ci(1, "other", serial="THEIRS", tag="T1", text="Text", location=IN_ROOM))
        entries = self.change().detail["entries"]
        self.assertEqual([(e["field"], e["mode"]) for e in entries],
                         [("asset_tag", "fill"), ("description", "fill")])
        self.assertFalse(self.change().needs_choice)
        self.accept()
        d.refresh_from_db()
        self.assertEqual((d.name, d.serial_number, d.asset_tag, d.description),
                         ("a", "OURS", "T1", "Text"))

    def test_a_difference_alone_proposes_nothing_by_default(self):
        self.linked(1, self.device("a", serial_number="OURS"))
        self.run_sync(ci(1, "b", serial="THEIRS"))
        self.assertFalse(ServiceNowChange.objects.exists())

    def test_servicenow_wins_where_told(self):
        d = self.device("a", serial_number="OURS")
        self.linked(1, d)
        self.rule("serial_number", "servicenow")
        self.run_sync(ci(1, "b", serial="THEIRS"))
        self.assertEqual(self.change().detail["entries"][0]["mode"], "set")
        self.accept()
        d.refresh_from_db()
        self.assertEqual((d.name, d.serial_number), ("a", "THEIRS"))

    def test_blank_in_servicenow_clears_nothing(self):
        self.linked(1, self.device("a", serial_number="OURS", description="x"))
        for field in ("serial_number", "description", "site", "device_type"):
            self.rule(field, "servicenow")
        self.run_sync(ci(1, "a"))
        self.assertFalse(ServiceNowChange.objects.exists())

    def test_ignored_stays_ignored_until_servicenow_says_something_else(self):
        self.linked(1, self.device("a", serial_number="OURS"))
        self.rule("serial_number", "servicenow")
        self.run_sync(ci(1, "a", serial="S1"), ci(2, "n", text="one"))
        ignore(self.change(1))
        ignore(self.change(2))
        self.run_sync(ci(1, "a", serial="S1"), ci(2, "n", text="one"))
        self.assertTrue(self.change(1).ignored and self.change(2).ignored)
        with self.assertRaises(Refused):
            self.accept(1)
        self.run_sync(ci(1, "a", serial="S2"), ci(2, "n", text="two"))
        self.assertFalse(self.change(1).ignored or self.change(2).ignored)
        ignore(self.change(1))
        restore(self.change(1))
        self.run_sync(ci(1, "a", serial="S2"), ci(2, "n", text="two"))
        self.assertFalse(self.change(1).ignored)

    def test_site_is_made_only_from_a_ticked_location(self):
        ServiceNowLocationMap.objects.all().delete()
        self.site.delete()
        ServiceNowLocationMap.objects.create(
            tenant=self.tenant, connection=self.conn, sys_id=sid(CITY), name="Copenhagen",
            create=True)
        self.run_sync(ci(1, "sw-1", location=IN_ROOM))
        self.assertEqual(Site.objects.count(), 0)
        self.assertEqual(self.change(CITY).kind, "site")
        self.assertFalse(self.change(1).needs_choice)
        with self.assertRaisesMessage(Refused, "Accept the site Copenhagen first"):
            self.accept(1)
        self.accept(CITY)
        site = Site.objects.get()
        self.assertEqual((site.name, site.location), ("Copenhagen", "Main 1"))
        self.accept(1)
        self.assertEqual(Device.objects.get().site, site)
        self.run_sync(ci(1, "sw-1", location=IN_ROOM))
        self.assertFalse(ServiceNowChange.objects.exists())

    def test_addresses_need_a_prefix_and_are_never_taken(self):
        other = self.device("other")
        vrf = VRF.objects.create(tenant=self.tenant, name="blue")
        p = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24")
        Prefix.objects.create(tenant=self.tenant, cidr="10.1.0.0/24", vrf=vrf)
        IPAddress.objects.create(
            tenant=self.tenant, ip_address="10.0.0.9", prefix=p, assigned_device=other)
        self.run_sync(ci(1, "a", ip="10.0.0.9"), ci(2, "b", ip="10.1.0.1"),
                      ci(3, "c", ip="not an ip"), ci(4, "d", ip="10.0.0.4"))
        self.assertEqual([("primary_ip" in self.change(n).detail["values"])
                          for n in (1, 2, 3, 4)], [False, False, False, True])
        self.assertIn("no prefix in Global", self.change(2).detail["notes"][0])
        ServiceNowConnection.objects.update(vrf=vrf)
        self.run_sync(ci(2, "b", ip="10.1.0.1"))
        self.assertIn("primary_ip", self.change(2).detail["values"])

    def test_a_deleted_device_is_proposed_but_never_added_again_by_itself(self):
        d = self.device("a")
        self.linked(1, d)
        d.delete()
        ServiceNowConnection.objects.update(sync_mode="auto", last_full_at=timezone.now())
        self.run_sync(ci(1, "a", location=IN_ROOM))
        self.assertEqual((self.change().kind, self.change().held), ("new", True))
        self.assertFalse(Device.objects.exists())
        self.accept()
        self.assertEqual(ServiceNowLink.objects.get().device, Device.objects.get())


class MergeTests(Base):
    def setUp(self):
        super().setUp()
        self.d = self.device("a", serial_number="OURS", asset_tag="T-OURS")
        self.linked(1, self.d)
        self.rule("serial_number", "merge")
        self.rule("asset_tag", "merge")
        self.row = ci(1, "a", serial="THEIRS", tag="T-THEIRS", text="Text")

    def shown(self, n=1):
        from .servicenow_apply import shown_version
        return shown_version(self.change(n))

    def test_merge_asks_in_every_mode(self):
        ServiceNowConnection.objects.update(sync_mode="auto", last_full_at=timezone.now())
        self.run_sync(self.row)
        self.assertTrue(self.change().needs_choice)
        self.assertEqual([(e["field"], e["mode"]) for e in self.change().detail["entries"]], [
            ("serial_number", "choose"), ("asset_tag", "choose"), ("description", "fill")])
        self.d.refresh_from_db()
        self.assertEqual((self.d.serial_number, self.d.description), ("OURS", ""))
        with self.assertRaises(NeedsChoice):
            self.accept()

    def test_one_accept_applies_the_choices_together(self):
        self.run_sync(self.row)
        ChangeLogEntry.objects.all().delete()
        self.accept(shown=self.shown(),
                    choices={"serial_number": "servicenow", "asset_tag": "danbyte"})
        self.d.refresh_from_db()
        self.assertEqual((self.d.serial_number, self.d.asset_tag, self.d.description),
                         ("THEIRS", "T-OURS", "Text"))
        self.assertEqual(
            list(ChangeLogEntry.objects.values_list("object_id", "cause")),
            [(str(self.d.pk), "ServiceNow sync")])
        self.run_sync(self.row)  # the choice for Danbyte is remembered …
        self.assertFalse(ServiceNowChange.objects.exists())
        self.run_sync(ci(1, "a", serial="THEIRS", tag="T-NEW", text="Text"))
        self.assertEqual(  # … until ServiceNow's value is another one
            [e["field"] for e in self.change().detail["entries"]], ["asset_tag"])

    def test_every_choice_is_checked(self):
        self.run_sync(self.row)
        both_ = {"serial_number": "danbyte", "asset_tag": "danbyte"}
        for choices, error in (
            ({}, NeedsChoice), ({"serial_number": "danbyte"}, NeedsChoice),
            ({**both_, "description": "danbyte"}, Refused), ({**both_, "nope": "danbyte"}, Refused),
            ({**both_, "serial_number": "free text"}, Refused),
        ):
            with self.subTest(choices=choices), self.assertRaises(error):
                self.accept(shown=self.shown(), choices=choices)
        self.d.refresh_from_db()
        self.assertEqual(self.d.serial_number, "OURS")

    def test_a_value_that_moved_is_shown_not_overwritten(self):
        self.run_sync(self.row)
        shown = self.shown()
        Device.objects.filter(pk=self.d.pk).update(serial_number="EDITED")
        choices = {"serial_number": "servicenow", "asset_tag": "danbyte"}
        with self.assertRaises(Moved):
            self.accept(shown=shown, choices=choices)
        self.d.refresh_from_db()
        self.assertEqual(self.d.serial_number, "EDITED")
        self.assertEqual(self.change().detail["entries"][0]["danbyte"]["value"], "EDITED")
        self.accept(shown=self.shown(), choices=choices)
        self.d.refresh_from_db()
        self.assertEqual(self.d.serial_number, "THEIRS")

    def test_servicenow_moving_meanwhile_is_caught_too(self):
        self.run_sync(self.row)
        shown = self.shown()
        self.run_sync(ci(1, "a", serial="THIRD", tag="T-THEIRS", text="Text"))
        with self.assertRaises(Moved):
            self.accept(shown=shown, choices={"serial_number": "servicenow",
                                              "asset_tag": "danbyte"})

    def test_a_first_match_offers_every_difference(self):
        ServiceNowLink.objects.all().delete()
        ServiceNowFieldMap.objects.all().delete()
        Device.objects.filter(pk=self.d.pk).update(serial_number="S1", description="Ours")
        self.run_sync(ci(1, "b", serial="S1", tag="T-THEIRS", text="Theirs"))
        c = self.change()
        self.assertEqual((c.kind, c.needs_choice), ("link", False))
        self.assertEqual([e["field"] for e in c.detail["entries"]],
                         ["name", "asset_tag", "description"])
        self.accept(shown=self.shown(), choices={"description": "servicenow"})
        self.d.refresh_from_db()
        self.assertEqual((self.d.name, self.d.asset_tag, self.d.description),
                         ("a", "T-OURS", "Theirs"))

    def test_bulk_linking_keeps_danbytes_values(self):
        ServiceNowLink.objects.all().delete()
        ServiceNowFieldMap.objects.all().delete()
        Device.objects.filter(pk=self.d.pk).update(serial_number="S1")
        self.run_sync(ci(1, "b", serial="S1", tag="T-THEIRS"))
        self.accept()
        self.d.refresh_from_db()
        self.assertEqual((self.d.name, self.d.asset_tag), ("a", "T-OURS"))
        self.assertEqual(ServiceNowLink.objects.get().device, self.d)


class AutomaticTests(Base):
    def setUp(self):
        super().setUp()
        self.conn.sync_mode = "auto"
        self.conn.save()

    def test_a_first_runs_proposals_are_left_to_a_person(self):
        self.run_sync(ci(1, "a", location=IN_ROOM))
        self.run_sync(ci(1, "a", location=IN_ROOM), ci(2, "b", location=IN_ROOM), ci(3, "c"))
        self.assertEqual(list(Device.objects.values_list("name", flat=True)), ["b"])
        self.assertEqual(self.conn.last_sync_counts["applied"], 1)
        self.assertTrue(self.change(1).held)
        self.assertTrue(self.change(3).needs_choice)  # no site
        entry = ChangeLogEntry.objects.get(object_id=str(Device.objects.get().pk))
        self.assertEqual((entry.cause, entry.user), ("ServiceNow sync", None))

    def test_a_failure_stays_in_the_list_with_its_reason(self):
        self.run_sync()
        with mock.patch.object(sync, "accept", side_effect=Refused("No.")):
            self.run_sync(ci(1, "a", location=IN_ROOM))
        self.assertEqual(self.change().error, "No.")


class MissingTests(Base):
    def setUp(self):
        super().setUp()
        self.a, self.b = self.device("a"), self.device("b")
        self.linked(1, self.a)
        self.linked(2, self.b)
        ServiceNowConnection.objects.update(grace_days=0)
        self.conn.refresh_from_db()

    def flagged(self):
        return ServiceNowLink.objects.filter(missing_since__isnull=False).count()

    def test_a_complete_full_pass_flags_and_never_deletes(self):
        self.run_sync(ci(1, "a"))
        self.assertEqual(self.change(2).kind, "missing")
        self.assertEqual(Device.objects.count(), 2)
        self.accept(2)
        self.assertEqual(Device.objects.count(), 2)
        self.assertFalse(ServiceNowLink.objects.filter(device=self.b).exists())

    def test_the_grace_period_and_coming_back(self):
        ServiceNowConnection.objects.update(grace_days=7)
        self.run_sync(ci(1, "a"))
        self.assertEqual((self.flagged(), ServiceNowChange.objects.count()), (1, 0))
        ServiceNowLink.objects.filter(sys_id=sid(2)).update(
            missing_since=timezone.now() - timedelta(days=8))
        self.run_sync(ci(1, "a"))
        self.assertEqual(self.change(2).kind, "missing")
        self.run_sync(ci(1, "a"), ci(2, "b"))
        self.assertEqual((self.flagged(), ServiceNowChange.objects.count()), (0, 0))

    def test_nothing_is_flagged_when_the_read_was_not_complete(self):
        path = f"/api/now/table/{NETGEAR}"
        rows = [ci(1, "a"), ci(2, "b")]
        for name, kw in {
            "hidden": {"fake": self.fake(*rows, hidden=[sid(2)])},
            "no count": {"fake": self.fake(rows[0], count=False)},
            "empty": {"fake": self.fake()},
            "sleeping": {"fake": self.fake(answers={
                path: (200, {"Content-Type": "text/html"}, "<html>zzz</html>")})},
            "rate limit": {"fake": self.fake(answers={path: (429, {"Retry-After": "60"}, {})})},
            "incremental": {"fake": self.fake(rows[0]), "full": False},
        }.items():
            with self.subTest(name):
                ServiceNowConnection.objects.update(
                    last_full_at=timezone.now(), synced_through=timezone.now())
                self.run_sync(**kw)
                self.assertEqual(self.flagged(), 0)
                self.assertFalse(ServiceNowChange.objects.exists())

    def test_an_error_on_a_later_page_flags_nothing(self):
        fake = self.fake(ci(1, "a"), ci(3, "c"))
        real = fake._reply

        def reply(request, path, params):
            if params.get("sysparm_offset") == "1" and path.endswith(NETGEAR):
                return 500, {}, {"error": {"message": "x"}}
            return real(request, path, params)

        fake._reply = reply
        with mock.patch("integrations.servicenow_client.PAGE_SIZE", 1):
            self.run_sync(fake=fake)
        self.assertEqual(self.conn.last_sync_status, "failed")
        self.assertEqual(self.flagged(), 0)
        self.assertIsNone(self.conn.last_full_at)

    def test_a_count_that_moves_during_the_read_flags_nothing(self):
        fake = self.fake(ci(1, "a"), ci(3, "c"))
        real = fake._reply

        def reply(request, path, params):
            status, headers, body = real(request, path, params)
            if params.get("sysparm_offset") == "0" and path.endswith(NETGEAR):
                headers["X-Total-Count"] = "3"
            return status, headers, body

        fake._reply = reply
        with mock.patch("integrations.servicenow_client.PAGE_SIZE", 1):
            self.run_sync(fake=fake)
        self.assertEqual(self.flagged(), 0)


class JobTests(Base):
    def test_incremental_then_nightly_full(self):
        rows = [ci(1, "a", updated="2020-01-01 00:00:00")]
        self.assertTrue(self.run_sync(*rows, full=False)["full"])
        self.assertFalse(self.run_sync(*rows, full=False)["full"])
        query = next(s.params["sysparm_query"] for s in self.sent.sent
                     if s.path.endswith(NETGEAR))
        self.assertTrue(query.startswith("sys_updated_on>="))
        self.assertEqual(self.conn.last_sync_counts.get("read", 0), 0)
        self.assertEqual(ServiceNowChange.objects.count(), 1)
        now = timezone.localtime().replace(hour=12)
        for last, due in ((now - timedelta(hours=1), False), (now - timedelta(hours=11), True)):
            self.conn.last_full_at = last
            self.assertEqual(sync.full_pass_due(self.conn, now), due)

    def test_the_job_checks_again(self):
        for change_, why in (
            (lambda: ServiceNowConnection.objects.update(enabled=False), "gone-or-disabled"),
            (lambda: ServiceNowConnection.objects.update(enabled=True, setup_at=None),
             "not-set-up"),
            (lambda: IntegrationSettings.objects.update(servicenow_enabled=False), "toggle-off"),
            (lambda: Tenant.objects.update(is_active=False), "tenant-inactive"),
            (lambda: ServiceNowConnection.objects.all().delete(), "gone-or-disabled"),
        ):
            change_()
            fake = self.fake(ci(1, "a"))
            with resolves_to(PUBLIC_IP), fake.patch():
                self.assertEqual(sync.run_sync(str(self.conn.pk)), {"skipped": why})
            self.assertEqual(fake.sent, [])

    def test_a_switch_turned_off_during_a_run_stops_it(self):
        fake = self.fake(ci(1, "a"))
        real = fake._reply

        def reply(request, path, params):
            IntegrationSettings.objects.update(servicenow_enabled=False)
            return real(request, path, params)

        fake._reply = reply
        self.assertEqual(self.run_sync(fake=fake), {"skipped": "toggle-off"})
        self.assertFalse(ServiceNowChange.objects.exists())

    def test_a_failure_is_stored_and_a_rate_limit_waits(self):
        answers = {f"/api/now/table/{NETGEAR}": (429, {"Retry-After": "7200"}, {})}
        self.run_sync(answers=answers)
        self.assertIn("request limit", self.conn.last_sync_error)
        now = timezone.now()
        self.assertFalse(sync.due(self.conn, now + timedelta(hours=1, minutes=30)))
        self.assertTrue(sync.due(self.conn, now + timedelta(hours=2, minutes=1)))

    def test_the_beat_queues_each_due_connection_once(self):
        queue = SimpleNamespace(enqueue=mock.Mock())
        self.assertEqual(sync.enqueue_due(queue=queue), 1)
        self.assertEqual(sync.enqueue_due(queue=queue), 0)
        ServiceNowConnection.objects.update(queued_at=None, sync_mode="manual")
        self.assertEqual(sync.enqueue_due(queue=queue), 0)
        ServiceNowConnection.objects.update(sync_mode="review", last_sync_at=timezone.now())
        self.assertEqual(sync.enqueue_due(queue=queue), 0)
        self.assertEqual(queue.enqueue.call_count, 1)

    def test_the_timer_command_reports_it(self):
        out = io.StringIO()
        with mock.patch("integrations.sync_tasks.django_rq"):
            call_command("external_sync", stdout=out)
        self.assertIn("1 servicenow", out.getvalue())

    def test_secrets_stay_out_of_the_log(self):
        answers = {f"/api/now/table/{NETGEAR}": (500, {}, {"error": {"message": SECRET}})}
        with self.assertLogs("danbyte.external_sync", "INFO") as logs:
            self.run_sync(answers=answers)
        self.assertNotIn(SECRET, "".join(logs.output) + self.conn.last_sync_error)

    def test_queries_do_not_grow_with_records(self):
        def queries(n):
            ServiceNowChange.objects.all().delete()
            rows = [ci(i, f"d{i}", serial=f"S{i}", tag=f"T{i}", location=IN_ROOM,
                       model=(sid(50), "X"), ip=f"10.0.0.{i}") for i in range(1, n + 1)]
            with CaptureQueriesContext(db, ) as ctx:
                self.run_sync(*rows)
            return len(ctx)
        self.assertEqual(queries(3), queries(60))


class LockTests(TransactionTestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        # These tests empty the database, also of what the migrations put in.
        from auth_api.builtin_groups import ensure_builtin_groups

        ensure_builtin_groups()

    def test_two_runs_of_one_connection_never_overlap(self):
        import threading
        import uuid

        key, other = uuid.uuid4(), uuid.uuid4()
        got = {}

        def elsewhere():
            try:
                for k in (key, other):
                    with sync.connection_lock(k) as ok:
                        got[k] = ok
            finally:
                db.close()

        with sync.connection_lock(key) as mine:
            t = threading.Thread(target=elsewhere)
            t.start()
            t.join()
        self.assertTrue(mine)
        self.assertEqual(got, {key: False, other: True})


class ImportApiTests(APITestCase):
    def setUp(self):
        Base.setUp(self)
        self.admin = User.objects.create_superuser("admin", "a@x", "x")
        self.as_(self.admin)
        self.base = f"/api/servicenow-connections/{self.conn.pk}/"

    device, rule, fake, linked, change, run_sync = (
        Base.device, Base.rule, Base.fake, Base.linked, Base.change, Base.run_sync)

    def as_(self, user):
        self.client.force_login(user)
        session = self.client.session
        session["current_tenant_id"] = str(self.tenant.pk)
        session.save()

    def member(self, name, grants, sites=()):
        """``grants``: ``{action: [types]}``."""
        user = User.objects.create_user(name, password="x")
        UserProfile.objects.create(user=user).tenants.add(self.tenant)
        for action, types in grants.items():
            perm = ObjectPermission.objects.create(
                name=f"{name}-{action}", object_types=types, actions=[action])
            perm.users.add(user)
            perm.tenants.add(self.tenant)
            perm.sites.set(sites)
        return user

    def call(self, fake, method, path, body=None):
        with resolves_to(PUBLIC_IP), fake.patch(), mock.patch(
            "core.sync_lanes.django_rq") as rq:
            r = getattr(self.client, method)(
                self.base + path, body, **({"format": "json"} if body is not None else {}))
        self.enqueued = rq.get_queue.return_value.enqueue
        return r

    def draft(self, **kw):
        return {"tables": [{"table": NETGEAR}],
                "locations": [{"sys_id": sid(CITY), "name": "Copenhagen",
                               "site": str(self.site.pk)}], "rules": {}, **kw}

    def test_setup_round_trip_and_first_run(self):
        ServiceNowConnection.objects.update(setup_at=None, last_full_at=timezone.now())
        role = DeviceRole.objects.create(tenant=self.tenant, name="Switch", slug="switch")
        r = self.call(self.fake(), "put", "setup/", self.draft(
            tables=[{"table": NETGEAR, "role": str(role.pk)}, {"table": "cmdb_ci_ups"}],
            locations=[{"sys_id": sid(CITY), "name": "Copenhagen", "create": True}],
            rules={"serial_number": "merge", "name": "danbyte"}))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["queued"])
        self.enqueued.assert_called_once()
        data = self.client.get(self.base + "setup/").json()
        self.assertEqual(data["tables"][0], {
            "table": NETGEAR, "label": "Network gear", "role": str(role.pk)})
        self.assertEqual(data["locations"], [
            {"sys_id": sid(CITY), "name": "Copenhagen", "create": True, "site": None}])
        rules = {f["field"]: f["rule"] for f in data["fields"]}
        self.assertEqual((rules["serial_number"], rules["name"]), ("merge", "danbyte"))
        self.conn.refresh_from_db()
        self.assertIsNone(self.conn.last_full_at)

    def test_setup_refuses_bad_input(self):
        other = Tenant.objects.create(name="U", slug="u", org=self.tenant.org)
        foreign_site = Site.objects.create(tenant=other, name="Theirs")
        foreign_role = DeviceRole.objects.create(tenant=other, name="R", slug="r")
        spot = {"sys_id": sid(CITY), "name": "C"}
        for body in (
            {"tables": []}, {"tables": [{"table": "sys_user"}]},
            {"tables": [{"table": "cmdb_ci_x^y"}]},
            {"tables": [{"table": NETGEAR}, {"table": NETGEAR}]},
            {"tables": [{"table": NETGEAR, "role": str(foreign_role.pk)}]},
            {"locations": [{**spot, "site": str(foreign_site.pk)}]},
            {"locations": [spot]}, {"locations": [{**spot, "sys_id": "x", "create": True}]},
            {"rules": {"nope": "merge"}}, {"rules": {"name": "nope"}},
        ):
            with self.subTest(body=body):
                r = self.call(self.fake(), "put", "setup/", self.draft(**body))
                self.assertEqual(r.status_code, 400, r.content)

    def test_save_without_sync_stores_the_schedule_and_queues_nothing(self):
        vrf = VRF.objects.create(tenant=self.tenant, name="Blue")
        r = self.call(self.fake(), "put", "setup/", self.draft(sync=False, schedule={
            "sync_mode": "auto", "poll_interval_minutes": 120, "grace_days": 3,
            "vrf_id": str(vrf.pk), "vrf_mode": "search"}))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertFalse(r.json()["queued"])
        self.enqueued.assert_not_called()
        self.conn.refresh_from_db()
        self.assertEqual(
            (self.conn.sync_mode, self.conn.poll_interval_minutes, self.conn.grace_days,
             self.conn.vrf_id, self.conn.vrf_mode), ("auto", 120, 3, vrf.pk, "search"))
        self.assertIsNotNone(self.conn.setup_at)
        # The beat leaves it for one interval; Sync now still runs it.
        now = timezone.now()
        self.assertFalse(sync.due(self.conn, now + timedelta(minutes=110)))
        self.assertTrue(sync.due(self.conn, now + timedelta(minutes=121)))
        r = self.call(self.fake(), "post", "sync/", {})
        self.assertEqual(r.status_code, 202, r.content)
        self.enqueued.assert_called_once()

    def test_save_and_sync_with_a_schedule_queues_a_run(self):
        r = self.call(self.fake(), "put", "setup/", self.draft(
            sync=True, schedule={"sync_mode": "manual"}))
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(r.json()["queued"])
        self.conn.refresh_from_db()
        self.assertEqual(self.conn.sync_mode, "manual")

    def test_a_bad_schedule_saves_nothing(self):
        other = Tenant.objects.create(name="U", slug="u", org=self.tenant.org)
        foreign = VRF.objects.create(tenant=other, name="Theirs")
        for schedule in ({"poll_interval_minutes": 1}, {"sync_mode": "x"},
                         {"vrf_id": str(foreign.pk)}, {"name": "Renamed"},
                         {"client_secret": "x"}):
            with self.subTest(schedule=schedule):
                r = self.call(self.fake(), "put", "setup/", self.draft(
                    schedule=schedule, tables=[{"table": "cmdb_ci_server"}]))
                self.assertEqual(r.status_code, 400, r.content)
                self.enqueued.assert_not_called()
        self.conn.refresh_from_db()
        self.assertEqual(self.conn.import_tables[0]["table"], NETGEAR)
        self.assertEqual((self.conn.name, self.conn.poll_interval_minutes), ("SN", 60))

    def test_the_list_counts_open_review_rows(self):
        hidden_site = Site.objects.create(tenant=self.tenant, name="Aarhus")
        hidden = self.device("sw-hidden", site=hidden_site)
        for n, kw in enumerate(({}, {}, {"ignored": True}, {"device": hidden}), 1):
            ServiceNowChange.objects.create(
                tenant=self.tenant, connection=self.conn, sys_id=sid(n), table=NETGEAR,
                name=f"r{n}", kind="new", **kw)
        rows = self.client.get("/api/servicenow-connections/").json()["results"]
        self.assertEqual(rows[0]["open_review"], 3)
        viewer = self.member("viewer", {"view": ["servicenowconnection", "servicenowchange"]})
        perm = ObjectPermission.objects.create(
            name="viewer-device", object_types=["device"], actions=["view"])
        perm.users.add(viewer)
        perm.tenants.add(self.tenant)
        perm.sites.set([self.site])
        self.as_(viewer)
        rows = self.client.get("/api/servicenow-connections/").json()["results"]
        self.assertEqual(rows[0]["open_review"], 2)
        blind = self.member("blind", {"view": ["servicenowconnection"]})
        self.as_(blind)
        row = self.client.get(self.base).json()
        self.assertIsNone(row["open_review"])
        self.assertNotIn("credentials", row)

    def test_locations_are_a_tree_with_sites_by_name(self):
        r = self.call(self.fake(), "get", "locations/")
        rows = {x["path"]: x for x in r.json()["locations"]}
        self.assertEqual(list(rows), [
            "Denmark", "Denmark / Copenhagen", "Denmark / Copenhagen / Room 4"])
        self.assertEqual(rows["Denmark / Copenhagen"]["match"]["id"], str(self.site.pk))
        self.assertIsNone(rows["Denmark"]["match"])

    def test_a_loop_in_the_locations_ends(self):
        loop = [place(1, "A", 2), place(2, "B", 1)]
        r = self.call(self.fake(tables={"cmn_location": loop}), "get", "locations/")
        self.assertEqual(len(r.json()["locations"]), 2)

    def test_preview_writes_nothing(self):
        self.device("sw-1", serial_number="S1")
        fake = self.fake(ci(1, "sw-1", serial="S1", tag="T1"),
                         ci(2, "sw-2", location=IN_ROOM, model=(sid(50), "X1"), maker="Acme"),
                         ci(3, ""))
        with CaptureQueriesContext(db) as ctx:
            r = self.call(fake, "post", "preview/", self.draft())
        wrote = [q["sql"] for q in ctx if q["sql"].split()[0] in ("INSERT", "UPDATE", "DELETE")]
        self.assertEqual(wrote, [])
        data = r.json()
        self.assertEqual({k: v for k, v in data["counts"].items() if v},
                         {"read": 3, "new": 1, "link": 1, "skipped": 1})
        rows = {x["sys_id"]: x for x in data["rows"]}
        self.assertEqual(rows[sid(1)]["device"]["name"], "sw-1")
        self.assertEqual(rows[sid(1)]["fields"], ["Asset tag"])
        self.assertEqual(rows[sid(2)]["site"], "Copenhagen")
        self.assertEqual(rows[sid(3)]["reason"], "No name")
        self.assertEqual(data["unmatched_models"],
                         [{"manufacturer": "Acme", "model": "X1", "count": 1}])
        self.assertEqual({s.request.method for s in fake.sent if "/table/" in s.path}, {"GET"})

    def test_preview_of_a_sleeping_instance(self):
        fake = self.fake(answers={"/oauth_token.do": (200, {"Content-Type": "text/html"}, "<p>")})
        r = self.call(fake, "post", "preview/", self.draft())
        self.assertEqual((r.status_code, r.json()["code"]), (502, "not_json"))

    def test_sync_now(self):
        with lanes() as (low, high):
            # One of the schedule waits: the person's takes its place.
            sync.enqueue(self.conn.pk)
            self.assertEqual((low.count, high.count), (1, 0))
            self.assertTrue(self.client.post(self.base + "sync/").json()["queued"])
            self.assertEqual((low.count, high.count), (0, 1))
            self.assertFalse(self.client.post(self.base + "sync/").json()["queued"])
            self.assertEqual(high.count, 1)
        ServiceNowConnection.objects.update(queued_at=None, setup_at=None)
        self.assertEqual(self.call(self.fake(), "post", "sync/").status_code, 400)

    def test_unmatched_models_drop_out_once_they_have_a_type(self):
        self.run_sync(ci(1, "a", model=(sid(50), "X1"), maker="Acme"))
        self.assertEqual(len(self.client.get(self.base + "models/").json()["results"]), 1)
        acme = Manufacturer.objects.create(tenant=self.tenant, name="Acme", slug="acme")
        DeviceType.objects.create(tenant=self.tenant, name="X1", model="X1", manufacturer=acme)
        self.assertEqual(self.client.get(self.base + "models/").json()["results"], [])

    def rows(self, query=""):
        return self.client.get(
            f"/api/servicenow-changes/?connection={self.conn.pk}{query}").json()["results"]

    def post(self, path, body=None):
        return self.client.post(f"/api/servicenow-changes/{path}", body or {}, format="json")

    def test_review_list_and_bulk(self):
        self.linked(3, self.device("m", serial_number="OURS"))
        self.rule("serial_number", "merge")
        self.run_sync(ci(1, "a", location=IN_ROOM), ci(2, "b"), ci(3, "m", serial="THEIRS"),
                      ci(4, "d", location=IN_ROOM))
        rows = self.rows()
        self.assertEqual([r["name"] for r in rows], ["a", "b", "d", "m"])
        self.assertTrue(rows[0]["url"].startswith(f"https://{HOST}/"))
        counts = self.client.get(
            f"/api/servicenow-changes/counts/?connection={self.conn.pk}").json()
        self.assertEqual((counts["open"], counts["kinds"]["new"]), (4, 3))
        self.assertEqual(self.post("ignore-selected/", {"ids": [rows[2]["id"]]}).json(),
                         {"ignored": 1})
        self.assertEqual([r["name"] for r in self.rows("&ignored=1")], ["d"])
        self.assertEqual(self.post("restore-selected/", {"ids": [rows[2]["id"]]}).json(),
                         {"restored": 1})
        self.device("d")  # taken meanwhile
        r = self.post("accept-selected/", {"ids": [x["id"] for x in rows]}).json()
        self.assertEqual((r["accepted"], r["needs_choice"]), (1, 2))
        self.assertEqual([f["name"] for f in r["failed"]], ["d"])
        self.assertEqual(self.post("accept-selected/", {"ids": []}).status_code, 400)
        self.assertEqual(self.client.post("/api/servicenow-changes/", {}).status_code, 405)

    def test_accept_with_choices_and_a_conflict(self):
        d = self.device("m", serial_number="OURS")
        self.linked(1, d)
        self.rule("serial_number", "merge")
        self.run_sync(ci(1, "m", serial="THEIRS"))
        row = self.client.get(f"/api/servicenow-changes/{self.change().pk}/").json()
        self.assertEqual(row["entries"][0]["danbyte"]["value"], "OURS")
        Device.objects.update(serial_number="EDITED")
        body = {"version": row["version"], "choices": {"serial_number": "servicenow"}}
        r = self.post(f"{row['id']}/accept/", body)
        self.assertEqual((r.status_code, r.json()["code"]), (409, "changed"))
        now = r.json()["change"]
        self.assertEqual(now["entries"][0]["danbyte"]["value"], "EDITED")
        r = self.post(f"{row['id']}/accept/", {**body, "version": now["version"]})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.post(f"{row['id']}/accept/", body).status_code, 404)
        entry = ChangeLogEntry.objects.filter(object_id=str(d.pk)).latest("timestamp")
        self.assertEqual((entry.user, entry.cause), (self.admin, "ServiceNow sync"))

    def test_picking_the_device_of_an_unclear_match(self):
        a, b = self.device("a", serial_number="S1"), self.device("b", serial_number="S1")
        self.run_sync(ci(1, "x", serial="S1"))
        row = self.rows()[0]
        self.assertEqual({c["name"] for c in row["candidates"]}, {"a", "b"})
        r = self.post(f"{row['id']}/pick/", {"device_id": str(b.pk)}).json()
        self.assertEqual((r["kind"], r["device"]["name"]), ("link", "b"))
        self.post(f"{row['id']}/accept/", {"version": r["version"], "choices": {}})
        self.assertEqual(ServiceNowLink.objects.get().device, b)
        self.assertNotEqual(a, b)

    def test_links_of_a_device_and_unlinking(self):
        d = self.device("a")
        link = self.linked(1, d)
        r = self.client.get(f"/api/servicenow-links/?device={d.pk}").json()["results"]
        self.assertEqual(r[0]["connection_name"], "SN")
        self.assertIn(sid(1), r[0]["url"])
        self.assertEqual(self.client.delete(f"/api/servicenow-links/{link.pk}/").status_code, 204)
        self.assertTrue(Device.objects.filter(pk=d.pk).exists())

    def test_off_means_404(self):
        self.run_sync(ci(1, "a"))
        pk = self.change().pk
        IntegrationSettings.objects.update(servicenow_enabled=False)
        for path in ("servicenow-changes/", f"servicenow-changes/{pk}/", "servicenow-links/",
                     f"servicenow-connections/{self.conn.pk}/setup/"):
            self.assertEqual(self.client.get(f"/api/{path}").status_code, 404)
        self.assertEqual(self.post(f"{pk}/accept/", {"version": "x"}).status_code, 404)

    def test_another_tenant_sees_and_changes_nothing(self):
        self.linked(2, self.device("a"))
        self.run_sync(ci(1, "x"))
        change, link = self.change().pk, ServiceNowLink.objects.get().pk
        other = Tenant.objects.create(name="U", slug="u", org=self.tenant.org)
        IntegrationSettings.objects.create(tenant=other, servicenow_enabled=True)
        session = self.client.session
        session["current_tenant_id"] = str(other.pk)
        session.save()
        self.assertEqual(self.rows(), [])
        for path in ("accept/", "pick/"):
            self.assertEqual(self.post(f"{change}/{path}", {"version": "x"}).status_code, 404)
        self.assertEqual(self.post("accept-selected/", {"ids": [str(change)]}).json()["accepted"],
                         0)
        self.assertEqual(self.client.delete(f"/api/servicenow-links/{link}/").status_code, 404)
        for path in ("setup/", "locations/", "models/"):
            self.assertEqual(self.client.get(self.base + path).status_code, 404)

    def test_foreign_picks_are_refused(self):
        other = Tenant.objects.create(name="U", slug="u", org=self.tenant.org)
        site = Site.objects.create(tenant=other, name="Theirs")
        device = Device.objects.create(tenant=other, name="theirs")
        self.run_sync(ci(1, "x"))
        row = self.rows()[0]
        r = self.post(f"{row['id']}/accept/", {"version": row["version"],
                                              "site_id": str(site.pk)})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(
            self.post(f"{row['id']}/pick/", {"device_id": str(device.pk)}).status_code, 400)
        self.assertEqual(Device.objects.filter(tenant=self.tenant).count(), 0)

    def test_each_write_needs_its_own_right(self):
        self.linked(2, self.device("a"))
        self.run_sync(ci(1, "x", location=IN_ROOM), ci(2, "a", tag="T1"))
        ids = {"ids": [str(self.change(n).pk) for n in (1, 2)]}
        everything = ["servicenowchange", "device"]
        self.as_(self.member("viewer", {"view": everything}))
        self.assertEqual(len(self.rows()), 2)
        self.assertEqual(self.post("accept-selected/", ids).status_code, 403)
        self.assertEqual(self.client.get(self.base + "setup/").status_code, 403)
        self.as_(self.member("queue", {"view": everything, "change": ["servicenowchange"]}))
        r = self.post("accept-selected/", ids).json()
        self.assertEqual((r["accepted"], len(r["failed"])), (0, 2))
        self.as_(self.member("nodevice", {"view": ["servicenowchange"]}))
        self.assertEqual([x["name"] for x in self.rows()], ["x"])
        self.as_(self.member("editor", {"view": everything, "change": everything,
                                        "add": ["device"]}))
        self.assertEqual(self.post("accept-selected/", ids).json()["accepted"], 2)

    def test_a_site_limited_user_stays_in_their_site(self):
        aarhus = Site.objects.create(tenant=self.tenant, name="Aarhus")
        ServiceNowLocationMap.objects.create(
            tenant=self.tenant, connection=self.conn, sys_id=sid(810), name="Aarhus", site=aarhus)
        self.device("twin-1", serial_number="S9", site=aarhus)
        self.device("twin-2", serial_number="S9", site=aarhus)
        self.linked(5, self.device("far", site=aarhus))
        self.run_sync(
            ci(1, "here", location=IN_ROOM), ci(2, "there", location=(sid(810), "Aarhus")),
            ci(3, "nowhere"), ci(4, "t", serial="S9"), ci(5, "far", tag="T5"))
        types = ["servicenowchange", "servicenowlink", "device", "site", "servicenowconnection"]
        self.as_(self.member("local", {a: types for a in ("view", "change", "add", "delete")},
                             sites=[self.site]))
        rows = {r["name"]: r for r in self.rows()}
        # Rows with no site are shared: seen, never written.
        self.assertEqual(set(rows), {"here", "nowhere", "t"})
        self.assertEqual(rows["t"]["candidates"], [])
        ids = [str(self.change(n).pk) for n in (1, 2, 3, 4, 5)]
        self.assertEqual(self.post("accept-selected/", {"ids": ids}).json(),
                         {"accepted": 1, "needs_choice": 0, "failed": []})
        self.assertEqual(Device.objects.get(name="here").site, self.site)
        self.assertEqual(
            self.client.get("/api/servicenow-links/").json()["count"], 1)
        for method, path in (("get", "setup/"), ("post", "sync/"), ("post", "preview/")):
            self.assertEqual(getattr(self.client, method)(self.base + path).status_code, 403)

    def test_a_new_instance_address_starts_over(self):
        self.run_sync(ci(1, "a"))
        r = self.client.patch(self.base, {"instance": "dev2", "client_secret": "new"},
                              format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertIsNone(r.json()["last_full_at"])
