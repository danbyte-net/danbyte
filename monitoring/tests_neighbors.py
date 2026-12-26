"""Neighbours read over LLDP and CDP (#581): what the collector returns, which
device each one is, the rows kept of them, and adding one as a device."""
from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import SimpleTestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import (
    Cable,
    Device,
    DeviceType,
    Interface,
    InterfaceTemplate,
    IPAddress,
    MACAddress,
    Manufacturer,
    Prefix,
    Site,
    VirtualChassis,
)
from auth_api.api import assemble_site_role
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant
from danbyte_checks import snmp_facts as sf

from .models import DeviceSnmp, MacSighting, NetworkNeighbor
from .neighbors import Facts, Matcher, record_neighbors, same_port
from .snmp_poll import persist_snmp_result
from .tests_mac_collector import FakeAgent, walk

URL = "/api/monitoring/neighbors/"
MAC = "70:1f:53:aa:00:01"

REM = "1.0.8802.1.1.2.1.4.1.1"
MAN = "1.0.8802.1.1.2.1.4.2.1.3"
CDP = "1.3.6.1.4.1.9.9.23.1.2.1.1"

#: A switch with an IOS neighbour seen over both protocols (ports 1), a phone
#: named by its address (2), a box without a system name (3) and one that only
#: speaks CDP (4).
SWITCH = walk(f"""
.1.3.6.1.2.1.1.5.0 = STRING: "sw1"
.1.3.6.1.2.1.31.1.1.1.1.101 = STRING: "Gi1/0/1"
.1.3.6.1.2.1.31.1.1.1.1.102 = STRING: "Gi1/0/2"
.1.3.6.1.2.1.31.1.1.1.1.103 = STRING: "Gi1/0/3"
.1.3.6.1.2.1.31.1.1.1.1.104 = STRING: "Gi1/0/4"
.1.0.8802.1.1.2.1.3.1.0 = INTEGER: 4
.1.0.8802.1.1.2.1.3.2.0 = Hex-STRING: 00 11 22 AA BB 00
.1.0.8802.1.1.2.1.3.7.1.2.1 = INTEGER: 5
.1.0.8802.1.1.2.1.3.7.1.2.2 = INTEGER: 5
.1.0.8802.1.1.2.1.3.7.1.2.3 = INTEGER: 5
.1.0.8802.1.1.2.1.3.7.1.3.1 = STRING: "Gi1/0/1"
.1.0.8802.1.1.2.1.3.7.1.3.2 = STRING: "Gi1/0/2"
.1.0.8802.1.1.2.1.3.7.1.3.3 = STRING: "Gi1/0/3"
.1.0.8802.1.1.2.1.3.7.1.4.1 = STRING: "GigabitEthernet1/0/1"
.{REM}.4.0.1.1 = INTEGER: 4
.{REM}.4.0.2.1 = INTEGER: 5
.{REM}.4.0.3.1 = INTEGER: 4
.{REM}.5.0.1.1 = Hex-STRING: 70 1F 53 AA 00 01
.{REM}.5.0.2.1 = Hex-STRING: 01 0A 0A 03 2C
.{REM}.5.0.3.1 = Hex-STRING: 00 80 77 12 34 56
.{REM}.6.0.1.1 = INTEGER: 5
.{REM}.6.0.2.1 = INTEGER: 7
.{REM}.6.0.3.1 = INTEGER: 3
.{REM}.7.0.1.1 = STRING: "Gi0/24"
.{REM}.7.0.2.1 = STRING: "001B44113AB7:P1"
.{REM}.7.0.3.1 = Hex-STRING: 00 80 77 12 34 57
.{REM}.8.0.1.1 = STRING: "Uplink to sw1"
.{REM}.9.0.1.1 = STRING: "core.example.com"
.{REM}.9.0.2.1 = STRING: "SEP001B44113AB7"
.{REM}.10.0.1.1 = STRING: "Cisco IOS Software, C9300 Software"
.{REM}.12.0.1.1 = Hex-STRING: 28 00
.{REM}.12.0.2.1 = Hex-STRING: 24 00
.{MAN}.0.1.1.1.4.10.0.0.9 = INTEGER: 2
.{MAN}.0.3.1.1.4.127.0.0.1 = INTEGER: 2
.{CDP}.3.101.1 = INTEGER: 1
.{CDP}.4.101.1 = Hex-STRING: 0A 00 00 09
.{CDP}.6.101.1 = STRING: "core.example.com"
.{CDP}.7.101.1 = STRING: "GigabitEthernet0/24"
.{CDP}.8.101.1 = STRING: "cisco C9300-24T"
.{CDP}.9.101.1 = Hex-STRING: 00 00 00 29
.{CDP}.3.104.1 = INTEGER: 1
.{CDP}.4.104.1 = Hex-STRING: 0A 00 00 0A
.{CDP}.6.104.1 = STRING: "n9k(FDO1234)"
.{CDP}.7.104.1 = STRING: "Ethernet1/1"
.{CDP}.8.104.1 = STRING: "N9K-C93180YC-FX"
.{CDP}.9.104.1 = Hex-STRING: 00 00 02 28
""")


