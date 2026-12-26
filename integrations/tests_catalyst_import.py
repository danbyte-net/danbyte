"""The Catalyst Center import: matching, stacks, interfaces, resuming,
accepting, rights and the diagnostics file."""
from __future__ import annotations

import json
from datetime import timedelta
from unittest import mock

import requests
from django.contrib.auth.models import User
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import (
    VRF,
    Device,
    DeviceRole,
    DeviceType,
    Interface,
    InterfaceTemplate,
    IPAddress,
    Manufacturer,
    Prefix,
    Site,
    VirtualChassis,
)
from api.status_registry import seed_builtin_statuses
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant

from . import catalyst_client as cc
from . import catalyst_sync as sync
from .catalyst_apply import (
    Gone,
    Moved,
    NeedsChoice,
    Refused,
    accept,
    ignore,
    pick,
    restore,
    shown_version,
)
from .catalyst_diagnostics import report
from .catalyst_fields import GROUPS
from .models import (
    CatalystChange,
    CatalystConnection,
    CatalystFieldMap,
    CatalystLink,
    CatalystPage,
    CatalystRun,
    CatalystSiteMap,
    IntegrationSettings,
)
from .tests_catalyst_fake import HOST, PASSWORD, USER, FakeController, campus, member
from .tests_servicenow import PUBLIC_IP, resolves_to

C = CatalystChange


class Setup:
    """A tenant with one connection, one building mapped to one site."""

    def make(self):
        self.tenant = Tenant.objects.create(
            name="T", slug="t", org=Organization.objects.create(name="O", slug="o"))
        seed_builtin_statuses(self.tenant)
        IntegrationSettings.objects.create(tenant=self.tenant, catalyst_enabled=True)
        self.site = Site.objects.create(tenant=self.tenant, name="Aarhus")
        self.maker = Manufacturer.objects.create(
            tenant=self.tenant, name="Cisco Systems", slug="cisco")
        self.type = DeviceType.objects.create(
            tenant=self.tenant, name="Catalyst 9300-24P", model="Catalyst 9300-24P",
            part_number="C9300-24P", manufacturer=self.maker)
        InterfaceTemplate.objects.bulk_create([
            InterfaceTemplate(device_type=self.type, name=f"Gi{{position}}/0/{n}",
                              type="1000base-t") for n in (1, 2)])
        self.conn = CatalystConnection.objects.create(
            tenant=self.tenant, name="CC", address=HOST, setup_at=timezone.now(),
            credentials={"username": USER, "password": PASSWORD},
            groups=[{"key": k, "role": None} for k, _ in GROUPS])
        self.fake = self.controller()

    def controller(self, **kw):
        fake = FakeController(**kw)
        self.building = fake.building("HQ", fake.area("Denmark"), "Main 1")
        self.floor = fake.floor("1st", self.building)
        CatalystSiteMap.objects.update_or_create(
            connection=self.conn, ext_id=self.building,
            defaults={"tenant": self.tenant, "name": "HQ", "site": self.site})
        return fake

    def device(self, name, **kw):
        return Device.objects.create(tenant=self.tenant, name=name, **{"site": self.site, **kw})

    def rule(self, field, rule):
        CatalystFieldMap.objects.update_or_create(
            connection=self.conn, field=field, defaults={"tenant": self.tenant, "rule": rule})

    def run_sync(self, fake=None, asked=True):
        fake = fake or self.fake
        fake.sent.clear()
        with resolves_to(PUBLIC_IP), fake.patch(), mock.patch.object(
            cc.CatalystClient, "_sleep"
        ):
            out = sync.run_sync(str(self.conn.pk), asked)
        self.conn.refresh_from_db()
        for s in fake.sent:  # read only
            self.assertTrue(s.method == "GET" or (s.method, s.path) == ("POST", cc.TOKEN))
        return out

    def change(self, name):
        return C.objects.get(connection=self.conn, name=name)

    def kinds(self):
        return dict(C.objects.values_list("name", "kind"))

    def accept(self, name, **kw):
        return accept(self.change(name).pk, tenant=self.tenant, **kw)


class Base(Setup, TestCase):
    def setUp(self):
        self.make()


