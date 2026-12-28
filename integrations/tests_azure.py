"""Azure sync against a stand-in written from Microsoft's documentation. No
test talks to Azure."""
from __future__ import annotations

import json
from datetime import timedelta
from unittest import mock

import requests
from django.contrib.auth.models import User
from django.core import serializers as dump
from django.core.cache import cache
from django.db import connection
from django.test import SimpleTestCase, TestCase
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APITestCase

from api.models import (
    VRF,
    Cluster,
    ClusterType,
    Device,
    IPAddress,
    NATRule,
    Prefix,
    Site,
    VirtualDisk,
    VirtualMachine,
    VMInterface,
)
from api.status_registry import seed_builtin_statuses
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile
from core import entra
from core.models import Organization, Tenant
from core.tests_sync_lanes import lanes

from . import azure_client as ac
from . import azure_sync, sync_tasks
from .models import (
    IntegrationSettings,
    VirtChange,
    VirtGuest,
    VirtNetwork,
    VirtNetworkLink,
    VirtPrefixLink,
    VirtualizationSource,
)
from .tests_azure_fake import (
    ADMIN,
    APPLICATION,
    ARM,
    DIRECTORY,
    GRAPH,
    LOGIN,
    PROD,
    SECRET,
    TEST,
    TOKEN,
    FakeAzure,
    estate,
)
from .tests_servicenow import PUBLIC_IP, resolves_to
from .virt_client import VirtAPIError

HTML = "<!DOCTYPE html><html><body>Proxy</body></html>"
KEYS = {"directory_id": DIRECTORY, "client_id": APPLICATION, "secret": SECRET}
BOTH = {PROD: "Production", TEST: "Test"}
VMS = "microsoft.compute/virtualmachines"
CARDS = "microsoft.network/networkinterfaces"
NETS = "microsoft.network/virtualnetworks"
SUBS = "microsoft.resources/subscriptions"


def fresh() -> None:
    cache.clear()
    entra.clear_token_cache()


class ReadingTests(SimpleTestCase):
    def test_ids_and_secrets(self):
        self.assertEqual(ac.guid(f" {DIRECTORY.upper()} "), DIRECTORY)
        for bad in ("", None, "contoso.com", f"{DIRECTORY}/x", f"{DIRECTORY}\n{DIRECTORY}"):
            self.assertEqual(ac.guid(bad), "", bad)
        self.assertTrue(ac.valid_secret(SECRET))
        for bad in ("", None, "a b", "a\nb"):
            self.assertFalse(ac.valid_secret(bad))

    def test_a_key_is_short_and_ignores_nothing_but_case(self):
        long = f"/subscriptions/{PROD}/resourcegroups/{'g' * 90}/providers/x/y/{'n' * 80}"
        self.assertLess(len(ac.key_of(long)), 80)
        self.assertTrue(ac.key_of(long).startswith(f"{PROD}/"))
        self.assertNotEqual(ac.key_of(long), ac.key_of(long + "a"))

    def test_a_card_can_hold_a_block(self):
        card = ac.card_row({"id": "/x", "name": "n", "mac": "00-0D-3A-1B-C7-21", "configs": [
            {"properties": {"privateIPAddress": "172.20.2.16/28"}},
            {"properties": {"privateIPAddress": "172.20.2.4/32", "primary": True}},
            {"properties": {}}]})
        self.assertEqual((card["mac"], card["blocks"], [i["ip"] for i in card["ips"]]),
                         ("00:0d:3a:1b:c7:21", 1, ["172.20.2.4"]))

    def test_an_answer_of_another_form_is_no_answer(self):
        row = {"id": "/x", "name": "n", "subscriptionId": PROD}
        for fn, bad in ((ac.network_row, {**row, "subnets": "none"}),
                        (ac.network_row, {**row, "name": None}),
                        (ac.network_row, {**row, "subscriptionId": "x"}),
                        (ac.network_row, {**row, "subnets": [{"properties": {}}]}),
                        (ac.machine_row, {**row, "cards": {}}),
                        (ac.card_row, {"id": "/x", "configs": [
                            {"properties": {"privateIPAddress": "ten"}}]}),
                        (ac.address_row, {**row, "address": "ten"})):
            with self.subTest(bad=bad), self.assertRaises(VirtAPIError):
                fn(bad)


class ClientCase(TestCase):
    def setUp(self):
        fresh()

    def client_of(self, fake, *, keys=KEYS, patient=True):
        source = VirtualizationSource(kind="azure", credentials=keys)
        client = ac.AzureClient(source, patient=patient)
        self.slept = []
        client._sleep = self.slept.append
        return client

    def read(self, fake, *, fn=None, chosen=None, **kw):
        chosen = BOTH if chosen is None else chosen
        with resolves_to(PUBLIC_IP), fake.patch(), self.client_of(fake, **kw) as client:
            return (fn or (lambda c: c.read(chosen)))(client)

    def fails(self, fake, text, **kw):
        with self.assertRaises(VirtAPIError) as caught:
            self.read(fake, **kw)
        said = str(caught.exception)
        self.assertIn(text, said)
        for secret in (SECRET, TOKEN):
            self.assertNotIn(secret, said)
        return said


