"""ServiceNow connections: the read-only client against a scripted instance,
and the API around it. No test talks to ServiceNow."""
from __future__ import annotations

import io
import json
import re
import socket
from types import SimpleNamespace
from unittest import mock
from urllib.parse import parse_qs, urlsplit

import requests
from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase
from requests.adapters import HTTPAdapter
from rest_framework.test import APITestCase

from audit.models import ChangeLogEntry
from core.models import Organization, Tenant
from core.ssrf import _PinnedSNIAdapter

from . import servicenow_client as sn
from . import servicenow_setup
from .models import IntegrationSettings, ServiceNowConnection

PUBLIC_IP = "93.184.216.34"
HOST = "dev12345.service-now.com"
SECRET = "s3cr3t-client-value"
TOKEN = "tok-abcdefghijklmnop"
HTML = "<!DOCTYPE html><html><body>Your instance is hibernating</body></html>"
ALL_TABLES = [t for t, _ in (*sn.INVENTORY_TABLES, *sn.DEFINITION_TABLES)]


def resolves_to(ip):
    return mock.patch(
        "core.ssrf.socket.getaddrinfo",
        return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))],
    )


def both(value, shown=None):
    return {"value": value, "display_value": value if shown is None else shown}


class FakeInstance:
    """Stands in for the adapter's ``send``. ``tables`` maps a table to its
    rows; ``answers`` overrides a path with ``(status, headers, body)`` or an
    exception. Like ServiceNow, the limit applies before ``hidden`` rows are
    taken out, and the count includes them."""

    def __init__(self, tables=None, answers=None, hidden=(), count=True):
        self.tables = tables or {}
        self.answers = answers or {}
        self.hidden = set(hidden)
        self.count = count
        self.sent = []

    def _reply(self, request, path, params):
        if path in self.answers:
            answer = self.answers[path]
            if isinstance(answer, Exception):
                raise answer
            return answer
        if path == "/oauth_token.do":
            return 200, {}, {"access_token": TOKEN, "expires_in": 1799}
        table = path.rsplit("/", 1)[-1]
        if table not in self.tables:
            return 400, {}, {"error": {"message": f"Invalid table {table}"}, "status": "failure"}
        rows = self._match(self.tables[table], params.get("sysparm_query", ""))
        start, size = int(params["sysparm_offset"]), int(params["sysparm_limit"])
        page = [r for r in rows[start:start + size] if r["sys_id"]["value"] not in self.hidden]
        wanted = params.get("sysparm_fields")
        if wanted:
            page = [{k: v for k, v in r.items() if k in wanted.split(",")} for r in page]
        return 200, {"X-Total-Count": str(len(rows))} if self.count else {}, {"result": page}

    @staticmethod
    def _match(rows, query):
        for term in query.split("^"):
            if re.match(r"[a-z_]+IN", term):
                key, names = term.split("IN", 1)
                rows = [r for r in rows if r[key]["value"] in names.split(",")]
            elif ">=" in term:
                key, want = term.split(">=", 1)
                rows = [r for r in rows if r[key]["value"] >= want]
            elif "=" in term:
                key, want = term.split("=", 1)
                rows = [r for r in rows if key not in r or r[key]["value"] == want]
        return rows

    def __call__(self, adapter, request, **kw):
        parts = urlsplit(request.url)
        params = {k: v[0] for k, v in parse_qs(parts.query).items()}
        self.sent.append(SimpleNamespace(
            adapter=adapter, request=request, kw=kw, path=parts.path, params=params))
        status, headers, body = self._reply(request, parts.path, params)
        r = requests.Response()
        r.status_code = status
        r.headers.update({"Content-Type": "application/json", **headers})
        r.raw = io.BytesIO(body.encode() if isinstance(body, str) else json.dumps(body).encode())
        r.request, r.url = request, request.url
        return r

    def patch(self):
        return mock.patch.object(
            HTTPAdapter, "send", lambda adapter, request, **kw: self(adapter, request, **kw))


def rows(n, **extra):
    return [{"sys_id": both(f"{i:032x}"), **extra} for i in range(n)]


def conn(**kw):
    return ServiceNowConnection(**{
        "name": "SN", "instance": HOST, "auth_kind": "oauth",
        "credentials": {"client_id": "cid", "client_secret": SECRET}, **kw})


