"""Catalyst Center: the read-only client and the connection API, against a
stand-in written from Cisco's published definitions. No test talks to a
controller."""
from __future__ import annotations

import base64
import json
from unittest import mock

import requests
from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from rest_framework.test import APITestCase

from audit.models import ChangeLogEntry
from core.models import Organization, Tenant

from . import catalyst_client as cc
from .catalyst_fields import (
    SiteTree,
    device_row,
    give_keys,
    group_of,
    member_rows,
    port_changes,
    port_key,
    port_row,
    share_ports,
    site_row,
    units_of,
)
from .models import CatalystConnection, IntegrationSettings
from .tests_catalyst_fake import HOST, PASSWORD, USER, FakeController, campus, member, port
from .tests_servicenow import PUBLIC_IP, resolves_to

HTML = "<!DOCTYPE html><html><body>Login</body></html>"


def conn(**kw):
    return CatalystConnection(**{
        "name": "CC", "address": HOST,
        "credentials": {"username": USER, "password": PASSWORD}, **kw})


class AddressTests(SimpleTestCase):
    def test_accepted(self):
        for given, want in (
            (HOST, HOST), (f" https://{HOST.upper()}/ ", HOST), (f"{HOST}:443", HOST),
            (f"https://{HOST}:8443/dna/home?x=1", f"{HOST}:8443"), ("10.0.0.5", "10.0.0.5"),
            ("dnac", "dnac"), ("https://[2001:db8::5]", "[2001:db8::5]"),
        ):
            with self.subTest(given=given):
                self.assertEqual(cc.normalize_address(given), want)

    def test_refused(self):
        for given in ("", "http://dnac.example.com", "https://u:p@dnac.example.com", "a b",
                      "https://x:99999", "dnac!.com", "ftp://x"):
            with self.subTest(given=given), self.assertRaises(ValueError):
                cc.normalize_address(given)


