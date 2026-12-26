"""Datalix sync against a stand-in written from the published API description.
No test talks to Datalix."""
from __future__ import annotations

import json
from datetime import timedelta
from unittest import mock

import requests
from django.contrib.auth.models import User
from django.core import serializers as dump
from django.test import SimpleTestCase, TestCase
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import (
    Cluster,
    ClusterType,
    Device,
    IPAddress,
    Location,
    LocationType,
    Platform,
    Prefix,
    Site,
    Status,
    VirtualMachine,
)
from api.status_registry import seed_builtin_statuses
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant
from core.tests_sync_lanes import lanes

from . import datalix_client as dc
from . import sync_tasks
from .models import IntegrationSettings, VirtChange, VirtGuest, VirtualizationSource
from .tests_datalix_fake import (
    CONSOLE,
    KEY,
    ROOT_PASSWORD,
    SHARED,
    FakeDatalix,
    account,
    uid,
)
from .tests_servicenow import PUBLIC_IP, resolves_to
from .virt_client import VirtAPIError

HTML = "<!DOCTYPE html><html><body>Login</body></html>"


class ReadingTests(SimpleTestCase):
    def test_what_counts_as_a_server(self):
        for product, kind in (("KVM Server", "kvm"), ("Dedicated Server", "dedicated"),
                              ("Dedizierter Server", "dedicated"), ("Gameserver", ""),
                              ("Webspace", ""), ("Nextcloud", "")):
            self.assertEqual(dc.kind_of(product), kind, product)

    def test_addresses(self):
        got = dc.addresses({"ipv4": {"0": {"ip": "192.0.2.5", "gw": "192.0.2.1",
                                           "netmask": "255.255.255.0"},
                                     "2": {"ip": "192.0.2.6", "gw": None, "netmask": "0.0.0.0"},
                                     "3": {"ip": None}},
                            "ipv6": [{"subnet": "2a0c:520:1:30:0:0:0:0/64",
                                      "gw": "2a0c:520:1:30::1", "firstip": "2a0c:520:1:30::2"},
                                     {"subnet": "::/0"}]})
        self.assertEqual(got["ips"], ["192.0.2.5", "192.0.2.6", "2a0c:520:1:30::2"])
        self.assertEqual(got["prefixes"], [
            {"cidr": "192.0.2.0/24", "gateway": "192.0.2.1"},
            {"cidr": "2a0c:520:1:30::/64", "gateway": "2a0c:520:1:30::1"}])
        self.assertEqual(got["odd"], ["an IPv4 address", "::/0"])

    def test_half_an_answer_is_no_answer(self):
        for data in (None, [], {}, {"ipv4": []}, {"ipv4": [], "ipv6": "none"},
                     {"ipv4": ["1.2.3.4"], "ipv6": []}, {"error": "busy"}):
            with self.subTest(data=data), self.assertRaises(VirtAPIError):
                dc.addresses(data)

    def test_keys(self):
        self.assertTrue(dc.valid_key(KEY))
        for bad in ("", None, "a b", "a\nX-Other: 1", "nøgle"):
            self.assertFalse(dc.valid_key(bad))

    def test_secrets_are_dropped_as_the_answer_is_parsed(self):
        names = ("password", "rootPassword", "passwd", "user", "username", "token", "api_key",
                 "consolelink", "novnc", "vncticket", "encryption_key", "keys", "supportpin",
                 "client_secret", "loginurl")
        got = dc.parse(json.dumps({
            "product": {n: "s3cret" for n in names} | {
                "hostname": "a", "empty": None, "mac": "b", "packet": "c"},
            "list": [{"password": {"deep": "s3cret"}}]}).encode())
        self.assertNotIn("s3cret", repr(got))
        self.assertTrue(all(got["product"][n] is dc.HIDDEN for n in names))
        self.assertEqual({k: got["product"][k] for k in ("hostname", "mac", "packet")},
                         {"hostname": "a", "mac": "b", "packet": "c"})