class MatchTests(Base):
    def test_new_waits_for_review_in_every_mode(self):
        self.fake.add("sw", "S1", self.floor)
        for mode in ("review", "auto", "manual"):
            C.objects.all().delete()
            CatalystConnection.objects.update(sync_mode=mode, last_full_at=None)
            self.run_sync()
            self.assertEqual((self.change("sw").kind, self.change("sw").site),
                             ("new", self.site))
            self.assertFalse(Device.objects.exists())

    def test_serial_then_address_then_name_at_the_site(self):
        Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/8")
        a = self.device("a", serial_number="s1")
        b, c = self.device("b", device_type=self.type), self.device("sw3")
        ip = IPAddress.objects.create(
            tenant=self.tenant, ip_address="10.20.0.9", assigned_device=b,
            prefix=Prefix.objects.get())
        b.primary_ip = ip
        b.save()
        self.fake.add("x1", "S1", self.floor, managementIpAddress="10.20.0.9")
        self.fake.add("x2", "S2", self.floor, managementIpAddress="10.20.0.9")
        self.fake.add("sw3.example.com", "S3", self.floor)
        self.run_sync()
        got = {n: (self.change(n).device, self.change(n).detail["matched_by"])
               for n in ("x1", "x2", "sw3.example.com")}
        self.assertEqual(got, {"x1": (a, "serial"), "x2": (b, "address"),
                               "sw3.example.com": (c, "name")})

    def at(self, name, ip="10.20.0.9", vrf=None, **kw):
        """A device with a management address and no serial number."""
        d = self.device(name, **kw)
        prefix, _new = Prefix.objects.get_or_create(
            tenant=self.tenant, cidr="10.0.0.0/8", vrf=vrf)
        d.primary_ip = IPAddress.objects.create(
            tenant=self.tenant, ip_address=ip, assigned_device=d, prefix=prefix)
        d.save()
        return d

    def router(self):
        return DeviceType.objects.create(
            tenant=self.tenant, name="ISR 4331", model="ISR 4331", part_number="ISR4331/K9",
            manufacturer=self.maker)

    def unclear(self, name, reason, device):
        """Asked, never matched, and out of reach of a bulk or automatic accept."""
        c = self.change(name)
        self.assertEqual((c.kind, c.device, c.needs_choice), ("ambiguous", None, True))
        self.assertEqual(c.detail["reason"], f"A device has this management address, but {reason}")
        self.assertEqual(c.detail["candidates"], [str(device.pk)])
        with self.assertRaises(NeedsChoice):
            accept(c.pk, tenant=self.tenant)

    def test_a_router_that_only_shares_the_address(self):
        router = self.at("ESB01-RTR01", device_type=self.router())
        for shape in ({"serialNumber": "S1"}, {"serialNumber": None}):
            C.objects.all().delete()
            self.fake.devices.clear()
            self.fake.add("sw-aar-001", "", self.floor, managementIpAddress="10.20.0.9", **shape)
            self.run_sync()
            self.unclear("sw-aar-001", "another name and another type.", router)
        CatalystConnection.objects.update(sync_mode="auto")
        self.run_sync()
        router.refresh_from_db()
        self.assertEqual((router.name, router.serial_number), ("ESB01-RTR01", ""))

    def test_a_stack_member_that_only_shares_the_address(self):
        for name, kw, reason in (
            ("ESB01-RTR01", {"device_type": self.router()}, "another name and another type."),
            ("closet-9", {"device_type": self.type}, "another name."),
        ):
            Device.objects.all().delete()
            IPAddress.objects.all().delete()
            C.objects.all().delete()
            d = self.at(name, **kw)
            fake = self.controller()
            fake.add("sw-aar-001", "A1,B2", self.floor, managementIpAddress="10.20.0.9",
                     members=[member(1, "A1", role="MASTER"), member(2, "B2")])
            self.run_sync(fake)
            self.unclear("sw-aar-001-1", reason, d)
            self.assertEqual(self.change("sw-aar-001-2").kind, "new")

    def test_overlapping_addresses_at_two_sites(self):
        north = Site.objects.create(tenant=self.tenant, name="North")
        far = self.at("sw", device_type=self.type, site=north)
        self.fake.add("other", "S1", self.floor, managementIpAddress="10.20.0.9")
        self.run_sync()
        self.unclear("other", "at another site.", far)
        # A building that is still to become a site is another site too.
        CatalystSiteMap.objects.update(site=None, create=True)
        self.run_sync()
        self.unclear("other", "at another site.", far)
        # The one here is found by name, whoever has the address elsewhere.
        CatalystSiteMap.objects.update(site=self.site, create=False)
        here = self.device("other")
        self.run_sync()
        self.assertEqual((self.change("other").device,
                          self.change("other").detail["matched_by"]), (here, "name"))

    def test_the_same_address_in_another_vrf(self):
        vrf = VRF.objects.create(tenant=self.tenant, name="Lab")
        d = self.at("lab", vrf=vrf, device_type=self.type)
        self.fake.add("sw", "S1", self.floor, managementIpAddress="10.20.0.9")
        self.run_sync()
        self.assertEqual(self.change("sw").kind, "new")  # not looked at outside the VRF
        CatalystConnection.objects.update(vrf_mode="search")
        self.run_sync()
        self.unclear("sw", "in another VRF.", d)

    def test_no_serial_but_the_name_agrees(self):
        d = self.at("sw1")
        self.fake.add("sw1.example.com", "S1", self.floor, managementIpAddress="10.20.0.9")
        self.run_sync()
        c = self.change("sw1.example.com")
        self.assertEqual((c.device, c.detail["matched_by"]), (d, "address"))

    def test_renamed_with_the_same_type_and_address(self):
        d = self.at("old-name", device_type=self.type)
        self.fake.add("new-name", None, self.floor, managementIpAddress="10.20.0.9")
        self.run_sync()
        self.assertEqual((self.change("new-name").device,
                          self.change("new-name").detail["matched_by"]), (d, "address"))
        # Unless another device already has the new name.
        self.device("new-name", site=Site.objects.create(tenant=self.tenant, name="North"))
        self.run_sync()
        self.assertEqual(self.change("new-name").kind, "ambiguous")

    def test_a_mac_address_agrees_and_an_address_alone_does_not(self):
        d = self.at("old-name")
        self.fake.add("new-name", "S1", self.floor, managementIpAddress="10.20.0.9")
        self.run_sync()
        self.unclear("new-name", "nothing else agrees.", d)
        Interface.objects.create(
            device=d, name="Vlan1", mac_address=self.fake.devices[0]["macAddress"].upper())
        self.run_sync()
        self.assertEqual(self.change("new-name").device, d)

    def test_a_local_copy_of_the_type_is_the_type(self):
        copy = DeviceType.objects.create(
            tenant=self.tenant, name="Ours", model="Ours", manufacturer=self.maker,
            copied_from=self.type)
        d = self.at("old-name", device_type=copy)
        self.fake.add("new-name", "S1", self.floor, managementIpAddress="10.20.0.9")
        self.run_sync()
        c = self.change("new-name")
        self.assertEqual(c.device, d)
        self.assertNotIn("device_type", {e["field"] for e in c.detail["entries"]})

    def test_an_unclear_one_can_be_added_as_new(self):
        CatalystSiteMap.objects.update(site=None, create=True)
        self.at("ESB01-RTR01", device_type=self.router(), site=None)
        self.fake.add("sw", "S1", self.floor, managementIpAddress="10.20.0.9")
        self.run_sync()
        self.assertEqual(self.change("sw").kind, "ambiguous")
        root = User.objects.create_superuser("root", password="x")
        c = pick(self.change("sw").pk, None, tenant=self.tenant, user=root)
        self.assertEqual((c.kind, c.needs_choice, c.detail["waits_for_name"]),
                         ("new", False, "HQ"))
        self.accept("HQ")
        self.accept("sw")
        d = Device.objects.get(name="sw")
        self.assertEqual((d.site.name, d.primary_ip), ("HQ", None))
        self.run_sync()
        self.assertEqual(self.kinds(), {})

    def test_an_address_that_moved_on_is_no_match(self):
        Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/8")
        b = self.device("ap-1", serial_number="OLD1")
        IPAddress.objects.create(tenant=self.tenant, ip_address="10.20.0.9", assigned_device=b,
                                 prefix=Prefix.objects.get())
        self.fake.add("ap-2", "S2", self.floor, managementIpAddress="10.20.0.9")
        self.run_sync()
        self.assertEqual(self.change("ap-2").kind, "new")
        self.assertIn("10.20.0.9 belongs to another device", self.change("ap-2").detail["notes"])

    def test_unclear_matches_ask(self):
        self.device("a", serial_number="S1")
        self.device("b", serial_number="S1")
        self.device("same", serial_number="OTHER")
        self.device("far", site=Site.objects.create(tenant=self.tenant, name="Odense"))
        self.fake.add("two", "S1", self.floor)
        self.fake.add("same", "S2", self.floor)
        self.fake.add("far", None, self.floor)
        self.fake.add("d1", "DUP", self.floor)
        self.fake.add("d2", "DUP", self.floor)
        self.fake.add("twin", "S5", self.floor)
        self.fake.add("twin", "S6", self.floor)
        self.run_sync()
        self.assertEqual({c.kind for c in C.objects.all()}, {"ambiguous"})
        self.assertEqual(C.objects.count(), 7)
        self.assertEqual(len(self.change("two").detail["candidates"]), 2)
        with self.assertRaises(NeedsChoice):
            self.accept("two")

    def test_another_tenants_device_never_matches(self):
        other = Tenant.objects.create(name="U", slug="u", org=self.tenant.org)
        Device.objects.create(tenant=other, name="sw", serial_number="S1")
        self.fake.add("sw", "S1", self.floor)
        self.run_sync()
        self.assertEqual(self.change("sw").kind, "new")

    def test_buildings_left_out_and_kinds_not_chosen(self):
        self.conn.groups = [{"key": "access", "role": None}]
        self.conn.save()
        elsewhere = self.fake.building("Barn", self.fake.area("Norway"))
        self.fake.add("in", "S1", self.floor)
        self.fake.add("out", "S2", elsewhere)
        self.fake.add("nowhere", "S3")
        self.fake.add("ap", "S4", self.floor, family="Unified AP")
        self.run_sync()
        self.assertEqual(self.kinds(), {"in": "new", "nowhere": "new"})
        self.assertTrue(self.change("nowhere").needs_choice)
        counts = self.conn.last_sync_counts
        self.assertEqual((counts["left_out"], counts["not_chosen"]), (1, 1))
        self.assertEqual(self.conn.last_sync_skipped, [])

    def test_a_building_that_becomes_a_site(self):
        CatalystSiteMap.objects.update(site=None, create=True)
        self.fake.add("sw", "S1", self.floor)
        self.run_sync()
        self.assertEqual(self.kinds(), {"HQ": "site", "sw": "new"})
        with self.assertRaisesMessage(Refused, "Accept the site HQ first."):
            self.accept("sw")
        self.accept("HQ")
        self.accept("sw")
        site = Site.objects.get(name="HQ")
        self.assertEqual((site.location, Device.objects.get().site), ("Main 1", site))


