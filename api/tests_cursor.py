"""Reading a list with ``?cursor=`` (#579): each row once, whatever is added
or deleted meanwhile, and never a way around the list's own limits."""
from __future__ import annotations

import io
import urllib.error
import urllib.parse
from unittest import mock

from django.contrib.auth.models import User
from django.core import signing
from django.test import override_settings

from api.models import VLAN, Device, Interface, MACAddress, Site
from api.pagination import StandardResultsSetPagination
from api.tests_edit_version import _TwoPeople
from auth_api.api import assemble_site_role
from auth_api.models import UserProfile
from core.models import Tag, Tenant
from danbyte_sdk import ApiError, Client


class _Reads(_TwoPeople):
    def get(self, url, status=200, client=None, **params):
        r = (client or self.a).get(url, params)
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def walk(self, url, *, between=None, client=None, **params):
        """Every row of a cursor read, following ``next``."""
        client = client or self.a
        page = self.get(url, client=client, cursor="", **params)
        rows = page["results"]
        while page["next"]:
            if between:
                between()
            r = client.get(page["next"])
            self.assertEqual(r.status_code, 200, r.content)
            page = r.json()
            rows += page["results"]
        return rows

    def vlans(self, n, start=100, **kw):
        return [VLAN.objects.create(tenant=self.tenant, vlan_id=start + i, name=f"v{i}",
                                    site=self.site, **kw) for i in range(n)]


class CursorTests(_Reads):
    def test_shape(self):
        self.vlans(3)
        page = self.get("/api/vlans/", cursor="", page_size=2)
        self.assertEqual(set(page), {"next", "previous", "results"})
        self.assertIsNone(page["previous"])
        last = self.a.get(page["next"]).json()
        self.assertEqual((len(last["results"]), last["next"]), (1, None))
        ids = [r["id"] for r in [*page["results"], *last["results"]]]
        self.assertEqual(ids, sorted(ids))

    def test_a_full_last_page_has_no_next(self):
        self.vlans(4)
        self.assertEqual(len(self.walk("/api/vlans/", page_size=2)), 4)
        self.assertIsNone(self.get("/api/vlans/", cursor="", page_size=4)["next"])

    def test_total_only_when_asked_for(self):
        self.vlans(3)
        page = self.get("/api/vlans/", cursor="", page_size=2, count="true")
        self.assertEqual(page["count"], 3)

    def test_deleted_and_added_rows_shift_nothing(self):
        """The case that lost rows with page numbers."""
        stay = {str(v.pk) for v in self.vlans(20)}
        extra = self.vlans(20, start=1000)
        n = iter(range(2000, 3000))

        def churn():
            for v in [extra.pop() for _ in range(min(3, len(extra)))]:
                v.delete()
            self.vlans(1, start=next(n))

        got = [r["id"] for r in self.walk("/api/vlans/", page_size=3, between=churn)]
        self.assertEqual(len(got), len(set(got)))
        self.assertLessEqual(stay, set(got))

    def test_a_row_renamed_between_pages_is_read_once(self):
        vs = self.vlans(6)
        names = iter("zyxwv")

        def rename():
            VLAN.objects.filter(pk__in=[v.pk for v in vs]).update(name=next(names))

        got = [r["id"] for r in self.walk("/api/vlans/", page_size=2, between=rename)]
        self.assertEqual(sorted(got), sorted(str(v.pk) for v in vs))

    def test_the_last_row_of_a_page_may_go(self):
        self.vlans(6)
        page = self.get("/api/vlans/", cursor="", page_size=2)
        VLAN.objects.filter(pk=page["results"][-1]["id"]).delete()
        rest = self.walk_from(page["next"])
        self.assertEqual(len(rest), 4)

    def walk_from(self, url):
        out = []
        while url:
            page = self.a.get(url).json()
            out += page["results"]
            url = page["next"]
        return out

    def test_rows_a_filter_repeats(self):
        """A tag filter joins to-many links; an annotated list groups."""
        tags = [Tag.objects.create(tenant=self.tenant, name=f"t{n}", slug=f"t{n}")
                for n in range(3)]
        for n in range(7):
            d = Device.objects.create(tenant=self.tenant, name=f"d{n}", site=self.site)
            d.tags.set(tags)
        got = [r["id"] for r in self.walk(
            "/api/devices/", page_size=3, tag=["t0", "t1", "t2"])]
        self.assertEqual((len(got), len(set(got))), (7, 7))
        vs = self.vlans(5)
        for v in vs:
            v.tags.set(tags)
        got = [r["id"] for r in self.walk("/api/vlans/", page_size=2, f_tags="t0,t1,t2")]
        self.assertEqual(sorted(got), sorted(str(v.pk) for v in vs))
        self.assertEqual(
            self.get("/api/vlans/", cursor="", count="true", f_tags="t0,t1")["count"], 5)

    def test_same_rows_as_paging(self):
        """Across lists of every build: annotated, a database view, integer
        keys, a summary table."""
        i = [Interface.objects.create(device=self.device, name=f"e{n}") for n in range(5)]
        for n, x in enumerate(i):
            MACAddress.objects.create(
                tenant=self.tenant, mac_address=f"02:00:00:00:00:0{n}", assigned_interface=x)
        self.vlans(5)
        for n in range(5):
            Tag.objects.create(tenant=self.tenant, name=f"g{n}", slug=f"g{n}")
        self.device.tags.set(Tag.objects.filter(tenant=self.tenant))
        for url in ("sites", "devices", "interfaces", "vlans", "tags", "mac-addresses", "macs",
                    "inventory", "lifecycle", "changelog", "statuses", "device-roles",
                    "port-utilization", "applications", "blueprints"):
            with self.subTest(url), mock.patch.object(
                    StandardResultsSetPagination, "page_size", 2):
                url = f"/api/{url}/"
                want = self.get(url, page_size=1000)
                got = self.walk(url)
                self.assertEqual(len(got), want["count"])
                self.assertEqual(sorted(map(repr, got)), sorted(map(repr, want["results"])))


