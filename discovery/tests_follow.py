"""Following neighbours (#581): a chain of fake switches that answer SNMP the
way real ones do, with a loop, one that stays silent, one outside the ranges,
one with two names, phones, liars - and the run around it."""
from __future__ import annotations

import asyncio
from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import (
    Device,
    Interface,
    IPAddress,
    Prefix,
    Site,
    Status,
    VirtualChassis,
)
from auth_api.api import assemble_site_role
from auth_api.models import ObjectPermission, UserProfile
from core.models import DeploymentSettings, Organization, Tenant
from danbyte_checks import netguard
from danbyte_checks import snmp_facts as sf
from integrations.models import IntegrationSettings
from monitoring.models import (
    EventImpact,
    MaintenanceEvent,
    MonitoringDenySubnet,
    MonitoringEngine,
    MonitoringEngineBinding,
    NetworkNeighbor,
    SnmpProfile,
    SnmpProfileBinding,
)
from monitoring.tests_mac_collector import FakeAgent, RequestTimedOut, walk

from . import follow, runner
from .models import DiscoverySettings, InventoryHostResult, InventoryProfile, InventoryRun

URL = "/api/discovery/follow/"
REM = "1.0.8802.1.1.2.1.4.1.1"
MAN = "1.0.8802.1.1.2.1.4.2.1.3"
SWITCH, PHONE, AP, STATION, NOTHING = "28 00", "24 00", "30 00", "21 00", "00 00"


def mac(n: int) -> str:
    return f"70:1F:53:00:00:{n:02X}"


def hexed(m: str) -> str:
    return m.replace(":", " ")


def neighbour(port, n, name=None, ip=None, caps=SWITCH, their="Gi1/0/1", i=1):
    """What a switch's LLDP table says about box ``n`` on ``port``."""
    at = f"0.{port}.{i}"
    out = f"""
.{REM}.4.{at} = INTEGER: 4
.{REM}.5.{at} = Hex-STRING: {hexed(mac(n))}
.{REM}.6.{at} = INTEGER: 5
.{REM}.7.{at} = STRING: "{their}"
.{REM}.9.{at} = STRING: "{name or f'sw{n}'}"
.{REM}.12.{at} = Hex-STRING: {caps}
"""
    if ip:
        out += f".{MAN}.{at}.1.4.{ip} = INTEGER: 2\n"
    return out


def switch(n, *neighbours, name=None, ip=None, own=None):
    own = own or mac(n)
    ports = "\n".join(f"""
.1.3.6.1.2.1.31.1.1.1.1.{p} = STRING: "Gi1/0/{p}"
.1.0.8802.1.1.2.1.3.7.1.2.{p} = INTEGER: 5
.1.0.8802.1.1.2.1.3.7.1.3.{p} = STRING: "Gi1/0/{p}"
.1.0.8802.1.1.2.1.3.7.1.4.{p} = STRING: "Gi1/0/{p}"
.1.3.6.1.2.1.17.1.4.1.2.{p} = INTEGER: {p}""" for p in range(1, 9))
    return walk(f"""
.1.3.6.1.2.1.1.1.0 = STRING: "Cisco IOS Software, C9300"
.1.3.6.1.2.1.1.5.0 = STRING: "{name or f'sw{n}'}"
.1.0.8802.1.1.2.1.3.1.0 = INTEGER: 4
.1.0.8802.1.1.2.1.3.2.0 = Hex-STRING: {hexed(own)}
{f'.1.3.6.1.2.1.4.20.1.2.{ip} = INTEGER: 1' if ip else ''}
""", ports, *neighbours)


class Net(FakeAgent):
    """Several agents behind the pysnmp API, told apart by address."""

    def __init__(self, boxes: dict, community="public"):
        super().__init__({}, community=community)
        self.boxes = {ip: FakeAgent(tree, community=community) for ip, tree in boxes.items()}
        self.asked: list[str] = []

    def _box(self, transport):
        ip = transport.address[0]
        if ip not in self.asked:
            self.asked.append(ip)
        return self.boxes.get(ip)

    async def get_cmd(self, engine, auth, transport, ctx, *oids, **options):
        box = self._box(transport)
        if box is None:
            return RequestTimedOut(), 0, 0, ()
        return await box.get_cmd(engine, auth, transport, ctx, *oids, **options)

    async def bulk_cmd(self, engine, auth, transport, ctx, *args, **options):
        box = self._box(transport)
        if box is None:
            return RequestTimedOut(), 0, 0, ()
        return await box.bulk_cmd(engine, auth, transport, ctx, *args, **options)