class CollectorTests(SimpleTestCase):
    def fetch(self, agent):
        with patch.object(sf, "_load_pysnmp", return_value=agent):
            return sf.fetch_snmp("10.0.0.1", "v2c", {}, {"community": "public"}, 2000)

    def test_lldp_and_cdp(self):
        result = self.fetch(FakeAgent(SWITCH))
        self.assertEqual(result["neighbors_meta"], {"complete": True})
        self.assertEqual(result["data"]["chassis_mac"], "00:11:22:aa:bb:00")
        rows = {n["local_if_index"]: n for n in result["neighbors"]}
        self.assertEqual(len(result["neighbors"]), 4)
        core = rows["101"]
        self.assertEqual(core["protocols"], ["lldp", "cdp"])
        self.assertEqual(core["remote_device"], "core.example.com")
        self.assertEqual(core["remote_mac"], MAC)
        self.assertEqual(core["mgmt_addresses"], ["10.0.0.9"])
        self.assertEqual((core["remote_port"], core["remote_port_id"]), ("Uplink to sw1", "Gi0/24"))
        self.assertEqual(core["platform"], "cisco C9300-24T")
        self.assertEqual(core["remote_caps"], ["bridge", "router"])
        self.assertIn("C9300", core["remote_descr"])
        phone = rows["102"]
        self.assertEqual(phone["mgmt_addresses"], ["10.10.3.44"])
        self.assertEqual(phone["remote_mac"], "00:1b:44:11:3a:b7")
        nameless = rows["103"]
        self.assertEqual(nameless["remote_device"], "")
        self.assertEqual(nameless["remote_mac"], "00:80:77:12:34:56")
        self.assertEqual(nameless["remote_port"], "00:80:77:12:34:57")
        self.assertEqual(nameless["mgmt_addresses"], [])  # loopback says nothing
        n9k = rows["104"]
        self.assertEqual((n9k["remote_device"], n9k["serial"]), ("n9k", "FDO1234"))
        self.assertEqual(n9k["protocols"], ["cdp"])

    def test_a_cut_short_read_is_not_complete(self):
        for prefix in (REM, CDP):
            agent = FakeAgent(SWITCH)
            agent.fail_on(prefix)
            self.assertEqual(self.fetch(agent)["neighbors_meta"], {"complete": False})

    def test_an_agent_without_either_is_complete_and_empty(self):
        result = self.fetch(FakeAgent(walk('.1.3.6.1.2.1.1.5.0 = STRING: "r1"')))
        self.assertEqual((result["neighbors"], result["neighbors_meta"]), ([], {"complete": True}))

    def test_an_address_without_its_length(self):
        rows = {"0.1.1.1.10.0.0.9": {}, "0.1.1.2.16." + ".".join(["32", "1"] + ["0"] * 13 + ["7"]): {},
                "0.1.1.6.6.1.2.3.4.5.6": {}, "junk": {}}
        self.assertEqual(sf.parse_lldp_addresses(rows), {"0.1.1": ["10.0.0.9", "2001::7"]})


class PortNameTests(SimpleTestCase):
    def test_short_and_long(self):
        for a, b in (("Gi1/0/1", "GigabitEthernet1/0/1"), ("Te1/1", "TenGigabitEthernet1/1"),
                     ("Eth1/1", "ethernet1/1"), ("Port 1", "Port #1")):
            self.assertTrue(same_port(a, b), a)
        for a, b in (("Gi1/0/1", "GigabitEthernet1/0/11"), ("Gi1/0/1", "Te1/0/1"), ("", ""),
                     ("ge-0/0/1", "xe-0/0/1"), ("1", "11")):
            self.assertFalse(same_port(a, b), a)