class AddressTests(SimpleTestCase):
    def test_accepted_forms(self):
        for given in ("dev12345", " DEV12345 ", HOST, f"https://{HOST}", f"https://{HOST}/",
                      f"https://{HOST}:443/now/nav/ui/classic?x=1"):
            with self.subTest(given=given):
                self.assertEqual(sn.normalize_instance(given), HOST)
        self.assertEqual(sn.normalize_instance("it.example.com"), "it.example.com")

    def test_refused_forms(self):
        for given in ("", "http://dev1.service-now.com", "https://u:p@dev1.service-now.com",
                      "https://dev1.service-now.com:8443", "dev1.service-now.com:8443",
                      "dev1.service-now.com/path", "10.0.0.5", "https://127.0.0.1", "[::1]",
                      "https://[::1", "ftp://x.com", "a b", "dev1#.evil.com", "-x", "x..com"):
            with self.subTest(given=given), self.assertRaises(ValueError):
                sn.normalize_instance(given)


class ClientTests(TestCase):
    # TestCase, not SimpleTestCase: the outbound guard reads its allow-list
    # from the deployment settings.

    def run_client(self, fake, fn, c=None, ip=PUBLIC_IP):
        with resolves_to(ip), fake.patch(), sn.ServiceNowClient(c or conn()) as client:
            return fn(client)

    def fails(self, fake, code, c=None, ip=PUBLIC_IP, fn=lambda cl: cl.page("core_company")):
        with self.assertRaises(sn.ServiceNowError) as caught:
            self.run_client(fake, fn, c, ip)
        exc = caught.exception
        self.assertEqual(exc.code, code, str(exc))
        for secret in (SECRET, TOKEN):
            self.assertNotIn(secret, str(exc))
        self.assertIsNone(exc.__cause__)
        return exc

    def test_token_request_and_table_request(self):
        fake = FakeInstance({"core_company": rows(2)})
        page = self.run_client(
            fake, lambda c: c.page("core_company", fields=("sys_id", "name"), query="active=true"))
        self.assertEqual((len(page.rows), page.total), (2, 2))
        token, table = fake.sent
        self.assertEqual((token.request.method, token.path), ("POST", "/oauth_token.do"))
        self.assertEqual(parse_qs(token.request.body), {
            "grant_type": ["client_credentials"], "client_id": ["cid"],
            "client_secret": [SECRET]})
        self.assertEqual((table.request.method, table.path),
                         ("GET", "/api/now/table/core_company"))
        self.assertEqual(table.request.headers["Authorization"], f"Bearer {TOKEN}")
        self.assertEqual(table.params, {
            "sysparm_query": "active=true^ORDERBYsys_id", "sysparm_limit": "500",
            "sysparm_offset": "0", "sysparm_display_value": "all",
            "sysparm_exclude_reference_link": "true", "sysparm_fields": "sys_id,name"})
        for sent in fake.sent:  # pinned, verified against the real name
            self.assertTrue(sent.request.url.startswith(f"https://{PUBLIC_IP}/"))
            self.assertEqual(sent.request.headers["Host"], HOST)
            self.assertIsInstance(sent.adapter, _PinnedSNIAdapter)
            self.assertEqual(sent.adapter._sni, HOST)
            self.assertTrue(sent.kw["verify"])

    def test_token_is_reused_within_the_pass_and_renewed_when_it_expires(self):
        fake = FakeInstance({"core_company": rows(1)})

        def two(c):
            c.page("core_company")
            c.page("core_company")
            c._token_until = 0
            c.page("core_company")

        self.run_client(fake, two)
        self.assertEqual([s.path for s in fake.sent].count("/oauth_token.do"), 2)

    def test_basic_auth_needs_no_token(self):
        c = conn(auth_kind="basic", credentials={"username": "bø", "password": SECRET})
        fake = FakeInstance({"core_company": rows(1)})
        self.run_client(fake, lambda cl: cl.login().page("core_company"), c)
        self.assertEqual(len(fake.sent), 1)
        self.assertTrue(fake.sent[0].request.headers["Authorization"].startswith("Basic "))
        self.fails(FakeInstance(answers={"/api/now/table/core_company": (401, {}, {})}),
                   "credentials", c)

    def test_wrong_client_or_secret(self):
        for status, error in ((401, "access_denied"), (400, "invalid_client"), (403, "")):
            self.fails(FakeInstance(answers={
                "/oauth_token.do": (status, {}, {"error": error, "echo": SECRET})}), "credentials")

    def test_grant_not_allowed(self):
        self.fails(FakeInstance(answers={
            "/oauth_token.do": (400, {}, {"error": "unsupported_grant_type"})}), "grant")

    def test_no_token_in_the_answer(self):
        self.fails(FakeInstance(answers={"/oauth_token.do": (200, {}, {"ok": 1})}), "sign_in")
        self.fails(FakeInstance(answers={"/oauth_token.do": (200, {}, [])}), "sign_in")

    def test_table_errors(self):
        cases = {
            "api_unauthorized": (401, {}, {"error": {"message": "User Not Authenticated"}}),
            "forbidden": (403, {}, {"error": {"message": "ACL"}}),
            "not_found": (400, {}, {"error": {"message": "Invalid table core_company"}}),
            "not_json": (200, {"Content-Type": "text/html"}, HTML),
            "server": (500, {}, {"error": {"message": f"boom {TOKEN} {SECRET}"}}),
            "redirect": (302, {"Location": "http://127.0.0.1/x"}, ""),
            "timeout": requests.exceptions.ReadTimeout("read timed out"),
            "tls": requests.exceptions.SSLError("bad cert"),
            "unreachable": requests.exceptions.ConnectionError("refused"),
        }
        for code, answer in cases.items():
            with self.subTest(code=code):
                fake = FakeInstance(answers={"/api/now/table/core_company": answer})
                exc = self.fails(fake, code)
                self.assertEqual(len(fake.sent), 2)  # a redirect is never followed
                if code == "api_unauthorized":
                    self.assertIn("access policy", str(exc))
                if code == "not_json":
                    self.assertIn("sleeps", str(exc))

    def test_sleeping_instance_and_redirect_at_sign_in(self):
        self.fails(FakeInstance(answers={
            "/oauth_token.do": (200, {"Content-Type": "text/html"}, HTML)}), "not_json")
        fake = FakeInstance(answers={"/oauth_token.do": (302, {"Location": "https://e.com"}, "")})
        self.fails(fake, "redirect")
        self.assertEqual(len(fake.sent), 1)

    def test_rate_limit_carries_retry_after(self):
        path = "/api/now/table/core_company"
        exc = self.fails(FakeInstance(answers={path: (429, {"Retry-After": "42"}, {})}),
                         "rate_limited")
        self.assertEqual(exc.retry_after, 42)
        self.assertIn("42 seconds", str(exc))
        exc = self.fails(FakeInstance(answers={path: (429, {}, HTML)}), "rate_limited")
        self.assertIsNone(exc.retry_after)

    def test_private_address_never_reaches_the_wire(self):
        fake = FakeInstance()
        self.fails(fake, "blocked", ip="10.0.0.5")
        self.assertEqual(fake.sent, [])

    def test_answer_size_is_bounded(self):
        fake = FakeInstance({"core_company": rows(50)})
        with mock.patch.object(sn, "MAX_BYTES", 1000):
            self.fails(fake, "too_large")

    def test_the_pass_has_a_time_budget(self):
        fake = FakeInstance({"core_company": rows(1)})
        with resolves_to(PUBLIC_IP), fake.patch(), self.assertRaises(sn.ServiceNowError) as caught:
            sn.ServiceNowClient(conn(), budget=0).page("core_company")
        self.assertEqual(caught.exception.code, "timeout")
        self.assertEqual(fake.sent, [])

    def test_names_and_limits_are_validated_before_any_request(self):
        fake = FakeInstance()
        for call in (lambda c: c.page("../sys_user"), lambda c: c.page("a?b=1"),
                     lambda c: c.page("core_company", limit=0),
                     lambda c: c.page("core_company", limit=100_000),
                     lambda c: c.page("core_company", fields=("a,b",))):
            with self.assertRaises(ValueError):
                self.run_client(fake, call)
        self.assertEqual(fake.sent, [])

    def test_paging(self):
        fake = FakeInstance({"core_company": rows(5)})
        got = self.run_client(fake, lambda c: c.read_all("core_company", page_size=2))
        self.assertEqual((len(got.rows), got.total, got.complete), (5, 5, True))
        self.assertEqual([s.params["sysparm_offset"] for s in fake.sent[1:]], ["0", "2", "4"])

    def test_paging_goes_on_past_a_page_emptied_by_access_rules(self):
        fake = FakeInstance({"core_company": rows(5)}, hidden=[f"{i:032x}" for i in (0, 1)])
        got = self.run_client(fake, lambda c: c.read_all("core_company", page_size=2))
        self.assertEqual((len(got.rows), got.total, got.complete), (3, 5, False))

    def test_paging_without_a_count_and_with_a_cap(self):
        fake = FakeInstance({"core_company": rows(5)}, count=False)
        got = self.run_client(fake, lambda c: c.read_all("core_company", page_size=2))
        self.assertEqual((len(got.rows), got.complete), (5, False))
        fake = FakeInstance({"core_company": rows(5)})
        got = self.run_client(
            fake, lambda c: c.read_all("core_company", page_size=2, max_rows=3))
        self.assertEqual((len(got.rows), got.complete), (3, False))