class RefusalTests(_Reads):
    def setUp(self):
        super().setUp()
        self.vlans(5)
        self.next = self.get("/api/vlans/", cursor="", page_size=2, search="v")["next"]
        self.token = urllib.parse.parse_qs(urllib.parse.urlsplit(self.next).query)["cursor"][0]

    def test_other_ordering(self):
        for url in ("vlans", "sites", "contacts"):
            body = self.get(f"/api/{url}/", 400, cursor="", ordering="name")
            self.assertIn("order of id", str(body["ordering"]))
        self.assertTrue(self.get("/api/vlans/", cursor="", ordering="id")["results"])

    def test_page_and_cursor(self):
        self.assertIn("page", self.get("/api/vlans/", 400, cursor="", page=2))

    def test_other_filters_list_or_tenant(self):
        for url, params in (
            ("/api/vlans/", {}),
            ("/api/vlans/", {"search": "w"}),
            ("/api/vlans/", {"search": "v", "site": str(self.site.pk)}),
            ("/api/sites/", {"search": "v"}),
        ):
            body = self.get(url, 400, cursor=self.token, **params)
            self.assertIn("other filters", str(body["cursor"]))
        # The page size is not a filter.
        self.assertTrue(
            self.get("/api/vlans/", cursor=self.token, search="v", page_size=1)["results"])
        other = Tenant.objects.create(org=self.org, name="X", slug="x")
        c = self.client_for(User.objects.create_superuser("root", password="x"), other)
        self.get("/api/vlans/", 400, client=c, cursor=self.token, search="v")

    def test_made_up_or_altered(self):
        for bad in ("x", "1", self.token[:-2] + "xx", signing.dumps({"q": "a", "a": "b"}),
                    signing.dumps([1], salt="danbyte.list-cursor")):
            body = self.get("/api/vlans/", 400, cursor=bad, search="v")
            self.assertIn("Start again", str(body["cursor"]))

    def test_unknown_filter_is_still_refused(self):
        body = self.get("/api/vlans/", 400, cursor="", nope="1")
        self.assertEqual(body["unknown"], ["nope"])

    def test_count_without_a_cursor_is_unknown_as_before(self):
        self.assertEqual(self.get("/api/vlans/", 400, count="true")["unknown"], ["count"])

    def test_a_list_that_is_no_table_says_so(self):
        body = self.get("/api/inventory/counts/", 400, cursor="")
        self.assertIn("can't be read with a cursor", str(body["cursor"]))

    def test_paging_is_as_before(self):
        page = self.get("/api/vlans/", page_size=2)
        self.assertEqual(set(page), {"count", "next", "previous", "results"})
        self.assertIn("page=2", page["next"])


class ScopeTests(_Reads):
    def test_a_cursor_opens_no_other_site_or_tenant(self):
        """Carl reads one site. A cursor from someone who reads all of them
        takes him to his own rows after that place, and no others."""
        far = Site.objects.create(tenant=self.tenant, name="Far")
        for n in range(6):
            Device.objects.create(tenant=self.tenant, name=f"far{n}", site=far)
            Device.objects.create(tenant=self.tenant, name=f"near{n}", site=self.site)
        other = Tenant.objects.create(org=self.org, name="X", slug="x")
        Device.objects.create(tenant=other, name="foreign")
        carl = self.person("carl", "Carl", "Lund")
        assemble_site_role(self.tenant, "viewer", [self.site], user_ids=[carl.pk])
        c = self.client_for(User.objects.get(pk=carl.pk))
        names = {r["name"] for r in self.walk("/api/devices/", client=c, page_size=2)}
        self.assertEqual(names, {"sw-01", *(f"near{n}" for n in range(6))})
        link = self.get("/api/devices/", cursor="", page_size=1)["next"]
        page = c.get(link).json()
        self.assertLessEqual({r["name"] for r in page["results"]}, names)
        # Taken away in the middle of a read: nothing more comes.
        UserProfile.objects.get(user=carl).tenants.clear()
        carl.object_permissions.all().delete()
        for g in carl.groups.all():
            carl.groups.remove(g)
        self.assertNotIn("near", c.get(link).content.decode())