class Base(APITestCase):
    def setUp(self):
        cache.clear()
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.other = Tenant.objects.create(org=org, name="X", slug="x")
        self.a = Site.objects.create(tenant=self.tenant, name="A")
        self.b = Site.objects.create(tenant=self.tenant, name="B")
        self.sw = Device.objects.create(tenant=self.tenant, name="sw1", site=self.a)
        self.port = Interface.objects.create(device=self.sw, name="Gi1/0/1", type="1000base-t")
        self.admin = User.objects.create_superuser("admin", "a@b.c", "x")
        self.login(self.admin)

    def login(self, user):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def limited(self, *sites, role="viewer", **grants):
        user = User.objects.create_user(f"u{User.objects.count()}", password="x")
        UserProfile.objects.create(user=user).tenants.add(self.tenant)
        assemble_site_role(self.tenant, role, list(sites), user_ids=[user.id], silo=True)
        for slug, actions in grants.items():
            p = ObjectPermission.objects.create(name=slug, object_types=[slug], actions=actions)
            p.users.add(user)
            p.tenants.add(self.tenant)
        return user

    def device(self, name, site=None, tenant=None, **kw):
        return Device.objects.create(
            tenant=tenant or self.tenant, name=name, site=site or self.a, **kw)

    def poll(self, *rows, device=None, complete=True, meta=True, now=None):
        result = {
            "reachable": True, "data": {}, "interfaces": [
                {"if_index": str(i), "name": f"Gi1/0/{i}"} for i in range(1, 9)],
            "neighbors": list(rows),
        }
        if meta:
            result["neighbors_meta"] = {"complete": complete}
        device = device or self.sw
        state, _ = DeviceSnmp.objects.get_or_create(tenant=self.tenant, device=device)
        state.neighbors = list(rows)
        state.save()
        record_neighbors(state, result, now=now)
        return list(NetworkNeighbor.objects.order_by("port_key"))

    @staticmethod
    def row(port=1, name="core.example.com", mac=MAC, addresses=(), **kw):
        return {"local_port": f"Gi1/0/{port}", "local_if_index": str(port), "remote_device": name,
                "remote_port": kw.pop("remote_port", "Gi0/24"), "remote_mac": mac,
                "mgmt_addresses": list(addresses), **kw}


class MatcherTests(Base):
    def match(self, **kw):
        facts = Facts.of(self.row(**kw))
        return Matcher(self.tenant, [facts]).match(facts)

    def is_(self, device, by, **kw):
        m = self.match(**kw)
        self.assertEqual((m.device_id, m.by, m.candidates), (device.id, by, ()))

    def test_by_mac(self):
        d = self.device("renamed")
        i = Interface.objects.create(device=d, name="mgmt0", mac_address="701f.53aa.0001")
        self.device("core")  # the name says another device; the MAC wins
        self.is_(d, "mac")
        i.mac_address = ""
        i.save()
        MACAddress.objects.create(tenant=self.tenant, mac_address=MAC, assigned_interface=i)
        self.is_(d, "mac")
        MACAddress.objects.all().delete()
        DeviceSnmp.objects.create(tenant=self.tenant, device=d, data={"chassis_mac": MAC})
        self.is_(d, "mac")

    def test_by_management_address(self):
        d = self.device("x")
        prefix = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24")
        IPAddress.objects.create(
            tenant=self.tenant, ip_address="10.0.0.9", prefix=prefix, assigned_device=d)
        self.is_(d, "address", mac="", name="", addresses=["10.0.0.9"])

    def test_by_name_with_and_without_the_domain(self):
        d = self.device("core")
        self.is_(d, "name")
        d.name = "CORE.example.com"
        d.save()
        self.is_(d, "name")
        self.is_(d, "name", name="core")
        # Two domains are two boxes.
        self.assertIsNone(self.match(name="core.example.net").device_id)
        d.name = "other"
        d.save()
        DeviceSnmp.objects.create(tenant=self.tenant, device=d, data={"sys_name": "core"})
        self.is_(d, "name")

    def test_an_address_as_name_is_no_short_name(self):
        self.device("10")
        self.assertIsNone(self.match(name="10.0.0.9", mac="").device_id)

    def test_several_ask(self):
        one, two = self.device("core.site-a"), self.device("core.site-b")
        m = self.match(name="core")
        self.assertIsNone(m.device_id)
        self.assertEqual(set(m.candidates), {str(one.id), str(two.id)})
        # The exact name settles it, and so does an address.
        self.is_(one, "name", name="core.site-a")
        prefix = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24")
        IPAddress.objects.create(
            tenant=self.tenant, ip_address="10.0.0.9", prefix=prefix, assigned_device=two)
        self.is_(two, "address", name="core", addresses=["10.0.0.9"])

    def test_another_tenants_device_is_no_match(self):
        d = Device.objects.create(tenant=self.other, name="core")
        Interface.objects.create(device=d, name="e0", mac_address=MAC)
        self.assertEqual(self.match(), self.match(name="nobody", mac=""))

    def test_a_stack_is_one_box_and_the_port_names_the_member(self):
        vc = VirtualChassis.objects.create(tenant=self.tenant, name="core")
        m1 = self.device("core-1", virtual_chassis=vc, vc_position=1)
        m2 = self.device("core-2", virtual_chassis=vc, vc_position=2)
        for m in (m1, m2):
            Interface.objects.create(device=m, name="Vlan1", mac_address=MAC)
        self.is_(m2, "mac", remote_port="Gi2/0/3")
        self.is_(m1, "mac", remote_port="Gi1/0/3")