class ClientTests(TestCase):
    # TestCase, not SimpleTestCase: the outbound guard reads its allow-list.

    def run_client(self, fake, fn, c=None, **kw):
        with resolves_to(PUBLIC_IP), fake.patch(), cc.CatalystClient(c or conn(), **kw) as cl:
            self.slept = []
            cl._sleep = self.slept.append
            return fn(cl)

    def fails(self, fake, code, fn=lambda c: c.page(cc.DEVICES), **kw):
        with self.assertRaises(cc.CatalystError) as caught:
            self.run_client(fake, fn, **kw)
        self.assertEqual(caught.exception.code, code, str(caught.exception))
        for secret in (PASSWORD, "token-1"):
            self.assertNotIn(secret, str(caught.exception))
        return caught.exception

    def test_token_then_call(self):
        fake = FakeController()
        fake.add("a", "S1")
        self.assertEqual(len(self.run_client(fake, lambda c: c.page(cc.DEVICES)).rows), 1)
        token, call = fake.sent
        self.assertEqual((token.method, token.path), ("POST", cc.TOKEN))
        self.assertEqual(token.headers["Authorization"],
                         "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode())
        self.assertEqual(call.headers["X-Auth-Token"], "token-1-abcdef")
        self.assertNotIn("Authorization", call.headers)
        self.assertEqual(call.params, {"offset": "1", "limit": "500"})

    def test_an_expired_token_is_renewed_once(self):
        fake = FakeController(token_calls=2)
        fake.add("a", "S1")
        self.run_client(fake, lambda c: [c.page(cc.DEVICES) for _ in range(5)])
        self.assertEqual(fake.tokens, 3)
        refused = FakeController(answers={cc.DEVICES: (401, {}, {"message": "nope"})})
        self.fails(refused, "api_unauthorized")
        self.assertEqual(refused.tokens, 2)

    def test_every_error_says_what_it_is(self):
        for answer, code in (
            ((403, {}, {"response": {"message": "Role does not have valid permissions"}}),
             "forbidden"),
            ((404, {}, HTML), "not_found"), ((501, {}, ""), "not_found"),
            ((500, {}, {"response": {"detail": "boom"}}), "server"), ((200, {}, HTML), "not_json"),
            ((200, {}, "{oops"), "not_json"), ((200, {}, {"response": {"a": 1}}), "shape"),
            ((200, {}, {"version": "1.0"}), "shape"), ((302, {"Location": "/x"}, ""), "redirect"),
            (requests.exceptions.SSLError("x"), "tls"),
            (requests.exceptions.ConnectionError("x"), "unreachable"),
            (requests.exceptions.ReadTimeout("x"), "timeout"),
        ):
            with self.subTest(code=code):
                exc = self.fails(FakeController(answers={cc.DEVICES: answer}), code)
                if code == "forbidden":
                    self.assertIn("valid permissions", str(exc))
        self.fails(FakeController(), "credentials",
                   c=conn(credentials={"username": USER, "password": "wrong-one"}))
        with self.assertRaises(cc.CatalystError) as caught, resolves_to("10.0.0.5"):
            cc.CatalystClient(conn()).login()
        self.assertEqual(caught.exception.code, "blocked")

    def test_the_controllers_text_never_repeats_the_login(self):
        exc = self.fails(FakeController(answers={cc.DEVICES: (403, {}, {
            "response": {"message": f"<b>bad</b> {PASSWORD} for token-1-abcdef"}})}), "forbidden")
        self.assertIn("bad", str(exc))
        self.assertNotIn("<b>", str(exc))

    def test_empty_answers_are_empty_lists(self):
        for answer in ((204, {}, ""), (200, {}, {"response": None}), (200, {}, {"response": []}),
                       (200, {}, [])):
            got = self.run_client(FakeController(answers={cc.DEVICES: answer}),
                                  lambda c: c.page(cc.DEVICES))
            self.assertEqual((got.rows, got.next), ([], None))

    def test_paging(self):
        fake = FakeController()
        for n in range(1201):
            fake.add(f"d{n}", f"S{n}")
        got = self.run_client(fake, lambda c: [
            (len(p.rows), p.next) for p in (c.page(cc.DEVICES, o, total=1201)
                                            for o in (1, 501, 1001))])
        self.assertEqual(got, [(500, 501), (500, 1001), (201, None)])
        # A short page in the middle is not the end while the count says more.
        self.assertEqual(self.run_client(
            fake, lambda c: c.page(cc.DEVICES, 1001, total=5000).next), 1501)
        # Objects only.
        fake.devices[0] = "text"
        self.assertEqual(len(self.run_client(fake, lambda c: c.page(cc.DEVICES)).rows), 499)

    def test_a_smaller_page_when_the_controller_refuses_the_large_one(self):
        fake = FakeController(page_cap=100)
        for n in range(150):
            fake.add(f"d{n}", f"S{n}")
        page = self.run_client(fake, lambda c: c.page(cc.DEVICES))
        self.assertEqual((len(page.rows), page.next), (100, 101))

    def test_a_controller_that_ignores_the_offset(self):
        fake = FakeController(answers={cc.DEVICES: (200, {}, {"response": [
            {"id": f"x{n}"} for n in range(500)]})})
        page = self.run_client(fake, lambda c: c.page(cc.DEVICES, 501, before="x0"))
        self.assertEqual((page.rows, page.next), ([], None))

    def test_the_request_limit(self):
        fake = FakeController(limits=[2, 3], retry_after="7")
        fake.add("a", "S1")
        self.run_client(fake, lambda c: c.page(cc.DEVICES), patient=True, budget=600)
        self.assertEqual(self.slept, [7, 7])
        exc = self.fails(FakeController(limits=[2], retry_after="7"), "rate_limited")
        self.assertEqual((exc.retry_after, self.slept), (7, []))
        for kw in ({"retry_after": "900"}, {"limits": range(2, 30)}):
            self.fails(FakeController(**{"limits": [2], **kw}), "rate_limited",
                       patient=True, budget=600)
        self.run_client(FakeController(limits=[2], retry_after=""),
                        lambda c: c.page(cc.DEVICES), patient=True, budget=600)
        self.assertEqual(self.slept, [60])

    def test_a_run_stays_under_the_documented_calls_per_minute(self):
        fake = FakeController()
        self.run_client(fake, lambda c: [c.page(cc.SITES) for _ in range(95)],
                        patient=True, budget=600)
        self.assertGreaterEqual(len(self.slept), 1)


class ParseTests(SimpleTestCase):
    def test_one_port_two_spellings(self):
        for a, b in (("Gi1/0/1", "GigabitEthernet1/0/1"), ("Te1/1/1", "TenGigabitEthernet1/1/1"),
                     ("Po10", "Port-channel10"), ("Vl20", "Vlan20"), ("gi 1/0/1", "Gi1/0/1"),
                     ("Twe1/0/1", "TwentyFiveGigE1/0/1"), ("Lo0", "Loopback0")):
            self.assertEqual(port_key(a), port_key(b))
        self.assertNotEqual(port_key("Gi1/0/1"), port_key("Gi1/0/11"))
        self.assertNotEqual(port_key("Gi1/0/1"), port_key("Te1/0/1"))

    def test_ports(self):
        row = port_row(port(1, "d", "GigabitEthernet1/0/1", description="<< uplink >>",
                            adminStatus="DOWN", mtu="9198", macAddress="001B.0C00.0001"))
        self.assertEqual(row, {"dev": "d", "n": "GigabitEthernet1/0/1", "d": "<< uplink >>",
                               "m": "00:1b:0c:00:00:01", "u": 9198, "e": False})
        for name in ("Null0", "Bluetooth0/4", "StackSub-St1-1", None, "x" * 80):
            self.assertIsNone(port_row(port(1, "d", name)))
        for odd in ({}, {"deviceId": None, "portName": 5}, {"deviceId": "d", "portName": []}):
            self.assertIsNone(port_row(odd))
        bare = port_row({"deviceId": "d", "portName": "Vlan1", "mtu": "x", "macAddress": None})
        self.assertEqual(bare, {"dev": "d", "n": "Vlan1", "v": True})

    def test_port_changes_by_owner(self):
        have = [{"id": 1, "name": "Gi1/0/1", "snmp_name": "", "description": "ours",
                 "mac_address": "", "mtu": None, "enabled": True}]
        ports = [{"n": "GigabitEthernet1/0/1", "d": "theirs", "m": "00:1b:0c:00:00:01",
                  "e": False}, {"n": "GigabitEthernet1/0/2"}]
        kept = port_changes(have, ports, "danbyte")
        self.assertEqual([p["n"] for p in kept["add"]], ["GigabitEthernet1/0/2"])
        self.assertEqual(kept["set"][0]["fields"], {"mac_address": "00:1b:0c:00:00:01"})
        self.assertFalse(kept["set"][0]["over"])
        taken = port_changes(have, ports, "catalyst")["set"][0]
        self.assertEqual((taken["fields"]["description"], taken["fields"]["enabled"],
                          taken["over"]), ("theirs", False, True))
        twice = [*have, {**have[0], "id": 2, "name": "GigabitEthernet1/0/1"}]
        self.assertEqual(port_changes(twice, ports[:1], "catalyst"), {"add": [], "set": []})

    def test_stacks(self):
        d = device_row({"id": "x", "hostname": "sw", "serialNumber": "A1, B2",
                        "platformId": "C9300-24P, C9300-48P", "managementIpAddress": "10.0.0.1"})
        plain = units_of(d, None)
        self.assertEqual([(u.name, u.serial, u.model, u.member, u.ip) for u in plain],
                         [("sw-1", "A1", "C9300-24P", 1, "10.0.0.1"),
                          ("sw-2", "B2", "C9300-48P", 2, "")])
        members = member_rows({"response": {"stackSwitchInfo": [
            member(3, "B2", role="MASTER"), member(1, "A1"),
            member(2, None, state="PROVISIONED"), member(4, "C3", role="NOTMEMBER"), "x"]}})
        units = units_of(d, members)
        self.assertEqual([(u.name, u.member, u.stack["master"]) for u in units],
                         [("sw-3", 3, True), ("sw-1", 1, False)])
        share_ports(units, [{"dev": "x", "n": n} for n in
                            ("Gi1/0/1", "GigabitEthernet1/0/1", "Gi3/0/1", "Vlan1", "Gi0/0",
                             "Gi9/0/1")])
        self.assertEqual([[p["n"] for p in u.ports] for u in units],
                         [["Gi3/0/1", "Vlan1", "Gi0/0", "Gi9/0/1"], ["Gi1/0/1"]])
        for odd in (None, {}, {"response": None}, {"response": {"stackSwitchInfo": 4}}, []):
            self.assertEqual(member_rows(odd), [])
        # The newer device list sends arrays.
        self.assertEqual(device_row({"serialNumbers": ["A", "B"]})["serials"], ["A", "B"])

    def test_keys_and_groups(self):
        rows = [device_row({"id": i, "hostname": i, "serialNumber": s})
                for i, s in (("a", "S1"), ("b", "s1"), ("c", None), ("d", "S2"))]
        units = [u for r in rows for u in units_of(r, None)]
        give_keys(units)
        self.assertEqual([u.key for u in units], ["id:a:0", "id:b:0", "id:c:0", "sn:s2"])
        self.assertEqual([bool(u.problem) for u in units], [True, True, False, False])
        self.assertEqual(
            [group_of(*a) for a in (
                ("Unified AP", "", "ACCESS"), ("Wireless Controller", "", "ACCESS"),
                ("Switches and Hubs", "", "ACCESS"), ("Routers", "", "BORDER ROUTER"),
                ("", "", "BORDER_ROUTER"), ("", "", ""))],
            ["ap", "wlc", "access", "border", "border", "other"])

    def test_site_trees_of_both_releases(self):
        fake = FakeController()
        dk = fake.area("Denmark")
        b = fake.building("HQ", dk, "Main 1")
        f = fake.floor("1st", b)
        for rows in (fake.sites, [fake._older(s) for s in fake.sites],
                     [{**fake._older(s), "parentId": None} for s in fake.sites]):
            tree = SiteTree([site_row(r) for r in rows])
            self.assertEqual(tree.tops(), [dk])
            self.assertEqual(tree.chain(f)[:3], [f, b, dk])
            self.assertEqual(tree.path(f), "Denmark / HQ / 1st")
            self.assertEqual(tree.nodes[b]["address"], "Main 1")
            self.assertEqual([p["id"] for p in tree.places()], [dk, b])
            self.assertEqual(tree.below([dk]), [b, f])
        looped = SiteTree([{"id": "a", "parent": "b", "name": "a", "path": "a", "type": "area",
                            "address": ""}, {"id": "b", "parent": "a", "name": "b", "path": "b",
                                             "type": "area", "address": ""}])
        self.assertEqual(looped.chain("a"), ["a", "b"])


class ConnectionApiTests(APITestCase):
    def setUp(self):
        self.tenant = Tenant.objects.create(
            name="T", slug="t", org=Organization.objects.create(name="O", slug="o"))
        self.toggle = IntegrationSettings.objects.create(
            tenant=self.tenant, catalyst_enabled=True)
        self.user = User.objects.create_superuser("root", password="x")
        self.client.force_authenticate(self.user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.pk)
        s.save()
        self.url = "/api/catalyst-connections/"

    def add(self, **kw):
        return self.client.post(self.url, {
            "name": "CC", "address": f"https://{HOST}/", "username": USER,
            "password": PASSWORD, **kw}, format="json")

    def test_off_by_default_and_hidden(self):
        self.assertFalse(IntegrationSettings._meta.get_field("catalyst_enabled").default)
        IntegrationSettings.objects.update(catalyst_enabled=False)
        for path in (self.url, "/api/catalyst-changes/", "/api/catalyst-links/"):
            self.assertEqual(self.client.get(path).status_code, 404)

    def test_the_login_is_write_only_and_asked_for_again(self):
        r = self.add()
        self.assertEqual(r.status_code, 201, r.data)
        self.assertEqual((r.data["address"], r.data["sync_mode"], r.data["verify_ssl"],
                          r.data["credentials_set"]), (HOST, "review", True, True))
        self.assertNotIn(PASSWORD, json.dumps(r.json()))
        one = f"{self.url}{r.data['id']}/"
        self.assertNotIn(PASSWORD, json.dumps(self.client.get(one).json()))
        moved = self.client.patch(one, {"address": "evil.example.com"}, format="json")
        self.assertEqual(moved.status_code, 400)
        self.assertIn("password", moved.data)
        self.assertEqual(
            self.client.patch(one, {"name": "New"}, format="json").status_code, 200)
        c = CatalystConnection.objects.get()
        self.assertEqual(c.credentials, {"username": USER, "password": PASSWORD})
        ok = self.client.patch(
            one, {"address": "new.example.com", "password": "other"}, format="json")
        self.assertEqual(ok.status_code, 200, ok.data)
        self.assertNotIn(PASSWORD, str(list(ChangeLogEntry.objects.values_list("changes"))))
        self.assertEqual(self.add(name="X", password="").status_code, 400)

    def _test(self, fake, **kw):
        c = CatalystConnection.objects.create(tenant=self.tenant, **{
            "name": "CC", "address": HOST,
            "credentials": {"username": USER, "password": PASSWORD}, **kw})
        with resolves_to(PUBLIC_IP), fake.patch():
            r = self.client.post(f"{self.url}{c.pk}/test/")
        self.assertEqual(r.status_code, 200, r.data)
        c.refresh_from_db()
        CatalystConnection.objects.filter(pk=c.pk).delete()
        return r.json(), c

    def test_connection_test(self):
        for old in (False, True):
            with self.subTest(old=old):
                got, c = self._test(campus(old=old))
                self.assertEqual((got["status"], got["version"]), ("ok", "2.3.7.9-70301"), got)
                self.assertEqual({k["key"]: k["status"] for k in got["checks"]}, dict.fromkeys(
                    ("version", "devices", "sites", "assigned", "interfaces", "modules"), "readable"))
                self.assertEqual(c.version, "2.3.7.9-70301")

    def test_connection_test_says_what_is_closed(self):
        no = (403, {}, {"response": {"message": "Role does not have valid permissions"}})
        got, _c = self._test(campus(answers={cc.INTERFACES: no, cc.SITES: no,
                                             cc.RELEASE: (404, {}, "")}))
        self.assertEqual(got["status"], "partial")
        rows = {k["key"]: k for k in got["checks"]}
        self.assertEqual((rows["sites"]["status"], rows["interfaces"]["status"],
                          rows["version"]["status"]), ("not_allowed", "not_allowed", "not_found"))
        self.assertIn("valid permissions", rows["sites"]["detail"])
        got, c = self._test(campus(answers={cc.DEVICES: no}))
        self.assertEqual((got["status"], got["ok"]), ("failed", False))
        self.assertIn("valid permissions", c.last_test_error)
        got, _c = self._test(campus(), credentials={"username": USER, "password": "nope-nope"})
        self.assertEqual(got["error"], "The controller refused the username or password.")
        self.assertEqual(got["checks"], [])

    def test_only_with_the_right_to_change(self):
        c = CatalystConnection.objects.create(tenant=self.tenant, name="CC", address=HOST)
        plain = User.objects.create_user("plain", password="x")
        self.client.force_authenticate(plain)
        for method, path in (("get", ""), ("post", "test/"), ("get", "diagnostics/"),
                             ("get", "setup/"), ("post", "preview/"), ("post", "sync/")):
            with self.subTest(path=path):
                r = getattr(self.client, method)(f"{self.url}{c.pk}/{path}")
                self.assertIn(r.status_code, (403, 404))

    def test_another_tenants_connection(self):
        other = Tenant.objects.create(name="U", slug="u", org=self.tenant.org)
        c = CatalystConnection.objects.create(tenant=other, name="CC", address=HOST)
        for path in ("", "setup/", "runs/", "diagnostics/", "places/"):
            self.assertEqual(self.client.get(f"{self.url}{c.pk}/{path}").status_code, 404)

    def test_the_address_guard_covers_a_test(self):
        c = CatalystConnection.objects.create(
            tenant=self.tenant, name="CC", address="10.0.0.5",
            credentials={"username": USER, "password": PASSWORD})
        with mock.patch("core.ssrf._allowlist", return_value=()):
            r = self.client.post(f"{self.url}{c.pk}/test/")
        self.assertEqual(r.json()["status"], "failed")
        self.assertIn("non-public address", r.json()["error"])


