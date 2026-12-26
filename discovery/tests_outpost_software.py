"""The host an Outpost runs on, proposed as having it installed: by the address
it calls from, only when that is clear, and its version follows."""
from __future__ import annotations

from unittest import mock

from django.core.cache import cache
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone

from api.models import VRF, Application, InstalledSoftware, IPAddress, Prefix
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission
from compliance.models import EolProduct, EolSettings
from integrations.models import IntegrationSettings
from monitoring.models import MonitoringEngine

from . import outpost_findings, software
from .models import AcceptedFinding, HostOsFact, HostPackage, InventoryFindingDecision
from .tests_accepting import ACCEPT, BACK, LIST, AcceptBase

IGNORE = "/api/discovery/findings/ignore/"
HELLO = "/api/outpost/hello/"


class OutpostCase(AcceptBase):
    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.engine = self.outpost("site-a", "10.0.0.1", hostname="a.example.com")
        self.fid = f"software:outpost:device:{self.a.pk}"

    def outpost(self, name, ip, *, tenant=None, version="0.10.1", hostname="", **kw):
        return MonitoringEngine.objects.create(
            tenant=tenant or self.tenant, name=name, slug=name, **{
                "kind": MonitoringEngine.REMOTE, "agent_version": version, "agent_ip": ip,
                "agent_hostname": hostname, "last_seen_at": timezone.now(),
                "token": {"secret": f"tok-{name}"}, **kw})

    def hello(self, version, engine=None, addr="10.0.0.1", **headers):
        body = {"version": version, "hostname": "a", "ip": "10.0.0.2"}
        r = self.client.post(
            HELLO, body, format="json", REMOTE_ADDR=addr,
            HTTP_AUTHORIZATION=f"Bearer {(engine or self.engine).token['secret']}", **headers)
        self.assertEqual(r.status_code, 200, r.data)

    def outposts(self, **params):
        return {i: f for i, f in self.found(**params).items() if "outpost" in f}

    def accepted(self):
        return self.post(ACCEPT, [self.fid])["created"][0]