class AcceptTests(Base):
    def test_a_new_device_with_its_ports(self):
        role = DeviceRole.objects.create(tenant=self.tenant, name="Access", slug="access")
        self.conn.groups[0]["role"] = str(role.pk)
        self.conn.save()
        Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/8")
        self.fake.add("sw", "S1", self.floor, softwareVersion="17.09.04a", ports=[
            ("GigabitEthernet1/0/1", {"description": "Room 1", "adminStatus": "DOWN"}),
            "GigabitEthernet1/0/3", ("Vlan1", {"interfaceType": "Virtual"}), "Null0"])
        self.run_sync()
        ChangeLogEntry.objects.all().delete()
        self.assertEqual(self.accept("sw"), "sw added.")
        d = Device.objects.get()
        self.assertEqual(
            (d.serial_number, d.site, d.role, d.device_type, d.software_version,
             d.software_version_source, d.status.slug, str(d.primary_ip.ip_address)[:9]),
            ("S1", self.site, role, self.type, "17.09.04a", "catalyst", "active", "10.20.0.1"))
        # Two from the type, one of them under its short name, and two more.
        ports = {i.name: i for i in d.interfaces.all()}
        self.assertEqual(set(ports), {"Gi1/0/1", "Gi1/0/2", "GigabitEthernet1/0/3", "Vlan1"})
        one = ports["Gi1/0/1"]
        self.assertEqual((one.description, one.enabled, one.type), ("Room 1", False, "1000base-t"))
        self.assertTrue(ports["Vlan1"].virtual)
        entries = ChangeLogEntry.objects.filter(object_id=str(d.pk))
        self.assertEqual([e.cause for e in entries], ["Catalyst Center sync"])
        self.run_sync()
        self.assertEqual(self.kinds(), {})
        with self.assertRaises(Gone):
            accept(self.conn.pk, tenant=self.tenant)

    def test_a_stack_is_one_device_per_member(self):
        self.fake.add("stack", "A1, B2, C3", self.floor, model="C9300-24P, C9300-24P, C9300-24P",
                      ports=["GigabitEthernet1/0/1", "GigabitEthernet2/0/1",
                             "GigabitEthernet2/0/9", "GigabitEthernet3/0/1", "Port-channel1"],
                      members=[member(1, "A1"), member(2, "B2", role="MASTER"),
                               member(3, "C3")])
        self.run_sync()
        self.assertEqual(self.kinds(), {"stack-1": "new", "stack-2": "new", "stack-3": "new"})
        for name in ("stack-1", "stack-2", "stack-3"):
            self.accept(name)
        vc = VirtualChassis.objects.get()
        two = Device.objects.get(name="stack-2")
        self.assertEqual((vc.name, vc.master), ("stack", two))
        self.assertEqual(list(vc.members.order_by("vc_position").values_list(
            "name", "vc_position", "serial_number")),
            [("stack-1", 1, "A1"), ("stack-2", 2, "B2"), ("stack-3", 3, "C3")])
        self.assertEqual(set(two.interfaces.values_list("name", flat=True)),
                         {"Gi2/0/1", "Gi2/0/2", "GigabitEthernet2/0/9", "Port-channel1"})
        self.run_sync()
        self.assertEqual(self.kinds(), {})

    def test_existing_devices_join_their_stack(self):
        a, b = (self.device(n, serial_number=s, device_type=self.type)
                for n, s in (("left", "A1"), ("right", "B2")))
        Interface.objects.create(device=b, name="Gi1/0/1", marker_key="Gi1/0/1")
        self.fake.add("stack", "A1,B2", self.floor, ports=["GigabitEthernet2/0/1"],
                      members=[member(1, "A1", role="MASTER"), member(2, "B2")])
        self.run_sync()
        for c in C.objects.all():
            accept(c.pk, tenant=self.tenant)
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual((a.name, a.vc_position, b.name, b.vc_position),
                         ("left", 1, "right", 2))
        self.assertEqual(a.virtual_chassis, b.virtual_chassis)
        self.run_sync()
        self.assertEqual(self.kinds(), {})
        self.assertEqual(b.interfaces.count(), 1)

    def test_a_stack_name_that_is_taken(self):
        vc = VirtualChassis.objects.create(tenant=self.tenant, name="stack")
        self.device("old", virtual_chassis=vc, vc_position=1)
        self.fake.add("stack", "A1,B2", self.floor)
        self.run_sync()
        with self.assertRaisesMessage(Refused, "Another stack is named stack"):
            self.accept("stack-1")
        self.assertFalse(Device.objects.filter(name="stack-1").exists())

    def test_owner_per_field(self):
        d = self.device("mine", serial_number="S1", software_version="17.6.1",
                        software_version_source="snmp",
                        software_version_seen_at=timezone.now())
        i = Interface.objects.create(device=d, name="Gi1/0/1", description="Ours")
        Interface.objects.create(device=d, name="Gi1/0/7")
        key = self.fake.add("theirs", "S1", self.floor, softwareVersion="17.9.4a", ports=[
            ("GigabitEthernet1/0/1", {"description": "Theirs"}), "GigabitEthernet1/0/2"])
        self.run_sync()
        c = self.change("theirs")
        modes = {e["field"]: e["mode"] for e in c.detail["entries"]}
        self.assertEqual(modes, {"name": "choose", "device_type": "fill",
                                 "software_version": "set", "interfaces": "fill"})
        self.assertFalse(c.needs_choice)
        self.accept("theirs")
        d.refresh_from_db()
        i.refresh_from_db()
        self.assertEqual((d.name, d.software_version, d.device_type, i.description),
                         ("mine", "17.9.4a", self.type, "Ours"))
        self.assertEqual(d.interfaces.count(), 3)
        port = d.interfaces.get(name="GigabitEthernet1/0/2")
        self.assertEqual(
            ChangeLogEntry.objects.get(object_id=str(port.pk)).cause, "Catalyst Center sync")
        self.run_sync()
        self.assertEqual(self.kinds(), {})
        # The controller owns the ports: a person's description gives way.
        self.rule("interfaces", "catalyst")
        self.run_sync()
        self.accept("theirs")
        i.refresh_from_db()
        self.assertEqual(i.description, "Theirs")
        # Asked per time, and quiet once Danbyte's side was chosen.
        self.rule("name", "ask")
        self.run_sync()
        c = self.change("theirs")
        self.assertTrue(c.needs_choice)
        accept(c.pk, tenant=self.tenant, shown=shown_version(c), choices={"name": "danbyte"})
        self.run_sync()
        self.assertEqual(self.kinds(), {})
        next(r for r in self.fake.devices if r["id"] == key)["hostname"] = "third"
        self.run_sync()
        self.assertEqual(self.kinds(), {"third": "update"})

    def test_a_version_typed_by_a_person_stays(self):
        d = self.device("sw", serial_number="S1", software_version="16.1",
                        software_version_source="manual", device_type=self.type)
        self.fake.add("sw", "S1", self.floor)
        self.run_sync()
        self.assertEqual(self.change("sw").detail["entries"], [])
        self.accept("sw")
        d.refresh_from_db()
        self.assertEqual(d.software_version, "16.1")
        self.run_sync()
        self.assertEqual(self.kinds(), {})

    def test_the_same_version_in_two_spellings(self):
        self.device("sw", serial_number="S1", software_version="17.9.4a",
                    software_version_source="snmp", software_version_seen_at=timezone.now())
        self.fake.add("sw", "S1", self.floor, softwareVersion="17.09.04a", platformId=None,
                      type="")
        self.run_sync()
        self.assertEqual(self.change("sw").detail["entries"], [])

    def test_stale_and_double_accepts(self):
        d = self.device("sw", serial_number="S1")
        self.fake.add("sw", "S1", self.floor)
        self.run_sync()
        c = self.change("sw")
        d.software_version, d.software_version_source = "1.1", "snmp"
        d.software_version_seen_at = timezone.now()
        d.save()
        with self.assertRaises(Moved):
            accept(c.pk, tenant=self.tenant)
        accept(c.pk, tenant=self.tenant)  # shown again with the value it has now
        with self.assertRaises(Gone):
            accept(c.pk, tenant=self.tenant)

    def test_renamed_and_replaced_in_the_controller(self):
        key = self.fake.add("sw", "S1", self.floor)
        self.run_sync()
        self.accept("sw")
        row = self.fake.devices[0]
        row["hostname"] = "renamed"
        self.run_sync()
        self.assertEqual(self.kinds(), {})  # Danbyte owns the name
        self.rule("name", "catalyst")
        self.run_sync()
        self.accept("renamed")
        d = Device.objects.get()
        self.assertEqual(d.name, "renamed")
        # Another box under the same controller id.
        row["serialNumber"] = "S9"
        self.run_sync()
        self.assertEqual(self.kinds(), {"renamed": "update"})
        self.accept("renamed")
        d.refresh_from_db()
        self.assertEqual((d.serial_number, CatalystLink.objects.get().key), ("S9", "sn:s9"))
        # Removed and added again: another id, the same serial number.
        row["id"] = row["instanceUuid"] = "another-id"
        self.fake.assigned["another-id"] = self.fake.assigned[key]
        self.run_sync()
        self.assertEqual((self.kinds(), Device.objects.count()), ({}, 1))

    def test_a_device_deleted_here_is_proposed_not_added(self):
        self.fake.add("sw", "S1", self.floor)
        self.run_sync()
        self.accept("sw")
        CatalystConnection.objects.update(sync_mode="auto")
        Device.objects.all().delete()
        self.run_sync()
        self.assertEqual((self.kinds(), Device.objects.count()), ({"sw": "new"}, 0))

    def test_automatic_applies_what_later_runs_find(self):
        CatalystConnection.objects.update(sync_mode="auto")
        self.fake.add("first", "S1", self.floor)
        self.run_sync()
        self.assertEqual(Device.objects.count(), 0)
        self.fake.add("second", "S2", self.floor)
        self.run_sync()
        self.assertEqual(list(Device.objects.values_list("name", flat=True)), ["second"])
        self.assertEqual(CatalystRun.objects.first().counts["applied"], {"new": 1})

    def test_ignored_until_the_controller_says_something_else(self):
        self.fake.add("sw", "S1", self.floor)
        self.run_sync()
        self.accept("sw")
        self.fake.devices[0]["softwareVersion"] = "17.12.1"
        self.run_sync()
        ignore(self.change("sw"))
        self.run_sync()
        self.assertTrue(self.change("sw").ignored)
        restore(self.change("sw"))
        self.assertFalse(self.change("sw").ignored)
        ignore(self.change("sw"))
        self.fake.devices[0]["softwareVersion"] = "17.12.3"
        self.run_sync()
        self.assertFalse(self.change("sw").ignored)