class RecordTests(Base):
    def test_a_poll_stores_reads_and_closes(self):
        t0 = timezone.now() - timedelta(days=2)
        n, = self.poll(self.row(platform="cisco C9300", remote_caps=["bridge"]), now=t0)
        self.assertEqual((n.device, n.interface, n.port_name, n.name, n.kind),
                         (self.sw, self.port, "Gi1/0/1", "core.example.com", "switch"))
        n, = self.poll(self.row(name="core2"))
        self.assertEqual((n.first_seen, n.name), (t0, "core2"))
        self.assertGreater(n.last_seen, t0)
        n, = self.poll(complete=False)  # cut short: not gone
        self.assertIsNone(n.gone_at)
        n, = self.poll()
        self.assertIsNotNone(n.gone_at)
        n, = self.poll(self.row())  # back: the same row
        self.assertEqual((n.first_seen, n.gone_at), (t0, None))

    def test_an_older_outposts_rows(self):
        """Name and port only, no word on completeness; then the Outpost is
        upgraded and the row says more."""
        old = {"local_port": "Gi1/0/1", "remote_device": "core", "remote_port": "Gi0/24"}
        t0 = timezone.now() - timedelta(days=3)
        n, = self.poll(old, meta=False, now=t0)
        self.assertEqual((n.remote_key, n.interface), ("name:core", self.port))
        self.poll(meta=False, now=t0 + timedelta(hours=1))
        self.assertIsNone(NetworkNeighbor.objects.get().gone_at)
        self.poll(meta=False, now=t0 + timedelta(hours=30))
        self.assertIsNotNone(NetworkNeighbor.objects.get().gone_at)
        NetworkNeighbor.objects.update(ignored=True)
        after, = self.poll(self.row())
        self.assertEqual((after.pk, after.remote_key, after.ignored), (n.pk, f"mac:{MAC}", True))

    def test_junk_rows_are_harmless(self):
        state = DeviceSnmp.objects.create(tenant=self.tenant, device=self.sw)
        record_neighbors(state, {"interfaces": [None], "neighbors": [
            None, {}, {"remote_device": "\x00"}, "x",
            {"remote_device": "a" * 999, "mgmt_addresses": "nope", "remote_caps": 7,
             "local_port": None, "protocols": ["x"]}]})
        self.assertEqual(NetworkNeighbor.objects.get().name, "a" * 255)

    def test_ignoring_follows_the_box_to_another_port(self):
        self.poll(self.row(1))
        NetworkNeighbor.objects.update(ignored=True, ignored_by=self.admin)
        rows = self.poll(self.row(2))
        self.assertEqual([(r.port_key, r.ignored) for r in rows if not r.gone_at],
                         [("gi1/0/2", True)])

    def test_the_real_write_path_and_a_fault(self):
        result = {"reachable": True, "data": {}, "interfaces": [], "neighbors": [self.row()]}
        persist_snmp_result(self.tenant, None, result, device=self.sw)
        self.assertEqual(NetworkNeighbor.objects.count(), 1)
        with patch("monitoring.neighbors._store", side_effect=ValueError):
            with self.assertLogs("monitoring.snmp_poll", "ERROR"):
                state = persist_snmp_result(self.tenant, None, result, device=self.sw)
        self.assertTrue(state.reachable)


