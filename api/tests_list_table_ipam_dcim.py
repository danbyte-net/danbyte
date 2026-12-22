"""The Prefixes, VLANs, Circuits and Racks lists page, sort and count on the
server (#549): one page per request in the list's own row, every sortable
column sorted in SQL, the rail counted over every row and Select all from
``table-ids`` - scoped like the list, at a cost that does not grow with it."""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APITestCase

from core.models import Organization, Tag, Tenant
from customization.models import CustomField
from integrations.models import DhcpScope

from .list_specs import CIRCUIT_TABLE, PREFIX_TABLE, RACK_TABLE, VLAN_TABLE
from .models import (
    VLAN,
    VRF,
    Circuit,
    CircuitType,
    Device,
    DeviceType,
    IPAddress,
    Manufacturer,
    Prefix,
    Provider,
    Rack,
    RackRole,
    Site,
    VLANGroup,
    Zone,
)
from .test_utils import status_for
from .tests_site_scope_gaps import _TwoSites

User = get_user_model()


class _Base(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="Acme", slug="acme")
        self.tenant = t = Tenant.objects.create(org=org, name="Acme", slug="acme")
        self.other = Tenant.objects.create(org=org, name="Other", slug="other")
        admin = User.objects.create_superuser("admin", "a@example.com", "x")
        self.client.force_login(admin)
        s = self.client.session
        s["current_tenant_id"] = str(t.id)
        s.save()
        self.active = status_for(t)
        self.planned = status_for(t, "planned")
        self.container = status_for(t, "container")
        self.site_a = Site.objects.create(tenant=t, name="Alpha")
        self.site_b = Site.objects.create(tenant=t, name="Beta")
        self.core = Tag.objects.create(tenant=t, name="core", slug="core", color="#ef4444")

    def get(self, url, status=200):
        r = self.client.get(url)
        self.assertEqual(r.status_code, status, r.content)
        return r.json()

    def count_queries(self, url):
        self.client.get(url)
        with CaptureQueriesContext(connection) as ctx:
            r = self.client.get(url)
        self.assertEqual(r.status_code, 200, r.content)
        return len(ctx.captured_queries)

    def sorts_both_ways(self, endpoint, spec, total):
        for column in spec.sorts:
            for sign in ("", "-"):
                with self.subTest(column=f"{sign}{column}"):
                    body = self.get(f"{endpoint}?view=table&page_size=50&ordering={sign}{column}")
                    self.assertEqual(body["count"], total)

    def paged_like_whole(self, endpoint, ordering, total):
        """Walking the pages gives the whole sorted list, each row once."""
        whole = self.get(f"{endpoint}?view=table&page_size=100&ordering={ordering}")
        ids = [r["id"] for r in whole["results"]]
        paged, page = [], 1
        while True:
            body = self.get(f"{endpoint}?view=table&page={page}&page_size=2&ordering={ordering}")
            paged += [r["id"] for r in body["results"]]
            if not body["next"]:
                break
            page += 1
        self.assertEqual(paged, ids)
        self.assertEqual(len(ids), total)