class MissingTests(Base):
    def setUp(self):
        super().setUp()
        self.fake.add("gone", "S1", self.floor)
        self.fake.add("stays", "S2", self.floor)
        self.run_sync()
        self.accept("gone")
        self.accept("stays")
        self.record = self.fake.devices.pop(0)

    def later(self, days=8):
        CatalystLink.objects.exclude(missing_since=None).update(
            missing_since=timezone.now() - timedelta(days=days))

    def test_never_deleted_a_status_is_proposed(self):
        self.run_sync()
        self.assertEqual(self.kinds(), {})
        self.assertIsNotNone(CatalystLink.objects.get(name="gone").missing_since)
        self.later()
        self.run_sync()
        c = self.change("gone")
        self.assertEqual((c.kind, c.detail["status"]["name"]), ("missing", "Offline"))
        self.assertEqual(self.accept("gone"), "gone set to Offline and unlinked.")
        self.assertEqual(Device.objects.get(name="gone").status.slug, "offline")
        self.assertEqual(Device.objects.count(), 2)

    def test_the_status_may_be_left_alone(self):
        self.run_sync()
        self.later()
        self.run_sync()
        self.accept("gone", picks={"status": None})
        self.assertEqual(Device.objects.get(name="gone").status.slug, "active")

    def test_back_again(self):
        self.run_sync()
        self.later()
        self.run_sync()
        self.fake.devices.append(self.record)
        self.run_sync()
        self.assertEqual(self.kinds(), {})
        self.assertIsNone(CatalystLink.objects.get(name="gone").missing_since)

    def test_a_short_read_proves_nothing(self):
        self.fake.answers[cc.DEVICE_COUNT] = (200, {}, {"response": 9})
        self.run_sync()
        self.assertIsNone(CatalystLink.objects.get(name="gone").missing_since)
        self.assertEqual(self.conn.last_sync_counts["hidden"], 8)
        for answer in ((403, {}, {}), (200, {}, {"response": None})):
            self.fake.answers[cc.DEVICE_COUNT] = answer
            self.run_sync()
            self.assertIsNone(CatalystLink.objects.get(name="gone").missing_since)
        self.fake.answers = {cc.DEVICES: (200, {}, {"response": []})}
        self.run_sync()
        self.assertFalse(CatalystLink.objects.exclude(missing_since=None).exists())


