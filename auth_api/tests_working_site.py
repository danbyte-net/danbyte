"""The working site (auth_api.working_site): a filter on top of RBAC."""
from __future__ import annotations

import re
import uuid
from unittest import mock

from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APITestCase

from api.models import (
    VLAN,
    Cable,
    CableTermination,
    Circuit,
    CircuitType,
    Device,
    DeviceRole,
    DeviceType,
    Interface,
    IPAddress,
    MACAddress,
    Manufacturer,
    Prefix,
    Provider,
    Rack,
    Site,
)
from api.search_index import rebuild
from api.test_utils import status_for
from audit.models import ChangeLogEntry
from auth_api import working_site
from auth_api.models import (
    ApiToken,
    ObjectPermission,
    UserProfile,
    generate_api_key,
    hash_api_key,
)
from core.models import Organization, Tenant
from monitoring.models import Alert

URL = "/api/working-site/"
#: "now" in an answer: the one thing two reads of it differ in.
CLOCK = re.compile(rb"\d{4}-\d\d-\d\dT[\d:.]+(Z|\+00:00)")


class _Base(APITestCase):
    @classmethod
    def setUpTestData(cls):
        org = Organization.objects.create(name="O", slug="o")
        cls.tenant = t = Tenant.objects.create(org=org, name="T", slug="t")
        cls.other = Tenant.objects.create(org=org, name="T2", slug="t2")
        cls.a = Site.objects.create(tenant=t, name="Aarhus")
        cls.b = Site.objects.create(tenant=t, name="Billund")
        cls.foreign = Site.objects.create(tenant=cls.other, name="Foreign")
        mfr = Manufacturer.objects.create(tenant=t, name="C", slug="c")
        cls.dt = DeviceType.objects.create(tenant=t, manufacturer=mfr, model="X")
        cls.role = DeviceRole.objects.create(tenant=t, name="Core", slug="core")
        cls.dev, cls.port, cls.rack = {}, {}, {}
        active = status_for(t)
        for key, site in (("a", cls.a), ("b", cls.b)):
            cls.dev[key] = Device.objects.create(
                tenant=t, name=f"sw-{key}", device_type=cls.dt, role=cls.role, site=site)
            cls.port[key] = Interface.objects.create(
                device=cls.dev[key], name="eth0", mac_address=f"02:00:00:00:00:0{key}")
            cls.rack[key] = Rack.objects.create(tenant=t, name=f"rack-{key}", site=site)
        for i, (key, site) in enumerate((("a", cls.a), ("b", cls.b), ("shared", None))):
            VLAN.objects.create(tenant=t, vlan_id=10 + i, name=f"vlan-{key}", site=site)
            prefix = Prefix.objects.create(
                tenant=t, cidr=f"10.{i}.0.0/24", site=site, status=active)
            IPAddress.objects.create(
                tenant=t, ip_address=f"10.{i}.0.5", prefix=prefix, status=active)
        cls.admin = User.objects.create_superuser("root", password="x")
        UserProfile.objects.create(user=cls.admin).tenants.add(t, cls.other)

    def setUp(self):
        self.login(self.admin)

    def login(self, user):
        self.client.force_login(user)
        res = self.client.post(f"/api/tenants/{self.tenant.id}/switch/")
        if res.status_code != 200:  # no tenant.view: the session says it
            s = self.client.session
            s["current_tenant_id"] = str(self.tenant.id)
            s.save()

    def member(self, name, *grants):
        """A user with ``(types, actions, sites)`` grants."""
        user = User.objects.create_user(name)
        UserProfile.objects.create(user=user).tenants.add(self.tenant)
        for types, actions, sites in grants:
            p = ObjectPermission.objects.create(
                name=f"{name}-{types}", object_types=list(types), actions=list(actions))
            p.users.add(user)
            p.sites.set(sites)
        return user

    def pick(self, site):
        res = self.client.put(URL, {"site": str(site.pk) if site else None}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()

    def names(self, url, field="name", **params):
        res = self.client.get(url, params)
        self.assertEqual(res.status_code, 200, res.content)
        data = res.json()
        return {r[field] for r in (data["results"] if isinstance(data, dict) else data)}


class ChoosingTests(_Base):
    def test_state_lists_the_sites(self):
        got = self.client.get(URL).json()
        self.assertEqual((got["site"], got["locked"], got["count"]), (None, False, 2))
        self.assertEqual([s["name"] for s in got["sites"]], ["Aarhus", "Billund"])
        self.assertEqual(
            [s["name"] for s in self.client.get(URL, {"q": "bill"}).json()["sites"]], ["Billund"])

    def test_pick_and_back(self):
        self.assertEqual(self.pick(self.a)["site"]["name"], "Aarhus")
        self.assertEqual(self.client.get(URL).json()["site"]["name"], "Aarhus")
        self.assertIsNone(self.pick(None)["site"])

    def test_only_a_viewable_site_of_this_tenant(self):
        answers = set()
        for bad in (str(self.foreign.pk), str(uuid.uuid4()), "nope"):
            res = self.client.put(URL, {"site": bad}, format="json")
            self.assertEqual(res.status_code, 400)
            answers.add(res.content)
        self.assertEqual(len(answers), 1)  # says nothing about which it was
        self.assertEqual(self.client.put(URL, {}, format="json").status_code, 400)

    def test_needs_sign_in(self):
        self.client.logout()
        self.assertIn(self.client.get(URL).status_code, (401, 403))

    def test_tenant_switch_clears_it(self):
        self.pick(self.a)
        self.client.post(f"/api/tenants/{self.other.id}/switch/")
        self.assertIn(self.client.session.get(working_site.SESSION_KEY), (None, working_site.ALL))
        self.client.post(f"/api/tenants/{self.tenant.id}/switch/")
        self.assertIsNone(self.client.get(URL).json()["site"])

    def test_short_link_clears_it_only_across_tenants(self):
        self.pick(self.a)
        d = self.dev["b"]
        params = {"type": "device", "numid": d.numid, "tenant": "t"}
        self.assertEqual(self.client.get("/api/resolve/", params).status_code, 200)
        self.assertIn(working_site.SESSION_KEY, self.client.session)
        far = Device.objects.create(tenant=self.other, name="far", site=self.foreign)
        params = {"type": "device", "numid": far.numid, "tenant": "t2"}
        self.assertEqual(self.client.get("/api/resolve/", params).status_code, 200)
        self.assertIn(self.client.session.get(working_site.SESSION_KEY), (None, working_site.ALL))

    def test_deleted_site_falls_back_to_all(self):
        gone = Site.objects.create(tenant=self.tenant, name="Gone")
        self.pick(gone)
        gone.delete()
        self.assertEqual(self.names("/api/devices/"), {"sw-a", "sw-b"})
        self.assertIsNone(self.client.get(URL).json()["site"])
        self.assertIn(self.client.session.get(working_site.SESSION_KEY), (None, working_site.ALL))

    def test_site_no_longer_viewable_falls_back(self):
        user = self.member("m", (["site", "device"], ["view"], [self.a, self.b]))
        self.login(user)
        self.pick(self.b)
        self.assertEqual(self.names("/api/devices/"), {"sw-b"})
        for p in ObjectPermission.objects.filter(users=user):
            p.sites.set([self.a])
        self.assertEqual(self.names("/api/devices/"), {"sw-a"})


class LockTests(_Base):
    def test_one_site_user_is_locked(self):
        self.login(self.member("m", (["site", "device", "vlan"], ["view"], [self.a])))
        got = self.client.get(URL).json()
        self.assertTrue(got["locked"])
        self.assertEqual((got["site"]["name"], got["count"]), ("Aarhus", 1))
        # RBAC alone keeps the lists: nothing is stored, nothing changes.
        self.assertIn(self.client.session.get(working_site.SESSION_KEY), (None, working_site.ALL))
        self.assertEqual(self.names("/api/vlans/"), {"vlan-a", "vlan-shared"})
        res = self.client.put(URL, {"site": str(self.b.pk)}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_locked_when_the_site_list_itself_is_wider(self):
        self.login(self.member(
            "m", (["site"], ["view"], []), (["device"], ["view"], [self.a])))
        got = self.client.get(URL).json()
        self.assertTrue(got["locked"])
        self.assertEqual([s["name"] for s in got["sites"]], ["Aarhus"])

    def test_several_sites_pick_among_those(self):
        Site.objects.create(tenant=self.tenant, name="Copenhagen")
        self.login(self.member("m", (["site", "device"], ["view"], [self.a, self.b])))
        got = self.client.get(URL).json()
        self.assertEqual((got["locked"], got["site"], got["count"]), (False, None, 2))

    def test_edits_one_site_reads_all_is_not_locked(self):
        self.login(self.member(
            "m", (["site", "device"], ["view"], []), (["device"], ["change"], [self.a])))
        got = self.client.get(URL).json()
        self.assertEqual((got["locked"], got["count"]), (False, 2))


class ListTests(_Base):
    def test_lists_show_the_site_and_shared(self):
        self.pick(self.a)
        self.assertEqual(self.names("/api/devices/"), {"sw-a"})
        self.assertEqual(self.names("/api/racks/"), {"rack-a"})
        self.assertEqual(self.names("/api/vlans/"), {"vlan-a", "vlan-shared"})
        self.assertEqual(self.names("/api/ips/", "ip_address"), {"10.0.0.5", "10.2.0.5"})
        self.assertEqual(self.names("/api/prefixes/", "cidr"), {"10.0.0.0/24", "10.2.0.0/24"})

    def test_types_without_a_site_and_the_sites_are_whole(self):
        self.pick(self.a)
        self.assertEqual(self.names("/api/sites/"), {"Aarhus", "Billund"})
        self.assertEqual(self.names("/api/device-roles/"), {"Core"})
        res = self.client.get("/api/device-roles/").json()["results"][0]
        self.client.put(URL, {"site": None}, format="json")
        self.assertEqual(self.client.get("/api/device-roles/").json()["results"][0], res)

    def test_count_facets_and_ids_agree(self):
        self.pick(self.a)
        params = {"view": "table", "page_size": 50}
        page = self.client.get("/api/devices/", params).json()
        self.assertEqual((page["count"], len(page["results"])), (1, 1))
        facets = self.client.get("/api/devices/facets/", params)
        self.assertEqual(facets.status_code, 200, facets.content)
        sites = facets.json()["facets"]["site"]
        self.assertEqual([(s["label"], s["count"]) for s in sites], [("Aarhus", 1)])
        ids = self.client.get("/api/devices/table-ids/", params)
        self.assertEqual(ids.status_code, 200, ids.content)
        self.assertEqual(ids.json()["results"], [str(self.dev["a"].pk)])

    def test_a_request_about_an_object_is_whole(self):
        self.pick(self.a)
        b = self.dev["b"]
        self.assertEqual(self.names("/api/interfaces/", device=str(b.pk)), {"eth0"})
        self.assertEqual(self.names("/api/devices/", site=str(self.b.pk)), {"sw-b"})
        self.assertEqual(
            self.names("/api/devices/", role=str(self.role.pk)), {"sw-a", "sw-b"})
        self.assertEqual(
            self.names("/api/devices/", role=str(self.role.pk), working_site="current"),
            {"sw-a"})
        # Another site asked for by name wins, as it does without it.
        self.assertEqual(
            self.names("/api/devices/", site=str(self.b.pk), working_site="current"), {"sw-b"})
        self.assertEqual(self.names("/api/devices/", working_site="all"), {"sw-a", "sw-b"})

    def test_the_rail_filter_keeps_the_site(self):
        self.pick(self.a)
        got = self.names("/api/devices/", view="table", f_role=str(self.role.pk))
        self.assertEqual(got, {"sw-a"})
        got = self.names("/api/devices/", view="table", f_site=str(self.b.pk))
        self.assertEqual(got, {"sw-b"})

    def test_detail_writes_and_bulk_reach_other_sites(self):
        self.pick(self.a)
        b = self.dev["b"]
        url = f"/api/devices/{b.pk}/"
        self.assertEqual(self.client.get(url).status_code, 200)
        res = self.client.patch(url, {"description": "x"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        prefix = Prefix.objects.get(site=self.b)
        res = self.client.post(
            "/api/prefixes/bulk-update/",
            {"ids": [str(prefix.pk)], "fields": {"description": "y"}}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        prefix.refresh_from_db()
        self.assertEqual(prefix.description, "y")
        res = self.client.post("/api/devices/", {
            "name": "new-b", "device_type_id": str(self.dt.pk), "site_id": str(self.b.pk),
        }, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(self.client.delete(url).status_code, 204)

    def test_cables_with_one_end_here(self):
        iface = {k: self.port[k] for k in ("a", "b")}
        far = Interface.objects.create(device=self.dev["b"], name="eth1")
        far2 = Interface.objects.create(device=self.dev["b"], name="eth2")
        loose = Cable.objects.create(tenant=self.tenant, label="loose")
        cross = Cable.objects.create(tenant=self.tenant, label="cross")
        inside = Cable.objects.create(tenant=self.tenant, label="inside-b")
        CableTermination.objects.create(cable=cross, end="A", interface=iface["a"])
        CableTermination.objects.create(cable=cross, end="B", interface=iface["b"])
        CableTermination.objects.create(cable=inside, end="A", interface=far)
        CableTermination.objects.create(cable=inside, end="B", interface=far2)
        self.pick(self.a)
        self.assertEqual(self.names("/api/cables/", "label"), {"cross", "loose"})
        self.assertEqual(
            self.client.get("/api/dashboard/").json()["counts"]["cables"], 2)
        self.assertEqual(self.client.get(f"/api/cables/{inside.pk}/").status_code, 200)
        self.assertEqual(loose.terminations.count(), 0)

    def test_circuits_are_whole(self):
        Circuit.objects.create(
            tenant=self.tenant, cid="C-1", status=status_for(self.tenant),
            provider=Provider.objects.create(tenant=self.tenant, name="P", slug="p"),
            type=CircuitType.objects.create(tenant=self.tenant, name="Y", slug="y"))
        self.pick(self.a)
        self.assertEqual(self.names("/api/circuits/", "cid"), {"C-1"})

    def test_macs_use_live_counts(self):
        MACAddress.objects.create(
            tenant=self.tenant, mac_address="02:00:00:00:00:0b",
            assigned_interface=self.port["b"])
        self.pick(self.a)
        got = self.client.get("/api/macs/", {"view": "table"}).json()
        self.assertEqual([r["mac"].lower() for r in got["results"]], ["02:00:00:00:00:0a"])

    def test_prefix_tree(self):
        self.pick(self.a)
        cidrs = lambda **p: {  # noqa: E731
            r["cidr"] for r in self.client.get("/api/prefixes/tree/", p).json()["results"]}
        self.assertEqual(cidrs(vrf="global"), {"10.0.0.0/24", "10.1.0.0/24", "10.2.0.0/24"})
        self.assertEqual(
            cidrs(vrf="global", working_site="current"), {"10.0.0.0/24", "10.2.0.0/24"})

    def test_export_follows_the_list_but_not_for_ids(self):
        self.pick(self.a)
        body = lambda r: b"".join(r.streaming_content).decode()  # noqa: E731
        out = body(self.client.get("/api/io/device/export/", {"fmt": "json"}))
        self.assertIn("sw-a", out)
        self.assertNotIn("sw-b", out)
        out = body(self.client.get(
            "/api/io/device/export/", {"fmt": "json", "ids": str(self.dev["b"].pk)}))
        self.assertIn("sw-b", out)

    def test_change_log(self):
        for d in self.dev.values():
            ChangeLogEntry.objects.create(
                tenant=self.tenant, object_type="api.device", object_id=str(d.pk),
                object_repr=f"log-{d.name}", action="update", object_site_id=d.site_id)
        self.pick(self.a)
        got = self.names("/api/changelog/", "object_repr", page_size=200)
        self.assertIn("log-sw-a", got)
        self.assertNotIn("log-sw-b", got)
        got = self.names(
            "/api/changelog/", "object_repr", object_id=str(self.dev["b"].pk))
        self.assertIn("log-sw-b", got)

    def test_alerts(self):
        for ip in IPAddress.objects.all():
            Alert.objects.create(
                tenant=self.tenant, target_ip=ip, status="firing", severity="critical",
                kind="icmp", dedup_key=str(ip.pk))
        self.assertEqual(self.client.get("/api/monitoring/alerts/").json()["counts"]["firing"], 3)
        self.pick(self.a)
        got = self.client.get("/api/monitoring/alerts/").json()
        self.assertEqual((got["counts"]["firing"], len(got["results"])), (2, 2))


class DashboardAndSearchTests(_Base):
    def test_dashboard_counts_match_the_lists(self):
        whole = self.client.get("/api/dashboard/").json()
        self.pick(self.a)
        got = self.client.get("/api/dashboard/").json()
        for key, url in (("devices", "devices"), ("ips", "ips"), ("prefixes", "prefixes"),
                         ("vlans", "vlans"), ("interfaces", "interfaces"), ("sites", "sites")):
            self.assertEqual(
                got["counts"][key], self.client.get(f"/api/{url}/").json()["count"], key)
        self.assertEqual(got["counts"]["devices"], 1)
        # One site's cached numbers never answer another view.
        self.pick(None)
        self.assertEqual(self.client.get("/api/dashboard/").json(), whole)
        self.pick(self.b)
        names = [d["name"] for d in self.client.get("/api/dashboard/").json()["recent_devices"]]
        self.assertEqual(names, ["sw-b"])

    def test_a_dashboard_of_a_named_site_wins(self):
        self.pick(self.a)
        got = self.client.get("/api/dashboard/", {"site": str(self.b.pk)}).json()
        self.assertEqual([d["name"] for d in got["recent_devices"]], ["sw-b"])

    def test_search(self):
        rebuild()
        hits = lambda **p: {  # noqa: E731
            h["title"] for h in self.client.get("/api/search/", p).json()["hits"]}
        self.assertLessEqual({"sw-a", "sw-b"}, hits(q="sw-"))
        self.pick(self.a)
        self.assertIn("sw-a", hits(q="sw-"))
        self.assertNotIn("sw-b", hits(q="sw-"))
        self.assertIn("sw-b", hits(q="sw-", working_site="all"))
        self.assertIn("sw-b", hits(q="sw- site:billund"))
        self.assertIn("Billund", hits(q="billund"))

    def test_search_fills_from_the_site_not_past_it(self):
        """Other sites' rows don't use up the ranked candidates."""
        Device.objects.bulk_create(
            Device(tenant=self.tenant, name=f"crowd-{i}", site=self.b)
            for i in range(8))
        Device.objects.create(tenant=self.tenant, name="crowd-here", site=self.a)
        rebuild()
        self.pick(self.a)
        with mock.patch("api.search_views.CANDIDATES", 5):
            got = self.client.get("/api/search/", {"q": "crowd"}).json()
        self.assertEqual([h["title"] for h in got["hits"]], ["crowd-here"])


class NotSecurityTests(_Base):
    """It narrows what RBAC allows and never adds to it."""

    LISTS = ("devices", "vlans", "prefixes", "ips", "racks", "interfaces", "cables", "sites",
             "macs", "inventory", "lifecycle", "device-roles")

    def rows(self, url, **params):
        res = self.client.get(f"/api/{url}/", {"page_size": 200, **params})
        if res.status_code != 200:
            return res.status_code
        return {r["id"] for r in res.json()["results"]}

    def test_never_widens(self):
        every = ["device", "vlan", "prefix", "ipaddress", "rack", "interface", "cable", "site",
                 "macaddress", "inventoryitem", "devicerole"]
        users = [
            self.member("two", (every, ["view"], [self.a, self.b])),
            self.member("one", (every, ["view"], [self.a])),
            self.member("part", (["site"], ["view"], []), (["device"], ["view"], [self.b])),
            self.member("none"),
        ]
        for user in users:
            self.login(user)
            base = {u: self.rows(u) for u in self.LISTS}
            for value in (str(self.a.pk), str(self.b.pk), "current", "all"):
                for url, allowed in base.items():
                    got = self.rows(url, working_site=value)
                    if isinstance(allowed, int):
                        self.assertEqual(got, allowed, (user.username, url, value))
                    elif got != 400:
                        self.assertLessEqual(got, allowed, (user.username, url, value))
            # A site written into the session by hand grants nothing either.
            s = self.client.session
            s[working_site.SESSION_KEY] = str(self.b.pk)
            s.save()
            for url, allowed in base.items():
                got = self.rows(url)
                if not isinstance(allowed, int):
                    self.assertLessEqual(got, allowed, (user.username, url))

    def test_a_hidden_site_reads_like_a_missing_one(self):
        self.login(self.member("m", (["site", "device"], ["view"], [self.a])))
        hidden = self.client.get("/api/devices/", {"working_site": str(self.b.pk)})
        missing = self.client.get("/api/devices/", {"working_site": str(uuid.uuid4())})
        foreign = self.client.get("/api/devices/", {"working_site": str(self.foreign.pk)})
        self.assertEqual(hidden.status_code, 400)
        self.assertEqual(hidden.content, missing.content)
        self.assertEqual(hidden.content, foreign.content)

    def test_object_site_for_the_note(self):
        url = "/api/working-site/object/"
        ask = lambda d: self.client.get(  # noqa: E731
            url, {"type": "api.device", "id": str(d.pk)}).json()["site"]
        self.assertEqual(ask(self.dev["b"])["name"], "Billund")
        ip = IPAddress.objects.get(ip_address="10.1.0.5")
        got = self.client.get(url, {"type": "api.ipaddress", "id": str(ip.pk)}).json()
        self.assertEqual(got["site"]["name"], "Billund")  # through its prefix
        for params in ({"type": "api.devicerole", "id": str(self.role.pk)},
                       {"type": "api.site", "id": str(self.b.pk)},
                       {"type": "nope", "id": "1"}, {"type": "api.device", "id": "x"}, {}):
            self.assertEqual(self.client.get(url, params).json(), {"site": None}, params)
        self.login(self.member("m", (["site", "device"], ["view"], [self.a])))
        self.assertIsNone(ask(self.dev["b"]))


class TokenTests(_Base):
    def setUp(self):
        super().setUp()
        key = generate_api_key()
        ApiToken.objects.create(
            user=self.admin, tenant=self.tenant, name="t",
            key_hash=hash_api_key(key), prefix=key[:11])
        self.auth = {"HTTP_AUTHORIZATION": f"Token {key}"}

    def get(self, **params):
        res = self.client.get("/api/devices/", params, **self.auth)
        self.assertEqual(res.status_code, 200, res.content)
        return {r["name"] for r in res.json()["results"]}

    def test_session_is_ignored(self):
        self.pick(self.a)  # the same client still carries the session cookie
        self.assertEqual(self.get(), {"sw-a", "sw-b"})
        self.assertEqual(self.get(working_site="current"), {"sw-a", "sw-b"})

    def test_explicit_parameter(self):
        self.assertEqual(self.get(working_site=str(self.b.pk)), {"sw-b"})
        # Explicit holds also when the request names an object.
        self.assertEqual(
            self.get(working_site=str(self.b.pk), role=str(self.role.pk)), {"sw-b"})

    def test_the_choice_is_not_a_tokens(self):
        for res in (self.client.get(URL, **self.auth),
                    self.client.put(URL, {"site": str(self.a.pk)}, format="json", **self.auth)):
            self.assertEqual(res.status_code, 403)


class NothingChosenTests(_Base):
    """With nothing chosen every answer is what it was without the feature:
    the same bytes from the same queries."""

    URLS = (
        "/api/devices/", "/api/devices/?view=table", "/api/devices/facets/",
        "/api/devices/table-ids/", "/api/vlans/", "/api/prefixes/", "/api/prefixes/tree/",
        "/api/ips/", "/api/racks/", "/api/interfaces/", "/api/cables/", "/api/sites/",
        "/api/macs/", "/api/inventory/", "/api/inventory/counts/", "/api/lifecycle/",
        "/api/lifecycle/summary/", "/api/device-roles/", "/api/changelog/", "/api/journal/",
        "/api/search/?q=sw", "/api/dashboard/", "/api/monitoring/alerts/",
        "/api/monitoring/stats/", "/api/monitoring/checks/", "/api/monitoring/transitions/",
        "/api/me/", "/api/tenants/active/", "/api/devices/?nope=1",
        "/api/devices/port-utilization/", "/api/devices/coverage-summary/",
    )

    def read(self, url):
        with CaptureQueriesContext(connection) as ctx:
            res = self.client.get(url)
        return res.status_code, res.content, len(ctx)

    def test_byte_for_byte(self):
        rebuild()
        for user in (self.admin,
                     self.member("m", (["*"], ["view"], [self.a])),
                     self.member("n", (["*"], ["view"], []))):
            self.login(user)
            for url in self.URLS:
                with self.subTest(user=user.username, url=url):
                    self.read(url)  # warm what any first read warms
                    off = lambda request, **kw: None  # noqa: E731
                    with mock.patch.object(working_site, "active_site", off):
                        before = self.read(url)
                    after = self.read(url)
                    self.assertNotEqual(before[0], 404, url)
                    self.assertEqual(after[0], before[0])
                    self.assertEqual(CLOCK.sub(b"", after[1]), CLOCK.sub(b"", before[1]))
                    self.assertEqual(after[2], before[2], "queries")

    def test_current_is_the_plain_list(self):
        for url in ("/api/devices/", "/api/ips/", "/api/prefixes/"):
            with self.subTest(url=url):
                self.assertEqual(
                    self.client.get(url, {"working_site": "current"}).json()["results"],
                    self.client.get(url).json()["results"])

    def test_unknown_parameter_answer_does_not_name_it(self):
        res = self.client.get("/api/devices/", {"nope": "1"})
        self.assertEqual(res.status_code, 400)
        self.assertNotIn(b"working_site", res.content)
        self.pick(self.a)
        self.assertEqual(self.client.get("/api/devices/", {"nope": "1"}).content, res.content)


class HomeSiteTests(_Base):
    """The profile's home site: where a session starts, never a permission."""

    def set_home(self, site, expect=200):
        res = self.client.put(
            URL, {"home": str(site.pk) if site else None}, format="json")
        self.assertEqual(res.status_code, expect, res.content)
        return res.json()

    def fresh_session(self, user):
        self.client.logout()
        self.login(user)

    def test_new_session_starts_at_home(self):
        got = self.set_home(self.b)
        self.assertEqual((got["home"]["name"], got["site"]), ("Billund", None))
        self.assertEqual(UserProfile.objects.get(user=self.admin).home_site, self.b)
        self.fresh_session(self.admin)
        self.assertEqual(self.names("/api/devices/"), {"sw-b"})
        got = self.client.get(URL).json()
        self.assertEqual((got["site"]["name"], got["home"]["name"]), ("Billund", "Billund"))

    def test_all_sites_is_a_choice_the_home_site_does_not_override(self):
        self.set_home(self.b)
        self.fresh_session(self.admin)
        self.assertIsNone(self.pick(None)["site"])
        self.assertEqual(self.names("/api/devices/"), {"sw-a", "sw-b"})
        self.assertIsNone(self.client.get(URL).json()["site"])
        self.assertEqual(self.pick(self.a)["site"]["name"], "Aarhus")

    def test_tenant_switch_starts_at_home_again_in_its_tenant(self):
        self.set_home(self.b)
        self.pick(self.a)
        self.client.post(f"/api/tenants/{self.other.id}/switch/")
        # The home site is in another tenant: All sites here.
        self.assertIsNone(self.client.get(URL).json()["site"])
        self.assertIsNone(self.client.get(URL).json()["home"])
        self.client.post(f"/api/tenants/{self.tenant.id}/switch/")
        self.assertEqual(self.client.get(URL).json()["site"]["name"], "Billund")

    def test_only_a_viewable_site_of_this_tenant(self):
        answers = set()
        for bad in (str(self.foreign.pk), str(uuid.uuid4()), "nope"):
            res = self.client.put(URL, {"home": bad}, format="json")
            self.assertEqual(res.status_code, 400)
            answers.add(res.content)
        self.assertEqual(len(answers), 1)
        self.assertIsNone(UserProfile.objects.get(user=self.admin).home_site)
        user = self.member("m", (["site", "device"], ["view"], [self.a, self.b]))
        self.login(user)
        self.set_home(self.a)
        self.assertEqual(self.client.put(URL, {"home": None}, format="json").status_code, 200)
        self.assertIsNone(UserProfile.objects.get(user=user).home_site)

    def test_home_out_of_reach_grants_nothing(self):
        user = self.member("m", (["site", "device"], ["view"], [self.a, self.b]))
        self.login(user)
        self.set_home(self.b)
        for p in ObjectPermission.objects.filter(users=user):
            p.sites.set([self.a])
        self.fresh_session(user)
        self.assertEqual(self.names("/api/devices/"), {"sw-a"})
        got = self.client.get(URL).json()
        self.assertEqual((got["site"]["name"], got["home"], got["locked"]),
                         ("Aarhus", None, True))
        # A home site written past the API grants nothing either.
        UserProfile.objects.filter(user=user).update(home_site=self.foreign)
        self.fresh_session(user)
        self.assertEqual(self.names("/api/devices/"), {"sw-a"})

    def test_deleted_home_site_is_all_sites(self):
        gone = Site.objects.create(tenant=self.tenant, name="Gone")
        self.set_home(gone)
        gone.delete()
        self.assertIsNone(UserProfile.objects.get(user=self.admin).home_site)
        self.fresh_session(self.admin)
        self.assertEqual(self.names("/api/devices/"), {"sw-a", "sw-b"})

    def test_tokens_ignore_the_home_site(self):
        self.set_home(self.a)
        key = generate_api_key()
        ApiToken.objects.create(
            user=self.admin, tenant=self.tenant, name="t",
            key_hash=hash_api_key(key), prefix=key[:11])
        self.client.logout()
        res = self.client.get("/api/devices/", HTTP_AUTHORIZATION=f"Token {key}")
        self.assertEqual({r["name"] for r in res.json()["results"]}, {"sw-a", "sw-b"})
        res = self.client.put(URL, {"home": None}, format="json",
                              HTTP_AUTHORIZATION=f"Token {key}")
        self.assertEqual(res.status_code, 403)

    def test_resolved_once_per_session(self):
        self.set_home(self.b)
        self.fresh_session(self.admin)
        self.client.get("/api/devices/")
        self.assertEqual(self.client.session[working_site.SESSION_KEY], str(self.b.pk))
        with CaptureQueriesContext(connection) as home:
            self.client.get("/api/devices/")
        self.fresh_session(self.admin)
        self.pick(self.b)
        with CaptureQueriesContext(connection) as picked:
            self.client.get("/api/devices/")
        self.assertEqual(len(home), len(picked))


class EveryNarrowedListTests(_Base):
    """Each list the working site narrows answers, and only with rows it
    answers without one."""

    def test_every_narrowed_type(self):
        from api.api_urls import router
        from auth_api.drf import _object_type

        types = set(working_site.narrowed_types(self.tenant))
        seen = set()
        user = self.member("m", (["*"], ["view"], []))
        for who in (self.admin, user):
            self.login(who)
            for prefix, viewset, _ in router.registry:
                slug = _object_type(viewset)
                if slug not in types or not hasattr(viewset, "list") or "{" in prefix:
                    continue
                url = f"/api/{prefix}/"
                whole = self.client.get(url, {"page_size": 500})
                if whole.status_code != 200:
                    continue
                seen.add(slug)
                body = whole.json()
                rows = body["results"] if isinstance(body, dict) else body
                ids = {r.get("id") for r in rows if isinstance(r, dict)}
                for site in (self.a, self.b):
                    with self.subTest(user=who.username, url=url, site=site.name):
                        got = self.client.get(
                            url, {"page_size": 500, "working_site": str(site.pk)})
                        self.assertEqual(got.status_code, 200, got.content[:300])
                        data = got.json()
                        part = data["results"] if isinstance(data, dict) else data
                        self.assertLessEqual(
                            {r.get("id") for r in part if isinstance(r, dict)}, ids)
        # The sweep reached the main site-bound lists.
        self.assertLessEqual(
            {"device", "rack", "vlan", "prefix", "ipaddress", "interface", "location"}, seen)

    def test_each_site_holds_its_own_rows(self):
        cases = (("/api/devices/", "name", "sw-"), ("/api/racks/", "name", "rack-"),
                 ("/api/vlans/", "name", "vlan-"))
        for url, field, stem in cases:
            for key, site in (("a", self.a), ("b", self.b)):
                with self.subTest(url=url, site=site.name):
                    got = self.names(url, field, working_site=str(site.pk))
                    self.assertIn(f"{stem}{key}", got)
                    other = "b" if key == "a" else "a"
                    self.assertNotIn(f"{stem}{other}", got)


class QueryCountTests(_Base):
    """A chosen site adds a filter, not queries per row."""

    URLS = ("/api/devices/", "/api/devices/?view=table", "/api/vlans/", "/api/prefixes/",
            "/api/ips/", "/api/racks/", "/api/interfaces/", "/api/dashboard/")

    def count(self, url):
        self.client.get(url)  # warm
        with CaptureQueriesContext(connection) as ctx:
            res = self.client.get(url)
        self.assertEqual(res.status_code, 200, url)
        return len(ctx)

    def test_constant_cost(self):
        for user in (self.admin, self.member("m", (["*"], ["view"], [self.a, self.b]))):
            self.login(user)
            whole = {u: self.count(u) for u in self.URLS}
            self.pick(self.a)
            small = {u: self.count(u) for u in self.URLS}
            # Ten more devices at the chosen site cost no more queries.
            Device.objects.bulk_create(
                Device(tenant=self.tenant, name=f"more-{user.pk}-{i}", device_type=self.dt,
                       role=self.role, site=self.a) for i in range(10))
            grown = {u: self.count(u) for u in self.URLS}
            for url in self.URLS:
                with self.subTest(user=user.username, url=url):
                    self.assertEqual(grown[url], small[url])
                    # Resolving the session's site: a few queries, once.
                    self.assertLessEqual(small[url] - whole[url], 4)
            self.pick(None)


class SettleAtSignInTests(APITestCase):
    """Without a home site, sign-in stores All sites so the first ordinary
    request needs no session write; with one, the first request picks it."""

    def setUp(self):
        org = Organization.objects.create(name="SO", slug="so")
        self.tenant = Tenant.objects.create(org=org, name="ST", slug="st")
        self.site = Site.objects.create(tenant=self.tenant, name="Home")
        self.user = User.objects.create_superuser("settle-root", password="x")
        UserProfile.objects.get_or_create(user=self.user)[0].tenants.add(self.tenant)

    def test_no_home_site_settles_to_all_at_sign_in(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.session.get(working_site.SESSION_KEY), working_site.ALL)

    def test_a_home_site_is_left_for_the_first_request(self):
        profile = UserProfile.objects.get(user=self.user)
        profile.home_site = self.site
        profile.save()
        self.client.force_login(User.objects.get(pk=self.user.pk))
        self.assertNotIn(working_site.SESSION_KEY, self.client.session)