class PrefixListTests(_Base):
    def setUp(self):
        super().setUp()
        t = self.tenant
        self.blue = VRF.objects.create(tenant=t, name="Blue", color="#3b82f6")
        zone = Zone.objects.create(tenant=t, name="DMZ", slug="dmz")
        self.vlan = VLAN.objects.create(tenant=t, vlan_id=20, name="users", zone=zone)
        CustomField.objects.create(tenant=t, key="owner", label="Owner", type="text",
                                   applies_to=["prefix"])
        CustomField.objects.create(tenant=t, key="pinned", label="Pinned", type="boolean",
                                   applies_to=["prefix"])
        mk = lambda cidr, **kw: Prefix.objects.create(  # noqa: E731
            tenant=t, cidr=cidr, status=kw.pop("status", self.active), **kw)
        self.p16 = mk("10.0.0.0/16", status=self.container)
        self.p2 = mk("10.0.2.0/24", site=self.site_a, vlan=self.vlan,
                     custom_fields={"owner": "net", "pinned": True})
        self.p10 = mk("10.0.10.0/24", status=self.planned, custom_fields={"owner": "ops"})
        self.p30 = mk("10.0.2.0/30", custom_fields={"owner": "net"})
        self.blue1 = mk("10.0.0.0/24", vrf=self.blue, site=self.site_b)
        self.v6 = mk("2001:db8::/64")
        self.p2.tags.add(self.core)
        for h in range(1, 64):  # 63 of 254 hosts: 25%
            IPAddress.objects.create(tenant=t, ip_address=f"10.0.2.{h + 3}", prefix=self.p2)
        IPAddress.objects.create(tenant=t, ip_address="10.0.2.1", prefix=self.p30)
        DhcpScope.objects.create(tenant=t, scope_id="10.0.10.0", prefix=self.p10)
        Prefix.objects.create(tenant=self.other, cidr="10.9.0.0/24")
        self.total = 6

    def cidrs(self, url):
        return [r["cidr"] for r in self.get(url)["results"]]

    def test_default_order_groups_vrfs_and_nests_by_address(self):
        self.assertEqual(self.cidrs("/api/prefixes/?view=table&page_size=50"), [
            "10.0.0.0/16", "10.0.2.0/24", "10.0.2.0/30", "10.0.10.0/24", "2001:db8::/64",
            "10.0.0.0/24",
        ])
        ids = self.get("/api/prefixes/table-ids/")["results"]
        self.assertEqual(ids[-1], str(self.blue1.id))
        self.assertEqual(len(ids), self.total)
        # The plain API list keeps its address order.
        self.assertEqual(self.cidrs("/api/prefixes/?page_size=50")[:2],
                         ["10.0.0.0/16", "10.0.0.0/24"])

    def test_grouped_by_site(self):
        from api.models import Prefix

        rows = self.get("/api/prefixes/?view=table&page_size=50&ordering=by_site")["results"]
        sites = [r["site"]["name"] if r["site"] else None for r in rows]
        seen = list(dict.fromkeys(sites))
        # One run per site, by name, and the prefixes without one last.
        self.assertEqual(len([1 for a, b in zip(sites, sites[1:], strict=False) if a != b]),
                         len(seen) - 1)
        self.assertEqual(seen, sorted((x for x in seen if x), key=str.lower)
                         + ([None] if None in seen else []))
        self.assertEqual(len(rows), Prefix.objects.filter(tenant=self.tenant).count())
        self.paged_like_whole("/api/prefixes/", "by_site", self.total)

    def test_every_column_sorts(self):
        self.sorts_both_ways("/api/prefixes/", PREFIX_TABLE, self.total)
        self.assertEqual(self.cidrs("/api/prefixes/?view=table&ordering=cidr&page_size=3"),
                         ["10.0.0.0/16", "10.0.0.0/24", "10.0.2.0/24"])
        by_util = self.get("/api/prefixes/?view=table&ordering=-utilisation")["results"]
        self.assertEqual([(r["cidr"], r["utilisation_pct"]) for r in by_util[:2]],
                         [("10.0.2.0/30", 50), ("10.0.2.0/24", 25)])
        self.assertEqual({(r["cidr"], r["utilisation_pct"]) for r in by_util[2:4]},
                         {("10.0.0.0/24", 0), ("10.0.10.0/24", 0)})
        # A container and a /64 have no utilisation: last both ways.
        self.assertEqual({r["cidr"] for r in by_util[-2:]}, {"10.0.0.0/16", "2001:db8::/64"})
        self.paged_like_whole("/api/prefixes/", "-utilisation", self.total)

    def test_facets_cover_every_row(self):
        body = self.get("/api/prefixes/facets/?cf_facets=owner,pinned")
        f = body["facets"]
        self.assertEqual({o["value"]: o["count"] for o in f["vrfName"]},
                         {"__global__": 5, str(self.blue.id): 1})
        self.assertEqual({o["value"]: o["count"] for o in f["family"]}, {"4": 5, "6": 1})
        self.assertEqual({o["value"]: o["count"] for o in f["dhcp"]}, {"scope": 1, "__none__": 5})
        vlan = {o["value"]: o for o in f["vlan"]}
        self.assertEqual(vlan[str(self.vlan.id)]["label"], "20 · users")
        self.assertEqual(vlan["__none__"]["count"], 5)
        self.assertEqual({o["label"]: o["count"] for o in f["zone"]}, {"DMZ": 1, "No zone": 5})
        self.assertEqual({o["value"]: o["count"] for o in f["cf_owner"]}, {"net": 2, "ops": 1})
        self.assertEqual({o["value"]: o["count"] for o in f["cf_pinned"]}, {"Yes": 1})
        self.assertEqual(f["tags"][0]["count"], 1)
        self.assertNotIn("monitoring", f)
        for column in ("cidr", "utilisation", "vrfName", "tags", "updated"):
            self.assertIn(column, body["sortable"])

    def test_facets_filter_the_page(self):
        def cidrs(q):
            return sorted(self.cidrs(f"/api/prefixes/?view=table&page_size=50&{q}"))

        self.assertEqual(cidrs("f_vrfName=__global__&f_family=6"), ["2001:db8::/64"])
        self.assertEqual(cidrs("f_dhcp=scope"), ["10.0.10.0/24"])
        self.assertEqual(cidrs("f_cf_owner=net"), ["10.0.2.0/24", "10.0.2.0/30"])
        self.assertEqual(cidrs("f_cf_pinned=Yes"), ["10.0.2.0/24"])
        self.assertEqual(cidrs("f_utilisation=20..30"), ["10.0.2.0/24"])
        self.assertEqual(cidrs(f"f_vlan={self.vlan.id}"), ["10.0.2.0/24"])
        self.assertEqual(cidrs("f_tags=core"), ["10.0.2.0/24"])
        # Each facet counts within the others, leaving its own out.
        f = self.get("/api/prefixes/facets/?f_cf_owner=net&cf_facets=owner")["facets"]
        self.assertEqual({o["value"]: o["count"] for o in f["cf_owner"]}, {"net": 2, "ops": 1})
        self.assertEqual(sum(o["count"] for o in f["status"]), 2)
        self.get("/api/prefixes/?f_cf_bad key=x", status=400)
        self.get("/api/prefixes/?f_monitoring=up", status=400)

    def test_search_tree_and_free_space_keep_working(self):
        self.assertEqual(self.cidrs("/api/prefixes/?view=table&search=10.0.2"),
                         ["10.0.2.0/24", "10.0.2.0/30"])
        within = self.cidrs(f"/api/prefixes/?view=table&within={self.p2.id}")
        self.assertEqual(within, ["10.0.2.0/24", "10.0.2.0/30"])
        body = self.get("/api/prefixes/?view=table&free=1&page_size=2")
        self.assertEqual([r["cidr"] for r in body["results"]], ["10.0.0.0/16", "10.0.2.0/24"])
        self.assertTrue(body["free"])
        self.assertIn(str(self.p16.id), body["free_totals"])
        # The hierarchy figures (#533) ride the page.
        row = self.get("/api/prefixes/?view=table&ordering=cidr&page_size=1")["results"][0]
        self.assertEqual(row["child_count"], 3)

    def test_cost_is_flat(self):
        urls = ["/api/prefixes/?view=table&page_size=3",
                "/api/prefixes/?view=table&page=2&page_size=3&ordering=-utilisation",
                "/api/prefixes/facets/?cf_facets=owner",
                "/api/prefixes/table-ids/?f_family=4"]
        before = [self.count_queries(u) for u in urls]
        for i in range(30):
            p = Prefix.objects.create(tenant=self.tenant, cidr=f"10.{100 + i}.0.0/24",
                                      status=self.active, custom_fields={"owner": f"o{i}"})
            p.tags.add(self.core)
        self.assertEqual([self.count_queries(u) for u in urls], before)