class ToleranceTests(Base):
    def test_odd_records_never_stop_a_run(self):
        self.fake.add("good", "S1", self.floor)
        self.fake.add(None, "S2", self.floor)
        self.fake.add("n" * 300, "S3", self.floor)
        self.fake.add("types", {"a": 1}, self.floor, managementIpAddress=[1], role=7,
                      family=True, softwareVersion=None, platformId=3, ports=[
                          ("Gi1/0/1", {"mtu": {"x": 1}, "macAddress": 5, "adminStatus": None})])
        self.fake.devices += [{}, {"id": None}, None, 5, "x", {"id": "only-an-id"}]
        self.fake.ports += [{}, None, {"deviceId": 4}]
        self.fake.sites += [{}, {"id": "s"}, {"name": "x"}]
        out = self.run_sync()
        self.assertEqual(self.kinds(), {"good": "new", "types": "new"})
        self.assertEqual(out["skipped_by"], {"No id": 2, "No name": 2, "Name is too long": 1})
        self.assertIn("Unnamed device: No id", self.conn.last_sync_skipped)
        self.accept("types")

    def test_a_device_that_breaks_the_comparison_is_skipped(self):
        self.fake.add("good", "S1", self.floor)
        self.fake.add("bad", "S2", self.floor)
        from .catalyst_plan import Planner

        real = Planner._match

        def match(planner, u, *a):
            if u.name == "bad":
                raise KeyError("surprise")
            return real(planner, u, *a)

        with mock.patch.object(Planner, "_match", match):
            out = self.run_sync()
        self.assertEqual((self.kinds(), out["skipped_by"]),
                         ({"good": "new"}, {"Could not be compared": 1}))

    def test_an_older_release(self):
        old = self.controller(old=True)
        old.add("sw", "S1", self.floor)
        old.add("sw2", "S2", self.building)
        old.version = ""
        out = self.run_sync(old)
        self.assertEqual((self.change("sw").site, self.change("sw2").site),
                         (self.site, self.site))
        self.assertEqual(out["not_read"], {})
        self.assertFalse(old.called("networkDevices/assignedToSite"))
        # The building's answer covers its floor.
        self.assertEqual(len([s for s in old.sent if "/membership/" in s.path]), 1)

    def test_membership_answers_of_other_shapes(self):
        for shape in ("own", "under site"):
            C.objects.all().delete()
            old = self.controller(old=True)
            key = old.add("sw", "S1", self.floor)
            row = next(d for d in old.devices if d["id"] == key)
            for spot in (self.building, self.floor):
                inside = [row] if spot == self.floor else []
                old.answers[cc.OLD_MEMBERS.replace("{id}", spot)] = (200, {}, {
                    "own": {"site": {"response": []}, "device": [
                        {"siteId": spot, "response": inside}, None]},
                    "under site": {"site": {"response": inside}, "device": None},
                }[shape])
            self.run_sync(old)
            self.assertEqual(self.change("sw").site, self.site, shape)

    def test_the_sites_call_without_the_assignment_call(self):
        self.fake.add("sw", "S1", self.floor)
        self.fake.answers[cc.ASSIGNED] = (404, {}, "")
        self.run_sync()
        self.assertEqual(self.change("sw").site, self.site)

    def test_what_may_not_be_read_is_left_out(self):
        self.fake.add("stack", "A1,B2", self.floor, ports=["Gi1/0/1"],
                      members=[member(1, "A1"), member(2, "B2")])
        no = (403, {}, {"response": {"message": "no"}})
        self.fake.answers = {cc.INTERFACES: no, cc.ASSIGNED: no, cc.RELEASE: no,
                             cc.STACK.replace("{id}", self.fake.devices[0]["id"]): no}
        out = self.run_sync()
        self.assertEqual(out["not_read"], {"interfaces": "forbidden", "assigned": "forbidden",
                                           "stacks": "forbidden"})
        self.assertEqual(self.kinds(), {"stack-1": "new", "stack-2": "new"})
        self.assertTrue(self.change("stack-1").needs_choice)

    def test_no_devices_allowed_fails_with_the_reason(self):
        self.fake.answers[cc.DEVICES] = (403, {}, {"response": {"message": "Role is closed"}})
        self.run_sync()
        self.assertEqual(self.conn.last_sync_status, "failed")
        self.assertIn("Role is closed", self.conn.last_sync_error)