NET, SWITCH_PARENT = "cmdb_ci_netgear", "cmdb_ci"
PARENT_ID = "a" * 32


def dictionary():
    def col(table, element, label, kind, reference=""):
        return {"sys_id": both("1" * 32), "name": both(table), "element": both(element),
                "column_label": both(label), "internal_type": both(kind, kind.title()),
                "reference": both(reference)}

    return {
        "sys_db_object": [
            {"sys_id": both("b" * 32), "name": both(NET), "super_class": both(PARENT_ID, "CI")},
            {"sys_id": both(PARENT_ID), "name": both(SWITCH_PARENT), "super_class": both("")},
        ],
        "sys_dictionary": [
            col(SWITCH_PARENT, "name", "Name", "string"),
            col(SWITCH_PARENT, "u_env", "Environment (old)", "string"),
            col(NET, "u_env", "Environment", "choice"),
            col(SWITCH_PARENT, "location", "Location", "reference", "cmn_location"),
            col(NET, "u_login", "Login", "password2"),
            col("sys_user", "email", "Email", "string"),
        ],
        "sys_choice": [
            {"sys_id": both("2" * 32), "name": both(NET), "element": both("u_env"),
             "value": both("prod"), "label": both(label), "language": both(lang)}
            for label, lang in (("Produktion", "da"), ("Production", "en"))
        ],
    }