class ListTests(Base):
    def get(self, **params):
        r = self.client.get(URL, params)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def labels(self, **params):
        return [r.get("label") for r in self.get(**params)["results"]]

    def test_states_and_search(self):
        self.device("known")
        self.device("two.a")
        self.device("two.b")
        rows = self.poll(
            self.row(1, name="new", mac=""), self.row(2, name="known", mac=""),
            self.row(8, name="two", mac=""),
            self.row(3, name="SEP1", mac="", remote_caps=["bridge", "telephone"],
                     addresses=["10.1.1.1"]))
        self.assertEqual(self.labels(), ["new", "SEP1", "two"])
        self.assertEqual(self.labels(state="known"), ["known"])
        self.assertEqual(self.labels(kind="phone"), ["SEP1"])
        self.assertEqual(self.labels(q="10.1.1"), ["SEP1"])
        self.assertEqual(self.labels(q="1/0/8"), ["two"])
        self.assertEqual(self.labels(site=str(self.b.id)), [])
        two = self.get(q="two")["results"][0]
        self.assertEqual(two["state"], "ambiguous")
        self.assertEqual({c["name"] for c in two["candidates"]}, {"two.a", "two.b"})
        r = self.client.post(f"{URL}ignore/", {"ids": [str(rows[0].id)]}, format="json")
        self.assertEqual(r.json(), {"updated": 1})
        self.assertEqual(self.labels(), ["SEP1", "two"])
        self.assertEqual(self.labels(state="ignored"), ["new"])
        self.client.post(f"{URL}ignore/", {"ids": [str(rows[0].id)], "ignored": False},
                         format="json")
        self.assertEqual(len(self.labels()), 3)
        page = self.get(page_size=2, page=2)
        self.assertEqual((page["count"], page["num_pages"], len(page["results"])), (3, 2, 1))
        self.assertEqual(self.client.get(URL, {"state": "x"}).status_code, 400)

    def test_a_device_added_since_the_poll_is_not_unknown(self):
        self.poll(self.row(name="late", mac=""))
        self.assertEqual(self.labels(), ["late"])
        cache.clear()
        self.device("late")
        self.assertEqual(self.labels(), [])

    def test_pick_which_device(self):
        a, _b = self.device("two.a"), self.device("two.b")
        n, = self.poll(self.row(name="two", mac=""))
        url = f"{URL}{n.id}/match/"
        self.assertEqual(self.client.post(url, {"device": str(a.id)}, format="json").json()[
            "matched_device"], {"id": str(a.id), "name": "two.a"})
        n, = self.poll(self.row(name="two", mac=""))  # the choice outlives a poll
        self.assertEqual((n.matched_device, n.matched_by), (a, "user"))
        r = self.client.post(url, {"device": None}, format="json")
        self.assertEqual(r.json()["state"], "ambiguous")
        far = Device.objects.create(tenant=self.other, name="far")
        for bad in (str(far.id), "nope"):
            r = self.client.post(url, {"device": bad}, format="json")
            self.assertEqual(r.status_code, 400)

    def test_a_hidden_device_is_not_unknown_and_not_named(self):
        self.device("secret-core", site=self.b)
        n, = self.poll(self.row(name="secret-core", addresses=["10.9.9.9"]))
        self.login(self.limited(self.a))
        self.assertEqual(self.get()["count"], 0)
        found = self.get(state="known")
        self.assertEqual([r["state"] for r in found["results"]], ["hidden"])
        for path in (f"{URL}?state=all", f"{URL}{n.id}/",
                     f"/api/monitoring/devices/{self.sw.id}/snmp/",
                     "/api/monitoring/topology/unknown-neighbors/"):
            text = self.client.get(path).content.decode()
            for leak in ("secret", "10.9.9.9", MAC, "Gi0/24"):
                self.assertNotIn(leak, text, path)
        # Searching for it doesn't find it either.
        for q in ("secret", "10.9.9", MAC):
            self.assertEqual(self.get(state="all", q=q)["count"], 0)
        self.assertEqual(self.get(state="all", kind=n.kind)["count"], 0)

    def test_only_hidden_candidates_are_a_hidden_device(self):
        self.device("two.a", site=self.b)
        two_b = self.device("two.b", site=self.b)
        self.poll(self.row(name="two", mac=""))
        self.login(self.limited(self.a))
        self.assertEqual(self.get()["count"], 0)
        two_b.site = self.a
        two_b.save()
        row, = self.get()["results"]
        self.assertEqual([c["name"] for c in row["candidates"]], ["two.b"])

    def test_other_sites_and_tenants(self):
        n, = self.poll(self.row(name="new", mac=""))
        self.login(self.limited(self.b))
        self.assertEqual(self.get(state="all")["count"], 0)
        self.assertEqual(self.client.get(f"{URL}{n.id}/").status_code, 404)
        for path, body in (("ignore/", {"ids": [str(n.id)]}), (f"{n.id}/match/", {"device": None}),
                           (f"{n.id}/add/", {"name": "x"})):
            r = self.client.post(f"{URL}{path}", body, format="json")
            self.assertIn(r.status_code, (403, 404), path)
        self.login(self.limited(self.a))  # may look, not touch
        self.assertEqual(self.get()["count"], 1)
        r = self.client.post(f"{URL}ignore/", {"ids": [str(n.id)]}, format="json")
        self.assertEqual(r.status_code, 403)
        NetworkNeighbor.objects.update(tenant=self.other)
        self.login(self.admin)
        self.assertEqual(self.get(state="all")["count"], 0)

    def test_the_device_card_says_which_device(self):
        d = self.device("core")
        n, _ = self.poll(self.row(1), self.row(2, name="new", mac=""))
        rows = self.client.get(f"/api/monitoring/devices/{self.sw.id}/snmp/").json()["neighbors"]
        self.assertEqual(rows[0]["matched_device"], {"id": str(d.id), "name": "core"})
        self.assertEqual((rows[0]["neighbor_id"], rows[1]["state"]), (str(n.id), "unknown"))