class ResumeTests(Base):
    def big(self, **kw):
        fake = self.controller(**kw)
        for n in range(1100):
            fake.add(f"sw{n}", f"S{n}", self.floor, ports=["GigabitEthernet1/0/1"])
        return fake

    def test_a_limited_run_goes_on_where_it_was(self):
        # token, release, 1 sites, 3 assigned, count, devices …
        fake = self.big(limits=[9], retry_after="900")
        self.assertTrue(self.run_sync(fake)["paused"])
        self.assertEqual(CatalystRun.objects.get().state, "paused")
        self.assertTrue(CatalystPage.objects.exists())
        self.assertFalse(C.objects.exists())
        wait = (self.conn.retry_at - timezone.now()).total_seconds()
        self.assertTrue(800 < wait <= 900)
        self.assertFalse(sync.due(self.conn, timezone.now()))
        self.assertEqual(self.run_sync(fake, asked=False), {"skipped": "waiting"})
        self.assertTrue(sync.due(self.conn, timezone.now() + timedelta(seconds=901)))
        fake.limits = set()
        out = self.run_sync(fake)
        self.assertEqual([s.params["offset"] for s in fake.called("network-device")],
                         ["501", "1001"])
        self.assertFalse(fake.called("sites"))
        self.assertEqual((out["new"], out["complete"], C.objects.count()), (1100, True, 1100))
        self.assertFalse(CatalystPage.objects.exists())
        self.assertEqual(self.conn.progress, {})
        self.assertIsNone(self.conn.retry_at)
        self.assertTrue(self.conn.diagnostics["run"]["resumed"])

    def test_stopped_at_any_call_the_result_is_the_same(self):
        want = None
        with mock.patch.object(cc, "PAGE_SIZE", 2):
            for cut in range(3, 18):
                C.objects.all().delete()
                CatalystConnection.objects.update(last_full_at=None, progress={}, retry_at=None)
                fake = self.controller(limits=[cut], retry_after="900")
                for n in range(5):
                    fake.add(f"d{n}", f"S{n}", self.floor, ports=["Gi1/0/1", "Gi1/0/2"])
                fake.add("stack", "A1,B2", self.floor, members=[
                    member(1, "A1"), member(2, "B2")])
                with resolves_to(PUBLIC_IP), fake.patch(), mock.patch.object(
                    cc.CatalystClient, "_sleep"):
                    first = sync.run_sync(str(self.conn.pk), True)
                    self.assertIn("error", first, cut)
                    sync.run_sync(str(self.conn.pk), True)
                got = {c.name: (c.kind, c.fingerprint, c.detail) for c in C.objects.all()}
                self.assertEqual(len(got), 7, cut)
                want = want or got
                self.assertEqual(got, want, cut)

    def test_a_dead_worker(self):
        fake = self.big()
        real = cc.CatalystClient.page
        calls = []

        def page(client, template, *a, **kw):
            calls.append(template)
            if len(calls) == 5:
                raise SystemExit
            return real(client, template, *a, **kw)

        with mock.patch.object(cc.CatalystClient, "page", page), self.assertRaises(SystemExit):
            self.run_sync(fake)
        self.assertEqual(CatalystRun.objects.get().state, "failed")
        self.assertEqual(self.run_sync(fake)["new"], 1100)

    def test_a_changed_setup_starts_over(self):
        fake = self.big(limits=[9], retry_after="900")
        self.run_sync(fake)
        CatalystConnection.objects.update(setup_at=timezone.now())
        fake.limits = set()
        self.run_sync(fake)
        self.assertEqual(len(fake.called("network-device")), 3)

    def test_a_refused_login_is_not_tried_again_soon(self):
        CatalystConnection.objects.update(credentials={"username": USER, "password": "wrong-1"})
        self.conn.refresh_from_db()
        self.run_sync()
        self.assertEqual(self.fake.tokens, 0)
        self.assertEqual((len(self.fake.sent), self.conn.retry_at), (1, None))
        self.assertFalse(sync.due(self.conn, timezone.now() + timedelta(minutes=30)))

    def test_stopping(self):
        self.fake.add("sw", "S1", self.floor)
        for change, why in (
            (lambda: CatalystConnection.objects.update(enabled=False), "gone-or-disabled"),
            (lambda: IntegrationSettings.objects.update(catalyst_enabled=False), "toggle-off"),
            (lambda: Tenant.objects.update(is_active=False), "tenant-inactive"),
        ):
            with self.subTest(why=why):
                CatalystConnection.objects.update(enabled=True)
                IntegrationSettings.objects.update(catalyst_enabled=True)
                real = cc.CatalystClient.page

                def page(client, *a, _change=change, _real=real, **kw):
                    _change()
                    return _real(client, *a, **kw)

                with mock.patch.object(cc.CatalystClient, "page", page):
                    self.assertEqual(self.run_sync(), {"skipped": why})
                self.assertFalse(C.objects.exists())

    def test_the_beat(self):
        queue = mock.Mock()
        self.assertEqual(sync.enqueue_due(queue=queue), 1)
        self.assertEqual(sync.enqueue_due(queue=queue), 0)  # queued already
        self.fake.add("sw", "S1", self.floor)
        self.run_sync()
        self.assertEqual(sync.enqueue_due(queue=queue), 0)
        later = timezone.now() + timedelta(minutes=361)
        CatalystConnection.objects.update(sync_mode="manual")
        self.assertEqual(sync.enqueue_due(later, queue), 0)
        CatalystConnection.objects.update(sync_mode="review")
        self.assertEqual(sync.enqueue_due(later, queue), 1)


class CampusTests(Base):
    """The size a real campus has."""

    def test_the_whole_campus(self):
        fake = campus(token_calls=20, limits=[12, 30])
        CatalystSiteMap.objects.all().delete()
        for s in fake.sites:
            if s["type"] == "building":
                CatalystSiteMap.objects.create(
                    tenant=self.tenant, connection=self.conn, ext_id=s["id"], name=s["name"],
                    create=True)
        out = self.run_sync(fake)
        self.assertEqual((out["complete"], out["stacks"]), (True, 41))
        self.assertEqual(C.objects.filter(kind="site").count(), 10)
        self.assertEqual(
            C.objects.filter(kind="new", detail__info__kind="Access points").count(), 900)
        self.assertGreaterEqual(C.objects.filter(kind="new").exclude(
            detail__info__kind="Access points").count(), 300)
        self.assertGreater(fake.tokens, 2)
        self.assertLess(len(fake.sent), 120)
        for c in C.objects.filter(kind="site"):
            accept(c.pk, tenant=self.tenant)
        for c in C.objects.filter(kind="new", needs_choice=False).order_by("name")[:60]:
            accept(c.pk, tenant=self.tenant)
        left = C.objects.count()
        out = self.run_sync(fake)
        self.assertEqual((out["same"], C.objects.count()), (60, left))
        body = json.dumps(report(self.conn))
        for d in fake.devices:
            if isinstance(d, dict) and d.get("hostname"):
                self.assertNotIn(f'"{d["hostname"]}"', body)