class Base(APITestCase):
    def setUp(self):
        cache.clear()
        netguard.configure(block_internal=False)
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.other = Tenant.objects.create(org=org, name="X", slug="x")
        dep = DeploymentSettings.load()
        dep.discovery_enabled = True
        dep.save()
        IntegrationSettings.objects.update_or_create(
            tenant=self.tenant, defaults={"discovery_enabled": True})
        self.a = Site.objects.create(tenant=self.tenant, name="A")
        self.b = Site.objects.create(tenant=self.tenant, name="B")
        self.prefix = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/24", site=self.a)
        self.snmp = SnmpProfile.objects.create(
            tenant=self.tenant, name="P", slug="p", is_default=True, timeout_ms=1000,
            secret_params={"community": "public"})
        self.sw1 = self.device("sw1", "10.0.0.1")
        for p in range(1, 9):
            Interface.objects.create(device=self.sw1, name=f"Gi1/0/{p}")
        self.profile = InventoryProfile.objects.create(
            tenant=self.tenant, name="Switches", enabled=True, authorisation="OK by the CIO",
            authorised_by_name="cio", authorised_at=timezone.now(), interval_hours=0, follow_neighbours=True)
        self.profile.prefixes.add(self.prefix)
        self.admin = User.objects.create_superuser("admin", "a@b.c", "x")
        self.login(self.admin)

    def login(self, user):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def device(self, name, ip=None, site=None, **kw):
        d = Device.objects.create(tenant=self.tenant, name=name, site=site or self.a, **kw)
        if ip:
            d.primary_ip = IPAddress.objects.create(
                tenant=self.tenant, ip_address=ip, prefix=self.prefix, assigned_device=d)
            d.save()
        return d

    def start(self, code=202, **body):
        body = {"profile": str(self.profile.id), "devices": [str(self.sw1.id)], "steps": 3,
                "limit": 50, **body}
        with patch("django_rq.get_queue") as queue:
            with self.captureOnCommitCallbacks(execute=True):
                r = self.client.post(URL, body, format="json")
        self.assertEqual(r.status_code, code, r.content)
        if code == 202:
            queue.return_value.enqueue.assert_called_once()
            return InventoryRun.objects.get(pk=r.json()["id"])
        return r.json()

    def run_(self, boxes, code=202, read=None, **body):
        run = self.start(code, **body)
        self.net = boxes if isinstance(boxes, Net) else Net(boxes)
        with patch.object(sf, "_load_pysnmp", return_value=self.net):
            runner.execute(str(run.pk), read_box=read)
        run.refresh_from_db()
        return run

    def results(self, run=None):
        qs = InventoryHostResult.objects.filter(run=run) if run else InventoryHostResult.objects
        return {(r.device.name if r.device else r.name): (r.status, r.message, r.step)
                for r in qs.select_related("device")}

    def found(self):
        """``{neighbour: (where it was seen, port)}`` of what is there now."""
        return {(n.seen_by.label if n.seen_by else n.device.name, n.port_name, n.label)
                for n in NetworkNeighbor.objects.filter(gone_at=None).select_related(
                    "seen_by", "device")}