class VlanListTests(_Base):
    def setUp(self):
        super().setUp()
        t = self.tenant
        self.group = VLANGroup.objects.create(tenant=t, name="G1", slug="g1")
        self.vlans = [
            VLAN.objects.create(tenant=t, vlan_id=vid, name=name, site=site,
                                group=self.group if vid < 100 else None,
                                status=self.planned if vid == 30 else self.active)
            for vid, name, site in ((10, "vlan-10", self.site_a), (30, "vlan-2", None),
                                    (200, "vlan-1", self.site_b), (4000, "vlan-30", None))
        ]
        Prefix.objects.create(tenant=t, cidr="10.0.0.0/24", vlan=self.vlans[2])
        Prefix.objects.create(tenant=t, cidr="10.0.1.0/24", vlan=self.vlans[2])
        VLAN.objects.create(tenant=self.other, vlan_id=10, name="theirs")
        self.vlans[0].tags.add(self.core)

    def names(self, q):
        return [r["name"] for r in self.get(f"/api/vlans/?view=table&{q}")["results"]]

    def test_paging_sorting_and_facets(self):
        self.sorts_both_ways("/api/vlans/", VLAN_TABLE, 4)
        self.assertEqual(self.names("ordering=name"), ["vlan-1", "vlan-2", "vlan-10", "vlan-30"])
        self.assertEqual(self.names("ordering=-prefixes")[0], "vlan-1")
        self.assertEqual(self.names("f_vlan_id=20..300&ordering=vlan_id"), ["vlan-2", "vlan-1"])
        self.assertEqual(self.names("f_site=__none__&ordering=vlan_id"), ["vlan-2", "vlan-30"])
        f = self.get(f"/api/vlans/facets/?f_status={self.planned.id}")["facets"]
        self.assertEqual(sum(o["count"] for o in f["status"]), 4)
        # The other facets count within the status filter: VLAN 30 alone.
        self.assertEqual({o["label"]: o["count"] for o in f["site"]}, {"No site": 1})
        self.assertEqual({o["value"]: o["count"] for o in f["vrf"]}, {"__global__": 1})
        ids = self.get("/api/vlans/table-ids/?ordering=-vlan_id")["results"]
        self.assertEqual(ids, [str(v.id) for v in reversed(self.vlans)])
        # The search box still finds a VID.
        self.assertEqual(self.names("search=200"), ["vlan-1"])
        self.paged_like_whole("/api/vlans/", "name", 4)

    def test_cost_is_flat(self):
        urls = ["/api/vlans/?view=table&page_size=2&ordering=-prefixes",
                "/api/vlans/facets/"]
        before = [self.count_queries(u) for u in urls]
        for i in range(20):
            v = VLAN.objects.create(tenant=self.tenant, vlan_id=500 + i, name=f"x{i}",
                                    site=self.site_a, group=self.group)
            v.tags.add(self.core)
        self.assertEqual([self.count_queries(u) for u in urls], before)