class DiagnosticsTests(Base):
    def test_nothing_sensitive_is_in_the_file(self):
        fake = self.controller()
        fake.add("core-secret-01", "FCWSECRET1", self.floor, description="FCWSECRET1 at HQ",
                 snmpLocation="Basement", snmpContact="jane@example.com", ports=[
                     ("GigabitEthernet1/0/1", {"description": "to Basement"})])
        fake.add("SecretSite", "FCWSECRET3, FCWSECRET4", self.floor, role="core-secret-01",
                 family="FCWSECRET1", softwareVersion="10.1.2.3")
        fake.devices[0].update({
            "coreSecretKey": "v", "core-secret-01": {"10.20.0.1": "x"}, "FCWSECRET1": 1,
            "newField": "jane@example.com"})
        fake.answers[cc.STACK.replace("{id}", fake.devices[1]["id"])] = (
            500, {}, {"response": {"message": "core-secret-01 at 10.20.0.1 broke"}})
        fake.answers[cc.INTERFACE_COUNT] = (200, {}, {"10.20.0.1": "FCWSECRET1"})
        self.device("known-name", serial_number="FCWSECRET1")
        self.run_sync(fake)
        self.conn.name = "Prod Jane"
        self.conn.save()
        with resolves_to(PUBLIC_IP), fake.patch():
            sync.remember(self.conn, "test", sync.CallLog(
                cc.test_connection(self.conn)["log"]), state="ok")
        self.conn.refresh_from_db()
        body = json.dumps(report(self.conn))
        for secret in ("core-secret", "SecretSite", "FCWSECRET", "10.20.", "10.1.2", "jane",
                       "Jane", "Basement", "known-name", "Aarhus", "Denmark", "HQ", HOST,
                       "example.com", USER, PASSWORD, "token-", "00:1b:0c", "00:2a:10",
                       "5f7f7b4e", "Main 1", "coreSecret-", fake.devices[0]["id"]):
            self.assertNotIn(secret, body)
        got = json.loads(body)
        self.assertEqual(got["controller_version"], "2.3.7.9-70301")
        self.assertEqual(got["runs"][0]["started_at"][:4], str(timezone.now().year))
        self.assertEqual(got["run"]["log"]["values"]["sites: type"],
                         {"global": 1, "area": 1, "building": 1, "floor": 1})
        self.assertIn("newField", got["run"]["surprises"]["network-device"]["undocumented"])
        fields = got["run"]["log"]["fields"]["network-device"]
        self.assertEqual(fields["response[].serialNumber"],
                         {"string": 1, "string, comma list": 1})
        call = got["run"]["log"]["calls"][f"GET {cc.DEVICES}"]
        self.assertEqual((call["statuses"], call["rows"]), ({"200": 1}, 2))
        self.assertEqual(got["run"]["log"]["calls"][f"GET {cc.STACK}"]["statuses"], {"500": 1})

    def test_reasons_and_failures(self):
        self.fake.add(None, "FCWX1", self.floor)
        self.run_sync()
        got = report(self.conn)
        self.assertEqual(got["runs"][0]["counts"]["skipped_by"], {"No name": 1})
        self.fake.answers[cc.SITES] = requests.exceptions.ConnectionError("x")
        self.run_sync()
        got = report(self.conn)
        self.assertEqual((got["run"]["state"], got["run"]["code"]), ("failed", "unreachable"))