class ChainTests(Base):
    def chain(self):
        """sw1 - sw2 - sw3 - sw4, sw3 back to sw1, and a phone on sw2."""
        return {
            "10.0.0.1": switch(1, neighbour(1, 2, ip="10.0.0.2"), neighbour(2, 3, ip="10.0.0.3")),
            "10.0.0.2": switch(2, neighbour(1, 1, ip="10.0.0.1"), neighbour(2, 3, ip="10.0.0.3"),
                               neighbour(5, 50, name="SEP1", ip="10.0.0.50", caps=PHONE),
                               ip="10.0.0.2"),
            "10.0.0.3": switch(3, neighbour(1, 1, ip="10.0.0.1"), neighbour(2, 2, ip="10.0.0.2"),
                               neighbour(3, 4, ip="10.0.0.4"), ip="10.0.0.3"),
            "10.0.0.4": switch(4, neighbour(1, 3, ip="10.0.0.3"), ip="10.0.0.4"),
        }

    def test_the_whole_ring_once(self):
        devices = Device.objects.count()
        run = self.run_(self.chain())
        self.assertEqual((run.status, run.errors), ("ok", []))
        self.assertEqual(sorted(self.net.asked), [f"10.0.0.{i}" for i in (1, 2, 3, 4)])
        self.assertEqual(self.found(), {
            ("sw1", "Gi1/0/1", "sw2"), ("sw1", "Gi1/0/2", "sw3"),
            ("sw2", "Gi1/0/5", "SEP1"), ("sw2", "Gi1/0/2", "sw3"), ("sw3", "Gi1/0/3", "sw4"),
        })
        self.assertEqual(self.results(run)["SEP1"][0], "not_followed")
        self.assertEqual(self.results(run)["sw4"][::2], ("ok", 2))
        self.assertEqual(run.counts["contacted"], 4)
        self.assertIn("neighbours found", runner.summary(run.counts))
        self.assertEqual(Device.objects.count(), devices)  # creates nothing
        ids = set(NetworkNeighbor.objects.values_list("pk", flat=True))
        again = self.run_(self.chain())
        self.assertEqual(again.status, "ok")
        self.assertEqual(set(NetworkNeighbor.objects.values_list("pk", flat=True)), ids)

    def test_the_number_of_steps(self):
        run = self.run_(self.chain(), steps=1)
        self.assertEqual(sorted(self.net.asked), ["10.0.0.1", "10.0.0.2", "10.0.0.3"])
        self.assertIn(("sw3", "Gi1/0/3", "sw4"), self.found())  # seen, not read
        self.assertNotIn("sw4", self.results(run))

    def test_a_neighbour_unplugged_since(self):
        self.run_(self.chain())
        net = self.chain()
        net["10.0.0.3"] = switch(3, neighbour(1, 1, ip="10.0.0.1"), ip="10.0.0.3")
        self.run_(net)
        self.assertNotIn(("sw3", "Gi1/0/3", "sw4"), self.found())

    def test_one_that_stays_silent(self):
        net = self.chain()
        del net["10.0.0.3"]
        run = self.run_(net)
        self.assertEqual(run.status, "partial")
        self.assertEqual(self.results(run)["sw3"][:2], ("unreachable", "No SNMP answer."))
        self.assertIn(("sw2", "Gi1/0/5", "SEP1"), self.found())
        self.assertNotIn("10.0.0.4", self.net.asked)

    def test_two_names_and_addresses_for_one_box(self):
        """sw2 is announced on two ports under two names; neither says so."""
        both = switch(2, neighbour(3, 7, ip="10.0.0.7"), name="sw2")
        run = self.run_({
            "10.0.0.1": switch(1, neighbour(1, 2, ip="10.0.0.2"),
                               neighbour(2, 22, name="mgmt2", ip="10.0.0.22")),
            "10.0.0.2": both, "10.0.0.22": both, "10.0.0.7": switch(7),
        })
        self.assertEqual(self.results(run)["mgmt2"][:2],
                         ("not_followed", "The same device as sw2."))
        self.assertEqual([f for f in self.found() if f[2] == "sw7"], [("sw2", "Gi1/0/3", "sw7")])

    def test_unknown_but_answers_as_a_device(self):
        known = self.device("core", "10.0.0.9")
        self.run_({
            "10.0.0.1": switch(1, neighbour(1, 9, name="odd", ip="10.0.0.2")),
            "10.0.0.2": switch(9, neighbour(2, 7, ip="10.0.0.7"), name="core"),
        })
        r = InventoryHostResult.objects.get(name="odd")
        self.assertEqual((r.device, r.status), (known, "ok"))
        self.assertFalse(NetworkNeighbor.objects.filter(seen_by__isnull=False).exists())

    def test_through_a_documented_device(self):
        """A device read an hour ago isn't read again; an older one is."""
        sw2 = self.device("sw2", "10.0.0.2")
        self.run_(self.chain())
        self.assertIn("10.0.0.2", self.net.asked)
        self.assertEqual(NetworkNeighbor.objects.get(name="SEP1").device, sw2)
        from monitoring.models import DeviceSnmp

        DeviceSnmp.objects.create(tenant=self.tenant, device=sw2, reachable=True,
                                  polled_at=timezone.now())
        run = self.run_(self.chain())
        self.assertNotIn("10.0.0.2", self.net.asked)
        self.assertEqual(self.results(run)["sw2"][:2], ("ok", "Its last poll was used."))

    def test_start_from_a_prefix(self):
        self.device("far", None)
        run = self.run_(self.chain(), devices=[], prefix=str(self.prefix.id))
        self.assertEqual(run.status, "ok")
        self.assertIn("10.0.0.4", self.net.asked)