class UplinkReasonTests(Base):
    """An uplink's reason names the LLDP neighbour; not one out of sight."""

    def setUp(self):
        super().setUp()
        learned = "02:00:00:00:00:01"
        for name in ("secret-core", "core-a"):
            port = 1 if name == "secret-core" else 2
            self.device(name, site=self.b if port == 1 else self.a)
            if port == 2:
                Interface.objects.create(device=self.sw, name="Gi1/0/2")
            MacSighting.objects.create(
                tenant=self.tenant, polled_device=self.sw, device=self.sw,
                interface=self.sw.interfaces.get(name=f"Gi1/0/{port}"), port_key=f"gi1/0/{port}",
                port_name=f"Gi1/0/{port}", mac=learned[:-1] + str(port),
                first_seen=timezone.now(), last_seen=timezone.now())
        DeviceSnmp.objects.create(
            tenant=self.tenant, device=self.sw, reachable=True, fdb_polled_at=timezone.now(),
            fdb_meta={"complete": True}, mac_ports={
                f"gi1/0/{port}": {"name": f"Gi1/0/{port}", "count": 1, "lldp": {
                    "name": name, "caps": ["bridge"], "switch": True}}
                for port, name in ((1, "secret-core.example.com"), (2, "core-a"))})
        self.paths = [
            f"/api/monitoring/devices/{self.sw.id}/macs/",
            f"/api/monitoring/interfaces/{self.port.id}/macs/",
            f"/api/macs/{learned}/",
        ]

    def test_the_name_only_shows_to_who_may_view_the_device(self):
        for path in self.paths:
            self.assertIn("secret-core", self.client.get(path).content.decode(), path)
        self.login(self.limited(
            self.a, macaddress=["view"], interface=["view"]))
        for path in self.paths:
            r = self.client.get(path)
            self.assertEqual(r.status_code, 200, path)
            text = r.content.decode()
            self.assertNotIn("secret", text, path)
            self.assertIn("A device you can't view", text, path)
        self.assertIn("LLDP neighbour core-a", self.client.get(self.paths[0]).content.decode())

    def test_a_match_by_mac_hides_the_name_too(self):
        """The switch knows it by a name no device in Danbyte has."""
        d = Device.objects.get(name="secret-core")
        d.name = "x9"
        d.save()
        NetworkNeighbor.objects.create(
            tenant=self.tenant, polled_device=self.sw, device=self.sw, port_key="gi1/0/1",
            remote_key=f"mac:{MAC}", name="secret-core.example.com", matched_device=d,
            matched_by="mac", first_seen=timezone.now(), last_seen=timezone.now())
        self.login(self.limited(self.a, macaddress=["view"], interface=["view"]))
        for path in self.paths:
            self.assertNotIn("secret", self.client.get(path).content.decode(), path)