def gear():
    return [{"sys_id": both(f"{i:032x}"), "name": both(f"sw{i}"),
             "u_env": both("prod", "Production"), "location": both("c" * 32, "Aarhus"),
             "u_login": both("enc:xyz"), "u_extra": both("y" * 200), "u_blank": both("")}
            for i in range(5)]


class ColumnTests(TestCase):
    def columns(self, fake):
        with resolves_to(PUBLIC_IP), fake.patch(), sn.ServiceNowClient(conn()) as client:
            got = sn.list_columns(client, NET)
        return got, {c["name"]: c for c in got["columns"]}

    def test_definitions_include_parents_choices_and_samples(self):
        got, cols = self.columns(FakeInstance({NET: gear(), **dictionary()}))
        self.assertEqual(got["parents"], [SWITCH_PARENT])
        self.assertTrue(got["definitions_read"])
        self.assertEqual(cols["name"], {
            "name": "name", "label": "Name", "type": "string", "reference": "",
            "table": SWITCH_PARENT, "choices": [], "samples": ["sw0", "sw1", "sw2"]})
        # The nearest table's definition wins; English before other languages.
        self.assertEqual((cols["u_env"]["label"], cols["u_env"]["type"]), ("Environment", "choice"))
        self.assertEqual(cols["u_env"]["choices"], [{"value": "prod", "label": "Production"}])
        self.assertEqual(cols["location"]["reference"], "cmn_location")
        self.assertEqual(cols["location"]["samples"], ["Aarhus"])
        self.assertEqual(cols["u_login"]["samples"], [])  # an encrypted field
        self.assertEqual(cols["u_extra"]["type"], "")  # seen, but not defined
        self.assertEqual(len(cols["u_extra"]["samples"][0]), 80)
        self.assertNotIn("email", cols)

    def test_fallback_to_sampled_records(self):
        refused = (403, {}, {"error": {"message": "no"}})
        got, cols = self.columns(FakeInstance({NET: gear()}, answers={
            f"/api/now/table/{t}": refused
            for t in ("sys_dictionary", "sys_db_object", "sys_choice")}))
        self.assertFalse(got["definitions_read"])
        self.assertEqual(set(cols), set(gear()[0]))
        self.assertEqual({c["type"] for c in cols.values()}, {""})
        self.assertEqual(cols["u_env"]["samples"], ["Production"])
        self.assertEqual(cols["u_blank"]["samples"], [])

    def test_definitions_without_readable_records(self):
        fake = FakeInstance(dictionary(), answers={f"/api/now/table/{NET}": (403, {}, {})})
        _, cols = self.columns(fake)
        self.assertEqual(cols["name"]["samples"], [])

    def test_an_error_that_is_not_about_rights_is_not_swallowed(self):
        fake = FakeInstance({NET: gear()}, answers={
            "/api/now/table/sys_db_object": (429, {"Retry-After": "5"}, {})})
        with self.assertRaises(sn.ServiceNowError) as caught:
            self.columns(fake)
        self.assertEqual(caught.exception.code, "rate_limited")