class FindingTests(OutpostCase):
    def test_the_host_with_its_address(self):
        rows = self.outposts()
        self.assertEqual(list(rows), [self.fid])
        row = rows[self.fid]
        self.assertEqual(row["title"], "Add Danbyte Outpost 0.10.1 to a")
        self.assertEqual((row["kind"], row["place"], row["confidence"], row["can_accept"]),
                         ("software", "software", "high", True))
        self.assertEqual(row["proposal"]["version"], "0.10.1")
        self.assertIsNone(row["proposal"]["application"])
        self.assertEqual(list(self.outposts(device=self.a.pk)), [self.fid])
        self.assertEqual(self.outposts(device=self.b.pk), {})
        self.assertEqual(self.outposts(virtual_machine=self.b.pk), {})
        self.assertEqual(self.outposts(ip_address=self.a.primary_ip_id), {})

    def test_a_vm(self):
        vm = self.host("vm", "10.0.0.9", vm=True, cred=None, key=False)
        self.outpost("site-b", "10.0.0.9", hostname="other")
        row = self.outposts(virtual_machine=vm.pk)[f"software:outpost:virtual_machine:{vm.pk}"]
        # The address may be a router's: the name says otherwise.
        self.assertEqual(row["confidence"], "medium")

    def test_a_name_with_a_space_is_the_host_name_with_a_dash(self):
        from .outpost_findings import _short

        for name in ("Danbyte Testing", "danbyte_testing", "DANBYTE-TESTING.example.com"):
            self.assertEqual(_short(name), "danbyte-testing")
        self.assertEqual(_short("  "), "")

    def test_what_is_no_outpost_or_not_seen(self):
        M = MonitoringEngine
        for kw in ({"kind": M.LOCAL}, {"kind": "zabbix"}, {"enabled": False},
                   {"last_seen_at": None}, {"agent_version": ""}, {"agent_ip": ""},
                   {"agent_ip": "127.0.0.1"}, {"agent_ip": "no address"},
                   {"agent_ip": "10.0.0.77"}, {"transport": M.SSH}):
            with self.subTest(kw):
                self.engine.refresh_from_db()
                before = {k: getattr(self.engine, k) for k in kw}
                M.objects.filter(pk=self.engine.pk).update(**kw)
                self.assertEqual(self.outposts(), {})
                M.objects.filter(pk=self.engine.pk).update(**before)
        self.assertEqual(len(self.outposts()), 1)

    def test_not_when_two_call_from_one_address(self):
        two = self.outpost("site-b", "10.0.0.1")
        self.assertEqual(self.outposts(), {})
        # One that is switched off does not count.
        MonitoringEngine.objects.filter(pk=two.pk).update(enabled=False)
        self.assertEqual(len(self.outposts()), 1)

    def test_not_when_two_hosts_have_the_address(self):
        vrf = VRF.objects.create(tenant=self.tenant, name="red")
        ip = IPAddress.objects.create(tenant=self.tenant, ip_address="10.0.0.1", vrf=vrf,
                                      assigned_device=self.a, prefix=Prefix.objects.create(
                                          tenant=self.tenant, cidr="10.0.0.0/24", vrf=vrf))
        self.assertEqual(len(self.outposts()), 1)
        IPAddress.objects.filter(pk=ip.pk).update(assigned_device=self.b)
        self.assertEqual(self.outposts(), {})

    def test_another_tenants_host_is_not_matched(self):
        self.host("theirs", "10.0.0.50", tenant=self.other, cred=None, key=False)
        self.outpost("site-b", "10.0.0.50")
        self.outpost("site-c", "10.0.0.1", tenant=self.other)
        self.assertEqual(list(self.outposts()), [self.fid])

    def test_rights(self):
        self.outpost("site-b", "10.0.0.2")
        user = self.member("eye", {"ipaddress": ["view"], "device": ["view"]})
        self.assertEqual(self.outposts(), {})
        self.assertEqual(self.post(ACCEPT, [self.fid])["created"], [])
        # What they may see, by site.
        user = self.member("hq", {"device": ["view"], "installedsoftware": ["view"]},
                           sites=[self.site])
        self.assertEqual([r["can_accept"] for r in self.outposts().values()], [False])
        self.assertIn("permission", self.post(IGNORE, [self.fid])["refused"][0]["reason"])
        add = ObjectPermission.objects.create(
            name="add", object_types=["installedsoftware"], actions=["add", "delete"])
        add.users.add(user)
        add.tenants.add(self.tenant)
        add.sites.add(self.site)
        refused = self.post(ACCEPT, [self.fid])["refused"]
        self.assertIn("add the application Danbyte Outpost", refused[0]["reason"])
        other = f"software:outpost:device:{self.b.pk}"
        self.assertEqual(self.post(ACCEPT, [other])["refused"][0]["reason"], "Not found.")
        Application.objects.create(tenant=self.tenant, name="danbyte outpost", slug="dbo")
        made = self.accepted()
        # Taken back without any right on addresses.
        self.assertEqual(self.post(BACK, [made["accepted"]])["done"], [made["accepted"]])

    def test_a_fixed_number_of_queries_and_one_without_outposts(self):
        def count():
            with CaptureQueriesContext(connection) as ctx:
                self.client.get(LIST)
            return len(ctx)
        count()
        one = count()
        for n in range(20, 30):
            self.host(f"h{n}", f"10.0.0.{n}", cred=None, key=False)
            self.outpost(f"o{n}", f"10.0.0.{n}")
        self.assertEqual(len(self.outposts()), 11)
        self.assertEqual(count(), one)
        MonitoringEngine.objects.all().delete()
        with self.assertNumQueries(1):
            self.assertEqual(outpost_findings.hosts(self.tenant.pk), {})


class AcceptTests(OutpostCase):
    def test_accept_and_undo(self):
        out = self.accepted()
        inst = InstalledSoftware.objects.get()
        self.assertEqual(
            (inst.application.name, inst.version, inst.source, inst.version_source, inst.device),
            ("Danbyte Outpost", "0.10.1", "discovery", "outpost", self.a))
        self.assertIsNotNone(inst.last_seen)
        self.assertEqual(self.outposts(), {})
        back = self.post(BACK, [out["accepted"]])
        self.assertEqual((back["done"], back["refused"]), ([out["accepted"]], []))
        self.assertFalse(Application.objects.exists())
        # Taken back is a no, until it is shown again.
        self.assertEqual(self.outposts(), {})
        self.assertTrue(self.outposts(ignored="true")[self.fid]["ignored"])
        self.post(IGNORE, [self.fid], ignore=False)
        self.assertEqual(list(self.outposts()), [self.fid])

    def test_ignore(self):
        self.assertEqual(self.post(IGNORE, [self.fid])["done"], [self.fid])
        self.assertEqual(InventoryFindingDecision.objects.get().key, self.fid)
        # Also with the next version.
        self.hello("0.11.0")
        self.assertEqual(self.outposts(), {})

    def test_one_application_and_only_where_it_is_missing(self):
        self.outpost("site-b", "10.0.0.2")
        self.post(ACCEPT, list(self.outposts()))
        self.assertEqual(Application.objects.count(), 1)
        self.assertEqual(InstalledSoftware.objects.count(), 2)
        # Renamed, it is still the one.
        Application.objects.update(name="Collector", slug="collector")
        self.assertEqual(self.outposts(), {})

    def test_not_where_somebody_recorded_it(self):
        app = Application.objects.create(tenant=self.tenant, name="Danbyte Outpost",
                                         slug="danbyte-outpost")
        InstalledSoftware.objects.create(tenant=self.tenant, application=app, device=self.a,
                                         version="0.9")
        self.assertEqual(self.outposts(), {})
        self.hello("0.11.0")
        self.assertEqual(InstalledSoftware.objects.get().version, "0.9")

    def test_its_end_of_life_product(self):
        EolSettings.objects.update_or_create(pk=1, defaults={"enabled": True})
        for name in ("danbyte", "danbyte-outpost"):
            EolProduct.objects.create(
                source="custom", tenant=self.tenant, name=name, label=name,
                releases=[{"name": "0.10", "eol_date": "2030-01-01"}])
        self.accepted()
        self.assertEqual(Application.objects.get().eol_product, "danbyte-outpost")
        self.assertEqual(InstalledSoftware.objects.get().cycle, "0.10")

    def test_a_package_read_of_the_host_leaves_it(self):
        self.accepted()
        now = timezone.now()
        HostOsFact.objects.create(tenant=self.tenant, device=self.a, os_id="debian",
                                  version_id="13", collected_at=now)
        HostPackage.objects.create(tenant=self.tenant, device=self.a, purl_type="deb",
                                   namespace="debian", name="nginx", version="1.28",
                                   first_seen=now, last_seen=now)
        software.sync_installs(self.tenant, {"device": [self.a.pk], "virtual_machine": []})
        self.assertEqual(InstalledSoftware.objects.get().version, "0.10.1")