class CircuitListTests(_Base):
    def setUp(self):
        super().setUp()
        t = self.tenant
        self.p1 = Provider.objects.create(tenant=t, name="Zeta", slug="zeta", color="#111111")
        self.p2 = Provider.objects.create(tenant=t, name="Acme", slug="acme")
        self.mpls = CircuitType.objects.create(tenant=t, name="MPLS", slug="mpls")
        for i, (prov, rate) in enumerate(((self.p1, 1000), (self.p1, None), (self.p2, 50))):
            Circuit.objects.create(tenant=t, cid=f"C-{i + 9}", provider=prov,
                                   type=self.mpls if i else None, commit_rate_kbps=rate,
                                   status=self.active)
        other_p = Provider.objects.create(tenant=self.other, name="O", slug="o")
        Circuit.objects.create(tenant=self.other, cid="C-0", provider=other_p)
        Circuit.objects.get(cid="C-9").tags.add(self.core)

    def cids(self, q):
        return [r["cid"] for r in self.get(f"/api/circuits/?view=table&{q}")["results"]]

    def test_paging_sorting_and_facets(self):
        self.sorts_both_ways("/api/circuits/", CIRCUIT_TABLE, 3)
        self.assertEqual(self.cids("ordering=cid"), ["C-9", "C-10", "C-11"])
        self.assertEqual(self.cids("ordering=-commit"), ["C-9", "C-11", "C-10"])
        self.assertEqual(self.cids("ordering=provider")[0], "C-11")
        f = self.get("/api/circuits/facets/")["facets"]
        prov = {o["label"]: o for o in f["provider"]}
        self.assertEqual(prov["Zeta"]["count"], 2)
        self.assertEqual(prov["Zeta"]["color"], "#111111")
        self.assertEqual({o["label"]: o["count"] for o in f["type"]}, {"MPLS": 2, "None": 1})
        self.assertEqual(self.cids(f"f_provider={self.p2.id}"), ["C-11"])
        self.assertEqual(self.cids("f_type=__none__"), ["C-9"])
        self.assertEqual(self.get("/api/circuits/table-ids/")["count"], 3)
        self.paged_like_whole("/api/circuits/", "-commit", 3)

    def test_cost_is_flat(self):
        urls = ["/api/circuits/?view=table&page_size=2&ordering=tags", "/api/circuits/facets/"]
        before = [self.count_queries(u) for u in urls]
        for i in range(20):
            c = Circuit.objects.create(tenant=self.tenant, cid=f"X-{i}", provider=self.p2,
                                       type=self.mpls)
            c.tags.add(self.core)
        self.assertEqual([self.count_queries(u) for u in urls], before)