class ApiTests(Setup, APITestCase):
    def setUp(self):
        self.make()
        self.root = User.objects.create_superuser("root", password="x")
        self.sign_in(self.root)
        self.url = f"/api/catalyst-connections/{self.conn.pk}/"

    def sign_in(self, user):
        self.client.force_authenticate(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.pk)
        s.save()

    def member(self, name, grants, sites=()):
        """A user of the tenant with ``{type: [actions]}``, at ``sites`` only."""
        user = User.objects.create_user(name, password="x")
        UserProfile.objects.create(user=user).tenants.add(self.tenant)
        for slug, actions in grants.items():
            perm = ObjectPermission.objects.create(
                name=f"{name} {slug}", object_types=[slug], actions=actions)
            perm.tenants.add(self.tenant)
            perm.sites.set(sites)
            perm.users.add(user)
        return user

    def call(self, method, path, body=None, fake=None):
        with resolves_to(PUBLIC_IP), (fake or self.fake).patch():
            return getattr(self.client, method)(f"{self.url}{path}", body, format="json")

    def payload(self, **kw):
        return {"groups": [{"key": k, "role": None} for k, _ in GROUPS],
                "places": [{"id": self.building, "name": "HQ", "site": str(self.site.pk)}], **kw}

    def test_places(self):
        self.fake.add("a", "S1", self.floor)
        self.fake.add("b", "S2", self.building)
        hq = Site.objects.create(tenant=self.tenant, name="hq")
        for fake in (self.fake, self.controller(old=True)):
            if fake.old:
                fake.add("a", "S1", self.floor)
                fake.add("b", "S2", self.building)
            got = self.call("get", "places/", fake=fake).json()
            self.assertEqual([(p["path"], p["type"], p["devices"]) for p in got["places"]],
                             [("Denmark", "area", 2), ("Denmark / HQ", "building", 2)])
            self.assertEqual(got["places"][1]["match"], {"id": str(hq.pk), "name": "hq"})
            self.assertTrue(got["counted"])

    def test_preview_writes_nothing(self):
        self.device("have", serial_number="S1", software_version="")
        self.fake.add("have", "S1", self.floor)
        self.fake.add("new", "S2", self.floor)
        self.fake.add("loose", "S3")
        self.fake.add(None, "S4", self.floor)
        self.fake.add("stack", "A1,B2", self.floor)
        got = self.call("post", "preview/", self.payload()).json()
        self.assertEqual({k: v for k, v in got["counts"].items() if v},
                         {"read": 6, "new": 4, "link": 1, "skipped": 1})
        self.assertEqual((got["no_site"], got["skipped_by"], got["unmatched_models"]),
                         (1, {"No name": 1}, []))
        self.assertEqual({r["name"]: r["kind"] for r in got["rows"]}["have"], "link")
        self.assertFalse(C.objects.exists() or CatalystPage.objects.exists())
        self.assertEqual(self.call("post", "preview/", {"groups": []}).status_code, 400)

    def test_setup_is_stored_and_queues_a_run(self):
        with mock.patch.object(sync, "enqueue", return_value=True) as enqueue:
            r = self.call("put", "setup/", self.payload(
                rules={"name": "catalyst", "serial_number": "catalyst"}, read_interfaces=False,
                schedule={"sync_mode": "auto", "poll_interval_minutes": 120}))
        self.assertEqual(r.status_code, 200, r.data)
        enqueue.assert_called_once()
        self.conn.refresh_from_db()
        self.assertEqual((self.conn.sync_mode, self.conn.poll_interval_minutes,
                          self.conn.read_interfaces), ("auto", 120, False))
        # Only what differs from the default is a row.
        self.assertEqual(list(CatalystFieldMap.objects.values_list("field", "rule")),
                         [("name", "catalyst")])
        got = self.client.get(f"{self.url}setup/").json()
        self.assertEqual({f["field"]: f["rule"] for f in got["fields"]}["software_version"],
                         "catalyst")
        other = Tenant.objects.create(name="U", slug="u", org=self.tenant.org)
        theirs = Site.objects.create(tenant=other, name="X")
        for bad in ({"places": [{"id": "b", "name": "B", "site": str(theirs.pk)}]},
                    {"rules": {"nope": "danbyte"}}, {"places": [{"id": "b", "name": "B"}]},
                    {"schedule": {"credentials": {}}}, {"groups": [{"key": "nope"}]}):
            with self.subTest(bad=bad):
                self.assertEqual(
                    self.call("put", "setup/", self.payload(**bad)).status_code, 400)

    def test_review_and_bulk(self):
        for n in range(4):
            self.fake.add(f"d{n}", f"S{n}", self.floor if n else "", ports=["Gi1/0/1"])
        self.run_sync()
        rows = self.client.get(
            f"/api/catalyst-changes/?connection={self.conn.pk}").json()["results"]
        self.assertEqual((len(rows), rows[1]["interface_count"], rows[1]["interfaces"]),
                         (4, 1, None))
        self.assertNotIn("ports", json.dumps(rows))
        one = self.client.get(f"/api/catalyst-changes/{rows[1]['id']}/").json()
        self.assertEqual(one["interfaces"]["add"], [{"name": "Gi1/0/1", "description": ""}])
        self.device("d1")
        got = self.client.post("/api/catalyst-changes/accept-selected/", {
            "ids": [r["id"] for r in rows]}, format="json").json()
        self.assertEqual((got["accepted"], got["needs_choice"], got["left"]), (2, 1, []))
        self.assertEqual(got["failed"][0]["detail"], "A device with this name already exists.")
        self.assertEqual(self.client.get("/api/catalyst-changes/counts/").json()["open"], 2)
        r = self.client.post(f"/api/catalyst-changes/{rows[0]['id']}/accept/", {
            "version": rows[0]["version"], "site_id": str(self.site.pk)}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        links = self.client.get(f"/api/catalyst-links/?connection={self.conn.pk}").json()
        self.assertEqual(links["count"], 3)

    def test_pick_a_device(self):
        d = self.device("other")
        self.fake.add("sw", "S1", self.floor)
        self.run_sync()
        c = self.change("sw")
        got = self.client.post(f"/api/catalyst-changes/{c.pk}/pick/",
                               {"device_id": str(d.pk)}, format="json").json()
        self.assertEqual((got["kind"], got["matched_by"]), ("link", "Chosen"))
        r = self.client.post(f"/api/catalyst-changes/{c.pk}/accept/",
                             {"version": got["version"]}, format="json")
        self.assertEqual(r.status_code, 200, r.data)
        self.assertEqual(CatalystLink.objects.get().device, d)

    def test_an_unclear_match_is_never_accepted_in_bulk(self):
        d = self.device("ESB01-RTR01")
        d.primary_ip = IPAddress.objects.create(
            tenant=self.tenant, ip_address="10.20.0.9", assigned_device=d,
            prefix=Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/8"))
        d.save()
        self.fake.add("sw", "S1", self.floor, managementIpAddress="10.20.0.9")
        self.run_sync()
        c = self.change("sw")
        got = self.client.post("/api/catalyst-changes/accept-selected/",
                               {"ids": [str(c.pk)]}, format="json").json()
        self.assertEqual((got["accepted"], got["needs_choice"]), (0, 1))
        self.assertFalse(CatalystLink.objects.exists())
        got = self.client.post(f"/api/catalyst-changes/{c.pk}/pick/",
                               {"device_id": None}, format="json").json()
        self.assertEqual((got["kind"], got["site"]["name"]), ("new", "Aarhus"))

    def test_a_site_limited_user(self):
        north = Site.objects.create(tenant=self.tenant, name="North")
        self.device("known", site=north, serial_number="S2")
        self.fake.add("here", "S1", self.floor)
        self.fake.add("known", "S2", self.floor)
        self.run_sync()
        both = ["view", "change", "add"]
        self.sign_in(self.member(
            "north", {"catalystchange": both, "device": both}, sites=[north]))
        rows = self.client.get("/api/catalyst-changes/").json()["results"]
        self.assertEqual([r["name"] for r in rows], ["known"])
        c = self.change("here")
        for path in (f"{c.pk}/accept/", f"{c.pk}/pick/"):
            r = self.client.post(f"/api/catalyst-changes/{path}", {"version": "x"}, format="json")
            self.assertEqual(r.status_code, 404)
        r = self.client.post("/api/catalyst-changes/accept-selected/",
                             {"ids": [str(c.pk)]}, format="json")
        self.assertEqual(r.json()["accepted"], 0)

    def test_accept_needs_the_rights_on_the_objects(self):
        self.fake.add("sw", "S1", self.floor)
        self.run_sync()
        c = self.change("sw")
        user = self.member("reviewer", {"catalystchange": ["view", "change"]})
        with self.assertRaisesMessage(Refused, "You may not add devices."):
            accept(c.pk, tenant=self.tenant, user=user)

    def test_another_tenants_rows(self):
        self.fake.add("sw", "S1", self.floor)
        self.run_sync()
        c = self.change("sw")
        other = Tenant.objects.create(name="U", slug="u", org=self.tenant.org)
        IntegrationSettings.objects.create(tenant=other, catalyst_enabled=True)
        s = self.client.session
        s["current_tenant_id"] = str(other.pk)
        s.save()
        self.assertEqual(self.client.get("/api/catalyst-changes/").json()["count"], 0)
        self.assertEqual(self.client.get(f"/api/catalyst-changes/{c.pk}/").status_code, 404)
        r = self.client.post("/api/catalyst-changes/accept-selected/",
                             {"ids": [str(c.pk)]}, format="json")
        self.assertEqual(r.json()["accepted"], 0)

    def test_the_diagnostics_download(self):
        self.fake.add("sw", "S1", self.floor)
        self.run_sync()
        r = self.client.get(f"{self.url}diagnostics/")
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r["Content-Disposition"])
        self.assertEqual(json.loads(r.content)["in_danbyte"]["in_review"], {"new": 1})