class GuardTests(Base):
    """An announced address is a stranger's word."""

    def one(self, ip, n=2, **kw):
        run = self.run_({"10.0.0.1": switch(1, neighbour(1, n, ip=ip, **kw)), ip: switch(n)})
        return self.results(run)[kw.get("name") or f"sw{n}"][0]

    def refused(self, status, ip="10.0.0.2", **kw):
        self.assertEqual(self.one(ip, **kw), status)
        self.assertEqual(self.net.asked, ["10.0.0.1"])

    def test_outside_the_ranges(self):
        Prefix.objects.create(tenant=self.tenant, cidr="10.5.0.0/24")  # known, not authorised
        for ip in ("10.5.0.1", "192.0.2.1", "8.8.8.8"):
            with self.subTest(ip=ip):
                self.refused("outside", ip)

    def test_never_an_address_of_this_kind(self):
        self.profile.scope_global = True
        self.profile.save()
        Prefix.objects.create(tenant=self.tenant, cidr="0.0.0.0/0")
        for ip in ("10.0.0.255", "10.0.0.0", "255.255.255.255", "240.0.0.1"):
            with self.subTest(ip=ip):
                self.refused("blocked", ip)
        # The collector drops these before they are an address at all.
        for ip in ("169.254.169.254", "127.0.0.1", "0.0.0.0", "224.0.0.1"):
            with self.subTest(ip=ip):
                self.refused("no_address", ip)
        guard = follow.Guard(self.profile, timezone.now())
        for ip in ("::ffff:10.0.0.5", "169.254.169.254", "fe80::1", "127.0.0.1", "224.0.0.1"):
            self.assertEqual(guard.refuse(ip)[0], "blocked", ip)

    def test_exempt(self):
        ip = IPAddress.objects.create(tenant=self.tenant, ip_address="10.0.0.2",
                                      prefix=self.prefix, scan_exempt=True)
        self.refused("exempt")
        ip.delete()
        # An exempt range in another VRF counts: the switch names no VRF.
        from api.models import VRF

        Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/30", scan_exempt=True,
                              vrf=VRF.objects.create(tenant=self.tenant, name="v"))
        run = self.run_({"10.0.0.1": switch(1, neighbour(1, 2, ip="10.0.0.2"))})
        self.assertEqual(self.net.asked, [])  # nor the start device
        self.assertEqual(run.status, "nothing_read")

    def test_deny_subnets(self):
        row = DiscoverySettings.for_tenant(self.tenant)
        row.deny_subnets = ["10.0.0.2/32"]
        row.save()
        self.refused("denied")
        row.deny_subnets = []
        row.save()
        MonitoringDenySubnet.objects.create(tenant=self.tenant, cidr="10.0.0.2/32")
        self.refused("denied")

    def test_the_target_policy(self):
        netguard.configure(block_internal=True, allowlist=["10.0.0.1"])
        self.addCleanup(netguard.configure, block_internal=False)
        self.refused("blocked")

    def test_maintenance(self):
        from api.models import Cluster, ClusterType, VirtualMachine

        cluster = Cluster.objects.create(
            tenant=self.tenant, name="c",
            type=ClusterType.objects.create(tenant=self.tenant, name="t", slug="t"))
        vm = VirtualMachine.objects.create(tenant=self.tenant, name="vm", cluster=cluster)
        IPAddress.objects.create(tenant=self.tenant, ip_address="10.0.0.2", prefix=self.prefix,
                                 assigned_vm=vm)
        now = timezone.now()
        event = MaintenanceEvent.objects.create(
            tenant=self.tenant, name="M", status=Status.objects.create(
                tenant=self.tenant, name="Open", slug="open-m",
                available_to=["maintenanceevent"]), starts_at=now - timedelta(hours=1),
            ends_at=now + timedelta(hours=1))
        EventImpact.objects.create(tenant=self.tenant, event=event,
                                   object_type="api.virtualmachine", object_id=vm.pk)
        self.refused("maintenance")

    def test_only_switches_and_routers(self):
        for caps in (PHONE, AP, STATION, NOTHING, "08 00".replace("08", "10")):
            with self.subTest(caps=caps):
                self.refused("not_followed", caps=caps)

    def test_without_an_snmp_profile_and_with_the_sites_own(self):
        self.snmp.delete()
        own = SnmpProfile.objects.create(tenant=self.tenant, name="own", slug="own",
                                         secret_params={"community": "public"})
        SnmpProfile.objects.create(tenant=self.tenant, name="two", slug="two",
                                   secret_params={"community": "never"})
        SnmpProfileBinding.objects.create(tenant=self.tenant, scope="device",
                                          object_id=self.sw1.pk, profile=own)
        self.refused("no_credential")
        SnmpProfileBinding.objects.create(tenant=self.tenant, scope="site",
                                          object_id=self.a.pk, profile=own)
        self.assertEqual(self.one("10.0.0.2"), "ok")

    def test_a_refused_community_is_not_followed_by_another(self):
        SnmpProfile.objects.create(tenant=self.tenant, name="two", slug="two",
                                   secret_params={"community": "other"})
        net = Net({"10.0.0.1": switch(1, neighbour(1, 2, ip="10.0.0.2"))})
        net.boxes["10.0.0.2"] = FakeAgent(switch(2), community="other")
        run = self.run_(net)
        self.assertEqual(self.results(run)["sw2"][0], "unreachable")

    def test_nothing_behind_an_outpost(self):
        outpost = MonitoringEngine.objects.create(tenant=self.tenant, name="O", slug="o",
                                                  kind="remote")
        MonitoringEngineBinding.objects.create(tenant=self.tenant, scope="prefix",
                                               object_id=self.prefix.pk, engine=outpost)
        self.refused("no_outpost")
        MonitoringEngineBinding.objects.create(tenant=self.tenant, scope="device",
                                               object_id=self.sw1.pk, engine=outpost)
        run = self.run_({"10.0.0.1": switch(1)})
        self.assertEqual(self.net.asked, [])
        self.assertEqual(self.results(run)["sw1"][0], "no_outpost")

    def test_many_on_one_port_are_no_scan(self):
        run = self.run_({"10.0.0.1": switch(1, *(
            neighbour(1, n, ip=f"10.0.0.{n}", i=n) for n in range(10, 40)))})
        self.assertEqual(len(self.net.asked), 1 + follow.PER_PORT)
        self.assertEqual(run.counts["not_followed"], 30 - follow.PER_PORT)

    def test_one_address_per_box(self):
        extra = "".join(f".{MAN}.0.1.1.1.4.10.0.0.{i} = INTEGER: 2\n" for i in range(20, 30))
        self.run_({"10.0.0.1": switch(1, neighbour(1, 2, ip="10.0.0.2"), extra)})
        self.assertEqual(len(self.net.asked), 2)

    def test_the_limit(self):
        ports = [neighbour(p, 10 + p, ip=f"10.0.0.{10 + p}") for p in range(1, 9)]
        run = self.run_({"10.0.0.1": switch(1, *ports), **{
            f"10.0.0.{10 + p}": switch(10 + p) for p in range(1, 9)}}, limit=4)
        self.assertEqual(len(self.net.asked), 4)
        self.assertEqual((run.counts["limit"], run.status), (5, "partial"))

    def test_hostile_text(self):
        run = self.run_({
            "10.0.0.1": switch(1, neighbour(1, 2, name="<b>x</b>" + "y" * 300, ip="10.0.0.2")),
            "10.0.0.2": switch(2, neighbour(1, 3, name="z" * 400), name="n" * 400)})
        self.assertEqual(run.status, "ok")

    def test_an_answer_that_never_ends(self):
        async def forever(*_a):
            await asyncio.sleep(60)

        with patch.object(follow, "DEVICE_SECONDS", 0.05):
            run = self.run_({}, read=forever)
        self.assertEqual(self.results(run)["sw1"][0], "timeout")
        self.assertEqual(run.status, "failed")

        async def boom(*_a):
            raise MemoryError

        with self.assertLogs("discovery.follow", "ERROR"):
            run = self.run_({}, read=boom)
        self.assertEqual(self.results(run)["sw1"][0], "failed")

    def test_ignored_and_ambiguous(self):
        self.run_({"10.0.0.1": switch(1, neighbour(1, 2, ip="10.0.0.2"))})
        NetworkNeighbor.objects.update(ignored=True)
        self.refused("not_followed")
        NetworkNeighbor.objects.update(ignored=False)
        self.device("two.a")
        self.device("two.b")
        self.refused("not_followed", name="two")