class MapTests(Base):
    def test_single_cards_and_one_for_many(self):
        sw2 = self.device("sw2", site=self.b)
        self.poll(self.row(1, name="x"), self.row(2, name="y", mac=""))
        self.poll(*(self.row(i, name=f"SEP{i}", mac="", remote_caps=["telephone"])
                    for i in range(1, 7)), self.row(7, name="x"), device=sw2)
        url = "/api/monitoring/topology/unknown-neighbors/"
        data = self.client.get(url).json()
        self.assertEqual(sorted(n["data"]["name"] for n in data["nodes"]),
                         ["7 neighbours", "x", "y"])
        many = next(n["data"] for n in data["nodes"] if n["data"]["count"] > 1)
        self.assertEqual(many["kinds"], [
            {"kind": "phone", "count": 6}, {"kind": "other", "count": 1}])
        self.assertEqual((len(many["neighbors"]), len(data["edges"])), (7, 3))
        self.assertEqual(len(self.client.get(url, {"site": str(self.a.id)}).json()["nodes"]), 2)
        self.login(self.limited(self.a))
        self.assertEqual(len(self.client.get(url).json()["nodes"]), 2)

    def test_a_box_two_switches_report_is_one_card(self):
        sw2 = self.device("sw2")
        self.poll(self.row())
        self.poll(self.row(2), device=sw2)
        data = self.client.get("/api/monitoring/topology/unknown-neighbors/").json()
        self.assertEqual([n["data"]["name"] for n in data["nodes"]], ["core.example.com"])
        self.assertEqual({e["source"] for e in data["edges"]},
                         {f"dev:{self.sw.id}", f"dev:{sw2.id}"})

    def test_ghost_links_drop_the_domain(self):
        self.device("core")
        self.poll(self.row(mac=""))
        edge, = self.client.get("/api/monitoring/topology/ghosts/").json()["edges"]
        self.assertEqual(edge["data"]["local_port"], "Gi1/0/1")