class _Http:
    """``urllib`` for the SDK, answered by the test client."""

    def __init__(self, client):
        self.client, self.sent = client, []

    def __call__(self, req, timeout=None):
        url = urllib.parse.urlsplit(req.full_url)
        headers = {k.lower(): v for k, v in req.header_items()}
        self.sent.append((req.get_method(), url.path, url.query, headers.get("if-match")))
        extra = {"HTTP_IF_MATCH": headers["if-match"]} if "if-match" in headers else {}
        r = self.client.generic(
            req.get_method(), f"{url.path}?{url.query}", req.data or b"",
            content_type="application/json", **extra)
        if r.status_code >= 400:
            raise urllib.error.HTTPError(
                req.full_url, r.status_code, "", r.headers, io.BytesIO(r.content))
        out = io.BytesIO(r.content)
        out.headers = r.headers
        return out


class SdkTests(_Reads):
    def setUp(self):
        super().setUp()
        self.http = _Http(self.a)
        p = mock.patch("urllib.request.urlopen", self.http)
        p.start()
        self.addCleanup(p.stop)
        # As behind a proxy: the answer's links name another scheme and host.
        self.db = Client("https://danbyte.example", "t")

    def test_each_reads_with_a_cursor(self):
        vs = {str(v.pk) for v in self.vlans(7)}
        with mock.patch("danbyte_sdk.client.MAX_PAGE", 3):
            self.assertEqual(sorted(r["id"] for r in self.db.each("vlan")), sorted(vs))
        self.assertEqual(len(self.http.sent), 3)
        self.assertTrue(all("cursor=" in q for _, _, q, _ in self.http.sent))
        self.assertEqual([r["name"] for r in self.db.each("vlans", search="v1")], ["v1"])

    def test_each_misses_nothing_while_rows_go(self):
        first = self.vlans(5, start=100)
        stay = {str(v.pk) for v in self.vlans(20, start=500)}
        got = []
        with mock.patch("danbyte_sdk.client.MAX_PAGE", 4):
            for n, row in enumerate(self.db.each("vlans")):
                got.append(row["id"])
                if n % 4 == 3 and first:
                    first.pop().delete()
        self.assertEqual(len(got), len(set(got)))
        self.assertLessEqual(stay, set(got))

    def test_list_keeps_the_lists_own_order(self):
        """Scripts rely on it: by page number, as before there were cursors."""
        self.vlans(7)
        want = [r["id"] for r in self.get("/api/vlans/", page_size=100)["results"]]
        with mock.patch("danbyte_sdk.client.MAX_PAGE", 3):
            self.assertEqual([r["id"] for r in self.db.list("vlans")], want)
        self.assertEqual([r["name"] for r in self.db.list("vlans", limit=2)], ["v0", "v1"])
        self.assertEqual(self.db.list("vlans", ordering="-vlan_id")[0]["name"], "v6")
        self.assertFalse(any("cursor" in q for _, _, q, _ in self.http.sent))

    def test_each_on_a_list_that_only_pages(self):
        self.assertEqual([*self.db.each("inventory/counts")], [])
        self.assertEqual(
            ["cursor=" in q for _, _, q, _ in self.http.sent], [True, False])

    def test_each_reports_a_wrong_filter_or_an_ordering(self):
        with self.assertRaises(ApiError) as ctx:
            [*self.db.each("vlans", nope=1)]
        self.assertEqual(ctx.exception.detail["unknown"], ["nope"])
        with self.assertRaises(ApiError) as ctx:
            [*self.db.each("vlans", ordering="name")]
        self.assertIn("ordering", ctx.exception.detail)

    def test_versions(self):
        d = self.db.get("devices", str(self.device.pk))
        self.assertTrue(d.version)
        self.assertEqual(d["name"], "sw-01")
        d2 = self.db.update("devices", d["id"], {"description": "mine"}, version=d.version)
        self.assertNotEqual(d2.version, d.version)
        for write in (
            lambda v: self.db.update("devices", d["id"], {"description": "x"}, version=v),
            lambda v: self.db.delete("devices", d["id"], version=v),
        ):
            with self.assertRaises(ApiError) as ctx:
                write(d.version)
            self.assertEqual((ctx.exception.status, ctx.exception.version), (412, d2.version))
        self.db.delete("devices", d["id"], version=ctx.exception.version)
        self.assertFalse(Device.objects.filter(pk=self.device.pk).exists())


@override_settings(API_STRICT_QUERY_PARAMS=False)
class LooseModeTests(_Reads):
    def test_cursor_works_without_strict_mode(self):
        self.vlans(3)
        self.assertEqual(len(self.walk("/api/vlans/", page_size=2)), 3)