class RunTests(Base):
    net_ = {"10.0.0.1": None}

    def test_what_a_start_refuses(self):
        self.assertIn("profile", self.start(400, profile="x"))
        self.assertIn("steps", self.start(400, steps=follow.STEPS_MAX + 1))
        self.assertIn("steps", self.start(400, steps=True))
        self.assertIn("limit", self.start(400, limit=follow.LIMIT_MAX + 1))
        self.assertIn("devices", self.start(400, devices=[]))
        self.assertIn("devices", self.start(400, prefix=str(self.prefix.id)))
        self.assertIn("devices", self.start(400, devices=["nope"]))
        theirs = Device.objects.create(tenant=self.other, name="t")
        self.assertIn("devices", self.start(400, devices=[str(theirs.id)]))
        empty = Prefix.objects.create(tenant=self.tenant, cidr="10.9.0.0/24")
        self.assertIn("prefix", self.start(400, devices=[], prefix=str(empty.id)))
        self.start()
        self.assertIn("already", self.start(409)["detail"])

    def test_the_profile_has_to_allow_it(self):
        for change, word in (
            ({"enabled": False}, "disabled"), ({"authorised_at": None}, "authorised"),
            ({"runs_on": "host"}, "Outpost"),
            ({"follow_neighbours": False}, "does not allow"),
        ):
            before = {k: getattr(self.profile, k) for k in change}
            InventoryProfile.objects.filter(pk=self.profile.pk).update(**change)
            self.assertIn(word, self.start(409)["detail"])
            InventoryProfile.objects.filter(pk=self.profile.pk).update(**before)
        self.profile.prefixes.clear()
        self.assertIn("no prefix", self.start(409)["detail"])
        self.assertIn("no prefix", self.client.get(URL).json()["profiles"][0]["reason"])
        self.profile.sites.add(self.a)  # the site's prefixes
        self.assertEqual(self.client.get(URL).json()["profiles"][0]["reason"], "")
        IntegrationSettings.objects.update(discovery_enabled=False)
        self.assertEqual(self.client.get(URL).status_code, 404)
        self.start(404)

    def test_allowing_it_needs_its_own_authorisation(self):
        """A statement about packages does not come to cover a crawl."""
        url = "/api/discovery/profiles/"
        made = self.client.post(url, {
            "name": "Packages", "authorisation": "Read packages", "enabled": True,
            "prefix_ids": [str(self.prefix.id)]}, format="json").json()
        self.assertEqual((made["follow_neighbours"], made["authorised"]), (False, True))
        self.assertNotIn(made["id"], [p["id"] for p in self.client.get(URL).json()["profiles"]])
        self.assertIn("does not allow", self.start(409, profile=made["id"])["detail"])

        def patch(**body):
            r = self.client.patch(f"{url}{made['id']}/", body, format="json")
            self.assertEqual(r.status_code, 200, r.content)
            return r.json()

        on = patch(follow_neighbours=True)
        self.assertEqual((on["authorised"], on["authorised_by_name"]), (False, ""))
        self.assertIn("authorised", self.start(409, profile=made["id"])["detail"])
        self.assertTrue(patch(authorisation="Read packages, follow neighbours")["authorised"])
        self.start(profile=made["id"])
        # Unchanged, or switched off: nothing wider, so the statement stands.
        self.assertTrue(patch(follow_neighbours=True)["authorised"])
        self.assertTrue(patch(follow_neighbours=False)["authorised"])
        self.assertTrue(patch(follow_neighbours=True, authorisation="Again")["authorised"])

    def test_switching_it_off_stops_a_waiting_run(self):
        run = self.start()
        InventoryProfile.objects.update(follow_neighbours=False)
        self.assertIsNone(runner.execute(str(run.pk)))
        run.refresh_from_db()
        self.assertEqual(run.status, "skipped")

    def test_an_open_run_leaves_the_profile_free(self):
        self.start()
        with patch("django_rq.get_queue"):
            runner.start(self.profile, user=self.admin)
        self.assertIsNone(InventoryProfile.objects.get(pk=self.profile.pk).last_run_at)

    def test_cancel(self):
        run = self.start()
        url = f"/api/discovery/runs/{run.id}/cancel/"
        self.assertEqual(self.client.post(url).json()["status"], "cancelled")
        self.assertEqual(self.client.post(url).status_code, 409)
        self.assertIsNone(runner.execute(str(run.pk)))
        # While it runs: stops before the next device.
        run = self.start()
        asked = []

        async def read(address, *_a):
            asked.append(address)
            InventoryRun.objects.filter(pk=run.pk)  # (sync ORM is off limits here)
            return {"data": {}, "interfaces": [], "neighbors": [{
                "local_port": "1", "remote_device": "sw2", "remote_caps": ["bridge"],
                "mgmt_addresses": ["10.0.0.2"]}], "neighbors_meta": {"complete": True}}

        real = follow.Walk.onward

        def onward(walk, box, rows):
            self.client.post(f"/api/discovery/runs/{run.id}/cancel/")
            return real(walk, box, rows)

        with patch.object(follow.Walk, "onward", onward):
            runner.execute(str(run.pk), read_box=read)
        run.refresh_from_db()
        self.assertEqual((run.status, asked), ("cancelled", ["10.0.0.1"]))
        self.assertIsNotNone(run.finished_at)
        self.assertEqual(run.counts["ok"], 1)

    def test_it_stops_when_the_right_goes_away(self):
        run = self.start()

        async def read(address, *_a):
            return {"data": {}, "interfaces": [], "neighbors": [{
                "local_port": "1", "remote_device": "sw2", "remote_caps": ["bridge"],
                "mgmt_addresses": ["10.0.0.2"]}], "neighbors_meta": {"complete": True}}

        real = follow.Walk.onward

        def onward(walk, box, rows):
            InventoryProfile.objects.update(enabled=False)
            return real(walk, box, rows)

        with patch.object(follow.Walk, "onward", onward):
            runner.execute(str(run.pk), read_box=read)
        run.refresh_from_db()
        self.assertEqual((run.status, run.errors), ("failed", ["The profile is disabled."]))

    def test_a_dead_run_is_not_running(self):
        run = self.start()
        old = timezone.now() - follow.SILENT_AFTER - timedelta(minutes=1)
        InventoryRun.objects.filter(pk=run.pk).update(status="running", updated_at=old)
        r = self.client.get(f"/api/discovery/runs/{run.id}/").json()
        self.assertEqual((r["status"], r["errors"]), ("failed", [follow.GAVE_UP]))
        self.start()  # and it is no longer in the way
        InventoryRun.objects.filter(status="queued").update(status="running", updated_at=old)
        self.assertEqual(runner.abandon_stale(), 1)

    def test_a_crash_ends_the_run(self):
        run = self.start()
        with patch.object(follow.Walk, "go", side_effect=RuntimeError("x")):
            with self.assertLogs("discovery.follow", "ERROR"), self.assertRaises(RuntimeError):
                runner.execute(str(run.pk))
        run.refresh_from_db()
        self.assertEqual(run.status, "failed")
        run = self.start()
        with patch.object(follow, "Guard", side_effect=RuntimeError("x")):
            with self.assertLogs("discovery.follow", "ERROR"), self.assertRaises(RuntimeError):
                runner.execute(str(run.pk))
        run.refresh_from_db()
        self.assertEqual(run.status, "failed")