class RackListTests(_Base):
    def setUp(self):
        super().setUp()
        t = self.tenant
        mfr = Manufacturer.objects.create(tenant=t, name="M", slug="m")
        self.two_u = DeviceType.objects.create(tenant=t, name="2U", manufacturer=mfr, u_height=2)
        self.blank = DeviceType.objects.create(tenant=t, name="Blank", manufacturer=mfr,
                                               exclude_from_utilization=True)
        self.role = RackRole.objects.create(tenant=t, name="Core", slug="core", color="#22c55e")
        self.r1 = Rack.objects.create(tenant=t, name="R1", site=self.site_a, u_height=10,
                                      role=self.role, cooling_capability="air")
        self.r2 = Rack.objects.create(tenant=t, name="R2", site=self.site_a, u_height=40)
        self.r10 = Rack.objects.create(tenant=t, name="R10", site=self.site_b, u_height=20)
        # R1: 2U + 2U overlapping one unit (3 used of 10) and a blanking panel.
        for pos in (1, 2):
            Device.objects.create(tenant=t, name=f"d{pos}", device_type=self.two_u,
                                  site=self.site_a, rack=self.r1, position=pos, face="front")
        Device.objects.create(tenant=t, name="blank", device_type=self.blank, site=self.site_a,
                              rack=self.r1, position=8, face="front")
        # R10: one 2U of 20, one unplaced device.
        Device.objects.create(tenant=t, name="d10", device_type=self.two_u, site=self.site_b,
                              rack=self.r10, position=5, face="front")
        Device.objects.create(tenant=t, name="loose", site=self.site_b, rack=self.r10)
        self.r2.tags.add(self.core)
        Rack.objects.create(tenant=self.other, name="R0",
                            site=Site.objects.create(tenant=self.other, name="O"))

    def names(self, q):
        return [r["name"] for r in self.get(f"/api/racks/?view=table&{q}")["results"]]

    def test_paging_sorting_and_facets(self):
        self.sorts_both_ways("/api/racks/", RACK_TABLE, 3)
        self.assertEqual(self.names("ordering=name"), ["R1", "R2", "R10"])
        self.assertEqual(self.names("ordering=-devices"), ["R1", "R10", "R2"])
        rows = self.get("/api/racks/?view=table&ordering=-utilisation")["results"]
        self.assertEqual([(r["name"], r["used_units"]) for r in rows],
                         [("R1", 3), ("R10", 2), ("R2", 0)])
        self.assertEqual(self.names("ordering=-height"), ["R2", "R10", "R1"])
        f = self.get("/api/racks/facets/")["facets"]
        self.assertEqual({o["label"]: o["count"] for o in f["site"]}, {"Alpha": 2, "Beta": 1})
        self.assertEqual({o["value"]: o["count"] for o in f["role"]},
                         {str(self.role.id): 1, "__none__": 2})
        self.assertEqual({o["value"]: (o["label"], o["count"]) for o in f["cooling"]},
                         {"air": ("Air", 1), "__none__": ("Not recorded", 2)})
        self.assertEqual(self.names("f_cooling=__none__&ordering=name"), ["R2", "R10"])
        self.assertEqual(self.get("/api/racks/table-ids/?f_site=" + str(self.site_a.id))["count"],
                         2)
        self.paged_like_whole("/api/racks/", "-utilisation", 3)

    def test_ports_ride_the_page(self):
        row = self.get("/api/racks/?view=table&include=ports&ordering=name")["results"][0]
        self.assertIn("total", row["ports"])
        row = self.get("/api/racks/?view=table&ordering=name")["results"][0]
        self.assertIsNone(row["ports"])

    def test_cost_is_flat(self):
        urls = ["/api/racks/?view=table&page_size=2&ordering=-utilisation",
                "/api/racks/?view=table&page_size=2&ordering=devices&include=ports",
                "/api/racks/facets/"]
        before = [self.count_queries(u) for u in urls]
        for i in range(12):
            r = Rack.objects.create(tenant=self.tenant, name=f"X{i}", site=self.site_b)
            r.tags.add(self.core)
            Device.objects.create(tenant=self.tenant, name=f"x{i}", device_type=self.two_u,
                                  site=self.site_b, rack=r, position=1, face="front")
        self.assertEqual([self.count_queries(u) for u in urls], before)


class ScopeTests(_TwoSites):
    """A Site A viewer's page, rail and Select all hold Site A's rows only."""

    def setUp(self):
        super().setUp()
        t = self.tenant
        for site, n in ((self.site_a, 2), (self.site_b, 3)):
            for i in range(n):
                Prefix.objects.create(tenant=t, cidr=f"10.{n}.{i}.0/24", site=site)
                VLAN.objects.create(tenant=t, vlan_id=n * 10 + i, name=f"v{n}{i}", site=site)
                Rack.objects.create(tenant=t, name=f"r{n}{i}", site=site)
        self._grant(["prefix", "vlan", "rack", "site"])
        self._login()

    def test_site_viewer(self):
        for endpoint in ("/api/prefixes/", "/api/vlans/", "/api/racks/"):
            with self.subTest(endpoint=endpoint):
                page = self.client.get(f"{endpoint}?view=table&ordering=-updated").json()
                self.assertEqual(page["count"], 2)
                facets = self.client.get(f"{endpoint}facets/").json()["facets"]
                self.assertEqual([(o["label"], o["count"]) for o in facets["site"]],
                                 [("SiteA", 2)])
                ids = self.client.get(f"{endpoint}table-ids/").json()
                self.assertEqual(ids["count"], 2)