class OnlyReadingTests(TestCase):
    """Read-only is what the client can do, not what the callers happen to."""

    def send(self, method, template, ext_id=""):
        fake = account()
        source = VirtualizationSource(credentials={"secret": KEY})
        with resolves_to(PUBLIC_IP), fake.patch(), dc.DatalixClient(source) as client:
            try:
                client._send(method, template, ext_id)
            finally:
                self.sent = fake.sent

    def test_the_list_is_exactly_this(self):
        self.assertEqual(dc.PATHS, {
            "/service/list", "/service/{id}", "/service/{id}/ip",
            "/kvmserver/packet/{id}", "/dedicated/packet/{id}"})

    def test_no_other_method_leaves(self):
        for method in ("POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "get", ""):
            for template in dc.PATHS:
                with self.subTest(method=method, template=template):
                    with self.assertRaises(ValueError):
                        self.send(method, template, uid(1) if "{id}" in template else "")
                    self.assertEqual(self.sent, [])

    def test_a_get_that_does_something_never_leaves(self):
        for call in ("start", "stop", "shutdown", "restart", "reset", "novncdata",
                     "websockettoken", "plesklogin", "keys", "sshkeys", "iam/users", "backup",
                     "backup/7/files", "file/unzip", "file/getuploadlink", "os", "hardware"):
            for template, ext_id in ((f"/service/{{id}}/{call}", uid(1)),
                                     (f"/service/{uid(1)}/{call}", ""),
                                     ("/service/{id}", f"{uid(1)}/{call}"),
                                     ("/service/{id}", f"{uid(1)}%2F{call}")):
                with self.subTest(template=template, ext_id=ext_id):
                    with self.assertRaises(ValueError):
                        self.send("GET", template, ext_id)
                    self.assertEqual(self.sent, [])

    def test_odd_ids_never_leave(self):
        for ext_id in ("", "..", "../user", "a?b=c", "a#b", "a b", "list/x", "x" * 65):
            with self.subTest(ext_id=ext_id):
                with self.assertRaises(ValueError):
                    self.send("GET", "/service/{id}", ext_id)
                self.assertEqual(self.sent, [])
        self.send("GET", "/service/{id}", uid(1))
        self.assertEqual(len(self.sent), 1)


class ClientTests(TestCase):
    def read(self, fake, *, key=KEY, patient=True, chosen=None, fn=None):
        source = VirtualizationSource(credentials={"secret": key})
        chosen = {s["id"] for s in fake.services} if chosen is None else chosen
        with resolves_to(PUBLIC_IP), fake.patch(), \
                dc.DatalixClient(source, patient=patient) as client:
            self.slept = []
            client._sleep = self.slept.append
            return (fn or (lambda c: c.read(chosen)))(client)

    def fails(self, fake, text, **kw):
        with self.assertRaises(VirtAPIError) as caught:
            self.read(fake, **kw)
        self.assertIn(text, str(caught.exception))
        self.assertNotIn(KEY, str(caught.exception))
        return str(caught.exception)

    def test_the_whole_account(self):
        listed, servers = self.read(account())
        self.assertEqual(len(listed), 9)
        self.assertEqual([s["name"] for s in servers], [
            "web-01", "db-01", "Mail & Groupware", "staging.example.net", "old-shop",
            "root-01", "root-02"])
        web, stopped, expired = servers[0], servers[3], servers[4]
        self.assertEqual((web["cores"], web["memory_mb"], web["disk_mb"], web["mac"]),
                         (4, 8192, 51200, "4a:63:06:6d:02:01"))
        self.assertEqual((web["city"], web["center"], web["at_cluster"], web["at_host"]),
                         ("Frankfurt am Main", "Cogent DC", "Old Xeon v2", "vhost16"))
        self.assertEqual({k: v for k, v in web["facts"].items() if k != "expires"}, {
            "node": "vhost16", "cluster": "Old Xeon v2", "cputype": "IvyBridge",
            "ostype": "Debian 12", "hostname": "v1001.example.net", "proxmoxid": 1001,
            "location": "Cogent DC - Frankfurt am Main - Germany", "uplink": 1000,
            "mitigation": "AS203446 SmartMitigate", "maxuplink": 10000, "port": 22,
            "autorenew": True})
        self.assertEqual((stopped["status"], expired["status"]), ("stopped", "expired"))
        for secret in (ROOT_PASSWORD, CONSOLE):
            self.assertNotIn(secret, json.dumps([listed, servers]))

    def test_only_chosen_services_are_asked_about(self):
        fake = account()
        listed, servers = self.read(fake, chosen={fake.web, fake.root2, fake.game})
        self.assertEqual((len(listed), len(servers)), (9, 2))
        self.assertEqual(fake.asked(), {fake.web, fake.root2})
        fake.sent.clear()
        self.read(fake, chosen=set())
        self.assertEqual([s.path for s in fake.sent], ["/v1/service/list"])

    def test_the_key_is_never_in_an_address(self):
        fake = account()
        self.read(fake)
        self.assertEqual({s.method for s in fake.sent}, {"GET"})
        self.assertEqual({s.query for s in fake.sent}, {""})
        self.assertEqual({s.headers["Host"] for s in fake.sent}, {dc.HOST})
        self.assertFalse([s for s in fake.sent if KEY in s.path])

    def test_a_wrong_key(self):
        self.assertIn("Invalid session", self.fails(account(), "refused the API key", key="wrong"))
        fake = account()
        self.fails(fake, "no usable API key", key="line\nbreak")
        self.assertEqual(fake.sent, [])

    def test_errors_say_what_they_are_without_the_key(self):
        for answer, text in (
            ((403, {}, {"error": "read-only"}), "may not read"),
            ((500, {}, {"error": f"Not Found token={KEY}"}), "HTTP 500"),
            ((200, {}, HTML), "isn't from a Datalix API"),
            ((200, {}, "{oops"), "isn't from a Datalix API"),
            ((200, {}, {}), "isn't from a Datalix API"),
            ((200, {}, {"error": "busy"}), "isn't from a Datalix API"),
            ((200, {}, [{"foo": 1}]), "isn't from a Datalix API"),
            ((302, {"Location": "https://evil.example"}, ""), "redirect"),
            (requests.exceptions.SSLError(KEY), "certificate"),
            (requests.exceptions.ConnectionError(KEY), "could not be reached"),
            (requests.exceptions.ReadTimeout(KEY), "in time"),
        ):
            with self.subTest(text=text, answer=answer):
                self.fails(account(answers={"/service/list": answer}), text)

    def test_too_large(self):
        with mock.patch.object(dc, "MAX_BYTES", 100):
            self.fails(account(), "too large")

    def test_a_private_address_is_refused(self):
        source = VirtualizationSource(credentials={"secret": KEY})
        with resolves_to("10.0.0.1"), account().patch(), dc.DatalixClient(source) as client, \
                self.assertRaises(VirtAPIError):
            client.services()

    def test_one_unreadable_server_stops_the_read(self):
        fake = account()
        for path in (f"/service/{fake.db}", f"/service/{fake.db}/ip"):
            for body in ({"error": "x"}, HTML, {"product": None}):
                with self.subTest(path=path, body=body):
                    fake.answers = {path: (200, {}, body)}
                    self.assertIn("db-01", self.fails(fake, "Nothing was changed"))

    def test_the_limit_is_waited_out(self):
        fake = account(limits={3}, retry_after="7")
        self.assertEqual(len(self.read(fake)[1]), 7)
        self.assertEqual(self.slept, [7])
        self.assertEqual(len(self.read(account(limits={2}))[1]), 7)
        self.assertEqual(self.slept, [dc.LIMIT_WAIT])

    def test_a_limit_that_stays_ends_the_run(self):
        self.fails(account(limits=range(1, 99)), "request limit")
        self.assertEqual(len(self.slept), dc.MAX_WAITS)
        self.fails(account(limits={1}), "request limit", patient=False)
        self.assertEqual(self.slept, [])
        self.fails(account(limits={1}, retry_after="9000"), "request limit")

    def test_it_stays_under_the_documented_limit(self):
        fake, now = FakeDatalix(), [1000.0]
        for n in range(70):
            fake.add(f"vm-{n}", v4=[(f"203.0.113.{n + 10}", *SHARED)])
        at: dict = {}
        real = fake.answer

        def answer(method, path, query, headers):
            route = "ip" if path.endswith("/ip") else path.split("/")[2]
            at.setdefault(route, []).append(now[0])
            now[0] += 0.05
            return real(method, path, query, headers)

        fake.answer = answer

        def read(client):
            client._deadline = now[0] + dc.RUN_BUDGET
            client._sleep = lambda s: now.__setitem__(0, now[0] + s)
            return client.read({s["id"] for s in fake.services})

        with mock.patch.object(dc.time, "monotonic", lambda: now[0]):
            self.assertEqual(len(self.read(fake, fn=read)[1]), 70)
        every = sorted(t for times in at.values() for t in times)
        for times, most in [*((t, 30) for t in at.values()), (every, 240)]:
            for start in times:
                self.assertLessEqual(sum(start <= t < start + 60 for t in times), most)

    def test_the_package_is_only_asked_for_a_place_the_service_does_not_name(self):
        fake = account()
        self.read(fake)
        self.assertFalse([c for c in fake.sent if "packet" in c.path])
        fake.products[fake.web]["location"] = None
        row = self.read(fake)[1][0]
        self.assertEqual((row["city"], row["center"]), ("Frankfurt am Main", "Equinix FR5"))
        fake.products[fake.web]["packet"] = uid(404)
        self.assertEqual(self.read(fake)[1][0]["city"], "")

    def test_it_tells_how_far_it_is(self):
        fake, seen = account(), []
        self.read(fake, fn=lambda c: c.read({fake.web, fake.db}, lambda *a: seen.append(a)))
        self.assertEqual(seen, [(1, 2), (2, 2)])


class SyncCase(APITestCase):
    MODE = "review"

    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.other = Tenant.objects.create(org=org, name="T2", slug="t2")
        for t in (self.tenant, self.other):
            seed_builtin_statuses(t)
            IntegrationSettings.objects.create(tenant=t, virt_datalix_enabled=True)
        self.site = Site.objects.create(tenant=self.tenant, name="Frankfurt")
        self.away = Site.objects.create(tenant=self.tenant, name="Aarhus")
        self.source = VirtualizationSource.objects.create(
            tenant=self.tenant, name="Datalix", kind="datalix", host=dc.HOST, port=443,
            verify_ssl=True, credentials={"secret": KEY}, site=self.site, sync_mode=self.MODE)
        self.url = f"/api/virtualization-sources/{self.source.pk}/"
        self.fake = account()
        self.boss = User.objects.create_superuser("boss", "b@x.y", "pw")
        self.sign_in(self.boss)
        self.look()
        self.choose(self.fake.servers)

    def sign_in(self, user, tenant=None):
        self.client.force_login(user)
        session = self.client.session
        session["current_tenant_id"] = str((tenant or self.tenant).pk)
        session.save()

    def person(self, name, types, actions=("view", "add", "change"), sites=()):
        user = User.objects.create_user(name)
        UserProfile.objects.create(user=user).tenants.add(self.tenant)
        grant = ObjectPermission.objects.create(
            name=name, object_types=list(types), actions=list(actions))
        grant.users.add(user)
        grant.tenants.add(self.tenant)
        if sites:
            grant.sites.add(*sites)
        return user

    def look(self):
        """What the page does first: test the key, which lists the account."""
        with resolves_to(PUBLIC_IP), self.fake.patch():
            return self.client.post(f"{self.url}test/")

    def choose(self, ids):
        r = self.client.post(f"{self.url}services/", {"chosen": list(ids)}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        return r.data["results"]

    def sync(self, fail=False):
        with resolves_to(PUBLIC_IP), self.fake.patch(), \
                mock.patch.object(dc.DatalixClient, "_sleep", lambda *a: None):
            got = sync_tasks.run_virt_sync(str(self.source.pk))
        self.source.refresh_from_db()
        (self.assertIn if fail else self.assertNotIn)("error", got, got)
        return got

    def change(self, kind, name):
        return next(c for c in VirtChange.objects.filter(kind=kind) if (
            c.detail.get("name") or (c.vm or c.device).name) == name)

    def accept(self, change, status=200, **body):
        r = self.client.post(f"/api/virt-changes/{change.pk}/accept/", body, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.data

    def accept_all(self):
        for c in VirtChange.objects.order_by("kind"):
            self.accept(c, **({"device_id": None} if c.kind == "match_device" else {}))

    def logged(self) -> int:
        """Change-log entries, but for the source's own "last sync"."""
        return ChangeLogEntry.objects.exclude(
            object_type="integrations.virtualizationsource").count()

    def everything(self) -> str:
        rows = [*VirtChange.objects.all(), *VirtGuest.objects.all(), *Device.objects.all(),
                *VirtualMachine.objects.all(), *Prefix.objects.all(), *IPAddress.objects.all()]
        return dump.serialize("json", rows)


class ChoosingTests(SyncCase):
    def setUp(self):
        super().setUp()
        VirtualizationSource.objects.update(services=[])
        self.fake.sent.clear()

    def test_nothing_is_chosen_until_somebody_looked(self):
        self.sync()
        self.assertEqual([s.path for s in self.fake.sent], ["/v1/service/list"])
        rows = self.client.get(f"{self.url}services/").data["results"]
        self.assertEqual([(r["chosen"], r["state"]) for r in rows],
                         [(None, "off")] * 7 + [(None, "other")] * 2)
        self.assertEqual(rows[2]["name"], "Mail & Groupware")
        self.sync()
        self.assertEqual(self.fake.asked(), set())
        self.assertFalse(VirtGuest.objects.exists())

    def test_only_the_chosen_one_is_read(self):
        self.look()
        self.choose([self.fake.web])
        self.sync()
        self.assertEqual(self.fake.asked(), {self.fake.web})
        self.assertEqual(VirtChange.objects.get().detail["name"], "web-01")
        source = self.client.get(self.url).data
        self.assertEqual((source["services_chosen"], source["services_new"]), (1, 0))

    def test_a_new_service_waits_for_an_answer(self):
        self.look()
        self.choose([self.fake.web])
        late = self.fake.add("late", v4=[("203.0.113.99", *SHARED)])
        self.sync()
        self.assertNotIn(late, self.fake.asked())
        self.assertEqual(self.client.get(self.url).data["services_new"], 1)

    def test_a_service_that_turned_up_meanwhile_stays_undecided(self):
        self.look()
        r = self.client.post(f"{self.url}services/", {
            "chosen": [self.fake.web], "seen": [self.fake.web, self.fake.db]}, format="json")
        said = {s["id"]: s["chosen"] for s in r.data["results"]}
        self.assertEqual([said[i] for i in (self.fake.web, self.fake.db, self.fake.root1)],
                         [True, False, None])

    def test_what_can_be_chosen(self):
        self.look()
        for chosen in ("x", None, [1], [uid(999)], [self.fake.game]):
            r = self.client.post(f"{self.url}services/", {"chosen": chosen}, format="json")
            self.assertEqual((r.status_code, list(r.data)), (400, ["chosen"]), chosen)

    def test_the_change_log_says_that_the_choice_changed(self):
        self.look()
        self.choose([self.fake.web])
        entry = ChangeLogEntry.objects.filter(
            object_type="integrations.virtualizationsource").order_by("-timestamp").first()
        self.assertEqual((list(entry.changes), entry.user_name), (["services"], "boss"))

    def test_letting_go_of_a_server_keeps_its_record(self):
        self.look()
        self.choose(self.fake.servers)
        self.sync()
        self.accept_all()
        self.choose([self.fake.db])
        self.fake.sent.clear()
        self.sync()
        self.assertEqual(self.fake.asked(), {self.fake.db})
        self.assertEqual(VirtGuest.objects.get().vm.name, "db-01")
        self.assertFalse(VirtChange.objects.exists())
        self.assertEqual((VirtualMachine.objects.count(), Device.objects.count()), (5, 2))

    def test_choosing_takes_the_right_to_change_the_source(self):
        self.look()
        self.sign_in(self.person("reader", ["virtualizationsource"], actions=["view"]))
        self.assertEqual(self.client.get(f"{self.url}services/").status_code, 200)
        for call in ("services", "test", "sync"):
            self.assertEqual(self.client.post(f"{self.url}{call}/", {"chosen": []},
                                              format="json").status_code, 403)
        self.assertEqual(self.client.get(f"{self.url}diagnostics/").status_code, 403)


class ReviewTests(SyncCase):
    def test_nothing_happens_before_somebody_accepts(self):
        self.sync()
        self.assertEqual(self.source.last_sync_status, "ok")
        kinds = sorted(VirtChange.objects.values_list("kind", flat=True))
        self.assertEqual(kinds, ["new_device"] * 2 + ["new_guest"] * 5)
        for model in (VirtualMachine, Device, Prefix, IPAddress, Cluster):
            self.assertFalse(model.objects.exists(), model)

    def test_accepting_a_vm_brings_everything_with_it(self):
        self.sync()
        self.accept(self.change("new_guest", "web-01"))
        vm = VirtualMachine.objects.get()
        self.assertEqual((vm.name, vm.vcpus, vm.memory_mb, vm.disk_gb, vm.site, vm.cluster.name,
                          vm.status.slug, vm.platform),
                         ("web-01", 4, 8192, 50, self.site, "Datalix", "active", None))
        self.assertEqual(vm.cluster.type.name, "Datalix")
        self.assertEqual(set(vm.ip_addresses.values_list("ip_address", flat=True)),
                         {"203.0.113.10", "2001:db8:10:1::2"})
        self.assertEqual(vm.primary_ip.ip_address, "203.0.113.10")
        card = vm.interfaces.get()
        self.assertEqual((card.mac_address, card.ip_addresses.count(), card.speed),
                         ("4a:63:06:6d:02:01", 2, "1G"))
        shared = Prefix.objects.get(cidr="203.0.113.0/24")
        self.assertEqual((shared.gateway, shared.site, shared.allocate_from_ranges),
                         ("203.0.113.1", self.site, True))
        own = Prefix.objects.get(cidr="2001:db8:10:1::/64")
        self.assertFalse(own.allocate_from_ranges)

    def test_accepting_a_dedicated_server(self):
        self.sync()
        self.accept(self.change("new_device", "root-01"))
        device = Device.objects.get()
        self.assertEqual((device.name, device.site, device.status.slug, device.primary_ip.ip_address),
                         ("root-01", self.site, "active", "203.0.113.50"))
        r = self.client.get(f"/api/devices/?virt_source={self.source.pk}")
        self.assertEqual([d["name"] for d in r.data["results"]], ["root-01"])

    def test_a_second_sync_changes_nothing(self):
        self.sync()
        self.accept_all()
        self.assertEqual((VirtualMachine.objects.count(), Device.objects.count()), (5, 2))
        self.sync()
        self.assertFalse(VirtChange.objects.exists())
        entries = self.logged()
        before = {m: list(m.objects.order_by("pk").values()) for m in (
            VirtualMachine, Device, Prefix, IPAddress)}
        self.sync()
        self.assertFalse(VirtChange.objects.exists())
        self.assertEqual(self.source.last_sync_skipped, [])
        self.assertEqual(self.logged(), entries)
        for model, rows in before.items():
            self.assertEqual(list(model.objects.order_by("pk").values()), rows)

    def test_a_new_network_is_proposed(self):
        self.sync()
        self.accept_all()
        self.fake.ips[self.fake.web]["ipv6"].append({
            "subnet": "2001:db8:99:0:0:0:0:0/64", "firstip": "2001:db8:99::2",
            "gw": "2001:db8:99::1"})
        self.sync()
        change = VirtChange.objects.get()
        self.assertEqual((change.kind, change.detail["prefixes"][0]["cidr"]),
                         ("new_prefix", "2001:db8:99::/64"))
        self.assertFalse(Prefix.objects.filter(cidr="2001:db8:99::/64").exists())
        self.assertFalse(IPAddress.objects.filter(ip_address="2001:db8:99::2").exists())
        self.client.post(f"/api/virt-changes/{change.pk}/ignore/")
        self.sync()
        self.assertTrue(VirtChange.objects.get().ignored)
        self.fake.ips[self.fake.web]["ipv6"].append({
            "subnet": "2001:db8:98:0:0:0:0:0/64", "firstip": "2001:db8:98::2", "gw": ""})
        self.sync()
        change.refresh_from_db()
        self.assertFalse(change.ignored)
        self.accept(change)
        self.assertEqual(IPAddress.objects.get(ip_address="2001:db8:99::2").assigned_vm.name,
                         "web-01")

    def test_your_own_prefix_is_used(self):
        mine = Prefix.objects.create(tenant=self.tenant, cidr="203.0.113.0/25")
        self.sync()
        self.accept(self.change("new_guest", "web-01"))
        self.assertEqual(IPAddress.objects.get(ip_address="203.0.113.10").prefix, mine)
        self.assertFalse(Prefix.objects.filter(cidr="203.0.113.0/24").exists())

    def test_a_vm_you_have_is_linked_and_not_overwritten(self):
        ctype = ClusterType.objects.create(tenant=self.tenant, name="X", slug="x")
        cluster = Cluster.objects.create(tenant=self.tenant, name="C", type=ctype)
        vm = VirtualMachine.objects.create(
            tenant=self.tenant, name="web-01", cluster=cluster, vcpus=2)
        self.sync()
        vm.refresh_from_db()
        self.assertEqual((vm.vcpus, vm.memory_mb), (2, 8192))
        self.sync()
        self.accept(VirtChange.objects.get(kind="spec_change"))
        vm.refresh_from_db()
        self.assertEqual(vm.vcpus, 4)

    def test_a_service_that_is_gone_is_marked_and_kept(self):
        self.sync()
        self.accept_all()
        self.fake.remove(self.fake.web)
        self.fake.remove(self.fake.root1)
        self.sync()
        self.assertEqual({(c.kind, (c.vm or c.device).name) for c in VirtChange.objects.all()},
                         {("gone", "web-01"), ("gone", "root-01")})
        self.assertIsNotNone(VirtGuest.objects.get(vm__name="web-01").missing_since)
        self.accept_all()
        self.assertEqual(VirtualMachine.objects.get(name="web-01").status.slug, "offline")
        self.assertEqual(Device.objects.get(name="root-01").status.slug, "offline")
        self.sync()
        self.assertFalse(VirtChange.objects.exists())

    def test_a_service_that_comes_back(self):
        self.sync()
        self.accept_all()
        kept = list(self.fake.services)
        self.fake.remove(self.fake.web)
        self.sync()
        self.fake.services = kept
        self.sync()
        self.assertFalse(VirtChange.objects.exists())
        self.assertFalse(VirtGuest.objects.exclude(missing_since=None).exists())

    def test_a_wrong_or_partial_answer_changes_nothing(self):
        self.sync()
        self.accept_all()
        self.sync()
        before, services = self.everything(), self.source.services
        for path, answer in (
            ("/service/list", (200, {}, HTML)), ("/service/list", (200, {}, {"error": "x"})),
            ("/service/list", (401, {}, {"error": "Invalid session"})),
            ("/service/list", (200, {}, [*self.fake.services[:2], {"id": 7}])),
            (f"/service/{self.fake.db}", (500, {}, "")),
            (f"/service/{self.fake.root2}/ip", (200, {}, {"ipv4": []})),
            (f"/service/{self.fake.root2}/ip", (404, {}, {"error": "gone"})),
        ):
            with self.subTest(path=path, answer=answer):
                self.fake.answers = {path: answer}
                self.sync(fail=True)
                self.assertEqual(self.source.last_sync_status, "failed")
                self.assertEqual(self.everything(), before)
                self.assertEqual(self.source.services, services)

    def test_no_secret_is_kept_anywhere(self):
        with self.assertLogs("danbyte", level="DEBUG") as logs:
            self.sync()
            self.accept_all()
            self.fake.answers = {"/service/list": (500, {}, {"error": f"bad {KEY}"})}
            self.sync(fail=True)
        self.source.credentials = {}
        kept = self.everything() + "\n".join(logs.output) + dump.serialize("json", [
            self.source, *ChangeLogEntry.objects.all()])
        for page in ("", "services/", "diagnostics/"):
            kept += self.client.get(f"{self.url}{page}").content.decode()
        for secret in (KEY, ROOT_PASSWORD, CONSOLE):
            self.assertNotIn(secret, kept)


class PlaceTests(SyncCase):
    """Nobody has said where Frankfurt am Main is."""

    PLACE = {"scope": "datacenter", "name": "Frankfurt am Main"}

    def setUp(self):
        super().setUp()
        VirtualizationSource.objects.update(site=None)

    def places(self):
        return self.client.get(f"{self.url}places/").data

    def answer(self, status=200, **body):
        with lanes() as (_low, high):
            r = self.client.post(f"{self.url}places/", {**self.PLACE, **body}, format="json")
            self.assertEqual(r.status_code, status, r.content)
            self.assertEqual(high.count, 1 if status == 200 else 0)
        return r.data

    def names(self, **params):
        r = self.client.get(f"{self.url}names/", params)
        self.assertEqual(r.status_code, 200, r.content)
        return r.data

    def test_the_servers_wait_and_the_page_asks(self):
        for mode in ("review", "auto"):
            with self.subTest(mode=mode):
                VirtualizationSource.objects.update(sync_mode=mode)
                self.sync()
                self.assertFalse(VirtChange.objects.exists())
                self.assertFalse(VirtualMachine.objects.exists() or Device.objects.exists())
                self.assertEqual(self.source.last_sync_skipped, [])
                self.assertEqual(self.client.get(self.url).data["unplaced"],
                                 [{**self.PLACE, "count": 7}])
        states = {r["state"] for r in self.client.get(f"{self.url}services/").data["results"]}
        self.assertEqual(states, {"place", "other"})

    def test_a_site_that_sounds_like_it_comes_first(self):
        self.sync()
        got = self.places()
        self.assertEqual([s["name"] for s in got["results"][0]["similar"]], ["Frankfurt"])
        self.assertTrue(got["may_answer"] and got["may_create"])

    def test_the_answer_is_a_rule_and_the_servers_go_on(self):
        self.sync()
        kind = LocationType.objects.create(tenant=self.tenant, name="Hall", slug="hall-x")
        hall = Location.objects.create(
            tenant=self.tenant, site=self.site, name="Hall 1", location_type=kind)
        got = self.answer(site_id=str(self.site.pk), location_id=str(hall.pk))
        self.assertEqual(got["results"], [])
        rule = self.source.placement_rules.get()
        self.assertEqual((rule.scope, rule.pattern, rule.site, rule.location),
                         ("datacenter", "Frankfurt am Main", self.site, hall))
        self.answer(status=400, site_id=str(self.site.pk))  # answered already
        self.sync()
        self.assertEqual(VirtChange.objects.count(), 7)
        self.accept(self.change("new_device", "root-01"))
        device = Device.objects.get()
        self.assertEqual((device.site, device.location), (self.site, hall))

    def test_what_is_no_answer(self):
        self.sync()
        foreign = Site.objects.create(tenant=self.other, name="F")
        self.answer(status=400, site_id=str(foreign.pk))
        self.answer(status=400, site_id=None)
        self.answer(status=400, name="Paris", site_id=str(self.site.pk))
        self.assertFalse(self.source.placement_rules.exists())

    def test_who_may_answer(self):
        self.sync()
        self.sign_in(self.person("reader", ["virtualizationsource", "site"], actions=["view"]))
        got = self.places()
        self.assertFalse(got["may_answer"] or got["may_create"])
        self.answer(status=403, site_id=str(self.site.pk))
        self.sign_in(self.person("half", ["virtualizationsource"], actions=["view", "change"]))
        self.assertEqual(self.places()["results"][0]["similar"], [])  # sees no sites
        self.answer(status=400, site_id=str(self.site.pk))

    def test_a_vm_without_a_site_is_asked_about_too(self):
        ctype = ClusterType.objects.create(tenant=self.tenant, name="X", slug="x")
        cluster = Cluster.objects.create(tenant=self.tenant, name="C", type=ctype)
        vm = VirtualMachine.objects.create(tenant=self.tenant, name="web-01", cluster=cluster)
        VirtGuest.objects.create(source=self.source, ext_id=self.fake.web, vm=vm)
        self.choose([self.fake.web])
        self.sync()
        self.assertEqual(self.source.unplaced, [{**self.PLACE, "count": 1}])
        vm.site = self.away
        vm.save()
        self.sync()
        self.assertEqual(self.source.unplaced, [])

    def test_the_names_to_write_rules_with(self):
        self.sync()
        got = self.names()
        self.assertEqual(got["total"], 7)
        self.assertEqual(got["found"]["cluster"],
                         [{"name": "Old Xeon v2", "count": 5, "covered": False}])
        self.assertEqual({n["name"] for n in got["found"]["datacenter"]},
                         {"Frankfurt am Main", "Cogent DC"})
        live = self.client.get(f"{self.url}discovered/").data
        self.assertEqual((live["cluster"], live["host"]), (["Old Xeon v2"], ["vhost16"]))
        self.source.placement_rules.create(scope="host", pattern="vhost*", site=self.site)
        self.fake.products[self.fake.web]["cluster"] = "New Epyc"
        self.fake.products[self.fake.web]["node"] = "epyc-1"
        self.sync()
        # What no rule reaches yet comes first.
        self.assertEqual([(n["name"], n["covered"]) for n in self.names()["found"]["cluster"]],
                         [("New Epyc", False), ("Old Xeon v2", True)])

    def test_what_a_pattern_matches_now(self):
        self.sync()
        for scope, pattern, count in (
            ("cluster", "Old Xeon v2", 5), ("cluster", "old*", 5), ("cluster", "Datalix", 7),
            ("cluster", "Lab*", 0), ("datacenter", "Frankfurt*", 7), ("host", "regex:^vh", 5),
            ("host", "regex:(", 0), ("ip", "203.0.113.8/30", 2),
        ):
            with self.subTest(scope=scope, pattern=pattern):
                got = self.names(scope=scope, pattern=pattern)["matches"]
                self.assertEqual(got["count"], count)
        self.assertEqual(self.names(scope="ip", pattern="203.0.113.10")["matches"]["names"],
                         ["web-01"])
        self.assertEqual(self.client.get(f"{self.url}names/", {
            "scope": "x", "pattern": "a"}).status_code, 400)
        self.sign_in(self.boss, self.other)
        self.assertEqual(self.client.get(f"{self.url}names/").status_code, 404)

    def test_rules_on_the_providers_names_and_on_the_sources_own(self):
        self.source.placement_rules.create(scope="cluster", pattern="Old Xeon v2", site=self.away)
        self.sync()
        self.accept(self.change("new_guest", "web-01"))
        self.assertEqual(VirtualMachine.objects.get().site, self.away)
        self.assertEqual(VirtualMachine.objects.get().cluster.name, "Datalix")
        self.source.placement_rules.all().delete()
        # Rules written before the provider's names could be used.
        self.source.placement_rules.create(scope="cluster", pattern="Datalix", site=self.site)
        self.sync()
        self.accept(self.change("new_guest", "db-01"))
        self.assertEqual(VirtualMachine.objects.get(name="db-01").site, self.site)


class ServiceStateTests(SyncCase):
    def rows(self):
        return {r["id"]: r for r in self.client.get(f"{self.url}services/").data["results"]}

    def test_what_became_of_each(self):
        self.choose([self.fake.web, self.fake.root1, self.fake.stopped])
        self.assertEqual(self.rows()[self.fake.web]["state"], "unread")
        self.sync()
        rows = self.rows()
        self.assertEqual([rows[i]["state"] for i in (self.fake.web, self.fake.db, self.fake.game)],
                         ["review", "off", "other"])
        self.assertEqual((rows[self.fake.stopped]["power_state"], rows[self.fake.db]["power_state"]),
                         ("stopped", ""))
        self.accept_all()
        rows = self.rows()
        self.assertEqual((rows[self.fake.web]["state"], rows[self.fake.web]["record"]["type"],
                          rows[self.fake.web]["record"]["name"],
                          rows[self.fake.web]["record"]["status"]["slug"]),
                         ("here", "vm", "web-01", "active"))
        self.assertEqual(rows[self.fake.root1]["record"]["type"], "device")

    def test_a_record_you_may_not_see_is_not_named(self):
        self.sync()
        self.accept_all()
        self.sign_in(self.person("reader", ["virtualizationsource"], actions=["view"]))
        row = self.rows()[self.fake.web]
        self.assertEqual((row["state"], row["record"]), ("here", None))

    def test_the_result_is_counted(self):
        self.sync()
        counts = self.client.get(self.url).data["last_sync_counts"]
        self.assertEqual((counts["vms"], counts["hosts"]), (5, 2))


class FactsTests(SyncCase):
    def facts(self, **params):
        r = self.client.get("/api/provider-facts/", params)
        self.assertEqual(r.status_code, 200)
        return r.data

    def test_the_card(self):
        self.sync()
        self.accept_all()
        vm = VirtualMachine.objects.get(name="web-01")
        got = self.facts(virtual_machine=vm.pk)
        self.assertEqual((got["source"]["name"], got["service"], got["facts"]["node"]),
                         ("Datalix", self.fake.web, "vhost16"))
        self.assertNotIn(ROOT_PASSWORD, json.dumps(got, default=str))
        self.assertNotIn("root", got["facts"].values())
        device = Device.objects.get(name="root-01")
        self.assertEqual(self.facts(device=device.pk)["service"], self.fake.root1)

    def test_only_for_who_may_see_the_record(self):
        self.sync()
        self.accept_all()
        vm = VirtualMachine.objects.get(name="web-01")
        self.sign_in(self.person("away", ["virtualmachine"], sites=[self.away]))
        self.assertEqual(self.facts(virtual_machine=vm.pk)["facts"], {})
        self.sign_in(self.boss, self.other)
        self.assertEqual(self.facts(virtual_machine=vm.pk)["facts"], {})
        self.assertEqual(self.facts(virtual_machine="x")["facts"], {})
        self.assertEqual(self.facts()["facts"], {})

    def test_a_changed_fact_is_no_change_log_entry(self):
        self.sync()
        self.accept_all()
        self.sync()
        entries = self.logged()
        self.fake.products[self.fake.web].update(node="vhost17", maxuplink=20000)
        self.fake.services[0]["expire_at"] += 86400
        self.sync()
        self.assertEqual(self.logged(), entries)
        self.assertEqual(VirtGuest.objects.get(ext_id=self.fake.web).facts["node"], "vhost17")

    def test_a_platform_you_have_is_used_and_none_is_made(self):
        debian = Platform.objects.create(tenant=self.tenant, name="debian-12", slug="debian-12")
        self.fake.products[self.fake.db]["ostype"] = "Plan 9"
        self.sync()
        self.accept_all()
        self.assertEqual(VirtualMachine.objects.get(name="web-01").platform, debian)
        self.assertIsNone(VirtualMachine.objects.get(name="db-01").platform)
        self.assertEqual(Platform.objects.filter(tenant=self.tenant).count(), 1)


class DiagnosticsTests(SyncCase):
    def test_the_file_has_the_shape_and_no_values(self):
        self.fake.products[self.fake.web].update(
            {"newfield": "Some Value", "203.0.113.77": 1, "cores": "4"})
        del self.fake.products[self.fake.root1]["memory"]
        self.sync()
        self.accept(self.change("new_guest", "web-01"))
        r = self.client.get(f"{self.url}diagnostics/")
        self.assertIn("attachment", r["Content-Disposition"])
        fields = r.data["run"]["log"]["fields"]["/service/{id}"]
        self.assertEqual(fields["product.password"], {"not read": 7})
        self.assertEqual(fields["product.consolelink"], {"not read": 7})
        self.assertEqual(fields["product.cores"], {"number as text": 1, "number": 6})
        self.assertEqual(fields["product.memory"], {"number": 6})
        self.assertEqual(fields["product.newfield"], {"string": 1})
        self.assertEqual(fields["product.(other name)"], {"number": 1})
        self.assertIn("newfield", r.data["run"]["surprises"]["/service/{id}"]["undocumented"])
        self.assertEqual(r.data["run"]["log"]["values"]["/service/list: productdisplay"],
                         {"KVM Server": 5, "Dedicated Server": 2, "Gameserver": 1, "Webspace": 1})
        self.assertEqual(r.data["services"],
                         {"listed": 9, "chosen": 7,
                          "kinds": {"kvm": 5, "dedicated": 2, "other": 2}})
        text = r.content.decode()
        for secret in (KEY, ROOT_PASSWORD, CONSOLE, "web-01", "root-01", "Groupware", "Some Value",
                       "203.0.113", "2001:db8", "4A:63", "4a:63", self.fake.web, "example.net",
                       "staging", "Cogent", "vhost16", "Old Xeon", "Debian"):
            self.assertNotIn(secret, text)

    def test_a_failure_names_no_server(self):
        self.fake.answers = {f"/service/{self.fake.db}": (500, {}, {"error": "db-01 at 10.1.2.3"})}
        self.sync(fail=True)
        said = self.client.get(f"{self.url}diagnostics/").data["last_sync"]
        self.assertIn("HTTP 500", said["error"])
        self.assertNotIn("db-01", said["error"])
        self.assertNotIn("10.1.2.3", said["error"])


class MatchTests(SyncCase):
    def ask(self, name="root-01"):
        self.sync()
        return self.change("match_device", name)

    def device(self, name, ip="", **kw):
        d = Device.objects.create(tenant=self.tenant, name=name, **kw)
        if ip:
            prefix, _ = Prefix.objects.get_or_create(tenant=self.tenant, cidr="203.0.113.0/24")
            IPAddress.objects.create(
                tenant=self.tenant, prefix=prefix, ip_address=ip, assigned_device=d)
        return d

    def test_name_and_address_link(self):
        d = self.device("ROOT-01", "203.0.113.50")
        self.sync()
        self.assertEqual(VirtGuest.objects.get(device=d).ext_id, self.fake.root1)
        d.refresh_from_db()
        self.assertEqual((d.name, d.site), ("ROOT-01", self.site))

    def test_name_at_the_same_site_links(self):
        d = self.device("root-01", site=self.site)
        self.sync()
        self.assertTrue(VirtGuest.objects.filter(device=d).exists())

    def test_an_address_alone_asks(self):
        d = self.device("fra-hv", "203.0.113.50")
        change = self.ask()
        self.assertFalse(VirtGuest.objects.filter(device=d).exists())
        row = self.client.get(f"/api/virt-changes/{change.pk}/").data
        self.assertEqual(row["candidates"], [{"id": str(d.pk), "name": "fra-hv"}])
        self.assertNotIn("candidates", row["detail"])
        self.accept(change, status=400)
        self.accept(change, device_id=str(d.pk))
        self.assertEqual(VirtGuest.objects.get(device=d).ext_id, self.fake.root1)
        self.sync()
        self.assertFalse(VirtChange.objects.filter(kind="match_device").exists())

    def test_a_name_somewhere_else_asks(self):
        self.device("root-01", site=self.away)
        self.assertIn("not its address or site", self.ask().detail["reason"])

    def test_name_and_address_on_different_devices_asks(self):
        self.device("root-01", site=self.site)
        self.device("other", "203.0.113.50")
        self.assertIn("different devices", self.ask().detail["reason"])

    def test_adding_it_as_new(self):
        d = self.device("fra-hv", "203.0.113.50")
        said = self.accept(self.ask(), device_id=None)
        self.assertTrue(Device.objects.filter(name="root-01").exists())
        # The address stays where it was, and the person is told.
        self.assertEqual(IPAddress.objects.get(ip_address="203.0.113.50").assigned_device, d)
        self.assertIn("203.0.113.50 belongs to another object", said["notes"][0])

    def test_a_new_server_can_be_a_device_you_have(self):
        d = self.device("something-else")
        self.sync()
        self.accept(self.change("new_device", "root-02"), device_id=str(d.pk))
        self.assertEqual(VirtGuest.objects.get(device=d).ext_id, self.fake.root2)
        self.accept(self.change("new_device", "root-01"), status=400, device_id=str(d.pk))

    def test_a_taken_name_is_refused(self):
        self.sync()
        self.device("root-01")
        said = self.accept(self.change("new_device", "root-01"), status=400)
        self.assertIn("exists already", said["detail"])


class AutomaticTests(SyncCase):
    MODE = "auto"

    def test_it_adds_everything_and_then_rests(self):
        self.sync()
        self.assertEqual((VirtualMachine.objects.count(), Device.objects.count()), (5, 2))
        self.assertEqual(set(Prefix.objects.values_list("cidr", flat=True)), {
            "203.0.113.0/24", "198.51.100.16/29", "2001:db8:10:1::/64", "2001:db8:10:2::/64",
            "2001:db8:20:1::/64"})
        self.assertFalse(VirtChange.objects.exists())
        self.assertEqual(self.source.last_sync_skipped, [])
        entries = self.logged()
        self.sync()
        self.assertEqual(self.logged(), entries)

    def test_an_unclear_match_still_asks(self):
        prefix = Prefix.objects.create(tenant=self.tenant, cidr="203.0.113.0/24")
        d = Device.objects.create(tenant=self.tenant, name="fra-hv")
        IPAddress.objects.create(tenant=self.tenant, prefix=prefix, ip_address="203.0.113.50",
                                 assigned_device=d)
        self.sync()
        self.assertEqual(VirtChange.objects.get().kind, "match_device")

    def test_gone_is_marked_and_not_deleted(self):
        self.sync()
        VirtualizationSource.objects.update(auto_prune=True, auto_prune_after_days=0)
        self.fake.services = []
        self.sync()
        self.sync()
        self.assertEqual((VirtualMachine.objects.count(), Device.objects.count()), (5, 2))
        self.assertEqual(VirtChange.objects.filter(kind="gone").count(), 7)

    def test_a_status_you_give_a_vm_stays(self):
        self.sync()
        vm = VirtualMachine.objects.get(name="web-01")
        self.assertEqual(vm.status.slug, "active")
        vm.status = Status.objects.get(tenant=self.tenant, slug="planned")
        vm.save()
        self.sync()
        vm.refresh_from_db()
        self.assertEqual(vm.status.slug, "planned")

    def test_the_site_by_name_and_by_rule(self):
        VirtualizationSource.objects.update(site=None)
        city = Site.objects.create(tenant=self.tenant, name="Frankfurt am Main")
        self.source.placement_rules.create(scope="ip", pattern="203.0.113.11", site=self.away)
        self.sync()
        self.assertEqual(VirtualMachine.objects.get(name="web-01").site, city)
        self.assertEqual(VirtualMachine.objects.get(name="db-01").site, self.away)
        self.assertEqual(Device.objects.get(name="root-01").site, city)


class RightsTests(SyncCase):
    ALL = ("virtchange", "virtualmachine", "device", "prefix", "ipaddress", "site")

    def test_another_tenant_sees_and_changes_nothing(self):
        self.sync()
        change = self.change("new_device", "root-01")
        theirs = Device.objects.create(tenant=self.other, name="theirs")
        self.accept(change, status=400, device_id=str(theirs.pk))
        self.sign_in(self.boss, self.other)
        self.assertEqual(self.client.get("/api/virt-changes/").data["count"], 0)
        self.accept(change, status=404)
        for call in ("sync", "test", "services"):
            self.assertEqual(self.client.post(f"{self.url}{call}/").status_code, 404)
        for call in ("services", "diagnostics"):
            self.assertEqual(self.client.get(f"{self.url}{call}/").status_code, 404)

    def test_the_same_names_in_another_tenant_are_not_touched(self):
        d = Device.objects.create(tenant=self.other, name="root-01")
        self.sync()
        self.accept_all()
        self.assertFalse(d.virt_guests.exists())
        self.assertEqual(Prefix.objects.filter(tenant=self.other).count(), 0)

    def test_accepting_takes_the_rights_on_what_it_writes(self):
        self.sync()
        self.sign_in(self.person("clerk", ["virtchange", "device"]))
        change = self.change("new_device", "root-01")
        self.accept(change, status=400)  # no prefixes or addresses
        self.assertFalse(Device.objects.exists())
        self.assertTrue(VirtChange.objects.filter(pk=change.pk).exists())
        self.sign_in(self.person("full", self.ALL))
        self.accept(change)

    def test_a_person_of_another_site(self):
        self.sync()
        self.accept_all()
        self.fake.remove(self.fake.web)
        self.fake.remove(self.fake.root1)
        self.fake.ips[self.fake.root2]["ipv6"].append(
            {"subnet": "2001:db8:99::/64", "firstip": "2001:db8:99::2", "gw": ""})
        self.sync()
        rows = list(VirtChange.objects.all())
        self.assertEqual(len(rows), 3)
        self.sign_in(self.person("away", self.ALL, sites=[self.away]))
        self.assertEqual(self.client.get("/api/virt-changes/").data["count"], 0)
        for c in rows:
            self.accept(c, status=404)
        self.sign_in(self.person("here", self.ALL, sites=[self.site]))
        self.assertEqual(self.client.get("/api/virt-changes/").data["count"], 3)
        for c in rows:
            self.accept(c)

    def test_a_device_you_may_not_see_is_not_offered(self):
        prefix = Prefix.objects.create(tenant=self.tenant, cidr="203.0.113.0/24")
        d = Device.objects.create(tenant=self.tenant, name="hidden", site=self.away)
        IPAddress.objects.create(tenant=self.tenant, prefix=prefix, ip_address="203.0.113.50",
                                 assigned_device=d)
        self.sync()
        change = self.change("match_device", "root-01")
        self.sign_in(self.person("noeyes", ["virtchange"]))
        self.assertEqual(self.client.get(f"/api/virt-changes/{change.pk}/").data["candidates"], [])
        self.accept(change, status=400, device_id=str(d.pk))


class SourceApiTests(SyncCase):
    URL = "/api/virtualization-sources/"

    def test_a_key_and_a_site_are_enough(self):
        r = self.client.post(self.URL, {
            "name": "Second", "kind": "datalix", "secret": f" {KEY} ",
            "site_id": str(self.site.pk)}, format="json")
        self.assertEqual(r.status_code, 201, r.data)
        self.assertNotIn(KEY, json.dumps(r.data, default=str))
        self.assertEqual((r.data["host"], r.data["port"], r.data["verify_ssl"],
                          r.data["sync_mode"], r.data["poll_interval_minutes"],
                          r.data["credentials_set"], r.data["site_name"]),
                         (dc.HOST, 443, True, "review", 10, True, "Frankfurt"))
        self.assertEqual(VirtualizationSource.objects.get(name="Second").credentials,
                         {"secret": KEY})
        self.assertNotIn(KEY, dump.serialize("json", ChangeLogEntry.objects.all()))

    def test_what_is_refused(self):
        base = {"name": "X", "kind": "datalix", "secret": KEY}
        foreign = Site.objects.create(tenant=self.other, name="F")
        for extra, field in (({"secret": ""}, "secret"), ({"secret": "a b"}, "secret"),
                             ({"host": "evil.example"}, "host"), ({"port": 8443}, "host"),
                             ({"site_id": str(foreign.pk)}, "site_id")):
            r = self.client.post(self.URL, {**base, **extra}, format="json")
            self.assertEqual((r.status_code, list(r.data)), (400, [field]), extra)

    def test_a_stored_key_never_moves_to_another_address(self):
        for body in ({"host": "evil.example"}, {"kind": "vcenter", "host": "evil.example"},
                     {"kind": "proxmox", "secret": "x", "token_id": "y"}):
            self.assertEqual(self.client.patch(self.url, body, format="json").status_code, 400)
        r = self.client.patch(self.url, {"name": "New", "verify_ssl": False, "auto_prune": True},
                              format="json")
        self.assertEqual((r.data["name"], r.data["verify_ssl"], r.data["auto_prune"]),
                         ("New", True, False))
        self.source.refresh_from_db()
        self.assertEqual(self.source.credentials, {"secret": KEY})

    def test_other_sources_still_need_a_host(self):
        IntegrationSettings.objects.update(virt_proxmox_enabled=True)
        r = self.client.post(self.URL, {"name": "P", "kind": "proxmox", "token_id": "a",
                                        "secret": "b"}, format="json")
        self.assertEqual((r.status_code, list(r.data)), (400, ["host"]))

    def test_testing_the_key(self):
        r = self.look()
        self.assertEqual((r.data["vms"], r.data["detail"]),
                         (5, "2 dedicated servers, 2 other services"))
        self.fake.key = "revoked"
        r = self.look()
        self.assertEqual(r.status_code, 502)
        self.assertIn("refused the API key", r.data["error"])

    def test_sync_now_does_not_wait_behind_scheduled_work(self):
        with lanes() as (low, high):
            self.assertEqual(sync_tasks.enqueue_due_virt_syncs(), 1)
            self.assertEqual((low.count, high.count), (1, 0))
            # A second scheduled one is not queued while one waits.
            self.assertEqual(sync_tasks.enqueue_due_virt_syncs(), 0)
            r = self.client.post(f"{self.url}sync/")
            self.assertEqual((r.status_code, r.data["state"]), (202, "queued"))
            self.assertEqual((low.count, high.count), (0, 1))
            self.assertEqual(self.client.get(self.url).data["syncing"],
                             {"state": "waiting", "done": None, "of": None})
            self.assertEqual(self.client.post(f"{self.url}sync/").data["state"], "waiting")
            self.assertEqual(high.count, 1)

    def test_the_schedule(self):
        with lanes() as (low, _high):
            old = timezone.now() - timedelta(minutes=11)
            for fields, due in (({"last_sync_at": timezone.now()}, 0), ({"last_sync_at": old}, 1),
                                ({"sync_mode": "manual"}, 0), ({"enabled": False}, 0)):
                low.empty()
                VirtualizationSource.objects.update(**{
                    "last_sync_at": old, "sync_mode": "review", "enabled": True, **fields})
                self.assertEqual(sync_tasks.enqueue_due_virt_syncs(), due, fields)

    def test_switched_off(self):
        IntegrationSettings.objects.update(virt_datalix_enabled=False)
        self.fake.sent.clear()
        self.assertEqual(self.client.get(self.URL).status_code, 404)
        self.assertEqual(self.sync(), {"skipped": "toggle-off"})
        self.assertEqual(self.fake.sent, [])