class RightsTests(Base):
    def user(self, *, role="editor", scan=True):
        user = User.objects.create_user(f"u{User.objects.count()}", password="x")
        UserProfile.objects.create(user=user).tenants.add(self.tenant)
        assemble_site_role(self.tenant, role, [self.a], user_ids=[user.id], silo=True)
        p = ObjectPermission.objects.create(
            name="disc", object_types=["inventoryprofile"],
            actions=["view", "scan"] if scan else ["view"])
        p.users.add(user)
        p.tenants.add(self.tenant)
        return user

    def test_who_may_start_and_cancel(self):
        run = self.start()
        self.login(self.user(scan=False))
        self.assertIn("profile", self.start(400))
        self.assertEqual(
            self.client.post(f"/api/discovery/runs/{run.id}/cancel/").status_code, 403)
        self.login(self.user(role="viewer"))
        self.assertIn("devices", self.start(400))  # may look at the switch, not poll it
        far = self.device("far", "10.0.0.77", site=self.b)
        self.login(self.user())
        self.assertIn("devices", self.start(400, devices=[str(far.id)]))

    def test_a_hidden_device_stops_the_way_and_stays_hidden(self):
        """sw1 - secret (site B) - sw3: a site A user's run neither reads the
        hidden one nor names it. Another one's run shows them only their part."""
        self.device("secret", "10.0.0.2", site=self.b)
        net = {
            "10.0.0.1": switch(1, neighbour(1, 2, name="secret", ip="10.0.0.2")),
            "10.0.0.2": switch(2, neighbour(2, 3, ip="10.0.0.3"), name="secret"),
            "10.0.0.3": switch(3),
        }
        user = self.user()
        self.login(user)
        run = self.run_(net)
        self.assertEqual(self.net.asked, ["10.0.0.1"])
        self.assertEqual(run.counts["hidden"], 1)
        self.login(self.admin)
        full = self.run_(net)
        self.assertEqual(set(self.results(full)), {"sw1", "secret", "sw3"})
        url = f"/api/discovery/runs/{full.id}/"
        rows = self.client.get(f"{url}hosts/").json()["results"]
        self.assertEqual([(r["step"], r["name"] or r["device"]["name"]) for r in rows],
                         [(0, "sw1"), (1, "secret"), (2, "sw3")])
        self.login(user)
        for path in (url, f"{url}hosts/", f"/api/discovery/runs/{run.id}/hosts/"):
            text = self.client.get(path).content.decode()
            for leak in ("secret", "sw3", "10.0.0.2", "10.0.0.3"):
                self.assertNotIn(leak, text, path)

    def test_the_job_checks_the_starter_again(self):
        user = self.user()
        self.login(user)
        run = self.start()
        ObjectPermission.objects.filter(name="disc").delete()
        self.assertIsNone(runner.execute(str(run.pk)))
        run.refresh_from_db()
        self.assertEqual(run.status, "skipped")