class OnlyReadingTests(ClientCase):
    """Read-only is what the client can do, not what the callers happen to."""

    def send(self, fake, *args, **kw):
        return self.read(fake, fn=lambda c: c._send(*args, **kw))

    def test_the_list_is_exactly_this(self):
        self.assertEqual(set(ac.CALLS), {
            ("POST", "/providers/Microsoft.ResourceGraph/resources"), ("GET", "/subscriptions"),
            ("GET", "/subscriptions/{id}/providers/Microsoft.Compute/skus"),
            ("GET", "/subscriptions/{id}/providers/Microsoft.Network/dnszones"),
            ("GET", "/subscriptions/{id}/resourceGroups/{group}/providers/Microsoft.Network"
                    "/dnsZones/{zone}/recordsets")})

    def test_nothing_else_leaves(self):
        fake = estate()
        query = {"query": ac.QUERIES["disks"], "subscriptions": [PROD], "options": {}}
        machine = f"/subscriptions/{PROD}/resourceGroups/g/providers/Microsoft.Compute/" \
                  "virtualMachines/web-01"
        tries = [((method, template, PROD if "{id}" in template else ""), {"body": body})
                 for method in ("PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "get", "")
                 for _m, template in ac.CALLS for body in (None, query)]
        tries += [(("POST", path), {"body": query}) for path in (
            f"{machine}/start", f"{machine}/deallocate", "/subscriptions", machine,
            "/providers/Microsoft.ResourceGraph/resourceChanges")]
        tries += [(("GET", path), {}) for path in (machine, f"/subscriptions/{PROD}", GRAPH)]
        tries += [(("GET", ac.SIZES, sub), {}) for sub in (
            "", "..", f"{PROD}/x", f"{PROD}?a=b", "x" * 36)]
        tries += [(("GET", ac.SUBSCRIPTIONS), {"body": query}), (("POST", ac.GRAPH), {}),
                  (("POST", ac.GRAPH), {"body": {**query, "query": "resources"}}),
                  (("POST", ac.GRAPH), {"body": {**query, "scope": "x"}})]
        for args, kw in tries:
            with self.subTest(args=args, kw=kw), self.assertRaises(ValueError):
                self.send(fake, *args, **kw)
        self.assertEqual(fake.sent, [])

    def test_a_whole_read_only_asks(self):
        fake = estate()
        self.read(fake)
        self.assertEqual({(s.method, s.host) for s in fake.sent}, {
            ("POST", LOGIN), ("POST", ARM), ("GET", ARM)})
        for s in fake.sent:
            if s.method == "POST":
                self.assertIn(s.path, (GRAPH, f"/{DIRECTORY}/oauth2/v2.0/token"))
            self.assertNotIn(SECRET, s.path + s.query)
            self.assertNotIn(TOKEN, s.path + s.query + s.body)

    def test_the_queries_ask_for_no_secrets(self):
        for query in ac.QUERIES.values():
            for word in ("osProfile", "customData", "userData", "project properties", "*"):
                self.assertNotIn(word, query)
            self.assertTrue(query.endswith("| order by id asc"))


class ClientTests(ClientCase):
    def test_everything(self):
        got = self.read(estate())
        self.assertEqual({n["name"] for n in got["networks"]},
                         {"hub-vnet", "spoke-vnet", "lab-vnet"})
        hub = next(n for n in got["networks"] if n["name"] == "hub-vnet")
        self.assertEqual({r["key"] for r in hub["ranges"]}, {
            "|10.0.0.0/16", "|fd00:10::/48", "web|10.0.1.0/24", "web|fd00:10:0:1::/64",
            "db|10.0.2.0/24"})
        self.assertEqual((hub["region"], hub["peers"]), ("westeurope", ["spoke-vnet"]))
        vms = {m["name"]: m for m in got["machines"]}
        self.assertEqual({n: (m["vcpus"], m["memory_mb"], m["power"]) for n, m in vms.items()}, {
            "web-01": (1, 512, "running"), "db-01": (4, 16384, "deallocated"),
            "app-01": (2, 65536, "running"), "lab-01": (1, 512, "running")})
        self.assertEqual([(d["key"], d["size"], d["sku"]) for d in vms["web-01"]["disks"]],
                         [("os", 32, "StandardSSD_LRS"), ("lun0", 64, "StandardSSD_LRS")])
        self.assertEqual((vms["web-01"]["os"], vms["web-01"]["tags"]),
                         ("ubuntu 24.04", {"env": "prod"}))
        self.assertEqual({a["ip"] for a in got["addresses"]}, {"20.50.1.10", "20.50.1.99"})
        self.assertEqual(got["warnings"], [])
        for secret in (ADMIN, SECRET, TOKEN):
            self.assertNotIn(secret, json.dumps(got))

    def test_nothing_chosen_asks_nothing(self):
        fake = estate()
        self.assertEqual(self.read(fake, chosen={})["machines"], [])
        self.assertEqual(fake.sent, [])

    def test_pages(self):
        fake = FakeAzure(page=7)
        net = fake.network("n", ["10.0.0.0/16"], {"a": "10.0.0.0/20"})
        for n in range(40):
            fake.machine(f"vm-{n:02}", [(net, "a", f"10.0.1.{n}")])
        got = self.read(fake)
        self.assertEqual((len(got["machines"]), len(got["cards"])), (40, 40))
        self.assertGreater(fake.queries, 12)

    def test_a_page_that_fails_stops_the_read(self):
        for kind in (VMS, CARDS, NETS):
            asked = [0]

            def second(_fake, asked=asked):
                asked[0] += 1
                return (500, {}, {"error": {"code": "Busy", "message": TOKEN}}) \
                    if asked[0] == 2 else None

            with self.subTest(kind=kind):
                self.fails(estate(page=1, answers={kind: second}), "HTTP 500")
                self.assertEqual(asked[0], 2)

    def test_an_incomplete_answer_stops_the_read(self):
        rows = [{"id": "/subscriptions/a", "name": "a", "subscriptionId": PROD}]
        self.fails(estate(answers={VMS: (200, {}, {"totalRecords": 5, "data": rows, "count": 1,
                                                   "resultTruncated": "true"})}), "wasn't complete")
        for body in (HTML, [], {}, {"data": []}, {"totalRecords": 0}, {"data": {}, "totalRecords": 0},
                     {"data": [1], "totalRecords": 1}, {"data": [{"name": "x"}], "totalRecords": 1},
                     {"data": rows, "totalRecords": 2, "$skipToken": 4},
                     {"data": [], "totalRecords": 2, "$skipToken": "x"}):
            with self.subTest(body=body):
                self.fails(estate(answers={VMS: (200, {}, body)}), "isn't from the Azure API")

    def test_a_list_that_changes_between_pages_is_read_again(self):
        fake, asked = estate(page=1), [0]

        def then_one_goes(f):
            asked[0] += 1
            if asked[0] == 2:
                f.remove("app-01")

        fake.answers[VMS] = then_one_goes
        got = self.read(fake)
        self.assertEqual({m["name"] for m in got["machines"]}, {"web-01", "db-01", "lab-01"})

        def always(f):
            f.machine(f"vm-{len(f.resources)}", [(f.hub, "web", "10.0.1.9")])

        self.fails(estate(page=1, answers={VMS: always}), "wasn't complete")

    def test_a_subscription_that_cant_be_read_is_never_empty(self):
        fake = estate()
        fake.unreadable = {TEST}
        self.assertIn("role Reader", self.fails(fake, "can't read Test"))
        # Lost while the read was going on.
        fake = estate()
        fake.answers["microsoft.compute/disks"] = lambda f: f.unreadable.add(TEST)
        self.fails(fake, "can't read Test")
        fake.unreadable = {PROD, TEST}
        self.fails(fake, "403")

    def test_the_limit_is_waited_out(self):
        self.assertEqual(len(self.read(estate(limits={3}))["machines"]), 4)
        self.assertEqual(self.slept, [7])
        fresh()
        self.read(estate(limits={2}, limit_headers={"x-ms-user-quota-resets-after": "00:01:04"}))
        self.assertEqual(self.slept, [65])
        self.read(estate(limits={2}, limit_headers={}))
        self.assertEqual(self.slept, [ac.LIMIT_WAIT])

    def test_a_limit_that_stays_ends_the_run(self):
        self.fails(estate(limits=range(1, 99)), "request limit")
        self.assertEqual(len(self.slept), ac.MAX_WAITS)
        self.fails(estate(limits={1}), "request limit", patient=False)
        self.assertEqual(self.slept, [])
        self.fails(estate(limits={1}, limit_headers={"Retry-After": "9000"}), "request limit")

    def test_signing_in(self):
        self.fails(estate(), "The client secret is wrong", keys={**KEYS, "secret": "wrong"})
        self.fails(estate(), "no directory", keys={**KEYS, "directory_id": APPLICATION})
        fake = estate()
        self.fails(fake, "isn't complete", keys={**KEYS, "client_id": "x"})
        self.assertEqual(fake.sent, [])

    def test_an_old_token_is_renewed_once(self):
        fake = estate()
        self.read(fake)
        with mock.patch.dict(entra._TOKENS, {
                k: ("old", exp) for k, (_, exp) in entra._TOKENS.items()}):
            self.assertEqual(len(self.read(fake)["machines"]), 4)
        self.fails(estate(answers={(ARM, GRAPH): (401, {}, {})}), "may not read")

    def test_errors_say_what_they_are_without_secrets(self):
        for answer, text in (
            ((500, {}, {"error": {"code": "X", "message": f"t={TOKEN} s={SECRET}"}}), "HTTP 500"),
            ((302, {"Location": "https://evil.example"}, ""), "redirect"),
            (requests.exceptions.SSLError(TOKEN), "certificate"),
            (requests.exceptions.ConnectionError(TOKEN), "could not be reached"),
            (requests.exceptions.ReadTimeout(TOKEN), "in time"),
        ):
            with self.subTest(text=text):
                self.fails(estate(answers={(ARM, GRAPH): answer}), text)

    def test_too_large(self):
        with mock.patch.object(ac, "MAX_BYTES", 100):
            self.fails(estate(), "too large")
        with mock.patch.object(ac, "MAX_ROWS", 3):
            self.fails(estate(), "Choose fewer")

    def test_a_private_address_is_refused(self):
        with resolves_to("10.0.0.1"), estate().patch(), self.client_of(None) as client, \
                self.assertRaises(VirtAPIError):
            client.subscriptions()

    def test_the_next_page_of_a_list_stays_at_azure(self):
        path = f"/subscriptions/{PROD}/providers/Microsoft.Compute/skus"
        for link in ("https://evil.example/x?a=b", 7, "/x"):
            fake = estate(answers={(ARM, path): (200, {}, {"value": [], "nextLink": link})})
            got = self.read(fake, chosen={PROD: "P"})
            self.assertIn("isn't from the Azure API", got["warnings"][0])
            self.assertLessEqual({s.host for s in fake.sent}, {ARM, LOGIN})
            self.assertEqual({m["vcpus"] for m in got["machines"]}, {0})

    def test_sizes_are_asked_once_a_day(self):
        fake = estate()
        self.read(fake)
        self.read(fake)
        self.assertEqual(sum("skus" in s.path for s in fake.sent), 4)  # two regions, two pages

    def test_many_subscriptions_are_asked_in_groups(self):
        fake = FakeAzure()
        fake.subscriptions = {f"{n:08x}-0000-4000-8000-000000000000": f"s{n}" for n in range(250)}
        self.read(fake, chosen=fake.subscriptions)
        sizes = [len(json.loads(s.body)["subscriptions"]) for s in fake.sent if s.path == GRAPH]
        self.assertEqual((max(sizes), len(sizes)), (100, 24))


class SyncCase(APITestCase):
    MODE = "review"

    def setUp(self):
        fresh()
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.other = Tenant.objects.create(org=org, name="T2", slug="t2")
        for t in (self.tenant, self.other):
            seed_builtin_statuses(t)
            IntegrationSettings.objects.create(tenant=t, virt_azure_enabled=True)
        self.west = Site.objects.create(tenant=self.tenant, name="Amsterdam")
        self.source = VirtualizationSource.objects.create(
            tenant=self.tenant, name="Azure", kind="azure", host=ac.HOST, port=443,
            verify_ssl=True, credentials=KEYS, sync_mode=self.MODE, sync_nat=True)
        self.url = f"/api/virtualization-sources/{self.source.pk}/"
        self.fake = estate()
        self.boss = User.objects.create_superuser("boss", "b@x.y", "pw")
        self.sign_in(self.boss)
        self.look()
        self.choose([PROD, TEST])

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
        with resolves_to(PUBLIC_IP), self.fake.patch():
            return self.client.post(f"{self.url}test/")

    def choose(self, ids, status=200):
        r = self.client.post(f"{self.url}services/", {"chosen": list(ids)}, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.data

    def sync(self, fail=False):
        with resolves_to(PUBLIC_IP), self.fake.patch(), \
                mock.patch.object(ac.AzureClient, "_sleep", lambda *a: None):
            got = sync_tasks.run_virt_sync(str(self.source.pk))
        self.source.refresh_from_db()
        (self.assertIn if fail else self.assertNotIn)("error", got, got)
        return got

    def change(self, kind, name):
        return next(c for c in VirtChange.objects.filter(kind=kind).select_related(
            "network", "vm") if (c.detail.get("name") or (c.vm or c.network).name) == name)

    def accept(self, change, status=200, **body):
        r = self.client.post(f"/api/virt-changes/{change.pk}/accept/", body, format="json")
        self.assertEqual(r.status_code, status, r.content)
        return r.data

    def accept_all(self):
        for kind in ("new_prefix", "new_guest"):
            for c in VirtChange.objects.filter(kind=kind).order_by("created_at"):
                self.accept(c)

    def where(self, ip) -> dict:
        """``{VRF name: VM name}`` of an address."""
        return {r.vrf.name if r.vrf_id else "Global": r.assigned_vm and r.assigned_vm.name
                for r in IPAddress.objects.filter(ip_address=ip)}

    def everything(self) -> str:
        return dump.serialize("json", [
            r for m in (VirtChange, VirtGuest, VirtNetwork, VirtualMachine, Prefix, IPAddress,
                        ChangeLogEntry) for r in m.objects.all()])


class ChoosingTests(SyncCase):
    def test_testing_lists_the_subscriptions(self):
        got = self.look().data
        self.assertEqual((got["ok"], got["detail"]), (True, "2 subscriptions"))
        rows = self.client.get(f"{self.url}services/").data["results"]
        self.assertEqual([(r["name"], r["chosen"], r["networks"]) for r in rows],
                         [("Production", True, 0), ("Test", True, 0)])

    def test_a_failed_test_says_how_far_it_came(self):
        for change, text in (
            (lambda f: f.answers.update({(LOGIN, f"/{DIRECTORY}/oauth2/v2.0/token"): (
                401, {}, {"error_description": "AADSTS7000222: expired"})}),
             "Signing in to Microsoft failed. The client secret has expired."),
            (lambda f: f.subscriptions.clear(), "The sign-in works, but the subscriptions can't"
             " be listed. There are none for this application."),
            (lambda f: f.unreadable.update(BOTH), "subscriptions can't be read. "),
        ):
            with self.subTest(text=text):
                self.fake = estate()
                change(self.fake)
                r = self.look()
                self.assertEqual((r.status_code, r.data["ok"]), (502, False))
                self.assertIn(text, r.data["error"])
                self.assertNotIn(SECRET, r.data["error"])

    def test_a_test_names_what_cant_be_read(self):
        self.fake.unreadable = {TEST}
        self.assertIn("Can't be read: Test.", self.look().data["detail"])

    def test_the_state_of_one_without_access_is_unknown(self):
        self.fake.subscriptions.pop(TEST)
        self.look()
        rows = self.client.get(f"{self.url}services/").data["results"]
        self.assertEqual([(r["name"], r["state"], r["gone"]) for r in rows],
                         [("Production", "Enabled", False), ("Test", "", True)])
        self.fake.subscriptions[TEST] = "Test"
        self.look()
        rows = self.client.get(f"{self.url}services/").data["results"]
        self.assertEqual({r["state"] for r in rows}, {"Enabled"})

    def test_nothing_is_read_until_one_is_chosen(self):
        self.choose([])
        self.fake.sent.clear()
        self.sync()
        self.assertEqual({s.path for s in self.fake.sent if s.host == ARM}, {"/subscriptions"})
        self.assertFalse(VirtNetwork.objects.exists() or VirtGuest.objects.exists())

    def test_only_the_chosen_one_is_asked_about(self):
        self.choose([TEST])
        self.fake.sent.clear()
        self.sync()
        asked = [json.loads(s.body)["subscriptions"] for s in self.fake.sent if s.path == GRAPH]
        self.assertTrue(asked and all(a == [TEST] for a in asked))
        self.assertEqual(VirtNetwork.objects.exclude(ext_key="public").get().name, "lab-vnet")

    def test_one_source_for_each_subscription(self):
        twin = VirtualizationSource.objects.create(
            tenant=self.tenant, name="Twin", kind="azure", host=ac.HOST, credentials=KEYS,
            services=self.source.__class__.objects.get(pk=self.source.pk).services)
        VirtualizationSource.objects.filter(pk=self.source.pk).update(
            services=[{**s, "chosen": None} for s in twin.services])
        self.assertIn("«Twin»", str(self.choose([PROD], 400)))
        VirtualizationSource.objects.filter(pk=twin.pk).update(tenant=self.other)
        self.choose([PROD])  # what another tenant reads is not said

    def test_letting_go_of_a_subscription_keeps_the_records(self):
        self.sync()
        self.accept_all()
        before = (Prefix.objects.count(), VirtualMachine.objects.count(),
                  IPAddress.objects.count())
        self.choose([PROD])
        self.sync()
        self.assertFalse(VirtChange.objects.exists())
        self.assertFalse(VirtNetwork.objects.filter(ext_key__startswith=TEST).exists())
        self.assertEqual(VirtGuest.objects.count(), 3)
        self.assertEqual(before, (Prefix.objects.count(), VirtualMachine.objects.count(),
                                  IPAddress.objects.count()))
        self.assertEqual(self.source.last_sync_status, "ok")

    def test_choosing_takes_the_right_to_change_the_source(self):
        self.sign_in(self.person("reader", ["virtualizationsource"], actions=["view"]))
        rows = self.client.get(f"{self.url}services/").data["results"]
        self.assertEqual([r["machines"] for r in rows], [0, 0])
        for call in ("services", "test", "sync"):
            self.assertEqual(self.client.post(f"{self.url}{call}/", {"chosen": []},
                                              format="json").status_code, 403)
        self.assertEqual(self.client.get(f"{self.url}diagnostics/").status_code, 403)


class ReviewTests(SyncCase):
    def test_nothing_happens_before_somebody_accepts(self):
        self.sync()
        self.assertEqual(self.source.last_sync_status, "ok")
        self.assertEqual(sorted(VirtChange.objects.values_list("kind", flat=True)),
                         ["new_guest"] * 4 + ["new_prefix"] * 4)
        for model in (VirtualMachine, Prefix, IPAddress, Cluster, VRF, NATRule):
            self.assertFalse(model.objects.exists(), model)
        rows = self.client.get(f"/api/virt-changes/?source={self.source.pk}").data["results"]
        self.assertEqual({r["kind_display"] for r in rows},
                         {"New VM", "New network", "New public addresses"})

    def test_the_second_network_of_a_range_is_proposed_with_its_own_vrf(self):
        self.sync()
        vrfs = {c.network.name: c.detail["vrf"] for c in VirtChange.objects.filter(
            kind="new_prefix")}
        own = [n for n in ("hub-vnet", "lab-vnet") if vrfs[n]["new"]]
        self.assertEqual(len(own), 1, vrfs)
        self.assertFalse(vrfs["spoke-vnet"]["new"])
        self.assertIn("is used by", self.change("new_prefix", own[0]).detail["reason"])
        self.sync()  # and the same proposal the next time
        self.assertTrue(self.change("new_prefix", own[0]).detail["vrf"]["new"])

    def test_everything_accepted(self):
        self.sync()
        self.accept_all()
        vm = VirtualMachine.objects.get(name="web-01")
        self.assertEqual((vm.vcpus, vm.memory_mb, vm.status.slug, vm.cluster.name,
                          vm.cluster.group.name, vm.cluster.type.name, vm.group.name),
                         (1, 512, "active", "Production / West Europe", "Production",
                          "Microsoft Azure", "rg-main"))
        self.assertEqual(set(self.where("10.0.1.4").values()), {"web-01", "lab-01"})
        self.assertEqual(vm.primary_ip.ip_address, "10.0.1.4")
        card = vm.interfaces.get()
        self.assertEqual((card.name, card.ip_addresses.count()), ("web-01-nic", 2))
        public = IPAddress.objects.get(ip_address="20.50.1.10")
        self.assertEqual((public.dns_name, public.status.slug),
                         ("web-01.westeurope.example.net", "active"))
        self.sync()
        self.assertFalse(VirtChange.objects.exists())
        rule = NATRule.objects.get()
        self.assertEqual((rule.external_ip.ip_address, rule.internal_ip, rule.kind),
                         ("20.50.1.10", vm.primary_ip, "static"))
        self.assertEqual({d.key: d.size_gb for d in vm.disks.all()}, {"os": 32, "lun0": 64})

    def test_a_vm_before_its_network(self):
        self.sync()
        notes = self.accept(self.change("new_guest", "web-01"))["notes"]
        self.assertIn("follow when their virtual network", notes[0])
        self.assertFalse(IPAddress.objects.exists() or Prefix.objects.exists())
        self.sync()
        self.assertFalse(IPAddress.objects.exists())
        self.assertEqual(self.source.last_sync_counts["ips_waiting"], 2)
        self.accept(self.change("new_prefix", "hub-vnet"))
        self.assertEqual(list(self.where("10.0.1.4").values()), ["web-01"])

    def test_the_networks_as_prefixes(self):
        self.sync()
        self.accept(self.change("new_prefix", "spoke-vnet"))
        space, subnet = Prefix.objects.order_by("cidr")
        self.assertEqual((space.cidr, space.status.slug, space.gateway),
                         ("10.1.0.0/16", "container", None))
        self.assertEqual((subnet.cidr, subnet.status.slug, subnet.gateway),
                         ("10.1.1.0/24", "active", "10.1.1.1"))
        self.assertIn("spoke-vnet / app", subnet.description)

    def test_a_second_sync_changes_nothing(self):
        self.sync()
        self.accept_all()
        self.sync()
        entries = ChangeLogEntry.objects.exclude(
            object_type="integrations.virtualizationsource").count()
        before = {m: list(m.objects.order_by("pk").values()) for m in (
            VirtualMachine, Prefix, IPAddress, VRF, NATRule, VMInterface, VirtPrefixLink,
            VirtNetworkLink, VirtualDisk)}
        self.sync()
        self.assertFalse(VirtChange.objects.exists())
        self.assertEqual(self.source.last_sync_skipped, [])
        self.assertEqual(ChangeLogEntry.objects.exclude(
            object_type="integrations.virtualizationsource").count(), entries)
        for model, rows in before.items():
            self.assertEqual(list(model.objects.order_by("pk").values()), rows, model)

    def test_a_new_subnet_is_proposed_and_an_ignore_is_about_one_thing(self):
        self.sync()
        self.accept_all()
        subnets = self.fake.find("spoke-vnet")["properties"]["subnets"]
        subnets.append({"name": "new", "properties": {"addressPrefix": "10.1.2.0/24"}})
        self.sync()
        change = VirtChange.objects.get()
        self.assertEqual([p["cidr"] for p in change.detail["prefixes"]], ["10.1.2.0/24"])
        self.client.post(f"/api/virt-changes/{change.pk}/ignore/")
        self.sync()
        self.assertTrue(VirtChange.objects.get().ignored)
        subnets.append({"name": "two", "properties": {"addressPrefix": "10.1.3.0/24"}})
        self.sync()
        self.assertFalse(VirtChange.objects.get().ignored)
        self.accept(change)
        self.assertEqual(Prefix.objects.filter(cidr__startswith="10.1.").count(), 4)

    def test_more_of_a_network_that_is_here_is_no_new_network(self):
        def said():
            rows = self.client.get(f"/api/virt-changes/?source={self.source.pk}").data["results"]
            return {r["vm_name"]: (r["kind_display"], r["network_known"]) for r in rows
                    if r["kind"] == "new_prefix"}

        self.sync()
        self.assertEqual(said()["spoke-vnet"], ("New network", False))
        self.accept_all()
        spaces = self.fake.find("spoke-vnet")["properties"]["addressSpace"]["addressPrefixes"]
        spaces.append("10.7.0.0/16")
        self.fake.address("one", "20.50.1.50")
        self.sync()
        self.assertEqual(said(), {"spoke-vnet": ("New prefix", True),
                                  "Public addresses": ("New public address", True)})
        spaces.append("10.8.0.0/16")
        self.fake.address("two", "20.50.1.51")
        self.sync()
        self.assertEqual({v[0] for v in said().values()}, {"New prefixes", "New public addresses"})
        # Nothing of it is left here: then it is a new one again.
        Prefix.objects.filter(cidr__startswith="10.1.").delete()
        self.sync()
        self.assertEqual(said()["spoke-vnet"], ("New network", False))

    def test_a_subnet_with_a_new_name_keeps_its_prefix(self):
        self.sync()
        self.accept_all()
        mine = Prefix.objects.get(cidr="10.1.1.0/24")
        self.fake.find("spoke-vnet")["properties"]["subnets"][0]["name"] = "renamed"
        self.sync()
        self.assertFalse(VirtChange.objects.exists())
        self.assertEqual(VirtPrefixLink.objects.get(prefix=mine).ext_key, "renamed|10.1.1.0/24")

    def test_a_vm_you_have_is_linked_and_not_overwritten(self):
        ctype = ClusterType.objects.create(tenant=self.tenant, name="X", slug="x")
        cluster = Cluster.objects.create(tenant=self.tenant, name="C", type=ctype)
        vm = VirtualMachine.objects.create(
            tenant=self.tenant, name="db-01", cluster=cluster, vcpus=2)
        self.sync()
        vm.refresh_from_db()
        self.assertEqual((vm.vcpus, vm.memory_mb, vm.cluster), (2, 16384, cluster))
        self.sync()
        self.accept(VirtChange.objects.get(kind="spec_change"))
        vm.refresh_from_db()
        self.assertEqual(vm.vcpus, 4)

    def test_a_region_is_a_question_and_the_vm_does_not_wait(self):
        self.sync()
        self.assertEqual({u["name"]: u["count"] for u in self.source.unplaced},
                         {"westeurope": 5, "northeurope": 2})
        r = self.client.post(f"{self.url}places/", {
            "scope": "datacenter", "name": "westeurope", "site_id": str(self.west.pk)},
            format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.accept(self.change("new_guest", "web-01"))
        self.accept(self.change("new_guest", "lab-01"))
        self.accept(self.change("new_prefix", "spoke-vnet"))
        sites = dict(VirtualMachine.objects.values_list("name", "site__name"))
        self.assertEqual(sites, {"web-01": "Amsterdam", "lab-01": None})
        self.assertEqual(set(Prefix.objects.values_list("site__name", flat=True)), {"Amsterdam"})

    def test_a_region_is_known_by_its_code_and_shown_by_its_name(self):
        self.fake.machine("moon", [(self.fake.hub, "web", "10.0.1.99")], region="mooneast")
        self.sync()
        rows = self.client.get(f"{self.url}places/").data["results"]
        self.assertEqual({r["name"]: r["label"] for r in rows}, {
            "westeurope": "West Europe", "northeurope": "North Europe", "mooneast": "mooneast"})
        got = self.client.get(f"/api/virt-networks/?source={self.source.pk}").data["results"]
        self.assertEqual({(r["facts"].get("region"), r["region_name"]) for r in got}, {
            ("westeurope", "West Europe"), ("northeurope", "North Europe"), (None, "")})

    def test_a_site_with_the_name_of_the_region_needs_no_question(self):
        # Made by the first version, and by this one.
        old = Site.objects.create(tenant=self.tenant, name="westeurope")
        new = Site.objects.create(tenant=self.tenant, name="North Europe")
        Site.objects.create(tenant=self.other, name="West Europe")
        self.sync()
        self.assertEqual(self.source.unplaced, [])
        self.accept_all()
        self.assertEqual(dict(VirtualMachine.objects.values_list("name", "site")), {
            "web-01": old.pk, "db-01": old.pk, "app-01": old.pk, "lab-01": new.pk})
        # Where both are, the first one is kept to.
        Site.objects.create(tenant=self.tenant, name="West Europe")
        self.fake.machine("web-02", [(self.fake.hub, "web", "10.0.1.5")])
        self.sync()
        self.accept(self.change("new_guest", "web-02"))
        self.assertEqual(VirtualMachine.objects.get(name="web-02").site, old)

    def test_a_rule_may_have_either_name(self):
        for scope, pattern in (("datacenter", "westeurope"), ("datacenter", "West Europe"),
                               ("cluster", "Production / westeurope"),
                               ("cluster", "Production / West Europe")):
            with self.subTest(pattern=pattern):
                rule = self.source.placement_rules.create(
                    scope=scope, pattern=pattern, site=self.west)
                self.sync()
                asked = {u["name"]: u["count"] - u["networks"] for u in self.source.unplaced}
                self.assertEqual(asked.get("westeurope", 0), 0)
                rule.delete()

    def test_a_question_says_how_many_are_networks(self):
        def asked():
            rows = self.client.get(f"{self.url}places/").data["results"]
            return {r["name"]: (r["count"], r["networks"]) for r in rows}

        self.sync()
        self.assertEqual(asked(), {"westeurope": (5, 2), "northeurope": (2, 1)})
        names = ("web-01", "db-01", "app-01", "lab-01")
        self.fake.remove(*names)
        self.sync()
        self.assertEqual(asked(), {"westeurope": (2, 2), "northeurope": (1, 1)})
        self.fake.remove("lab-vnet")
        self.fake.machine("solo", [], region="northeurope")
        self.sync()
        self.assertEqual(asked()["northeurope"], (1, 0))

    def test_an_answer_reaches_the_prefixes_that_are_there(self):
        self.sync()
        self.accept(self.change("new_prefix", "spoke-vnet"))
        VirtualizationSource.objects.filter(pk=self.source.pk).update(site=self.west)
        self.sync()
        self.assertEqual(set(Prefix.objects.values_list("site__name", flat=True)), {"Amsterdam"})


class OverlapTests(SyncCase):
    """Two networks with one range are two networks, whatever is done."""

    def test_an_address_goes_to_the_prefix_of_its_own_subnet(self):
        for order in (("hub-vnet", "lab-vnet"), ("lab-vnet", "hub-vnet")):
            with self.subTest(order=order):
                for model in (VirtNetwork, VirtGuest, NATRule, IPAddress, Prefix, VRF,
                              VirtualMachine):
                    model.objects.all().delete()
                self.sync()
                for name in ("web-01", "lab-01"):
                    self.accept(self.change("new_guest", name))
                for name in order:
                    self.accept(self.change("new_prefix", name))
                got = {r.assigned_vm.name: r for r in IPAddress.objects.filter(
                    ip_address="10.0.1.4").select_related("prefix", "assigned_vm")}
                self.assertEqual(set(got), {"web-01", "lab-01"})
                for vm, network in (("web-01", "hub-vnet"), ("lab-01", "lab-vnet")):
                    link = VirtPrefixLink.objects.get(prefix=got[vm].prefix)
                    self.assertEqual(link.network.name, network)

    def test_both_into_one_vrf_is_refused(self):
        self.sync()
        self.accept(self.change("new_prefix", "hub-vnet"), vrf_id=None)
        said = self.accept(self.change("new_prefix", "lab-vnet"), 400, vrf_id=None)
        self.assertIn("used by the virtual network hub-vnet in Global", said["detail"])
        self.assertEqual(Prefix.objects.filter(cidr="10.0.1.0/24").count(), 1)
        elsewhere = VRF.objects.create(tenant=self.tenant, name="Lab")
        self.accept(self.change("new_prefix", "lab-vnet"), vrf_id=str(elsewhere.pk))
        self.assertEqual(Prefix.objects.filter(cidr="10.0.1.0/24").count(), 2)

    def test_a_range_that_only_touches_is_kept_apart_too(self):
        self.sync()
        self.accept_all()
        self.fake.network("tiny", ["10.1.1.128/25"], {"x": "10.1.1.128/26"}, subscription=TEST)
        self.sync()
        change = VirtChange.objects.get()
        self.assertTrue(change.detail["vrf"]["new"])
        self.accept(change)
        self.assertEqual(Prefix.objects.get(cidr="10.1.1.128/25").vrf.name, "tiny")

    def test_a_network_that_grows_into_another_is_a_question(self):
        self.sync()
        self.accept_all()
        self.fake.find("spoke-vnet")["properties"]["addressSpace"]["addressPrefixes"].append(
            "10.0.0.0/20")
        spoke = VirtNetwork.objects.get(name="spoke-vnet")
        here = VirtNetwork.objects.get(name="hub-vnet").vrf_id == spoke.vrf_id or \
            VirtNetwork.objects.get(name="lab-vnet").vrf_id == spoke.vrf_id
        self.assertTrue(here)
        self.sync()
        change = VirtChange.objects.get()
        self.assertEqual((change.kind, change.detail.get("same")), ("match_prefix", None))
        self.accept(change, 400)
        self.accept(change, 400, vrf_id=None)
        self.accept(change, own_vrf=True)
        self.assertEqual(Prefix.objects.get(cidr="10.0.0.0/20").vrf.name, "spoke-vnet")
        self.sync()
        self.assertFalse(VirtChange.objects.exists())

    def test_what_you_recorded_is_a_question(self):
        mine = Prefix.objects.create(tenant=self.tenant, cidr="10.1.1.0/24", description="mine")
        self.sync()
        change = self.change("match_prefix", "spoke-vnet")
        self.assertEqual((change.detail["reason"], change.detail["same"]),
                         ("10.1.1.0/24 is in Global already", True))
        self.accept(change, 400)
        self.accept(self.change("new_guest", "app-01"))
        self.accept(change, vrf_id=None)
        self.assertEqual(IPAddress.objects.get(ip_address="10.1.1.4").prefix, mine)
        mine.refresh_from_db()
        self.assertEqual((mine.description, mine.gateway, mine.site), ("mine", None, None))
        self.assertFalse(VirtPrefixLink.objects.get(prefix=mine).created_prefix)

    def test_or_it_is_another_network(self):
        mine = Prefix.objects.create(tenant=self.tenant, cidr="10.1.1.0/24")
        theirs = IPAddress.objects.create(tenant=self.tenant, prefix=mine, ip_address="10.1.1.4")
        self.sync()
        self.accept(self.change("new_guest", "app-01"))
        self.accept(self.change("match_prefix", "spoke-vnet"), own_vrf=True)
        self.assertEqual(self.where("10.1.1.4"), {"Global": None, "spoke-vnet": "app-01"})
        theirs.refresh_from_db()
        self.assertEqual((theirs.prefix, theirs.assigned_vm), (mine, None))

    def test_an_address_in_a_larger_prefix_is_a_question_too(self):
        big = Prefix.objects.create(tenant=self.tenant, cidr="10.0.0.0/8")
        self.sync()
        self.assertFalse(VirtChange.objects.filter(kind="match_prefix").exists())
        IPAddress.objects.create(tenant=self.tenant, prefix=big, ip_address="10.1.1.4")
        self.sync()
        self.assertEqual(self.change("match_prefix", "spoke-vnet").detail["reason"],
                         "10.1.1.4 is in Global already")

    def test_what_you_recorded_meanwhile_is_not_taken(self):
        self.sync()
        Prefix.objects.create(tenant=self.tenant, cidr="10.1.1.0/24")
        said = self.accept(self.change("new_prefix", "spoke-vnet"), 400)
        self.assertIn("Sync again", said["detail"])

    def test_prefixes_somebody_moved_are_followed(self):
        self.sync()
        self.accept_all()
        vrf = VRF.objects.create(tenant=self.tenant, name="Spokes")
        for prefix in Prefix.objects.filter(cidr__startswith="10.1."):
            prefix.vrf = vrf
            prefix.save()
        self.fake.find("spoke-vnet")["properties"]["subnets"].append(
            {"name": "new", "properties": {"addressPrefix": "10.1.2.0/24"}})
        self.fake.machine("app-02", [(self.fake.spoke, "app", "10.1.1.5")], group="rg-spoke")
        self.sync()
        self.accept_all()
        self.assertEqual(VirtNetwork.objects.get(name="spoke-vnet").vrf, vrf)
        self.assertEqual(self.where("10.1.1.5"), {"Spokes": "app-02"})
        self.assertEqual(Prefix.objects.get(cidr="10.1.2.0/24").vrf, vrf)
        self.assertFalse(Prefix.objects.filter(cidr__startswith="10.1.", vrf=None).exists())

    def test_a_vrf_of_the_same_name_is_not_taken(self):
        VRF.objects.create(tenant=self.tenant, name="spoke-vnet")
        VirtualizationSource.objects.filter(pk=self.source.pk).update(vrf_per_network=True)
        self.sync()
        self.accept(self.change("new_prefix", "spoke-vnet"))
        self.assertEqual(Prefix.objects.get(cidr="10.1.1.0/24").vrf.name,
                         "spoke-vnet (Production)")

    def test_the_vrf_of_a_network_is_that_of_its_prefixes(self):
        self.sync()
        network = VirtNetwork.objects.get(name="hub-vnet")
        vrf = VRF.objects.create(tenant=self.tenant, name="V")
        r = self.client.patch(f"/api/virt-networks/{network.pk}/", {"vrf_id": str(vrf.pk)},
                              format="json")
        self.assertEqual(r.status_code, 400, r.content)


class AutoTests(SyncCase):
    MODE = "auto"

    def test_everything_comes_in_by_itself(self):
        got = self.sync()
        self.assertFalse(VirtChange.objects.exists())
        self.assertEqual((VirtualMachine.objects.count(), VRF.objects.count()), (4, 1))
        self.assertEqual(set(self.where("10.0.1.4").values()), {"web-01", "lab-01"})
        self.assertEqual(NATRule.objects.count(), 1)
        self.assertEqual((got["networks"], got["public_ips"], got["ips"], got["ips_waiting"]),
                         (3, 2, 5, 0))
        self.assertEqual(VirtNetworkLink.objects.count(), 4)

    def test_what_you_recorded_is_a_question_here_too(self):
        Prefix.objects.create(tenant=self.tenant, cidr="10.1.1.0/24")
        self.sync()
        self.assertEqual(VirtChange.objects.get().kind, "match_prefix")
        self.assertFalse(IPAddress.objects.filter(ip_address="10.1.1.4").exists())

    def test_a_vrf_each(self):
        VirtualizationSource.objects.filter(pk=self.source.pk).update(vrf_per_network=True)
        self.sync()
        self.assertEqual(set(VRF.objects.values_list("name", flat=True)),
                         {"hub-vnet", "spoke-vnet", "lab-vnet"})
        self.assertEqual(set(Prefix.objects.filter(vrf=None).values_list("cidr", flat=True)),
                         {"20.50.1.10/32", "20.50.1.99/32"})

    def test_an_address_that_is_something_elses_stays(self):
        self.sync()
        row = IPAddress.objects.get(ip_address="10.1.1.4")
        device = Device.objects.create(tenant=self.tenant, name="d", site=self.west)
        IPAddress.objects.filter(pk=row.pk).update(assigned_vm=None, assigned_vm_interface=None,
                                                   assigned_device=device)
        self.sync()
        row.refresh_from_db()
        self.assertEqual((row.assigned_device, row.assigned_vm), (device, None))
        self.assertIn("belongs to something else", " ".join(self.source.last_sync_skipped))

    def test_a_public_address_uses_a_prefix_you_have(self):
        mine = Prefix.objects.create(tenant=self.tenant, cidr="20.50.0.0/16")
        self.sync()
        self.assertEqual(set(IPAddress.objects.filter(ip_address__startswith="20.").values_list(
            "prefix", flat=True)), {mine.pk})

    def test_a_public_range_inside_a_network_is_not_the_public_address(self):
        self.fake.network("odd", ["20.50.0.0/16"], {"x": "20.50.1.0/24"})
        self.sync()
        self.assertFalse(IPAddress.objects.filter(ip_address="20.50.1.10").exists())
        self.assertIn("in the range of a virtual network", " ".join(self.source.last_sync_skipped))

    def test_scale_sets_are_counted_and_left_out(self):
        scale = self.fake.add("Microsoft.Compute/virtualMachineScaleSets", "workers", {})
        self.fake.machine("worker_1", [(self.fake.hub, "web", "10.0.1.77")], scale_set=scale)
        got = self.sync()
        self.assertEqual((got["scale_sets"], got["scale_set_vms"]), (1, 1))
        self.assertFalse(VirtualMachine.objects.filter(name="worker_1").exists())
        # One that joins a scale set later is not gone.
        self.fake.find("app-01")["properties"]["virtualMachineScaleSet"] = {"id": scale}
        self.sync()
        self.assertFalse(VirtChange.objects.exists())

    def test_a_network_of_a_subscription_nobody_chose(self):
        self.fake.machine("far", [(self.fake.lab, "web", "10.0.1.9")])
        self.choose([PROD])
        self.sync()
        self.assertFalse(IPAddress.objects.filter(ip_address="10.0.1.9").exists())
        self.assertIn("isn't chosen", " ".join(self.source.last_sync_skipped))

    def test_the_system_is_kept_while_the_vm_is_off(self):
        def system():
            self.sync()
            return VirtGuest.objects.get(vm__name="web-01").facts["ostype"]

        vm = self.fake.find("web-01")["properties"]
        view, storage = vm["extended"]["instanceView"], vm["storageProfile"]
        on = dict(view)
        off = {"powerState": {"code": "PowerState/deallocated"}}

        def turn(state):
            view.clear()
            view.update(state)

        self.assertEqual(system(), "ubuntu 24.04")
        turn(off)
        for _ in range(2):
            self.assertEqual(system(), "ubuntu 24.04")
        # As the first version stored it.
        guest = VirtGuest.objects.get(vm__name="web-01")
        guest.facts = {k: v for k, v in guest.facts.items() if k not in ("os_type", "os_disk")}
        guest.save()
        self.assertEqual(system(), "ubuntu 24.04")
        # It is updated once the VM runs.
        turn({**on, "osVersion": "26.04"})
        self.assertEqual(system(), "ubuntu 26.04")
        for rebuild, now in (
            (lambda: storage["imageReference"].update(sku="other"), "Linux"),
            (lambda: storage["osDisk"].update(name="restored"), "Linux"),
            (lambda: storage["osDisk"].update(osType="Windows"), "Windows"),
        ):
            turn(on)
            self.assertEqual(system(), "ubuntu 24.04")
            turn(off)
            rebuild()
            for _ in range(2):
                self.assertEqual(system(), now)

    def test_a_card_that_is_missing_in_the_answer_keeps_its_interface(self):
        self.sync()
        self.fake.remove("web-01-nic")
        self.sync()
        self.assertTrue(VMInterface.objects.filter(name="web-01-nic").exists())
        self.assertFalse(VirtChange.objects.exists())

    def test_a_cluster_of_the_first_version_is_found_again(self):
        ctype = ClusterType.objects.create(
            tenant=self.tenant, name="Microsoft Azure", slug="microsoft-azure")
        old = Cluster.objects.create(
            tenant=self.tenant, name="Production / westeurope", type=ctype)
        Cluster.objects.create(tenant=self.other, name="Test / northeurope", type=ctype)
        for _ in range(2):
            self.sync()
            self.assertEqual(
                set(Cluster.objects.filter(tenant=self.tenant).values_list("name", flat=True)),
                {"Production / westeurope", "Test / North Europe"})
        self.assertEqual(set(VirtualMachine.objects.filter(
            cluster=old).values_list("name", flat=True)), {"web-01", "db-01", "app-01"})
        # Somebody gives it the new name by hand: it stays the same cluster.
        Cluster.objects.filter(pk=old.pk).update(name="Production / West Europe")
        self.fake.machine("web-02", [(self.fake.hub, "web", "10.0.1.5")])
        self.sync()
        self.assertEqual(Cluster.objects.filter(tenant=self.tenant).count(), 2)
        self.assertEqual(VirtualMachine.objects.get(name="web-02").cluster, old)

    def test_two_subscriptions_with_one_name(self):
        self.fake.subscriptions[TEST] = "Production"
        self.sync()
        self.assertEqual(set(Cluster.objects.values_list("name", flat=True)), {
            f"Production ({PROD[:8]}) / West Europe", f"Production ({TEST[:8]}) / North Europe"})

    def test_a_vrf_of_another_tenant_or_site_is_not_written_to(self):
        foreign = VRF.objects.create(tenant=self.other, name="F")
        VirtualizationSource.objects.filter(pk=self.source.pk).update(vrf=foreign)
        self.sync(fail=True)
        self.assertFalse(Prefix.objects.exists())
        local = VRF.objects.create(tenant=self.tenant, name="L", owning_site=self.west)
        VirtualizationSource.objects.filter(pk=self.source.pk).update(vrf=local)
        self.sync()
        self.assertFalse(Prefix.objects.filter(vrf=local).exists())
        self.assertIn("is local to a site", " ".join(self.source.last_sync_skipped))
        VirtualizationSource.objects.filter(pk=self.source.pk).update(site=self.west)
        self.sync()
        self.assertTrue(Prefix.objects.filter(vrf=local).exists())

    def test_queries_do_not_grow_with_the_prefixes_and_addresses(self):
        def cost() -> int:
            self.sync()
            with CaptureQueriesContext(connection) as seen:
                self.sync()
            return len(seen)

        first = cost()
        subnets = self.fake.find("spoke-vnet")["properties"]["subnets"]
        subnets += [{"name": f"s{n}", "properties": {"addressPrefix": f"10.1.{n}.0/24"}}
                    for n in range(10, 60)]
        card = self.fake.find("app-01-nic")["properties"]["ipConfigurations"]
        card += [{"id": f"/c/{n}", "properties": {
            "privateIPAddress": f"10.1.{n}.4",
            "subnet": {"id": f"{self.fake.spoke}/subnets/s{n}"}}} for n in range(10, 60)]
        for n in range(30):
            self.fake.address(f"p{n}", f"20.60.0.{n}")
        self.assertLessEqual(cost(), first + 2)
        self.assertEqual(IPAddress.objects.filter(assigned_vm__name="app-01").count(), 51)


class DnsNameTests(SyncCase):
    """The DNS name of a public address follows Azure where it is Azure's."""

    MODE = "auto"
    IP = "20.50.1.99"

    def label(self, name: str, resource="nat-ip") -> None:
        self.fake.find(resource)["properties"]["dnsSettings"] = {"fqdn": name} if name else None

    def row(self) -> IPAddress:
        return IPAddress.objects.get(tenant=self.tenant, ip_address=self.IP)

    def after(self, name: str) -> str:
        """The name here after a sync with ``name`` in Azure."""
        self.label(name)
        self.sync()
        return self.row().dns_name

    def write(self, name: str) -> None:
        IPAddress.objects.filter(pk=self.row().pk).update(dns_name=name)

    def test_it_follows_azure(self):
        self.assertEqual(self.after(""), "")
        for name in ("a.example.net", "b.example.net", "", "c.example.net", "c.example.net"):
            self.assertEqual(self.after(name), name)
        entries = ChangeLogEntry.objects.filter(
            object_type="api.ipaddress", object_id=str(self.row().pk), action="update")
        self.assertEqual(entries.count(), 4)
        self.assertEqual({e.cause for e in entries}, {"Azure sync"})

    def test_a_name_from_the_start_follows_too(self):
        self.label("a.example.net")
        for mode in ("auto", "review"):
            with self.subTest(mode=mode):
                IPAddress.objects.all().delete()
                VirtNetwork.objects.all().delete()
                VirtualizationSource.objects.filter(pk=self.source.pk).update(sync_mode=mode)
                self.sync()
                self.accept_all()
                self.assertEqual(self.row().dns_name, "a.example.net")
                self.assertEqual(self.after("b.example.net"), "b.example.net")
                self.assertEqual(self.after("a.example.net"), "a.example.net")

    def test_a_name_somebody_wrote_stays(self):
        self.after("a.example.net")
        self.write("mine.example.net")
        for name in ("a.example.net", "b.example.net", "", "mine.example.net", "c.example.net"):
            self.assertEqual(self.after(name), "mine.example.net")

    def test_a_name_from_before_it_was_remembered_stays(self):
        self.after("a.example.net")
        VirtNetwork.objects.update(dns_names={})
        self.assertEqual(self.after("b.example.net"), "a.example.net")
        self.write("")
        self.assertEqual(self.after("b.example.net"), "b.example.net")

    def test_a_name_that_was_emptied_here_is_not_set_again(self):
        self.after("a.example.net")
        self.write("")
        self.assertEqual(self.after("a.example.net"), "")
        self.assertEqual(self.after("b.example.net"), "b.example.net")

    def test_an_address_you_had(self):
        prefix = Prefix.objects.create(tenant=self.tenant, cidr="20.50.1.0/24")
        mine = IPAddress.objects.create(
            tenant=self.tenant, prefix=prefix, ip_address=self.IP, description="mine")
        foreign = IPAddress.objects.create(
            tenant=self.other, ip_address=self.IP, prefix=Prefix.objects.create(
                tenant=self.other, cidr="20.50.1.0/24"))
        for name in ("a.example.net", "b.example.net", "", "c.example.net"):
            self.assertEqual(self.after(name), name)
        self.assertEqual((self.row().pk, self.row().description), (mine.pk, "mine"))
        foreign.refresh_from_db()
        self.assertEqual(foreign.dns_name, "")
        # It isn't the sync's: nothing is proposed when Azure lets go of it.
        self.fake.remove("nat-ip")
        self.sync()
        self.assertFalse(VirtChange.objects.exists())
        self.assertEqual(self.row().dns_name, "c.example.net")

    def test_an_address_that_was_deleted(self):
        self.after("a.example.net")
        old = self.row()
        old.delete()
        prefix = Prefix.objects.create(tenant=self.tenant, cidr="20.50.1.0/24")
        IPAddress.objects.create(
            tenant=self.tenant, prefix=prefix, ip_address=self.IP, dns_name="a.example.net")
        # A new row, with a name the sync didn't set.
        self.assertEqual(self.after("b.example.net"), "a.example.net")
        self.assertNotIn(str(old.pk), VirtNetwork.objects.get(ext_key="public").dns_names)
        self.row().delete()
        self.assertEqual(self.after("b.example.net"), "b.example.net")
        self.assertEqual(self.after("c.example.net"), "c.example.net")

    def test_a_dynamic_address_keeps_its_name_while_it_is_away(self):
        self.after("a.example.net")
        there = self.fake.find("nat-ip")["properties"]
        ip = there.pop("ipAddress")
        self.sync()
        self.assertEqual(self.row().dns_name, "a.example.net")
        there["ipAddress"] = ip
        self.assertEqual(self.after("b.example.net"), "b.example.net")

    def test_a_change_made_while_the_sync_runs_wins(self):
        self.after("a.example.net")
        real = azure_sync._set_names

        def then_somebody_writes(network):
            self.write("mine.example.net")
            return real(network)

        with mock.patch.object(azure_sync, "_set_names", then_somebody_writes):
            self.assertEqual(self.after("b.example.net"), "mine.example.net")


class GoneTests(SyncCase):
    MODE = "auto"

    def setUp(self):
        super().setUp()
        VirtualizationSource.objects.filter(pk=self.source.pk).update(auto_prune=True)
        self.sync()
        self.count = {m: m.objects.count() for m in (VirtualMachine, Prefix, IPAddress, VRF)}

    def nothing_lost(self):
        self.assertEqual(self.count, {m: m.objects.count() for m in self.count})

    def test_a_machine_is_marked_and_kept(self):
        self.fake.remove("app-01", "app-01-nic", "app-01-os")
        for _ in range(2):
            self.sync()
            self.nothing_lost()
        VirtGuest.objects.update(missing_since=timezone.now() - timedelta(days=400))
        self.sync()
        self.nothing_lost()
        self.accept(self.change("gone", "app-01"))
        self.nothing_lost()
        self.assertEqual(VirtualMachine.objects.get(name="app-01").status.slug, "offline")

    def test_a_subnet_and_a_network(self):
        mine = Prefix.objects.get(cidr="10.0.2.0/24")
        self.fake.find("hub-vnet")["properties"]["subnets"].pop()
        self.fake.remove("spoke-vnet")
        self.sync()
        self.nothing_lost()
        self.assertEqual(VirtChange.objects.filter(kind="gone").count(), 2)
        self.accept(self.change("gone", "hub-vnet"))
        self.accept(self.change("gone", "spoke-vnet"))
        self.nothing_lost()
        gone = set(Prefix.objects.filter(status__slug="deprecated").values_list("cidr", flat=True))
        self.assertEqual(gone, {mine.cidr, "10.1.0.0/16", "10.1.1.0/24"})
        self.assertFalse(VirtNetwork.objects.filter(name="spoke-vnet").exists())

    def test_what_comes_back_is_no_longer_gone(self):
        kept = self.fake.find("spoke-vnet")
        self.fake.remove("spoke-vnet")
        self.sync()
        self.assertIsNotNone(VirtNetwork.objects.get(name="spoke-vnet").missing_since)
        self.fake.resources.append(kept)
        self.sync()
        self.assertFalse(VirtChange.objects.exists())
        self.assertIsNone(VirtNetwork.objects.get(name="spoke-vnet").missing_since)

    def test_a_public_address(self):
        self.fake.remove("nat-ip")
        self.sync()
        self.nothing_lost()
        self.accept(VirtChange.objects.get(kind="gone"))
        self.assertEqual(IPAddress.objects.get(ip_address="20.50.1.99").status.slug, "deprecated")
        self.fake.find("web-01-ip")["properties"]["ipAddress"] = "20.50.1.11"
        self.sync()
        self.assertEqual(VirtChange.objects.get().detail["prefixes"][0]["cidr"], "20.50.1.10")
        self.assertEqual(NATRule.objects.get().external_ip.ip_address, "20.50.1.11")

    def test_half_an_answer_is_never_gone(self):
        def second(kind):
            asked = [0]

            def answer(_fake):
                asked[0] += 1
                return (503, {}, "") if asked[0] == 2 else None
            return {kind: answer}

        before = self.everything()
        for change in (
            lambda f: f.unreadable.add(TEST), lambda f: f.unreadable.update(BOTH),
            lambda f: f.subscriptions.pop(TEST),
            lambda f: f.answers.update({VMS: (200, {}, {"data": [], "totalRecords": 4})}),
            lambda f: (setattr(f, "page", 1), f.answers.update(second(VMS))),
            lambda f: (setattr(f, "page", 1), f.answers.update(second(NETS))),
            lambda f: f.answers.update({CARDS: (429, {"Retry-After": "1"}, {})}),
            lambda f: f.answers.update({SUBS: (200, {}, HTML)}),
        ):
            self.fake = estate()
            change(self.fake)
            self.sync(fail=True)
            self.assertFalse(VirtChange.objects.exists() or VirtGuest.objects.filter(
                missing_since__isnull=False).exists())
        self.assertEqual(self.everything(), before)
        self.assertEqual(self.source.last_sync_status, "failed")


class RightsTests(SyncCase):
    ALL = ["virtchange", "virtualizationsource", "virtualmachine", "prefix", "ipaddress", "vrf"]

    def test_accepting_takes_the_right_to_what_it_writes(self):
        self.sync()
        network, vm = self.change("new_prefix", "spoke-vnet"), self.change("new_guest", "app-01")
        for lacks, change, body in (("prefix", network, {}), ("vrf", network, {"own_vrf": True}),
                                    ("virtualmachine", vm, {})):
            with self.subTest(lacks=lacks):
                self.sign_in(self.person(f"no-{lacks}", [t for t in self.ALL if t != lacks]))
                self.accept(change, 400, **body)
                self.assertFalse(Prefix.objects.exists() or VRF.objects.exists()
                                 or VirtualMachine.objects.exists())
        self.sign_in(self.person("no-ip", [t for t in self.ALL if t != "ipaddress"]))
        self.accept(vm)
        self.accept(network, 400)
        self.sign_in(self.person("all", self.ALL))
        self.accept(network)

    def test_a_right_at_another_site(self):
        VirtualizationSource.objects.filter(pk=self.source.pk).update(site=self.west)
        away = Site.objects.create(tenant=self.tenant, name="Away")
        self.sync()
        self.sign_in(self.person("away", ["prefix", "ipaddress", "virtualmachine"], sites=[away]))
        grant = ObjectPermission.objects.create(
            name="inbox", object_types=["virtchange"], actions=["view", "change"])
        grant.users.add(User.objects.get(username="away"))
        grant.tenants.add(self.tenant)
        for kind, name in (("new_prefix", "spoke-vnet"), ("new_guest", "app-01")):
            self.accept(self.change(kind, name), 400)
        self.assertFalse(Prefix.objects.exists() or VirtualMachine.objects.exists())

    def test_only_a_vrf_the_reader_may_see(self):
        self.sync()
        change = self.change("new_prefix", "spoke-vnet")
        foreign = VRF.objects.create(tenant=self.other, name="F")
        self.accept(change, 400, vrf_id=str(foreign.pk))
        mine = VRF.objects.create(tenant=self.tenant, name="M")
        self.sign_in(self.person("novrf", [t for t in self.ALL if t != "vrf"]))
        self.accept(change, 400, vrf_id=str(mine.pk))

    def test_another_tenant_sees_nothing(self):
        self.sync()
        change = VirtChange.objects.first()
        self.sign_in(self.boss, self.other)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.accept(change, 404)
        self.assertEqual(self.client.get("/api/virt-networks/").data["count"], 0)

    def test_the_networks_page_shows_what_the_reader_may_see(self):
        self.sync()
        self.accept(self.change("new_prefix", "spoke-vnet"))
        url = f"/api/virt-networks/?source={self.source.pk}"
        rows = {r["name"]: r for r in self.client.get(url).data["results"]}
        self.assertEqual({n: r["state"] for n, r in rows.items()}, {
            "spoke-vnet": "here", "hub-vnet": "review", "lab-vnet": "review",
            "Public addresses": "review"})
        self.assertEqual([p["cidr"] for p in rows["spoke-vnet"]["prefixes"]],
                         ["10.1.0.0/16", "10.1.1.0/24"])
        self.sign_in(self.person("nets", ["virtnetwork"], actions=["view"]))
        rows = {r["name"]: r for r in self.client.get(url).data["results"]}
        self.assertEqual(rows["spoke-vnet"]["prefixes"], [])


class ConnectionTests(SyncCase):
    def make(self, **more):
        return self.client.post("/api/virtualization-sources/", {
            "name": "New", "kind": "azure", **KEYS, **more}, format="json")

    def test_making_one(self):
        r = self.make()
        self.assertEqual(r.status_code, 201, r.content)
        self.assertEqual((r.data["host"], r.data["port"], r.data["verify_ssl"],
                          r.data["auto_prune"], r.data["sync_nat"], r.data["directory_id"], r.data["client_id"]),
                         (ac.HOST, 443, True, False, True, DIRECTORY, APPLICATION))
        self.assertNotIn(SECRET, r.content.decode())
        self.assertNotIn("secret", r.data)
        for bad, field in (({"directory_id": "contoso.com"}, "directory_id"),
                           ({"client_id": "../x"}, "client_id"), ({"secret": ""}, "secret"),
                           ({"secret": "a b"}, "secret"), ({"host": "evil.example"}, "host")):
            r = self.make(**{"name": "Bad", **bad})
            self.assertEqual((r.status_code, list(r.data)), (400, [field]), bad)

    def test_the_secret_belongs_to_the_application_and_directory(self):
        for field in ("directory_id", "client_id"):
            r = self.client.patch(self.url, {field: PROD}, format="json")
            self.assertEqual((r.status_code, list(r.data)), (400, ["secret"]), field)
        r = self.client.patch(self.url, {"client_id": PROD, "secret": "other"}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.source.refresh_from_db()
        self.assertEqual(self.source.credentials["secret"], "other")
        r = self.client.patch(self.url, {
            "name": "Renamed", "directory_id": DIRECTORY.upper()}, format="json")
        self.assertEqual(r.status_code, 200, r.content)

    def test_a_source_stays_what_it_is(self):
        for kind in ("proxmox", "datalix"):
            r = self.client.patch(self.url, {"kind": kind, "host": "h"}, format="json")
            self.assertEqual(r.status_code, 400)

    def test_it_is_off_until_it_is_turned_on(self):
        IntegrationSettings.objects.filter(tenant=self.tenant).update(
            virt_azure_enabled=False, virt_proxmox_enabled=True)
        self.assertEqual(self.make().status_code, 400)
        self.fake.sent.clear()
        self.assertEqual(self.sync(), {"skipped": "toggle-off"})
        self.assertEqual(self.fake.sent, [])

    def test_sync_now_runs_in_the_background(self):
        with lanes():
            r = self.client.post(f"{self.url}sync/")
        self.assertEqual((r.status_code, r.data["queued"]), (202, True))

    def test_no_secret_anywhere(self):
        self.sync()
        self.accept_all()
        self.source.refresh_from_db()
        text = self.everything() + json.dumps(self.client.get(self.url).data, default=str)
        text += self.source.last_sync_log + json.dumps(self.source.diagnostics)
        for secret in (SECRET, TOKEN, ADMIN):
            self.assertNotIn(secret, text)

    def test_the_diagnostics_hold_no_values(self):
        self.fake.find("web-01")["tags"] = {"state": "hush", "secret-project": "x"}
        self.sync()
        self.accept_all()
        r = self.client.get(f"{self.url}diagnostics/")
        text = r.content.decode()
        self.assertEqual(r.data["run"]["surprises"], {})
        self.assertIn("PowerState/deallocated", text)
        for value in ("web-01", "hub-vnet", "10.0.", "20.50", "Production", "rg-main", PROD,
                      DIRECTORY, APPLICATION, SECRET, "hush", "secret-project"):
            self.assertNotIn(value, text)

    def test_the_facts_card(self):
        self.sync()
        self.accept(self.change("new_guest", "web-01"))
        vm = VirtualMachine.objects.get()
        got = self.client.get(f"/api/provider-facts/?virtual_machine={vm.pk}").data
        self.assertEqual((got["source"]["kind"], got["facts"]["size"], got["facts"]["tags"]),
                         ("azure", "Standard_B1ls", {"env": "prod"}))
        self.assertEqual((got["facts"]["region"], got["facts"]["region_name"]),
                         ("westeurope", "West Europe"))