class FollowTests(OutpostCase):
    def version(self):
        return InstalledSoftware.objects.get().version

    def test_the_address_is_the_connections(self):
        self.hello("0.10.1")
        self.engine.refresh_from_db()
        self.assertEqual(self.engine.agent_ip, "10.0.0.1")
        # Only what our own proxy added counts.
        self.hello("0.10.1", addr="127.0.0.1", HTTP_X_FORWARDED_FOR="10.0.0.2, 10.0.0.1")
        self.engine.refresh_from_db()
        self.assertEqual(self.engine.agent_ip, "10.0.0.1")

    def test_an_upgrade_is_followed_and_can_be_taken_back(self):
        out = self.accepted()
        self.hello("0.11.0")
        self.assertEqual(self.version(), "0.11.0")
        entry = ChangeLogEntry.objects.filter(
            object_id=str(InstalledSoftware.objects.get().pk)).order_by("-timestamp").first()
        self.assertEqual(entry.cause, "The Outpost has another version")
        self.assertEqual(InstalledSoftware.objects.get().version_source, "outpost")
        self.assertEqual(self.post(BACK, [out["accepted"]])["refused"], [])
        self.assertFalse(InstalledSoftware.objects.exists())

    def test_a_typed_version_stays(self):
        self.accepted()
        inst = InstalledSoftware.objects.get()
        inst.version = "0.10.1-custom"
        inst.save()
        self.hello("0.11.0")
        self.assertEqual(self.version(), "0.10.1-custom")

    def test_the_new_version_is_there_already(self):
        self.accepted()
        inst = InstalledSoftware.objects.get()
        InstalledSoftware.objects.create(tenant=self.tenant, application=inst.application,
                                         device=self.a, version="0.11.0")
        self.hello("0.11.0")
        self.assertEqual(set(InstalledSoftware.objects.values_list("version", flat=True)),
                         {"0.10.1", "0.11.0"})

    def test_only_looked_at_when_something_changed(self):
        self.accepted()
        with mock.patch.object(outpost_findings, "_follow") as follow:
            for version, addr, calls in (("0.10.1", "10.0.0.1", 1), ("0.10.1", "10.0.0.1", 1),
                                         ("0.11.0", "10.0.0.1", 2), ("0.11.0", "10.0.0.1", 2),
                                         ("0.11.0", "10.0.0.3", 3)):
                self.hello(version, addr=addr)
                self.assertEqual(follow.call_count, calls)

    def test_a_failure_does_not_stop_the_outpost(self):
        with mock.patch.object(outpost_findings, "_follow", side_effect=RuntimeError), \
                self.assertLogs("danbyte.discovery", "ERROR"):
            self.hello("0.11.0")

    def test_the_install_stays_without_the_outpost(self):
        self.accepted()
        self.engine.delete()
        self.assertEqual(self.version(), "0.10.1")
        self.assertEqual(AcceptedFinding.objects.count(), 1)

    def test_nothing_while_discovery_is_off(self):
        IntegrationSettings.objects.update(discovery_enabled=False)
        self.assertEqual(self.client.get(LIST).status_code, 404)