URL = "/api/servicenow-connections/"


class ApiTests(APITestCase):
    def setUp(self):
        from auth_api.models import ObjectPermission, UserProfile

        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.other = Tenant.objects.create(org=org, name="T2", slug="t2")
        self.users = {}
        for name, actions in (("admin", ["view", "add", "change", "delete"]),
                              ("reader", ["view"]), ("nobody", [])):
            user = User.objects.create_user(name, password="x")
            UserProfile.objects.create(user=user).tenants.add(self.tenant)
            if actions:
                perm = ObjectPermission.objects.create(
                    name=name, object_types=["servicenowconnection"], actions=actions)
                perm.users.add(user)
                perm.tenants.set([self.tenant])
            self.users[name] = user
        self.switch(True)
        self.login("admin")

    def login(self, name):
        self.client.force_login(self.users[name])
        self.client.post(f"/api/tenants/{self.tenant.id}/switch/")

    def switch(self, on):
        for tenant in (self.tenant, self.other):
            IntegrationSettings.objects.update_or_create(
                tenant=tenant, defaults={"servicenow_enabled": on})

    def make(self, tenant=None, **kw):
        c = conn(tenant=tenant or self.tenant, **kw)
        c.save()
        return c

    def body(self, **kw):
        return {"name": "SN", "instance": "dev12345", "client_id": "cid",
                "client_secret": SECRET, **kw}

    def on_wire(self, fake, method, url, ip=PUBLIC_IP):
        with resolves_to(ip), fake.patch():
            return getattr(self.client, method)(url)

    def test_create_normalises_and_never_returns_the_secret(self):
        r = self.client.post(URL, self.body(), format="json")
        self.assertEqual(r.status_code, 201, r.content)
        data = r.json()
        self.assertEqual((data["instance"], data["auth_kind"], data["verify_ssl"],
                          data["sync_mode"], data["credentials_set"]),
                         (HOST, "oauth", True, "review", True))
        row = ServiceNowConnection.objects.get()
        self.assertEqual(row.tenant, self.tenant)
        self.assertEqual(row.credentials, {"client_id": "cid", "client_secret": SECRET})
        for resp in (r, self.client.get(URL), self.client.get(f"{URL}{row.id}/")):
            self.assertNotIn(SECRET, resp.content.decode())
            self.assertNotIn("client_id", resp.content.decode())
        from django.db import connection

        with connection.cursor() as cur:
            cur.execute("SELECT credentials FROM integrations_servicenowconnection")
            self.assertNotIn(SECRET, cur.fetchone()[0])

    def test_create_needs_the_login_of_its_kind(self):
        for extra, field in (({"client_secret": ""}, "client_secret"),
                             ({"client_id": ""}, "client_id"),
                             ({"auth_kind": "basic"}, "password"),
                             ({"instance": "http://dev1.service-now.com"}, "instance")):
            r = self.client.post(URL, self.body(**extra), format="json")
            self.assertEqual(r.status_code, 400)
            self.assertIn(field, r.json())

    def test_duplicate_name_is_refused(self):
        self.make()
        r = self.client.post(URL, self.body(), format="json")
        self.assertEqual(r.status_code, 409, r.content)
        self.assertEqual(ServiceNowConnection.objects.count(), 1)

    def test_edit_keeps_or_replaces_the_secret(self):
        c = self.make(last_test_status="ok")
        url = f"{URL}{c.id}/"
        r = self.client.patch(url, {"name": "B", "client_secret": ""}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        c.refresh_from_db()
        self.assertEqual((c.credentials["client_secret"], c.last_test_status), (SECRET, "ok"))
        self.client.patch(url, {"client_secret": "new-secret"}, format="json")
        c.refresh_from_db()
        self.assertEqual(c.credentials, {"client_id": "cid", "client_secret": "new-secret"})
        self.assertEqual(c.last_test_status, "")

    def test_a_new_address_or_kind_needs_the_secret_again(self):
        c = self.make()
        url = f"{URL}{c.id}/"
        r = self.client.patch(url, {"instance": "evil.example.com"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("client_secret", r.json())
        r = self.client.patch(url, {"auth_kind": "basic"}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.client.patch(url, {"auth_kind": "basic", "username": "u", "password": "p"},
                              format="json")
        self.assertEqual(r.status_code, 200, r.content)
        c.refresh_from_db()
        self.assertEqual(c.credentials, {"username": "u", "password": "p"})

    def test_switch_off_is_404_everywhere(self):
        c = self.make()
        self.switch(False)
        for method, url in (("get", URL), ("post", URL), ("get", f"{URL}{c.id}/"),
                            ("patch", f"{URL}{c.id}/"), ("delete", f"{URL}{c.id}/"),
                            ("post", f"{URL}{c.id}/test/"), ("get", f"{URL}setup-script/"),
                            ("get", f"{URL}{c.id}/columns/?table={NET}")):
            with self.subTest(method=method, url=url):
                self.assertEqual(getattr(self.client, method)(url).status_code, 404)

    def test_another_tenants_connection_is_invisible(self):
        c = self.make(self.other)
        fake = FakeInstance()
        self.assertEqual(self.client.get(URL).json()["count"], 0)
        for method, url in (("get", f"{URL}{c.id}/"), ("patch", f"{URL}{c.id}/"),
                            ("delete", f"{URL}{c.id}/"), ("post", f"{URL}{c.id}/test/"),
                            ("get", f"{URL}{c.id}/columns/?table={NET}")):
            self.assertEqual(self.on_wire(fake, method, url).status_code, 404)
        self.assertEqual(fake.sent, [])

    def test_permissions(self):
        c = self.make()
        fake = FakeInstance()
        self.login("reader")
        self.assertEqual(self.client.get(f"{URL}{c.id}/").status_code, 200)
        calls = (("post", URL), ("patch", f"{URL}{c.id}/"), ("delete", f"{URL}{c.id}/"),
                 ("post", f"{URL}{c.id}/test/"), ("get", f"{URL}{c.id}/columns/?table={NET}"),
                 ("get", f"{URL}setup-script/"))
        for method, url in calls:
            self.assertEqual(self.on_wire(fake, method, url).status_code, 403, url)
        self.login("nobody")
        for method, url in (("get", URL), *calls):
            self.assertEqual(self.on_wire(fake, method, url).status_code, 403, url)
        self.client.logout()
        self.assertIn(self.client.get(URL).status_code, (401, 403))
        self.assertEqual(fake.sent, [])

    def test_a_site_limited_grant_does_not_write(self):
        from api.models import Site
        from auth_api.models import ObjectPermission

        perm = ObjectPermission.objects.get(name="admin")
        perm.sites.add(Site.objects.create(tenant=self.tenant, name="A"))
        c = self.make()
        self.assertEqual(self.client.get(f"{URL}{c.id}/").status_code, 200)
        fake = FakeInstance()
        self.assertIn(self.on_wire(fake, "post", f"{URL}{c.id}/test/").status_code, (403, 404))
        self.assertEqual(self.client.get(f"{URL}setup-script/").status_code, 403)
        self.assertEqual(fake.sent, [])

    def test_connection_test_reports_each_table(self):
        c = self.make()
        tables = {t: rows(3) for t in ALL_TABLES if t != "cmdb_model"}
        tables["alm_hardware"] = [{"sys_id": both(f"{i:032x}")} for i in range(900, 904)]
        fake = FakeInstance(
            tables, hidden=[f"{i:032x}" for i in range(900, 904)],
            answers={"/api/now/table/sys_dictionary": (403, {}, {}),
                     "/api/now/table/sys_choice": (401, {}, {})})
        r = self.on_wire(fake, "post", f"{URL}{c.id}/test/")
        self.assertEqual(r.status_code, 200, r.content)
        data = r.json()
        self.assertEqual((data["ok"], data["status"], data["error"]), (True, "partial", ""))
        got = {t["table"]: (t["status"], t["rows"]) for t in data["tables"]}
        self.assertEqual(got, {
            "cmdb_ci_netgear": ("readable", 3), "cmdb_ci_server": ("readable", 3),
            "cmn_location": ("readable", 3), "cmdb_model": ("not_found", None),
            "core_company": ("readable", 3), "alm_hardware": ("not_allowed", 0),
            "sys_dictionary": ("not_allowed", None), "sys_db_object": ("readable", 3),
            "sys_glide_object": ("readable", 3), "sys_choice": ("not_allowed", None)})
        c.refresh_from_db()
        self.assertEqual(c.last_test_status, "partial")
        self.assertEqual(c.last_test_tables, data["tables"])
        self.assertIsNotNone(c.last_test_at)
        self.assertEqual({s.request.method for s in fake.sent[1:]}, {"GET"})

    def test_connection_test_all_readable_and_partly_hidden(self):
        c = self.make()
        fake = FakeInstance({t: rows(3) for t in ALL_TABLES})
        self.assertEqual(self.on_wire(fake, "post", f"{URL}{c.id}/test/").json()["status"], "ok")
        fake.hidden = {f"{0:032x}"}
        data = self.on_wire(fake, "post", f"{URL}{c.id}/test/").json()
        self.assertEqual(data["status"], "partial")
        self.assertTrue(all(t["partial"] for t in data["tables"]))

    def test_connection_test_failures(self):
        c = self.make()
        cases = (
            ({"/oauth_token.do": (401, {}, {"error": "access_denied"})}, PUBLIC_IP, "client ID"),
            ({f"/api/now/table/{t}": (401, {}, {}) for t in ALL_TABLES}, PUBLIC_IP,
             "access policy"),
            ({}, "10.0.0.5", "non-public"),
        )
        for answers, ip, text in cases:
            r = self.on_wire(FakeInstance(answers=answers), "post", f"{URL}{c.id}/test/", ip=ip)
            self.assertEqual(r.status_code, 200)
            self.assertEqual((r.json()["ok"], r.json()["status"]), (False, "failed"))
            self.assertIn(text, r.json()["error"])
            c.refresh_from_db()
            self.assertEqual(c.last_test_error, r.json()["error"])

    def test_columns_endpoint(self):
        c = self.make()
        fake = FakeInstance({NET: gear(), **dictionary()})
        r = self.on_wire(fake, "get", f"{URL}{c.id}/columns/?table={NET}")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()["table"], NET)
        sent = len(fake.sent)
        for table in ("", "sys_user", "sys_dictionary", "../x", "cmdb_ci^a=b", "CMDB_CI"):
            with resolves_to(PUBLIC_IP), fake.patch():
                r = self.client.get(f"{URL}{c.id}/columns/", {"table": table})
            self.assertEqual(r.status_code, 400, table)
        self.assertEqual(len(fake.sent), sent)
        fake = FakeInstance(answers={"/oauth_token.do": (429, {"Retry-After": "9"}, {})})
        r = self.on_wire(fake, "get", f"{URL}{c.id}/columns/?table={NET}")
        self.assertEqual((r.status_code, r.json()["code"], r.json()["retry_after"]),
                         (502, "rate_limited", 9))

    def test_audit_has_no_secret_and_a_test_is_not_an_edit(self):
        with self.captureOnCommitCallbacks(execute=True):
            pk = self.client.post(URL, self.body(), format="json").json()["id"]
            self.client.patch(f"{URL}{pk}/", {"client_secret": "another-secret"}, format="json")
        entries = ChangeLogEntry.objects.filter(object_id=pk)
        self.assertGreaterEqual(entries.count(), 1)
        text = json.dumps(list(entries.values()), default=str)
        self.assertNotIn(SECRET, text)
        self.assertNotIn("another-secret", text)
        before = entries.count()
        with self.captureOnCommitCallbacks(execute=True):
            self.on_wire(FakeInstance(), "post", f"{URL}{pk}/test/")
        self.assertEqual(ChangeLogEntry.objects.filter(object_id=pk).count(), before)

    def test_export_has_no_credentials(self):
        self.make()
        r = self.client.post("/api/io/servicenowconnection/export/", {"fmt": "json"},
                             format="json")
        content = b"".join(r.streaming_content) if r.streaming else r.content
        self.assertNotIn(SECRET.encode(), content)

    def script(self, **params):
        return self.client.get(f"{URL}setup-script/", params)

    def test_setup_script_needs_add_or_change(self):
        from auth_api.models import ObjectPermission

        perm = ObjectPermission.objects.get(name="admin")
        for actions, status in ((["add"], 200), (["change"], 200),
                                (["view", "delete"], 403)):
            perm.actions = actions
            perm.save()
            with self.subTest(actions=actions):
                self.assertEqual(self.script().status_code, status)
        self.client.logout()
        self.assertIn(self.script().status_code, (401, 403))

    def test_setup_script_before_a_connection_exists(self):
        fake = FakeInstance()
        entries = ChangeLogEntry.objects.count()
        r = self.on_wire(fake, "get", f"{URL}setup-script/")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(set(body), {"user", "setup", "undo"})
        self.assertEqual(body["user"], "danbyte.sync")
        self.assertIn('"user": "danbyte.sync"', body["setup"])
        self.assertEqual(fake.sent, [])
        self.assertEqual(ServiceNowConnection.objects.count(), 0)
        self.assertEqual(ChangeLogEntry.objects.count(), entries)
        self.assertEqual(self.client.post(f"{URL}setup-script/").status_code, 405)

    def test_setup_script_carries_no_login(self):
        c = self.make()
        body = self.script().json()
        for text in (body["setup"], body["undo"]):
            for secret in (SECRET, "cid", c.instance, "user_password", "client_secret"):
                self.assertNotIn(secret, text)

    def test_setup_script_grants_read_only(self):
        self.assertEqual(servicenow_setup.GRANT_ROLES, ("cmdb_read",))
        config = self.config(self.script().json()["setup"])
        self.assertEqual(config["roles"], ["cmdb_read"])
        self.assertEqual(config["role"], "danbyte_read")
        self.assertEqual(config["tables"], [
            "core_company", "sys_dictionary", "sys_db_object", "sys_glide_object"])

    @staticmethod
    def config(script):
        line = next(x for x in script.splitlines() if x.strip().startswith("var CONFIG = "))
        return json.loads(line.strip().removeprefix("var CONFIG = ").removesuffix(";"))

    def test_setup_script_takes_only_a_plain_user_name(self):
        for name in ("danbyte", "a", "svc-danbyte_01.sync", "x" * 40):
            with self.subTest(name=name):
                r = self.script(user=name)
                self.assertEqual(r.status_code, 200)
                self.assertEqual(self.config(r.json()["setup"])["user"], name)
        for name in ("", " ", "x" * 41, "a b", "a\n", "a\nb", "a\u2028b", "a\x00", "\u00e5se",
                     'a"', "a'", "a\\", "a`", "${a}", 'a"};gs.print(1);//', "*/", "</script>",
                     "a;b", "a^ORuser_name=admin", ".a", "-a", "\uff41", "__DANBYTE_CONFIG__"):
            with self.subTest(name=name):
                r = self.script(user=name)
                self.assertEqual(r.status_code, 400)
                # A NUL is refused before it gets to the endpoint.
                self.assertEqual(list(r.json()), ["detail" if "\x00" in name else "user"])
                with self.assertRaises(ValueError):
                    servicenow_setup.build_scripts(name)

    def test_setup_script_differs_only_in_the_name(self):
        one, two = (self.script(user=u).json() for u in ("one.user", "two.user"))
        self.assertEqual(one["setup"].replace("one.user", "two.user"), two["setup"])
        self.assertEqual(one["undo"].replace("one.user", "two.user"), two["undo"])
        self.assertNotIn(servicenow_setup.PLACEHOLDER, one["setup"] + one["undo"])