class ListAndAddTests(Base):
    """What a run finds behind an unknown switch, in the list and on the map."""

    def setUp(self):
        super().setUp()
        self.run_({
            "10.0.0.1": switch(1, neighbour(1, 2, ip="10.0.0.2")),
            "10.0.0.2": switch(2, neighbour(2, 3, ip="10.0.0.3", their="Gi1/0/8")),
            "10.0.0.3": switch(3, ip="10.0.0.3"),
        })
        self.sw2 = NetworkNeighbor.objects.get(name="sw2")
        self.sw3 = NetworkNeighbor.objects.get(name="sw3")

    def add(self, n, code=201, **connection):
        r = self.client.post(f"/api/monitoring/neighbors/{n.id}/add/", {
            "name": n.name, "site_id": str(self.a.id), "device_type_id": None,
            "connection": {"port": n.remote_port_id, "address": "", **connection},
        }, format="json")
        self.assertEqual(r.status_code, code, r.content)
        return r.json()

    def test_the_list_and_the_map(self):
        rows = self.client.get("/api/monitoring/neighbors/").json()["results"]
        by = {r["name"]: r for r in rows}
        self.assertIsNone(by["sw2"]["seen_by"])
        self.assertEqual(by["sw3"]["seen_by"], {"id": str(self.sw2.id), "label": "sw2"})
        self.assertEqual((by["sw3"]["device"]["name"], by["sw3"]["port_name"]), ("sw1", "Gi1/0/2"))
        data = self.client.get("/api/monitoring/topology/unknown-neighbors/").json()
        ends = {(e["source"], e["target"]) for e in data["edges"]}
        self.assertIn((f"unknown:{self.sw2.remote_key}", f"unknown:{self.sw3.remote_key}"), ends)

    def test_a_regular_poll_leaves_them(self):
        from monitoring.models import DeviceSnmp
        from monitoring.neighbors import record_neighbors

        row = {"local_port": "Gi1/0/1", "remote_device": "sw2", "remote_mac": self.sw2.mac}
        state = DeviceSnmp(tenant=self.tenant, device=self.sw1)
        record_neighbors(state, {"neighbors": [row], "neighbors_meta": {"complete": True}})
        self.assertTrue(NetworkNeighbor.objects.filter(pk=self.sw3.pk, gone_at=None).exists())
        record_neighbors(state, {"neighbors": [], "neighbors_meta": {"complete": True}})
        self.assertFalse(NetworkNeighbor.objects.filter(gone_at=None).exists())

    def test_the_far_one_first_has_no_cable(self):
        p = self.client.get(f"/api/monitoring/neighbors/{self.sw3.id}/").json()["prefill"]
        self.assertEqual((p["cable"], p["cable_note"]), (False, "The switch it is on is not documented yet."))
        self.assertIn("cable", self.add(self.sw3, 400, cable=True))
        self.add(self.sw3)

    def test_adding_the_near_one_moves_the_far_one_onto_it(self):
        made = self.add(self.sw2, cable=True)
        self.sw3.refresh_from_db()
        self.assertEqual((str(self.sw3.device_id), self.sw3.seen_by, self.sw3.port_key),
                         (made["id"], None, "gi1/0/2"))
        self.add(self.sw3, cable=True)
        ends = {t.interface.device.name for t in Device.objects.get(
            name="sw3").interfaces.get().terminations.get().cable.terminations.all()}
        self.assertEqual(ends, {"sw2", "sw3"})

    def test_a_stack_member_takes_them_too(self):
        vc = VirtualChassis.objects.create(tenant=self.tenant, name="vc")
        self.device("other", virtual_chassis=vc, vc_position=1)
        Device.objects.create(tenant=self.tenant, name="sw2", site=self.a, virtual_chassis=vc,
                              vc_position=2)
        cache.clear()
        self.client.get("/api/monitoring/neighbors/")
        self.sw3.refresh_from_db()
        self.assertIsNone(self.sw3.seen_by)
