"""The DNS zones of an Azure source: reading them, which address a record means,
and what never happens. Against the stand-in; no test talks to Azure."""
from __future__ import annotations

import json
from unittest import mock

from django.contrib.auth.models import User
from django.db import IntegrityError, transaction

from api.models import VRF, IPAddress, Prefix
from auth_api.models import ObjectPermission
from core.models import Tenant

from . import azure_client as ac
from . import azure_dns
from .azure_sync import Space
from .models import (
    DnsDrift,
    DnsRecord,
    DnsZone,
    IntegrationSettings,
    VirtNetwork,
    VirtualizationSource,
    WindowsServerConnection,
)
from .tests_azure import KEYS, ClientCase, SyncCase
from .tests_azure_fake import ARM, PROD, RECORDS, TEST, TOKEN, FakeAzure, estate
from .tests_servicenow import PUBLIC_IP, resolves_to
from .virt_client import VirtAPIError

PRIVATE = "microsoft.network/privatednszones"
LINKS = f"{PRIVATE}/virtualnetworklinks"


class NamesTests(ClientCase):
    """The new requests only take the names of zones and groups."""

    def send(self, fake, *args, **kw):
        return self.read(fake, fn=lambda c: c._send(*args, **kw))

    def test_no_other_address_can_be_made(self):
        fake = FakeAzure()
        for group, zone in (("", "a.b"), ("g", ""), ("g/x", "a.b"), ("..", "a.b"), ("g", ".."),
                            ("g", "a.b/../../x"), ("g", "a.b?x=1"), ("g", "a.b#"), ("g", "a%2fb"),
                            ("g", "a b"), ("g", "a.b/"), ("g\n", "a.b"), ("g", "a.b\n")):
            with self.subTest(group=group, zone=zone), self.assertRaises(ValueError):
                self.send(fake, "GET", ac.PUBLIC_RECORDS, PROD, group=group, zone=zone)
        with self.assertRaises(ValueError):
            self.send(fake, "GET", ac.PUBLIC_ZONES, PROD, group="g", zone="a.b")
        with self.assertRaises(ValueError):
            self.send(fake, "GET", ac.PUBLIC_RECORDS, "", group="g", zone="a.b")
        self.assertEqual(fake.sent, [])

    def test_a_query_for_one_zone_is_only_that(self):
        fake = FakeAzure()
        zone = f"/subscriptions/{PROD}/resourcegroups/g/providers/{PRIVATE}/a.b"
        good = ac.zone_query(zone)
        self.assertTrue(ac._known(good))
        for bad in (good.replace("a.b", "a.b' or '1"), good + " | union resources",
                    good.replace("dnsresources", "resources"), good.replace(zone, ""),
                    f"dnsresources | where id startswith '{zone}/'"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.send(fake, "POST", ac.GRAPH, body={
                    "query": bad, "subscriptions": [PROD], "options": {}})
        for bad in (zone + "'", zone.upper(), "/x", f"{zone}/a/www"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                ac.zone_query(bad)
        self.assertEqual(fake.sent, [])

    def test_a_zone_for_part_of_a_range_is_encoded(self):
        fake = FakeAzure()
        zone = fake.public_zone("0/25.50.20.in-addr.arpa", [("10", "PTR", "a.example.org.")])
        got = self.read(fake, fn=lambda c: c.public_records(
            zone.lower(), "0/25.50.20.in-addr.arpa"))
        self.assertIn("/dnsZones/0%2F25.50.20.in-addr.arpa/recordsets", fake.sent[-1].raw)
        self.assertEqual([r["values"] for r in got if r["type"] == "PTR"], [["a.example.org"]])


class ReadingTests(ClientCase):
    def test_zones_and_links(self):
        fake = estate()
        fake.private_zone("Danbyte.Internal", [(fake.hub, True), (fake.spoke.upper(), False)])
        fake.private_zone("danbyte.internal", group="rg-two")
        fake.public_zone("example.org", subscription=TEST)
        got = {z["id"]: z for z in self.read(fake, fn=lambda c: c.dns_zones(
            {PROD: "Production", TEST: "Test"}))}
        self.assertEqual(sorted((z["name"], z["public"], z["sets"]) for z in got.values()), [
            ("danbyte.internal", False, 1), ("danbyte.internal", False, 1),
            ("example.org", True, 2)])
        links = next(z["links"] for z in got.values() if z["links"])
        self.assertEqual(links, [
            {"key": ac.key_of(fake.hub.lower()), "name": "hub-vnet", "registration": True},
            {"key": ac.key_of(fake.spoke.lower()), "name": "spoke-vnet", "registration": False}])

    def test_every_page_is_read(self):
        fake = estate(page=2)
        zone = fake.public_zone("example.org", [
            (f"h{n}", "A", f"20.50.2.{n}") for n in range(1, 8)])
        for n in range(3):
            fake.public_zone(f"z{n}.example")
        zones = self.read(fake, fn=lambda c: c.dns_zones({PROD: "Production"}))
        self.assertEqual(len(zones), 4)
        got = self.read(fake, fn=lambda c: c.public_records(zone.lower(), "example.org"))
        self.assertEqual(len([r for r in got if r["type"] == "A"]), 7)

    def test_a_next_page_somewhere_else_is_refused(self):
        path = f"/subscriptions/{PROD}/providers/Microsoft.Network/dnszones"
        for link in ("https://evil.example/x", f"https://{ARM}.evil.example/x", 5):
            fake = estate()
            fake.answers[(ARM, path)] = (200, {}, {"value": [], "nextLink": link})
            with self.subTest(link=link), self.assertRaises(VirtAPIError):
                self.read(fake, fn=lambda c: c.dns_zones({PROD: "Production"}))
            self.assertNotIn("evil.example", {s.host for s in fake.sent})

    def test_missing_access_is_an_error(self):
        fake = estate()
        fake.unreadable = {TEST}
        with self.assertRaises(VirtAPIError):
            self.read(fake, fn=lambda c: c.dns_zones({PROD: "Production", TEST: "Test"}))

    def test_a_limit_is_waited_for(self):
        fake, asked = estate(), []
        fake.public_zone("example.org")

        def slow(_fake):
            asked.append(1)
            return (429, {"Retry-After": "9"}, {}) if len(asked) == 1 else None

        fake.answers[(ARM, f"/subscriptions/{PROD}/providers/Microsoft.Network/dnszones")] = slow
        self.assertEqual(len(self.read(fake, fn=lambda c: c.dns_zones({PROD: "P"}))), 1)
        self.assertIn(9, self.slept)

    def test_the_form_of_each_type(self):
        read = ac.public_record_row
        row = {"name": "www", "type": "Microsoft.Network/dnszones/CNAME"}
        self.assertEqual(read({**row, "properties": {
            "TTL": 60, "CNAMERecord": {"cname": "a.example.org."}}})["values"], ["a.example.org"])
        self.assertEqual(read({**row, "type": "x/TXT", "properties": {
            "TXTRecords": [{"value": ["v=spf1 ", "-all"]}]}})["values"], ["v=spf1 -all"])
        self.assertEqual(read({**row, "type": "x/MX", "properties": {
            "MXRecords": [{"preference": 10, "exchange": "mx.example.org."}]}})["values"],
            ["10 mx.example.org"])
        alias = read({**row, "type": "x/A", "properties": {
            "ARecords": [], "targetResource": {"id": "/subscriptions/x/y/web-ip"}}})
        self.assertEqual((alias["values"], alias["alias"]), ([], "web-ip"))
        for bad in ({"ARecords": "x"}, {"ARecords": ["x"]}, {"ARecords": [{"ipv4Address": "x"}]}):
            with self.subTest(bad=bad), self.assertRaises(VirtAPIError):
                read({**row, "type": "x/A", "properties": bad})

    def test_the_address_of_a_reverse_record(self):
        for name, ip in (("4.1.0.10.in-addr.arpa", "10.0.1.4"),
                         ("10.0/25.50.20.in-addr.arpa", ""),
                         ("10.0/25.1.50.20.in-addr.arpa", "20.50.1.10"),
                         ("1.0.10.in-addr.arpa", ""), ("x.1.0.10.in-addr.arpa", ""),
                         ("999.1.0.10.in-addr.arpa", ""), ("www.example.org", ""),
                         (f"{'4.' + '0.' * 23}0.1.0.0.0.0.d.f.ip6.arpa", "fd00:10::4")):
            with self.subTest(name=name):
                self.assertEqual(azure_dns.ptr_ip(name), ip)


class DnsCase(SyncCase):
    MODE = "auto"
    ZONE = "danbyte.internal"

    def setUp(self):
        super().setUp()
        VirtualizationSource.objects.filter(pk=self.source.pk).update(sync_dns=True)
        self.source.refresh_from_db()

    def zone(self, name=None, **more) -> DnsZone:
        return DnsZone.objects.get(name=name or self.ZONE, **more)

    def compare(self, name=None, **more) -> DnsZone:
        """Turn on Reconcile, as the page does, and sync."""
        zone = self.zone(name)
        r = self.client.patch(f"/api/dns-zones/{zone.pk}/", {"sync": True, **more}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        return zone

    def names(self) -> dict:
        """``{(address, VRF): DNS name}`` of those that have one."""
        return {(r.ip_address, r.vrf and r.vrf.name): r.dns_name
                for r in IPAddress.objects.exclude(dns_name="").exclude(
                    dns_name__endswith=".example.net").select_related("vrf")}

    def drifts(self) -> list:
        return sorted(DnsDrift.objects.values_list(
            "zone__name", "kind", "ip", "danbyte_name", "server_name"))

    def record(self, ip, **more) -> DnsRecord:
        return DnsRecord.objects.get(ip=ip, **more)


class ZonesTests(DnsCase):
    def test_off_until_it_is_chosen(self):
        self.fake.private_zone(self.ZONE, [(self.fake.hub, True)], [("web", "A", "10.0.1.4")])
        VirtualizationSource.objects.update(sync_dns=False)
        self.fake.sent.clear()
        self.sync()
        self.assertFalse(DnsZone.objects.exists())
        self.assertFalse([s for s in self.fake.sent if "dns" in (s.path + s.body).lower()
                          and "dnsSettings" not in s.body])
        VirtualizationSource.objects.update(sync_dns=True)
        self.fake.sent.clear()
        got = self.sync()
        self.assertEqual(got["dns_zones"], 1)
        # Listed, and nothing more: the records are only read after Reconcile.
        self.assertFalse([s for s in self.fake.sent if RECORDS in s.body])
        self.assertFalse(DnsRecord.objects.exists() or self.names())
        self.compare()
        self.sync()
        self.assertEqual(DnsRecord.objects.count(), 1)

    def test_what_is_kept_of_a_zone(self):
        self.fake.private_zone(self.ZONE, [(self.fake.hub, True)])
        self.fake.private_zone("1.0.10.in-addr.arpa", [(self.fake.hub, False)])
        self.fake.public_zone("example.org")
        self.sync()
        self.assertEqual(sorted(DnsZone.objects.values_list(
            "name", "zone_type", "is_reverse", "sync", "tenant", "connection")), [
            ("1.0.10.in-addr.arpa", "Private", True, False, self.tenant.pk, None),
            (self.ZONE, "Private", False, False, self.tenant.pk, None),
            ("example.org", "Public", False, False, self.tenant.pk, None)])
        zone = self.zone()
        self.assertEqual((zone.is_local, zone.managed, zone.azure_state), (False, False, "read"))
        self.assertEqual([link["name"] for link in zone.links], ["hub-vnet"])

    def test_two_zones_of_one_name_are_two(self):
        self.fake.private_zone(self.ZONE, [(self.fake.hub, False)], [("web", "A", "10.0.1.4")])
        self.fake.private_zone(self.ZONE, [(self.fake.lab, False)], [("lab", "A", "10.0.1.4")],
                               group="rg-lab", subscription=TEST)
        self.sync()
        zones = DnsZone.objects.filter(name=self.ZONE)
        self.assertEqual(zones.count(), 2)
        zones.update(sync=True)
        for _ in range(2):
            self.sync()
            self.assertEqual(set(self.names().values()),
                             {f"web.{self.ZONE}", f"lab.{self.ZONE}"})
            self.assertEqual(self.drifts(), [])
        # Each in the VRF of its own network.
        for host, vm in (("web", "web-01"), ("lab", "lab-01")):
            row = IPAddress.objects.get(dns_name=f"{host}.{self.ZONE}")
            self.assertEqual(row.assigned_vm.name, vm)

    def test_a_zone_that_is_gone_is_marked_and_kept(self):
        self.fake.private_zone(self.ZONE, [(self.fake.hub, True)], [("web", "A", "10.0.1.4")])
        self.sync()
        zone = self.compare()
        self.sync()
        kept = [r for r in self.fake.resources if self.ZONE in r["id"]]
        self.fake.resources = [r for r in self.fake.resources if r not in kept]
        got = self.sync()
        self.assertEqual(got["dns_zones_missing"], 1)
        zone.refresh_from_db()
        since = zone.missing_since
        self.assertEqual((zone.azure_state, zone.records.count()), ("gone", 1))
        self.assertEqual(self.names(), {("10.0.1.4", None): f"web.{self.ZONE}"})
        self.sync()
        zone.refresh_from_db()
        self.assertEqual(zone.missing_since, since)
        self.fake.resources += kept
        self.sync()
        zone.refresh_from_db()
        self.assertEqual((zone.azure_state, zone.sync), ("read", True))

    def test_a_failure_is_never_gone_and_stops_nothing_else(self):
        self.fake.private_zone(self.ZONE, [(self.fake.hub, True)], [("web", "A", "10.0.1.4")])
        public = self.fake.public_zone("example.org", [("nat", "A", "20.50.1.99")])
        self.sync()
        DnsZone.objects.update(sync=True)
        self.sync()
        before = (sorted(DnsZone.objects.values_list("pk", "missing_since", "record_count")),
                  sorted(DnsRecord.objects.values_list("name", "ip", "ip_address")),
                  self.names(), self.drifts())
        zones = f"/subscriptions/{PROD}/providers/Microsoft.Network/dnszones"
        records = (f"/subscriptions/{PROD}/resourceGroups/rg-dns/providers/Microsoft.Network"
                   "/dnsZones/example.org/recordsets")
        empty = (200, {}, {"data": [], "totalRecords": 0, "count": 0})
        denied = (403, {}, {"error": {"code": "AuthorizationFailed", "message": "No."}})
        for n, answers in enumerate((
                {PRIVATE: denied}, {LINKS: denied}, {(ARM, zones): denied},
                {(ARM, zones): (500, {}, "x")}, {(ARM, zones): (200, {}, "<html>")},
                {RECORDS: denied, (ARM, records): denied},
                {RECORDS: empty, (ARM, records): (200, {}, {"value": []})},
                {RECORDS: (429, {"Retry-After": "9999"}, {}),
                 (ARM, records): (404, {}, {})})):
            with self.subTest(n=n):
                self.fake.answers = answers
                self.fake.network(f"new-{n}", [f"10.{50 + n}.0.0/16"], {"x": f"10.{50 + n}.1.0/24"})
                self.sync()
                self.assertTrue(VirtNetwork.objects.filter(name=f"new-{n}").exists())
                self.assertEqual(self.source.last_sync_status, "ok")
                self.assertTrue(self.source.last_sync_skipped)
                self.assertEqual(before, (
                    sorted(DnsZone.objects.values_list("pk", "missing_since", "record_count")),
                    sorted(DnsRecord.objects.values_list("name", "ip", "ip_address")),
                    self.names(), self.drifts()))
        self.assertNotIn(TOKEN, str(self.source.last_sync_skipped))
        self.fake.answers = {}
        self.fake.public_records(public, [("nat", "A")])
        self.sync()
        self.assertFalse(DnsRecord.objects.filter(zone__name="example.org").exists())

    def test_a_mistake_of_ours_stops_nothing_else(self):
        self.fake.private_zone(self.ZONE, [(self.fake.hub, True)])
        for name in ("_read", "_bring_in"):
            with self.subTest(name=name), mock.patch.object(
                    azure_dns, name, side_effect=RuntimeError("secret detail")):
                self.sync()
                self.assertFalse(DnsZone.objects.exists())
                self.assertEqual(VirtNetwork.objects.count(), 4)
                self.assertNotIn("secret detail", str(self.source.last_sync_skipped))

    def test_a_subscription_that_is_let_go(self):
        self.fake.private_zone(self.ZONE, [(self.fake.lab, True)], [("lab", "A", "10.0.1.4")],
                               subscription=TEST, group="rg-lab")
        self.sync()
        zone = self.compare()
        self.sync()
        self.choose([PROD])
        self.sync()
        zone.refresh_from_db()
        # It is still in Azure, for all Danbyte knows.
        self.assertEqual((zone.missing_since, zone.azure_state, zone.records.count()),
                         (None, "off", 1))

    def test_no_reconcile_no_records(self):
        self.fake.private_zone(self.ZONE, [(self.fake.hub, True)], [("x", "A", "10.0.1.4")])
        self.sync()
        zone = self.compare()
        self.sync()
        DnsZone.objects.filter(pk=zone.pk).update(sync=False)
        self.sync()
        self.assertFalse(DnsRecord.objects.exists())
        self.assertTrue(DnsZone.objects.filter(pk=zone.pk).exists())


class PlacesTests(DnsCase):
    """Which address a record means. Never a guess."""

    def setUp(self):
        super().setUp()
        self.sync()  # the hub in Global, the lab with the same range in its own VRF
        self.hub_row = IPAddress.objects.get(ip_address="10.0.1.4", assigned_vm__name="web-01")
        self.lab_row = IPAddress.objects.get(ip_address="10.0.1.4", assigned_vm__name="lab-01")
        self.assertNotEqual(self.hub_row.vrf_id, self.lab_row.vrf_id)

    def linked(self, *networks, records=(), **more):
        self.fake.private_zone(self.ZONE, [(n, False) for n in networks], records)
        self.sync()
        self.compare(**more)
        self.sync()

    def test_only_the_vrf_of_a_linked_network(self):
        self.linked(self.fake.lab, records=[("a", "A", "10.0.1.4"), ("b", "A", "10.0.2.4")])
        self.assertEqual(self.record("10.0.1.4").ip_address, self.lab_row)
        self.assertEqual(self.names(), {("10.0.1.4", self.lab_row.vrf.name): f"a.{self.ZONE}"})
        # 10.0.2.4 is db-01 in the hub, which this zone has nothing to do with.
        self.assertIsNone(self.record("10.0.2.4").ip_address)

    def test_two_networks_with_the_address(self):
        self.linked(self.fake.hub, self.fake.lab, records=[("a", "A", "10.0.1.4")],
                    auto_create=True)
        record = self.record("10.0.1.4")
        self.assertEqual((record.ip_address, record.unlinked), (None, "several"))
        self.assertEqual((self.names(), self.drifts()), ({}, []))
        self.assertEqual(IPAddress.objects.filter(ip_address="10.0.1.4").count(), 2)
        r = self.client.post(f"/api/dns-records/{record.pk}/import/")
        self.assertEqual((r.status_code, r.json()["reason"]), (400, "several"))

    def test_the_network_that_registered_it_decides(self):
        self.linked(self.fake.hub, self.fake.lab)
        zone = next(r["id"] for r in self.fake.resources if r["name"] == self.ZONE)
        self.fake.records(zone, [("lab-01", "A", "10.0.1.4")], network=self.fake.lab)
        self.sync()
        self.assertEqual(self.record("10.0.1.4").ip_address, self.lab_row)
        self.assertEqual(self.names(),
                         {("10.0.1.4", self.lab_row.vrf.name): f"lab-01.{self.ZONE}"})

    def test_the_same_address_in_two_networks_keeps_its_own_names(self):
        self.linked(self.fake.hub, self.fake.lab)
        zone = next(r["id"] for r in self.fake.resources if r["name"] == self.ZONE)
        self.fake.records(zone, [("hub-01", "A", "10.0.1.4")], network=self.fake.hub)
        self.fake.records(zone, [("lab-01", "A", "10.0.1.4")], network=self.fake.lab)
        self.sync()
        self.assertEqual(self.names(), {
            ("10.0.1.4", None): f"hub-01.{self.ZONE}",
            ("10.0.1.4", self.lab_row.vrf.name): f"lab-01.{self.ZONE}"})

    def test_a_network_danbyte_doesnt_know(self):
        stranger = f"/subscriptions/{'c' * 8}-0000-4000-8000-000000000000/resourceGroups/g" \
                   "/providers/Microsoft.Network/virtualNetworks/theirs"
        self.linked(self.fake.hub, stranger, auto_create=True,
                    records=[("a", "A", "10.0.1.4"), ("b", "A", "10.1.1.4")])
        self.assertEqual(self.record("10.0.1.4").ip_address, self.hub_row)
        # Not in the hub: it may be in the other one, so it isn't said.
        record = self.record("10.1.1.4")
        self.assertEqual((record.ip_address, record.unlinked), (None, "waiting"))

    def test_a_zone_without_links(self):
        self.linked(records=[("a", "A", "10.0.1.4")], auto_create=True)
        record = self.record("10.0.1.4")
        self.assertEqual((record.ip_address, record.unlinked), (None, "no_vrf"))
        self.assertEqual(self.names(), {})

    def test_a_network_in_review_waits(self):
        VirtualizationSource.objects.update(sync_mode="review")
        new = self.fake.network("new", ["10.9.0.0/16"], {"x": "10.9.1.0/24"})
        # The same range is in Global already, by hand.
        IPAddress.objects.create(
            tenant=self.tenant, ip_address="10.9.1.4",
            prefix=Prefix.objects.create(tenant=self.tenant, cidr="10.9.1.0/24"))
        self.linked(new, self.fake.hub, records=[("a", "A", "10.9.1.4")])
        record = self.record("10.9.1.4")
        self.assertEqual((record.ip_address, record.unlinked), (None, "waiting"))
        self.assertEqual(self.names(), {})

    def test_an_address_past_a_vpn(self):
        office = Prefix.objects.create(tenant=self.tenant, cidr="192.168.5.0/24")
        row = IPAddress.objects.create(
            tenant=self.tenant, prefix=office, ip_address="192.168.5.9")
        self.linked(self.fake.hub, records=[("printer", "A", "192.168.5.9"),
                                            ("new", "A", "192.168.5.10")], auto_create=True)
        self.assertEqual(self.record("192.168.5.9").ip_address, row)
        made = self.record("192.168.5.10").ip_address
        self.assertEqual((made.prefix, made.dns_name, made.description),
                         (office, f"new.{self.ZONE}", "Imported from Azure DNS «Azure»"))

    def test_a_public_zone_means_public_addresses(self):
        nat = IPAddress.objects.get(ip_address="20.50.1.99")
        self.fake.public_zone("example.org", [
            ("nat", "A", "20.50.1.99"), ("inside", "A", "10.0.1.4"), ("far", "A", "20.99.1.1")])
        self.sync()
        self.compare("example.org", auto_create=True)
        self.sync()
        self.assertEqual(self.record("20.50.1.99").ip_address, nat)
        self.assertEqual(self.record("10.0.1.4").unlinked, "no_vrf")
        self.assertEqual(self.names(), {("20.50.1.99", None): "nat.example.org"})
        self.assertEqual(self.record("20.99.1.1").unlinked, "")
        # Another VRF than that of the source is another address.
        VirtualizationSource.objects.filter(pk=self.source.pk).update(
            vrf=VRF.objects.create(tenant=self.tenant, name="Else"))
        self.sync()
        self.assertNotEqual(self.record("20.50.1.99").ip_address, nat)

    def test_new_addresses_go_in_the_right_vrf(self):
        self.linked(self.fake.lab, records=[("new", "A", "10.0.1.77")], auto_create=True)
        row = IPAddress.objects.get(ip_address="10.0.1.77")
        self.assertEqual((row.vrf, row.prefix), (self.lab_row.vrf, self.lab_row.prefix))
        self.assertEqual(row.status.slug, "active")
        self.sync()
        self.assertEqual(IPAddress.objects.filter(ip_address="10.0.1.77").count(), 1)

    def test_import_by_hand_goes_in_the_right_vrf(self):
        self.linked(self.fake.lab, records=[("new", "A", "10.0.1.77")])
        record = self.record("10.0.1.77")
        r = self.client.post(f"/api/dns-records/{record.pk}/import/")
        self.assertEqual(r.status_code, 200, r.content)
        row = IPAddress.objects.get(ip_address="10.0.1.77")
        self.assertEqual(row.vrf, self.lab_row.vrf)
        self.assertEqual(row.status.slug, "active")

    def test_import_without_a_prefix_names_the_vrf(self):
        self.linked(self.fake.lab, records=[("far", "A", "172.20.1.1")])
        r = self.client.post(f"/api/dns-records/{self.record('172.20.1.1').pk}/import/")
        self.assertEqual((r.status_code, r.json()["reason"]), (400, "no_prefix"))

    def test_the_address_page_only_shows_its_own(self):
        self.linked(self.fake.lab, records=[("a", "A", "10.0.1.4")])
        local = DnsZone.objects.create(tenant=self.tenant, name="local.example", managed=True)
        DnsRecord.objects.create(zone=local, name="b.local.example", record_type="A",
                                 data="10.0.1.4", ip="10.0.1.4", managed=True)
        for row, names in ((self.lab_row, {f"a.{self.ZONE}", "b.local.example"}),
                           (self.hub_row, {"b.local.example"})):
            got = self.client.get(f"/api/dns-records/?ip_address={row.pk}").json()["results"]
            self.assertEqual({r["name"] for r in got}, names)


class ComparingTests(DnsCase):
    def setUp(self):
        super().setUp()
        self.fake.zone = self.fake.private_zone(
            self.ZONE, [(self.fake.hub, True)], [("web-01", "A", "10.0.1.4")])
        self.sync()

    def write(self, ip, name) -> None:
        IPAddress.objects.filter(ip_address=ip, vrf__isnull=True).update(dns_name=name)

    def settle(self, strategy, status=200):
        r = self.client.post(f"/api/dns-drifts/{DnsDrift.objects.get().pk}/resolve/",
                             {"strategy": strategy}, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r

    def test_a_blank_name_is_filled_and_another_is_a_difference(self):
        self.compare()
        self.sync()
        self.assertEqual(self.names(), {("10.0.1.4", None): f"web-01.{self.ZONE}"})
        self.write("10.0.1.4", "mine.example")
        for _ in range(2):
            self.sync()
            self.assertEqual(self.names(), {("10.0.1.4", None): "mine.example"})
            self.assertEqual(self.drifts(), [
                (self.ZONE, "mismatch", "10.0.1.4", "mine.example", f"web-01.{self.ZONE}")])

    def test_accept_takes_one_name(self):
        self.compare()
        self.fake.records(self.fake.zone, [("api", "A", "10.0.1.4")])
        self.write("10.0.1.4", "mine.example")
        self.sync()
        self.assertEqual(DnsDrift.objects.get().server_name,
                         f"api.{self.ZONE}, web-01.{self.ZONE}")
        self.settle("accept")
        self.assertEqual(self.names(), {("10.0.1.4", None): f"api.{self.ZONE}"})
        self.sync()
        self.assertEqual(self.drifts(), [])

    def test_a_name_registered_by_itself_and_one_added_by_hand(self):
        self.compare()
        self.fake.records(self.fake.zone, [("web-01", "A", "10.0.1.4")], network=self.fake.hub)
        self.fake.records(self.fake.zone, [("www", "A", "10.0.1.4")])
        for name in ("web-01", "www"):
            self.write("10.0.1.4", f"{name}.{self.ZONE}")
            for _ in range(2):
                self.sync()
                self.assertEqual(self.names(), {("10.0.1.4", None): f"{name}.{self.ZONE}"})
                self.assertEqual(self.drifts(), [])
        self.write("10.0.1.4", "mine.example")
        self.sync()
        self.assertEqual(self.drifts(), [
            (self.ZONE, "mismatch", "10.0.1.4", "mine.example",
             f"web-01.{self.ZONE}, www.{self.ZONE}")])

    def test_there_is_no_push(self):
        self.compare()
        self.write("10.0.1.4", "mine.example")
        self.sync()
        with mock.patch("integrations.dns_sync.push_record") as push:
            self.settle("push", 400)
        push.assert_not_called()
        self.assertEqual(self.names(), {("10.0.1.4", None): "mine.example"})
        self.assertEqual(DnsDrift.objects.count(), 1)

    def test_a_name_that_isnt_in_the_zone(self):
        self.compare()
        self.write("10.0.2.4", f"db-01.{self.ZONE}")
        # In no network that the zone is linked to.
        spoke = IPAddress.objects.get(ip_address="10.1.1.4")
        lab = IPAddress.objects.get(ip_address="10.0.1.4", assigned_vm__name="lab-01")
        for row in (spoke, lab):
            row.dns_name = f"other.{self.ZONE}"
            row.save()
        self.sync()
        self.assertEqual(self.drifts(), [
            (self.ZONE, "missing_record", "10.0.2.4", f"db-01.{self.ZONE}", "")])
        got = self.client.get("/api/dns-drifts/").json()["results"]
        self.assertEqual([d["kind_display"] for d in got], ["No record in Azure"])
        self.settle("accept")
        self.assertNotIn(("10.0.2.4", None), self.names())

    def test_the_name_of_a_smaller_zone_isnt_missed(self):
        self.fake.private_zone(f"db.{self.ZONE}", [(self.fake.hub, False)],
                               [("one", "A", "10.0.2.4")])
        self.write("10.0.2.4", f"one.db.{self.ZONE}")
        self.sync()
        DnsZone.objects.update(sync=True)
        self.sync()
        self.assertEqual(self.drifts(), [])

    def test_a_wildcard_names_nothing(self):
        self.fake.records(self.fake.zone, [("*", "A", "10.0.2.4")])
        self.compare(auto_create=True)
        self.sync()
        self.assertNotIn(("10.0.2.4", None), self.names())
        record = self.record("10.0.2.4")
        self.assertEqual((record.name, record.ip_address.ip_address),
                         (f"*.{self.ZONE}", "10.0.2.4"))
        self.assertEqual(self.drifts(), [])

    def test_a_reverse_zone(self):
        self.fake.private_zone("0.10.in-addr.arpa", [(self.fake.hub, False)], [
            ("4.2", "PTR", f"db.{self.ZONE}.")])
        self.sync()
        self.compare("0.10.in-addr.arpa")
        self.sync()
        self.assertEqual(self.names(), {("10.0.2.4", None): f"db.{self.ZONE}"})

    def test_an_alias(self):
        web = IPAddress.objects.get(ip_address="20.50.1.10")
        web.dns_name = "www.example.org"
        web.save()
        zone = self.fake.public_zone("example.org", [
            ("www", "A", self.fake.pip), ("nat", "A", self.fake.pip, "20.50.1.99")])
        self.sync()
        self.compare("example.org")
        self.sync()
        # No address was given for www, so nothing is said about it.
        self.assertEqual(self.drifts(), [])
        self.assertEqual(self.names()["20.50.1.99", None], "nat.example.org")
        self.assertFalse(DnsRecord.objects.filter(name="www.example.org").exists())
        with resolves_to(PUBLIC_IP), self.fake.patch():
            r = self.client.get(
                f"/api/dns-zones/{self.zone('example.org').pk}/records/").json()
        self.assertIn("Alias for web-01-ip", [x["data"] for x in r["records"]])
        self.assertTrue(zone)

    def test_the_same_run_twice_changes_nothing(self):
        self.compare()
        self.write("10.0.2.4", f"db-01.{self.ZONE}")
        self.sync()
        before = (sorted(DnsRecord.objects.values_list("pk", "ip_address")),
                  sorted(DnsDrift.objects.values_list("pk", flat=True)), self.names())
        with mock.patch.object(IPAddress, "save") as saved:
            self.sync()
        saved.assert_not_called()
        self.assertEqual(before, (
            sorted(DnsRecord.objects.values_list("pk", "ip_address")),
            sorted(DnsDrift.objects.values_list("pk", flat=True)), self.names()))


class LabelTests(DnsCase):
    """A public address has a name from Azure, and may have one in a zone."""

    IP = "20.50.1.99"

    def setUp(self):
        super().setUp()
        self.public = self.fake.public_zone("example.org", [("shop", "A", self.IP)])
        self.sync()

    def label(self, name) -> None:
        self.fake.find("nat-ip")["properties"]["dnsSettings"] = {"fqdn": name} if name else None

    def after(self, times=2) -> tuple:
        """The name after each of some syncs, and what differs."""
        got = set()
        for _ in range(times):
            self.sync()
            got.add((IPAddress.objects.get(ip_address=self.IP).dns_name,
                     tuple(DnsDrift.objects.values_list("danbyte_name", "server_name"))))
        self.assertEqual(len(got), 1, got)
        return got.pop()

    def test_the_label_stays_and_the_zone_is_a_difference(self):
        self.label("nat.azure.example")
        self.compare("example.org")
        self.assertEqual(self.after(3), (
            "nat.azure.example", (("nat.azure.example", "shop.example.org"),)))
        # The label still follows Azure.
        self.label("nat2.azure.example")
        self.assertEqual(self.after()[0], "nat2.azure.example")

    def test_accepting_the_name_of_the_zone_is_final(self):
        self.label("nat.azure.example")
        self.compare("example.org")
        self.sync()
        r = self.client.post(f"/api/dns-drifts/{DnsDrift.objects.get().pk}/resolve/",
                             {"strategy": "accept"}, format="json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.after(), ("shop.example.org", ()))
        self.label("nat2.azure.example")
        self.assertEqual(self.after(), ("shop.example.org", ()))

    def test_without_a_label_the_zone_fills_it(self):
        self.compare("example.org")
        self.assertEqual(self.after(), ("shop.example.org", ()))
        # A label that comes later doesn't replace it.
        self.label("nat.azure.example")
        self.assertEqual(self.after(), ("shop.example.org", ()))

    def test_a_label_that_goes_makes_room(self):
        self.label("nat.azure.example")
        self.compare("example.org")
        self.sync()
        self.label("")
        self.assertEqual(self.after(), ("shop.example.org", ()))


class PagesTests(DnsCase):
    def setUp(self):
        super().setUp()
        self.fake.private_zone(self.ZONE, [(self.fake.hub, True)], [
            ("web-01", "A", "10.0.1.4"), ("www", "CNAME", "web-01.danbyte.internal"),
            ("note", "TXT", "hello")])
        self.sync()
        self.azure = self.compare()
        self.sync()
        self.one = f"/api/dns-zones/{self.azure.pk}/"

    def live(self, status=200):
        with resolves_to(PUBLIC_IP), self.fake.patch():
            r = self.client.get(f"{self.one}records/")
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def test_a_zone_says_where_it_is_from(self):
        row = self.client.get("/api/dns-zones/").json()["results"][0]
        self.assertTrue(row["resource_group"])
        self.assertNotIn("/", row["resource_group"])
        self.assertEqual((row["source_name"], row["state"], row["zone_type"], row["connection"],
                          row["networks"]), ("Azure", "read", "Private", None, []))
        self.assertNotIn("credentials", str(row))
        one = self.client.get(self.one).json()
        self.assertEqual(one["networks"], [
            {"name": "hub-vnet", "registration": True, "known": True, "vrfs": ["Global"]}])
        for path, n in (("dns-zones", 1), ("dns-records", 1), ("dns-drifts", 0)):
            got = self.client.get(f"/api/{path}/?source={self.source.pk}").json()["count"]
            self.assertEqual(got, n, path)

    def test_the_networks_need_the_right_to_see_them(self):
        self.sign_in(self.person("dns", ["dnszone"], actions=["view"]))
        self.assertEqual(self.client.get(self.one).json()["networks"], [])

    def test_all_records_are_read_live(self):
        got = self.live()
        self.assertEqual({(r["HostName"], r["rtype"], r["data"]) for r in got["records"]
                          if r["rtype"] != "SOA"}, {
            ("web-01", "A", "10.0.1.4"), ("www", "CNAME", "web-01.danbyte.internal"),
            ("note", "TXT", "hello")})
        self.assertFalse(got["more"])
        self.fake.page = 2
        self.assertTrue(self.live()["more"])

    def test_live_only_while_the_source_reads_it(self):
        def off(**values):
            VirtualizationSource.objects.filter(pk=self.source.pk).update(**values)

        self.fake.sent.clear()
        for turn, back in (
            (lambda: off(sync_dns=False), lambda: off(sync_dns=True)),
            (lambda: off(enabled=False), lambda: off(enabled=True)),
            (lambda: IntegrationSettings.objects.filter(tenant=self.tenant).update(
                virt_azure_enabled=False),
             lambda: IntegrationSettings.objects.filter(tenant=self.tenant).update(
                 virt_azure_enabled=True)),
            (lambda: self.choose([TEST]), lambda: self.choose([PROD, TEST])),
        ):
            turn()
            self.assertIn("no longer reads", self.live(502)["error"])
            back()
        self.assertEqual(self.fake.sent, [])
        self.live()

    def test_it_cant_be_written(self):
        for call, path, body in (
            ("patch", self.one, {"name": "x.example"}), ("patch", self.one, {"managed": True}),
            ("post", "/api/dns-records/", {"zone": str(self.azure.pk), "name": "x",
                                           "record_type": "A", "data": "10.0.1.9"}),
            ("delete", self.one, None),
            ("patch", f"/api/dns-records/{DnsRecord.objects.get().pk}/", {"data": "10.0.1.9"}),
            ("delete", f"/api/dns-records/{DnsRecord.objects.get().pk}/", None),
        ):
            with self.subTest(call=call, path=path, body=body):
                before = (list(DnsZone.objects.values()), list(DnsRecord.objects.values()))
                r = getattr(self.client, call)(path, body, format="json")
                if body != {"name": "x.example"}:
                    self.assertIn(r.status_code, (200, 400, 403), r.content)
                after = (list(DnsZone.objects.values()), list(DnsRecord.objects.values()))
                for old, new in zip(before, after, strict=True):
                    self.assertEqual([{k: v for k, v in r.items() if k != "updated_at"}
                                      for r in old],
                                     [{k: v for k, v in r.items() if k != "updated_at"}
                                      for r in new])

    def test_a_local_zone_of_the_same_name(self):
        r = self.client.post("/api/dns-zones/", {"name": self.ZONE}, format="json")
        self.assertEqual(r.status_code, 201, r.content)
        self.assertTrue(DnsZone.objects.get(pk=r.json()["id"]).is_local)
        r = self.client.post("/api/dns-zones/", {
            "name": "y.example", "source": str(self.source.pk)}, format="json")
        self.assertIsNone(DnsZone.objects.get(name="y.example").source_id)

    def test_one_that_is_gone_can_be_cleared_away(self):
        r = self.client.delete(self.one)
        self.assertIn("still read from Azure", str(r.json()))
        self.fake.resources = [r for r in self.fake.resources if self.ZONE not in r["id"]]
        self.sync()
        r = self.client.post("/api/dns-zones/bulk-delete/", {"ids": [str(self.azure.pk)]},
                             format="json")
        self.assertEqual(r.json()["deleted"], 1, r.content)
        self.assertFalse(DnsRecord.objects.exists())
        self.sync()
        self.assertFalse(DnsZone.objects.exists())

    def test_export_has_it(self):
        r = self.client.post("/api/io/dnszone/export/", {
            "fmt": "json", "ids": [str(self.azure.pk)]}, format="json")
        self.assertEqual(r.status_code, 200)
        text = b"".join(r.streaming_content).decode()
        self.assertEqual([row["name"] for row in json.loads(text)], [self.ZONE])
        self.assertNotIn(KEYS["secret"], text)

    def test_the_switches(self):
        self.assertTrue(self.client.get("/api/integrations/enabled/").json().get("azure_dns"))
        r = self.client.patch(self.url, {"sync_dns": False}, format="json")
        self.assertEqual((r.status_code, r.json()["sync_dns"]), (200, False))
        self.assertFalse(self.client.get("/api/integrations/enabled/").json()["azure_dns"])
        self.assertEqual(self.client.get(self.one).json()["state"], "off")

    def test_differences_need_the_switch_of_their_own_kind(self):
        IPAddress.objects.filter(ip_address="10.0.1.4", vrf__isnull=True).update(dns_name="x.y")
        self.sync()
        conn = WindowsServerConnection.objects.create(
            tenant=self.tenant, name="dc", host="dc", username="u")
        DnsDrift.objects.create(
            zone=DnsZone.objects.create(connection=conn, name="corp"), kind="mismatch",
            ip="10.0.2.4", ip_address=IPAddress.objects.get(ip_address="10.0.2.4"))
        settings = IntegrationSettings.objects.filter(tenant=self.tenant)
        for dns, azure, zones in ((True, True, {"corp", self.ZONE}), (True, False, {"corp"}),
                                  (False, True, {self.ZONE})):
            settings.update(dns_sync_enabled=dns, virt_azure_enabled=azure)
            got = self.client.get("/api/dns-drifts/").json()["results"]
            self.assertEqual({d["zone_name"] for d in got}, zones)


class ElsewhereTests(DnsCase):
    """Other places that read zones: none takes one of Azure for a local one."""

    def setUp(self):
        super().setUp()
        self.fake.private_zone(self.ZONE, [(self.fake.hub, True)], [
            ("web-01", "A", "10.0.1.4")])
        self.sync()
        self.azure = self.compare()
        self.sync()

    def test_a_change_set_cant_hold_it(self):
        from planning.change_set_types import ON_A_SERVER, KeptLocal, refuse_server

        record = DnsRecord.objects.get()
        for label, payload, obj in (
                ("integrations.dnszone", {"sync": False}, self.azure),
                ("integrations.dnsrecord", {"zone": str(self.azure.pk)}, None),
                ("integrations.dnsrecord", None, record)):
            with self.subTest(label=label, payload=payload), self.assertRaises(KeptLocal) as got:
                refuse_server(label, payload, obj)
            self.assertIn(ON_A_SERVER["azure"], str(got.exception.detail))
        refuse_server("integrations.dnszone", {"sync": False}, DnsZone.objects.create(
            tenant=self.tenant, name="local.example", managed=True))

    def test_renumbering_leaves_its_records(self):
        from api.renumber import build_plan

        prefix = IPAddress.objects.get(ip_address="10.0.1.4", vrf__isnull=True).prefix
        plan = build_plan(prefix, "10.200.1.0/24")
        self.assertFalse([c for c in plan.changes if c.kind == "dnsrecord"])
        self.assertIn("In Azure: change it there", str(plan.unchanged))

    def test_the_report_of_an_address_in_another_vrf(self):
        from api.object_report import _dns_narrow

        rows = {r.vrf_id: r for r in IPAddress.objects.filter(ip_address="10.0.1.4")}
        self.assertEqual(len(rows), 2)
        for vrf, row in rows.items():
            found = _dns_narrow(DnsRecord.objects.all(), {
                "id": row.pk, "ip_address": row.ip_address})
            self.assertEqual(found.count(), 0 if vrf else 1)


class TenantTests(DnsCase):
    """Another tenant sees, compares and accepts nothing."""

    def setUp(self):
        super().setUp()
        self.fake.private_zone(self.ZONE, [(self.fake.hub, True)], [
            ("web-01", "A", "10.0.1.4"), ("new", "A", "10.0.1.50")])
        self.sync()
        self.azure = self.compare()
        IPAddress.objects.filter(ip_address="10.0.1.4", vrf__isnull=True).update(dns_name="x.y")
        self.theirs = IPAddress.objects.create(
            tenant=self.other, ip_address="10.0.1.4", prefix=Prefix.objects.create(
                tenant=self.other, cidr="10.0.1.0/24"))
        self.sync()

    def test_nothing_of_theirs_is_touched(self):
        self.theirs.refresh_from_db()
        self.assertEqual(self.theirs.dns_name, "")
        self.assertFalse(DnsRecord.objects.filter(ip_address=self.theirs).exists())
        self.assertFalse(IPAddress.objects.filter(
            tenant=self.other, ip_address="10.0.1.50").exists())

    def test_they_see_and_do_nothing(self):
        drift, record = DnsDrift.objects.get(), self.record("10.0.1.50")
        person = User.objects.create_user("theirs", password="pw")
        grant = ObjectPermission.objects.create(
            name="all", actions=["view", "add", "change", "delete"],
            object_types=["dnszone", "dnsrecord", "dnsdrift", "ipaddress",
                          "virtualizationsource", "virtnetwork"])
        grant.users.add(person)
        grant.tenants.add(self.other)
        for user in (self.boss, person):
            self.sign_in(user, self.other)
            for path in ("dns-zones", "dns-records", "dns-drifts"):
                for query in ("", f"?source={self.source.pk}", "?ip=10.0.1.4",
                              f"?ip_address={record.pk}", f"?zone={self.azure.pk}"):
                    r = self.client.get(f"/api/{path}/{query}")
                    if r.status_code == 200:
                        self.assertEqual(r.json()["count"], 0, (path, query))
            for call, path, body in (
                ("get", f"dns-zones/{self.azure.pk}/", None),
                ("get", f"dns-zones/{self.azure.pk}/records/", None),
                ("patch", f"dns-zones/{self.azure.pk}/", {"sync": False}),
                ("delete", f"dns-zones/{self.azure.pk}/", None),
                ("post", f"dns-drifts/{drift.pk}/resolve/", {"strategy": "accept"}),
                ("post", f"dns-records/{record.pk}/import/", {}),
            ):
                with self.subTest(user=user.username, path=path):
                    r = getattr(self.client, call)(f"/api/{path}", body, format="json")
                    self.assertIn(r.status_code, (403, 404), r.content)
            r = self.client.post("/api/dns-records/", {
                "zone": str(self.azure.pk), "name": "x", "record_type": "A",
                "data": "10.0.1.9"}, format="json")
            self.assertIn(r.status_code, (400, 403), r.content)
        self.azure.refresh_from_db()
        self.assertTrue(self.azure.sync)
        self.assertEqual(DnsDrift.objects.count(), 1)

    def test_a_record_cant_go_in_a_local_zone_of_another_tenant(self):
        foreign = DnsZone.objects.create(tenant=self.other, name="f.example", managed=True)
        r = self.client.post("/api/dns-records/", {
            "zone": str(foreign.pk), "name": "x", "record_type": "A", "data": "10.0.1.9"},
            format="json")
        self.assertEqual(r.status_code, 400, r.content)

    def test_a_network_that_only_another_tenant_reads(self):
        VirtNetwork.objects.filter(name="hub-vnet").delete()
        twin = VirtualizationSource.objects.create(
            tenant=self.other, name="Twin", kind="azure", host=ac.HOST, credentials=KEYS)
        network = VirtNetwork.objects.create(
            source=twin, name="hub-vnet", ext_key=ac.key_of(self.fake.hub.lower()))
        places = azure_dns.AzurePlaces(Space(self.source), [self.azure], ["10.0.1.4"])
        self.assertNotIn(network.ext_key, places.networks)

    def test_the_database_keeps_the_tenant(self):
        for values in ({"tenant": None}, ):
            with self.assertRaises(IntegrityError), transaction.atomic():
                DnsZone.objects.create(source=self.source, name="x", ext_id="/x", **values)
        self.assertEqual(Tenant.objects.count(), 2)

    def test_accepting_takes_the_right_to_the_address(self):
        drift = DnsDrift.objects.get()
        self.sign_in(self.person("noip", ["dnszone", "dnsdrift", "dnsrecord"]))
        r = self.client.post(f"/api/dns-drifts/{drift.pk}/resolve/", {"strategy": "accept"},
                             format="json")
        self.assertIn(r.status_code, (403, 404), r.content)
        self.assertTrue(IPAddress.objects.filter(dns_name="x.y").exists())
        r = self.client.post(f"/api/dns-records/{self.record('10.0.1.50').pk}/import/")
        self.assertIn(r.status_code, (403, 404), r.content)
        self.assertFalse(IPAddress.objects.filter(ip_address="10.0.1.50").exists())