class AddTests(Base):
    def setUp(self):
        super().setUp()
        self.prefix = Prefix.objects.create(
            tenant=self.tenant, cidr="10.0.0.0/24", site=self.a)
        maker = Manufacturer.objects.create(tenant=self.tenant, name="Cisco", slug="cisco")
        self.type = DeviceType.objects.create(
            tenant=self.tenant, manufacturer=maker, model="C9300-24T", part_number="C9300-24T")
        InterfaceTemplate.objects.create(
            device_type=self.type, name="GigabitEthernet0/24", type="1000base-t")
        self.n, = self.poll(self.row(
            addresses=["10.0.0.9"], platform="cisco C9300-24T", remote_port_id="Gi0/24"))

    def add(self, code=201, n=None, connection=None, **payload):
        body = {
            "name": "core", "site_id": str(self.a.id), "device_type_id": str(self.type.id),
            "connection": {"address": "10.0.0.9", "port": "Gi0/24", "cable_type": "cat6",
                           **(connection or {})}, **payload}
        r = self.client.post(f"{URL}{(n or self.n).id}/add/", body, format="json")
        self.assertEqual(r.status_code, code, r.content)
        return r.json()

    def nothing_made(self, devices=1):
        self.assertEqual(Device.objects.filter(tenant=self.tenant).count(), devices)
        self.assertEqual((Cable.objects.count(), IPAddress.objects.count()), (0, 0))

    def test_what_the_form_starts_from(self):
        p = self.client.get(f"{URL}{self.n.id}/").json()["prefill"]
        self.assertEqual(p["name"], "core")  # this tenant's names have no domain
        self.assertEqual(p["site_id"], str(self.a.id))
        self.assertEqual(p["device_type_id"], str(self.type.id))
        self.assertEqual((p["address"], p["port"], p["cable"]), ("10.0.0.9", "Gi0/24", True))
        self.assertEqual(p["local_port"], {"name": "Gi1/0/1", "exists": True})
        self.prefix.delete()
        p = self.client.get(f"{URL}{self.n.id}/").json()["prefill"]
        self.assertEqual((p["address"], p["address_note"]), ("", "No prefix holds 10.0.0.9."))

    def test_device_ports_and_cable_in_one(self):
        made = self.add()
        d = Device.objects.get(pk=made["id"])
        self.assertEqual(d.primary_ip.ip_address, "10.0.0.9")
        # The type's own port, not a second one under the short name.
        remote = d.interfaces.get()
        self.assertEqual(remote.name, "GigabitEthernet0/24")
        ends = {t.interface for t in Cable.objects.get().terminations.all()}
        self.assertEqual(ends, {self.port, remote})
        self.n.refresh_from_db()
        self.assertEqual((self.n.matched_device, self.n.matched_by), (d, "user"))
        self.assertIn("already", self.add(400)["detail"][0] if isinstance(
            self.add(400)["detail"], list) else self.add(400)["detail"])

    def test_missing_ports_are_made(self):
        _, n = self.poll(self.row(), self.row(2, name="ap", mac="", remote_port="eth0"))
        made = self.add(n=n, name="ap", device_type_id=None,
                        connection={"address": "", "port": "eth0"})
        self.assertEqual(self.sw.interfaces.filter(name="Gi1/0/2").count(), 1)
        self.assertEqual(Device.objects.get(pk=made["id"]).interfaces.get().name, "eth0")
        self.assertEqual(Cable.objects.count(), 1)

    def test_without_a_cable(self):
        self.add(connection={"cable": False, "port": "", "address": ""})
        self.assertEqual(Cable.objects.count(), 0)

    def test_a_refusal_leaves_nothing_behind(self):
        self.assertIn("name", self.add(400, name=""))
        self.assertIn("address", self.add(400, connection={"address": "10.7.0.1"}))
        self.assertIn("address", self.add(400, connection={"address": "x"}))
        self.assertIn("port", self.add(400, connection={"port": ""}))
        self.nothing_made()
        other = self.device("z")
        cable = Cable.objects.create(tenant=self.tenant)
        cable.terminations.create(end="A", interface=self.port)
        cable.terminations.create(
            end="B", interface=Interface.objects.create(device=other, name="e0"))
        self.assertIn("cable", self.add(400))
        self.assertEqual(Device.objects.filter(tenant=self.tenant).count(), 2)
        self.assertEqual(IPAddress.objects.count(), 0)

    def test_an_address_of_another_device_is_refused(self):
        ip = IPAddress.objects.create(tenant=self.tenant, ip_address="10.0.0.9",
                                      prefix=self.prefix)
        ip.assigned_device = self.device("z")
        NetworkNeighbor.objects.update(addresses=[], address=None)
        ip.save()
        self.assertIn("address", self.add(400))

    def test_ids_of_another_tenant(self):
        site = Site.objects.create(tenant=self.other, name="far")
        self.assertIn("site_id", self.add(400, site_id=str(site.id)))
        self.nothing_made()

    def test_grants(self):
        """An editor of site A may add there and nowhere else; every part of
        it needs its own grant."""
        self.login(self.limited(self.a, role="editor"))
        self.add(403, site_id=str(self.b.id))
        self.nothing_made()
        self.add()
        for missing in ("cable", "interface", "ipaddress", "device"):
            with self.subTest(missing=missing):
                Device.objects.exclude(pk=self.sw.pk).delete()
                Cable.objects.all().delete()
                IPAddress.objects.all().delete()
                slugs = [s for s in ("cable", "interface", "ipaddress", "device") if s != missing]
                user = self.limited(self.a, **{s: ["view", "add", "change"] for s in slugs})
                if missing == "device":
                    # may change the switch, not add one
                    p = ObjectPermission.objects.create(
                        name="d", object_types=["device"], actions=["view", "change"])
                    p.users.add(user)
                    p.tenants.add(self.tenant)
                self.login(user)
                NetworkNeighbor.objects.update(matched_device=None, matched_by="", candidates=[])
                self.add(403, connection={"port": "extra9"})
                self.nothing_made()
