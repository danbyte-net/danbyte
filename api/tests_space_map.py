"""Prefix space map: free / partly used / full cells and zooming.

A block holding a smaller child prefix is *partly* used - it must not read as
taken, or deep-link to the child, when its free space is one zoom away.
"""

from __future__ import annotations

import ipaddress
from unittest import mock

from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APITestCase

from api import views
from api.models import VRF, IPAddress, IPRange, Prefix, PrefixRole, Site
from api.test_utils import status_for
from api.views import SPACE_MAP_MAX_SPANS, _build_space_map, _space_map_spans
from auth_api.models import ObjectPermission, UserProfile
from core.models import Organization, Tenant

net = ipaddress.ip_network


def _cells(rows, prefixlen):
    row = next(r for r in rows if r["prefixlen"] == prefixlen)
    return {c["cidr"]: c for c in row["cells"]}


class SpaceMapCase(APITestCase):
    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.admin = User.objects.create_user("a", password="x", is_superuser=True)
        UserProfile.objects.create(user=self.admin).tenants.add(self.tenant)
        self.client.force_login(self.admin)
        self.client.post(f"/api/tenants/{self.tenant.id}/switch/")

    def _mk(self, cidr):
        return Prefix.objects.create(tenant=self.tenant, cidr=cidr, status=status_for(self.tenant))

    def _map(self, root, children, **kw):
        return _build_space_map(
            net(root),
            child_nets=[net(c) for c in children],
            tenant=self.tenant,
            vrf=None,
            **kw,
        )

    def _get(self, prefix, **params):
        res = self.client.get(f"/api/prefixes/{prefix.id}/space-map/", params)
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()


class CellClassificationTests(SpaceMapCase):
    def test_small_child_makes_its_blocks_partial_not_full(self):
        # The reported case: a /28 inside a /18, seen at /26.
        rows = self._map("10.196.192.0/18", ["10.196.238.128/28"])
        c = _cells(rows, 26)["10.196.238.128/26"]
        self.assertEqual(c["state"], "partial")
        self.assertTrue(c["used"])
        self.assertFalse(c["exact"])
        self.assertEqual(c["overlap_with"], ["10.196.238.128/28"])
        self.assertEqual(c["used_fraction"], 0.25)
        self.assertEqual(c["used_spans"], [[0.0, 0.25, 1.0]])
        self.assertFalse(c["dirty"])
        # Every ancestor block up to /19 is partial too - none is "taken".
        for plen in range(19, 27):
            states = {x["state"] for x in _cells(rows, plen).values()}
            self.assertNotIn("full", states, plen)
        row26 = next(r for r in rows if r["prefixlen"] == 26)
        self.assertEqual((row26["free_count"], row26["partial_count"]), (255, 1))

    def test_span_sits_where_the_child_is(self):
        rows = self._map("10.196.192.0/18", ["10.196.238.128/28"])
        c = _cells(rows, 19)["10.196.224.0/19"]
        # (238.128 - 224.0) / 8192 addresses = 0.453125; a /28 is 16 of them.
        self.assertEqual(c["used_spans"], [[0.453125, 0.455078125, 1.0]])

    def test_block_equal_to_a_child_is_full_and_exact(self):
        rows = self._map("10.0.0.0/22", ["10.0.1.0/24"])
        c = _cells(rows, 24)["10.0.1.0/24"]
        self.assertEqual((c["state"], c["exact"]), ("full", True))
        self.assertEqual(c["used_fraction"], 1.0)

    def test_block_inside_a_child_is_full_not_exact(self):
        rows = self._map("10.0.0.0/22", ["10.0.1.0/24"])
        c = _cells(rows, 26)["10.0.1.64/26"]
        self.assertEqual((c["state"], c["exact"]), ("full", False))
        self.assertEqual(c["overlap_with"], ["10.0.1.0/24"])

    def test_covering_prefixes_most_specific_first(self):
        rows = self._map("10.0.0.0/22", ["10.0.1.0/24", "10.0.1.64/26"])
        c = _cells(rows, 26)["10.0.1.64/26"]
        self.assertTrue(c["exact"])
        self.assertEqual(c["overlap_with"], ["10.0.1.64/26", "10.0.1.0/24"])

    def test_grandchildren_do_not_count_twice(self):
        # A /23 holding a /24 which holds a /26: the /23 is half used, by
        # the /24 alone.
        rows = self._map("10.0.0.0/22", ["10.0.1.0/24", "10.0.1.64/26"])
        c = _cells(rows, 23)["10.0.0.0/23"]
        self.assertEqual(c["state"], "partial")
        self.assertEqual(c["overlap_with"], ["10.0.1.0/24"])
        self.assertEqual(c["overlap_count"], 1)
        self.assertEqual(c["used_fraction"], 0.5)

    def test_adjacent_children_merge_into_one_span(self):
        rows = self._map("10.0.0.0/24", ["10.0.0.0/27", "10.0.0.32/27"])
        c = _cells(rows, 25)["10.0.0.0/25"]
        self.assertEqual(c["used_spans"], [[0.0, 0.5, 1.0]])
        self.assertEqual(c["overlap_count"], 2)

    def test_free_cell_with_ips_is_dirty_partial_is_not(self):
        parent = self._mk("10.7.0.0/24")
        self._mk("10.7.0.0/28")
        for a in ("10.7.0.5", "10.7.0.200"):
            IPAddress.objects.create(tenant=self.tenant, prefix=parent, ip_address=a)
        rows = self._map("10.7.0.0/24", ["10.7.0.0/28"])
        cells = _cells(rows, 25)
        self.assertEqual(cells["10.7.0.0/25"]["state"], "partial")
        self.assertFalse(cells["10.7.0.0/25"]["dirty"])
        self.assertEqual(cells["10.7.0.128/25"]["state"], "free")
        self.assertTrue(cells["10.7.0.128/25"]["dirty"])

    def test_child_equal_to_the_map_root_is_context_not_a_child(self):
        # Zooming into an existing prefix maps its own space: the prefix
        # itself must not paint every cell as used.
        rows = self._map("10.0.1.0/24", ["10.0.1.0/24", "10.0.1.64/26"])
        cells = _cells(rows, 26)
        self.assertEqual(cells["10.0.1.0/26"]["state"], "free")
        self.assertEqual(cells["10.0.1.64/26"]["state"], "full")

    def test_ipv6_partial(self):
        rows = self._map("2001:db8::/48", ["2001:db8:0:140::/64"])
        c = _cells(rows, 56)["2001:db8:0:100::/56"]
        self.assertEqual(c["state"], "partial")
        self.assertEqual(c["used_fraction"], 1 / 256)
        self.assertEqual(c["used_spans"], [[0.25, 0.25 + 1 / 256, 1.0]])
        self.assertEqual(_cells(rows, 52)["2001:db8::/52"]["state"], "partial")

    def test_ipv6_tiny_child_keeps_a_nonzero_span(self):
        rows = self._map("2001:db8::/48", ["2001:db8::1/128"])
        c = _cells(rows, 56)["2001:db8::/56"]
        self.assertEqual(c["state"], "partial")
        # ::1 is 1 / 2**72 of the /56 - far below a pixel, but not zero.
        start, end, _share = c["used_spans"][0]
        self.assertGreater(start, 0.0)
        self.assertGreater(end, start)


class SpanCapTests(SpaceMapCase):
    def assertSpansHonest(self, c, size):
        """No span paints a gap as used: the drawn share adds up to the used
        fraction, and solid spans exceed it by at most the sub-pixel slack."""
        spans = c["used_spans"]
        self.assertLessEqual(len(spans), SPACE_MAP_MAX_SPANS)
        weighted = sum((e - s) * share for s, e, share in spans)
        self.assertAlmostEqual(weighted, c["used_fraction"], places=9)
        solid = sum(e - s for s, e, share in spans if share >= 0.99)
        self.assertLessEqual(solid, c["used_fraction"] + len(spans) / 256)

    def test_bins_spans_past_the_cap(self):
        # 40 scattered /32s in a /24: one solid sliver per sixteenth that
        # holds any, as wide as what it holds, inside that sixteenth.
        kids = [f"10.9.0.{i * 6}/32" for i in range(40)]
        rows = self._map("10.9.0.0/23", kids)
        c = _cells(rows, 24)["10.9.0.0/24"]
        self.assertEqual(c["overlap_count"], 40)
        self.assertEqual(c["used_fraction"], 40 / 256)
        self.assertEqual(len(c["used_spans"]), 15)
        for start, end, share in c["used_spans"]:
            self.assertEqual(share, 1.0)
            self.assertEqual(int(start * 16), int(end * 16 - 1e-9))
        # The first sixteenth holds .0, .6 and .12: three addresses around .6.
        self.assertEqual(c["used_spans"][0], [5 / 256, 8 / 256, 1.0])
        self.assertSpansHonest(c, 256)

    def test_many_small_children_never_paint_free_space_as_used(self):
        # 45 /24s and /30s spread over a /9: well under 1% used. Closing the
        # gaps between them used to paint about half of each /9 cell rose.
        kids = []
        for i in range(23):
            kids.append(f"11.{i * 5}.0.0/24")
        for i in range(22):
            kids.append(f"11.{i * 5 + 2}.9.0/30")
        rows = self._map("11.0.0.0/8", kids)
        for plen in (9, 10):
            for c in _cells(rows, plen).values():
                if c["state"] == "partial":
                    self.assertLess(c["used_fraction"], 0.01)
                    self.assertSpansHonest(c, 2 ** (32 - plen))
        c9 = _cells(rows, 9)["11.0.0.0/9"]
        self.assertEqual(c9["overlap_count"], 45)
        drawn = sum(e - s for s, e, _ in c9["used_spans"])
        self.assertAlmostEqual(drawn, c9["used_fraction"], places=9)

    def test_helper_merges_touching_blocks(self):
        self.assertEqual(
            _space_map_spans([(0, 3), (4, 7), (12, 15)], 0, 16),
            [[0.0, 0.5, 1.0], [0.75, 1.0, 1.0]],
        )

    def test_helper_merges_only_pixel_wide_gaps(self):
        # In a 16384-address cell a 16-address gap is 1/1024 of it: one span,
        # with the gap counted out of its share. A wider gap stays a gap.
        spans = _space_map_spans([(0, 15), (32, 47), (1024, 1039)], 0, 16384)
        self.assertEqual(len(spans), 2)
        self.assertEqual(spans[0][:2], [0.0, 48 / 16384])
        self.assertAlmostEqual(spans[0][2], 32 / 48)
        self.assertEqual(spans[1], [1024 / 16384, 1040 / 16384, 1.0])


class RangeTests(SpaceMapCase):
    def _range(self, start, end, vrf=None):
        return IPRange.objects.create(
            tenant=self.tenant, vrf=vrf, start_address=start, end_address=end
        )

    def test_range_only_block_stays_free_but_is_flagged(self):
        self._range("10.196.196.10", "10.196.196.50")
        rows = self._map("10.196.192.0/18", [])
        row = next(r for r in rows if r["prefixlen"] == 26)
        c = _cells(rows, 26)["10.196.196.0/26"]
        self.assertEqual(c["state"], "free")
        self.assertEqual(c["range_count"], 1)
        self.assertEqual(c["ranges"], ["10.196.196.10–50"])
        self.assertEqual(c["range_spans"], [[10 / 64, 51 / 64, 1.0]])
        self.assertEqual(row["ranged_count"], 1)
        self.assertEqual(row["free_count"], 256)
        self.assertEqual(_cells(rows, 26)["10.196.196.64/26"]["range_count"], 0)

    def test_range_straddling_two_cells_marks_both(self):
        self._range("10.0.0.120", "10.0.0.135")
        rows = self._map("10.0.0.0/24", [])
        cells = _cells(rows, 25)
        left, right = cells["10.0.0.0/25"], cells["10.0.0.128/25"]
        self.assertEqual((left["range_count"], right["range_count"]), (1, 1))
        self.assertEqual(left["range_spans"], [[120 / 128, 1.0, 1.0]])
        self.assertEqual(right["range_spans"], [[0.0, 8 / 128, 1.0]])
        self.assertEqual(left["ranges"], ["10.0.0.120–135"])
        self.assertEqual(next(r for r in rows if r["prefixlen"] == 25)["ranged_count"], 2)

    def test_range_inside_a_child_prefix_belongs_to_it(self):
        self._range("10.0.0.20", "10.0.0.30")
        rows = self._map("10.0.0.0/24", ["10.0.0.0/27"])
        self.assertEqual(_cells(rows, 25)["10.0.0.0/25"]["range_count"], 0)
        self.assertEqual(_cells(rows, 27)["10.0.0.0/27"]["range_count"], 0)

    def test_range_in_a_partial_blocks_free_part(self):
        self._range("10.0.0.40", "10.0.0.47")
        rows = self._map("10.0.0.0/24", ["10.0.0.0/28"])
        c = _cells(rows, 26)["10.0.0.0/26"]
        self.assertEqual((c["state"], c["range_count"]), ("partial", 1))

    def test_other_vrf_and_family_ranges_are_ignored(self):
        vrf = VRF.objects.create(tenant=self.tenant, name="red")
        self._range("10.0.0.10", "10.0.0.20", vrf=vrf)
        self._range("2001:db8::10", "2001:db8::20")
        rows = self._map("10.0.0.0/24", [])
        self.assertEqual(next(r for r in rows if r["prefixlen"] == 25)["ranged_count"], 0)

    def test_ipv6_range_label(self):
        self._range("2001:db8::10", "2001:db8::20")
        rows = self._map("2001:db8::/120", [])
        c = _cells(rows, 124)["2001:db8::10/124"]
        self.assertEqual(c["ranges"], ["2001:db8::10–2001:db8::20"])


class ZoomEndpointTests(SpaceMapCase):
    def setUp(self):
        super().setUp()
        self.p18 = self._mk("10.196.192.0/18")
        self.p28 = self._mk("10.196.238.128/28")
        self.p24 = self._mk("10.196.200.0/24")
        self.p27 = self._mk("10.196.200.64/27")

    def test_overview_stops_at_the_row_cap_and_marks_partial(self):
        data = self._get(self.p18)
        self.assertEqual([r["prefixlen"] for r in data["rows"]], list(range(19, 27)))
        c = _cells(data["rows"], 26)["10.196.238.128/26"]
        self.assertEqual(c["state"], "partial")
        self.assertEqual(c["prefix_id"], str(self.p28.id))
        exact = _cells(data["rows"], 24)["10.196.200.0/24"]
        self.assertEqual((exact["state"], exact["exact"]), ("full", True))
        self.assertEqual(exact["prefix_id"], str(self.p24.id))

    def test_zoom_into_a_partial_block_shows_the_child_and_free_siblings(self):
        data = self._get(self.p18, within="10.196.238.128/26")
        self.assertEqual(data["root"], "10.196.238.128/26")
        # /26 + 8 bits is past the IPv4 floor; rows run to /31.
        self.assertEqual([r["prefixlen"] for r in data["rows"]], [27, 28, 29, 30, 31])
        row28 = _cells(data["rows"], 28)
        self.assertEqual(row28["10.196.238.128/28"]["state"], "full")
        self.assertTrue(row28["10.196.238.128/28"]["exact"])
        self.assertEqual(row28["10.196.238.128/28"]["prefix_id"], str(self.p28.id))
        for free in ("10.196.238.144/28", "10.196.238.160/28", "10.196.238.176/28"):
            self.assertEqual(row28[free]["state"], "free")
        row27 = _cells(data["rows"], 27)
        self.assertEqual(row27["10.196.238.128/27"]["state"], "partial")
        self.assertEqual(row27["10.196.238.160/27"]["state"], "free")

    def test_zoom_respects_the_depth_preference(self):
        data = self._get(self.p18, within="10.196.238.128/26", v4_max=29)
        self.assertEqual([r["prefixlen"] for r in data["rows"]], [27, 28, 29])

    def test_zoom_into_an_existing_child_maps_its_own_space(self):
        data = self._get(self.p18, within="10.196.200.0/24")
        row27 = _cells(data["rows"], 27)
        self.assertEqual(row27["10.196.200.0/27"]["state"], "free")
        self.assertEqual(row27["10.196.200.64/27"]["state"], "full")
        self.assertEqual(row27["10.196.200.64/27"]["prefix_id"], str(self.p27.id))
        self.assertEqual(_cells(data["rows"], 25)["10.196.200.0/25"]["state"], "partial")

    def test_zoom_below_a_child_is_drawn_inside_it(self):
        # A block inside the /24 (not a prefix itself): the /24 is context.
        data = self._get(self.p18, within="10.196.200.0/26")
        row27 = _cells(data["rows"], 27)
        self.assertEqual(row27["10.196.200.0/27"]["state"], "free")
        self.assertEqual(row27["10.196.200.32/27"]["state"], "free")

    def test_ipv6_zoom_into_partial_block(self):
        p48 = self._mk("2001:db8::/48")
        p64 = self._mk("2001:db8:0:140::/64")
        top = self._get(p48)
        self.assertEqual(_cells(top["rows"], 56)["2001:db8:0:100::/56"]["state"], "partial")
        data = self._get(p48, within="2001:db8:0:100::/56")
        row64 = _cells(data["rows"], 64)
        self.assertEqual(row64["2001:db8:0:140::/64"]["state"], "full")
        self.assertEqual(row64["2001:db8:0:140::/64"]["prefix_id"], str(p64.id))
        self.assertEqual(row64["2001:db8:0:141::/64"]["state"], "free")


class ZoomContextTests(SpaceMapCase):
    """The endpoint names the prefix a zoomed view sits in, rejects a zoom
    into the other family, and serves the details and the map apart."""

    def setUp(self):
        super().setUp()
        self.p18 = self._mk("10.196.192.0/18")
        self.p28 = self._mk("10.196.238.128/28")
        self.p24 = self._mk("10.196.200.0/24")

    def test_context_is_the_most_specific_prefix_holding_the_view(self):
        self.assertIsNone(self._get(self.p18)["context"])
        self.assertIsNone(self._get(self.p18, within="10.196.238.128/26")["context"])
        self.assertEqual(
            self._get(self.p18, within="10.196.200.0/26")["context"],
            {"id": str(self.p24.id), "cidr": "10.196.200.0/24", "role": None},
        )
        self.assertEqual(
            self._get(self.p18, within="10.196.238.128/28")["context"],
            {"id": str(self.p28.id), "cidr": "10.196.238.128/28", "role": None},
        )

    def test_within_of_the_other_family_is_a_400(self):
        p6 = self._mk("2001:db8:5e::/48")
        for prefix, within in ((p6, "10.0.0.0/24"), (self.p18, "2001:db8::/64")):
            res = self.client.get(
                f"/api/prefixes/{prefix.id}/space-map/", {"within": within}
            )
            self.assertEqual(res.status_code, 400, within)

    def test_zoom_past_a_shallow_depth_preference_draws_the_full_window(self):
        top = self._get(self.p18, v4_max=24)
        self.assertEqual([r["prefixlen"] for r in top["rows"]], list(range(19, 25)))
        data = self._get(self.p18, within="10.196.238.0/24", v4_max=24)
        self.assertEqual([r["prefixlen"] for r in data["rows"]], list(range(25, 32)))
        # Above the cap it still trims.
        mid = self._get(self.p18, within="10.196.224.0/20", v4_max=24)
        self.assertEqual([r["prefixlen"] for r in mid["rows"]], [21, 22, 23, 24])

    def test_ipv6_zoom_past_the_preference_keeps_nibble_steps(self):
        p48 = self._mk("2001:db8::/48")
        top = self._get(p48, v6_max=64)
        self.assertEqual([r["prefixlen"] for r in top["rows"]], [52, 56])
        data = self._get(p48, within="2001:db8:0:1::/64", v6_max=64)
        self.assertEqual([r["prefixlen"] for r in data["rows"]], [68, 72])

    def test_details_and_rows_are_served_apart(self):
        details = self._get(self.p18, rows="0")
        self.assertEqual(details["rows"], [])
        self.assertTrue(details["subnet_details"])
        rows = self._get(self.p18, details="0")
        self.assertIsNone(rows["subnet_details"])
        self.assertEqual(rows["next_available"], [])
        self.assertEqual(len(rows["rows"]), 8)

    def test_ips_outside_the_view_are_not_counted(self):
        IPAddress.objects.create(
            tenant=self.tenant, prefix=self.p18, ip_address="10.196.238.150"
        )
        IPAddress.objects.create(
            tenant=self.tenant, prefix=self.p18, ip_address="10.196.238.200"
        )
        data = self._get(self.p18, within="10.196.238.128/26")
        row = next(r for r in data["rows"] if r["prefixlen"] == 27)
        self.assertEqual(sum(c["ip_count"] for c in row["cells"]), 1)


def _at(root, addr, prefixlen):
    """The index of the ``prefixlen`` cell holding ``addr`` in ``root``."""
    r = net(root)
    shift = r.max_prefixlen - prefixlen
    return (int(ipaddress.ip_address(addr)) - int(r.network_address)) >> shift


def _run(row, index):
    return next(r for r in row["runs"] if r[0] <= index <= r[1])


class DeeperRowTests(SpaceMapCase):
    """Rows past the +8 window come one at a time ("Show the next row"), as
    runs of cells: a /16 can go down to its 32,768 /31s."""

    def _covers(self, row):
        runs = row["runs"]
        self.assertEqual(runs[0][0], 0)
        self.assertEqual(runs[-1][1], row["count"] - 1)
        for a, b in zip(runs, runs[1:], strict=False):
            self.assertEqual(b[0], a[1] + 1)
            self.assertNotEqual(a[2:], b[2:])

    def test_deeper_rows_run_down_to_a_point_to_point_child(self):
        rows = self._map("10.0.0.0/16", ["10.0.1.6/31", "10.0.4.0/24"], deeper=7)
        deep = rows[8:]
        self.assertEqual([r["prefixlen"] for r in deep], [25, 26, 27, 28, 29, 30, 31])
        for row in deep:
            self.assertEqual(row["cells"], [])
            self._covers(row)
        r31 = deep[-1]
        self.assertEqual(r31["count"], 32768)
        self.assertEqual(
            _run(r31, _at("10.0.0.0/16", "10.0.1.6", 31))[2:],
            ["full", False, False, "10.0.1.6/31"],
        )
        self.assertEqual(r31["free_count"], 32768 - 1 - 128)
        # At /25 the /31 only makes its cell partly used; the /24 fills two.
        r25 = deep[0]
        self.assertEqual(_run(r25, _at("10.0.0.0/16", "10.0.1.6", 25))[2], "partial")
        self.assertEqual(
            _run(r25, _at("10.0.0.0/16", "10.0.4.0", 25))[2:], ["full", False, False, "10.0.4.0/24"]
        )
        self.assertEqual((r25["partial_count"], r25["free_count"]), (1, 512 - 1 - 2))

    def test_stray_ips_and_ranges_flag_their_cells(self):
        p16 = self._mk("10.0.0.0/16")
        self._mk("10.0.4.0/24")
        IPAddress.objects.create(tenant=self.tenant, prefix=p16, ip_address="10.0.200.5")
        IPAddress.objects.create(tenant=self.tenant, prefix=p16, ip_address="10.0.4.9")
        IPRange.objects.create(
            tenant=self.tenant, start_address="10.0.100.10", end_address="10.0.100.20"
        )
        data = self._get(p16, deeper=1)
        r25 = data["rows"][-1]
        self.assertEqual(r25["prefixlen"], 25)
        self.assertEqual(_run(r25, _at("10.0.0.0/16", "10.0.200.5", 25))[2:4], ["free", True])
        # An IP inside the child is the child's, not a stray.
        self.assertEqual(_run(r25, _at("10.0.0.0/16", "10.0.4.9", 25))[3], False)
        self.assertEqual(_run(r25, _at("10.0.0.0/16", "10.0.100.10", 25))[2:5], ["free", False, True])
        self.assertEqual((r25["dirty_count"], r25["ranged_count"]), (1, 1))
        self.assertEqual(data["more"], {"prefixlen": 26, "count": 1024})

    def test_more_names_the_next_row_until_the_map_ends(self):
        p16 = self._mk("10.0.0.0/16")
        self.assertEqual(self._get(p16)["more"], {"prefixlen": 25, "count": 512})
        self.assertIsNone(self._get(p16, deeper=7)["more"])
        self.assertIsNone(self._get(p16, v4_max=24)["more"])
        # The depth preference also ends the deeper rows.
        data = self._get(p16, v4_max=27, deeper=9)
        self.assertEqual(data["rows"][-1]["prefixlen"], 27)
        self.assertIsNone(data["more"])
        # IPv6 steps a nibble and stops at the 65,536-cell row.
        p48 = Prefix.objects.create(
            tenant=self.tenant, cidr="2001:db8::/48", status=status_for(self.tenant)
        )
        data = self._get(p48)
        self.assertEqual(data["more"], {"prefixlen": 60, "count": 4096})
        data = self._get(p48, deeper=5)
        self.assertEqual([r["prefixlen"] for r in data["rows"]][-2:], [60, 64])
        self.assertIsNone(data["more"])


class LabelTests(SpaceMapCase):
    """Cells carry the role of the most specific labelled prefix covering
    them; what a hidden prefix takes stays plain."""

    def setUp(self):
        super().setUp()
        self.site = Site.objects.create(tenant=self.tenant, name="A")
        self.far = Site.objects.create(tenant=self.tenant, name="B")
        self.it = PrefixRole.objects.create(tenant=self.tenant, name="IT", slug="it",
                                            color="#2563eb")
        self.mgmt = PrefixRole.objects.create(tenant=self.tenant, name="Management",
                                              slug="m", color="#7c3aed")
        self.hall = PrefixRole.objects.create(tenant=self.tenant, name="Hall", slug="hall",
                                              color="#0d9488", owning_site=self.far)
        self.root = self._mk("10.20.0.0/18")
        self.net_it = self._label("10.20.0.0/19", self.it, description="Offices")
        self.net_m = self._label("10.20.1.0/24", self.mgmt)
        self.plain = self._mk("10.20.32.0/20")

    def _label(self, cidr, role, site=None, **kw):
        return Prefix.objects.create(tenant=self.tenant, cidr=cidr, role=role,
                                     site=site or self.site, status=status_for(self.tenant), **kw)

    def _reader(self):
        Prefix.objects.filter(site=None).update(site=self.site)
        u = User.objects.create_user("r", password="x")
        UserProfile.objects.create(user=u).tenants.add(self.tenant)
        g = ObjectPermission.objects.create(name="r", object_types=["prefix"], actions=["view"])
        g.users.add(u)
        g.tenants.set([self.tenant])
        g.sites.set([self.site])
        self.client.force_login(u)
        self.client.post(f"/api/tenants/{self.tenant.id}/switch/")

    def test_cells_carry_the_most_specific_label(self):
        data = self._get(self.root)
        it, m = str(self.net_it.pk), str(self.net_m.pk)
        c19 = _cells(data["rows"], 19)
        self.assertEqual((c19["10.20.0.0/19"]["label"], c19["10.20.0.0/19"]["taken"]),
                         (it, True))
        self.assertEqual(c19["10.20.0.0/19"]["role_spans"], [[1 / 32, 2 / 32, str(self.mgmt.pk)]])
        self.assertIsNone(c19["10.20.32.0/19"]["label"])
        c24 = _cells(data["rows"], 24)
        self.assertEqual((c24["10.20.1.0/24"]["label"], c24["10.20.1.0/24"]["taken"]), (m, True))
        # Room inside IT: its label, not taken.
        self.assertEqual((c24["10.20.2.0/24"]["label"], c24["10.20.2.0/24"]["taken"]),
                         (it, False))
        c20 = _cells(data["rows"], 20)
        self.assertEqual(c20["10.20.0.0/20"]["inner_spans"], [[1 / 16, 2 / 16, 1.0]])
        # Unlabelled and free cells are as before.
        self.assertEqual((c20["10.20.32.0/20"]["state"], c20["10.20.32.0/20"]["label"]),
                         ("full", None))
        self.assertEqual((c20["10.20.48.0/20"]["state"], c20["10.20.48.0/20"]["label"]),
                         ("free", None))
        self.assertEqual(data["labels"][it], {
            "cidr": "10.20.0.0/19", "description": "Offices", "prefixes": 1, "empty": False,
            "role": str(self.it.pk)})
        self.assertEqual(data["roles"][str(self.it.pk)],
                         {"id": str(self.it.pk), "name": "IT", "color": "#2563eb"})
        self.assertEqual((data["labels"][m]["prefixes"], data["labels"][m]["empty"]), (0, True))
        self.assertEqual(data["labels_more"], 0)

    def test_the_empty_part_of_a_prefix_has_room(self):
        rows = self._get(self.root)["rows"]
        c24 = _cells(rows, 24)
        self.assertTrue(c24["10.20.2.0/24"]["room"])  # in IT, empty
        # In a leaf: a subnet in use, not free space.
        self.assertFalse(c24["10.20.33.0/24"]["room"])
        self.assertEqual(c24["10.20.33.0/24"]["closed"], "used")
        self.assertFalse(c24["10.20.1.0/24"]["room"])  # is a prefix
        self.assertFalse(c24["10.20.48.0/24"]["room"])  # free: in no prefix
        self.assertFalse(_cells(rows, 23)["10.20.0.0/23"]["room"])  # holds one
        # All 64 but Management and the 16 of the plain /20, which is in use.
        self.assertEqual(next(r for r in rows if r["prefixlen"] == 24)["available_count"], 47)

    def test_a_leaf_is_in_use_until_split_or_a_container(self):
        def cell():
            return _cells(self._get(self.root)["rows"], 24)["10.20.33.0/24"]

        self.assertEqual((cell()["closed"], cell()["room"]), ("used", False))
        # The leaf itself is a prefix like any other.
        row20 = _cells(self._get(self.root)["rows"], 20)
        self.assertIsNone(row20["10.20.32.0/20"]["closed"])
        # On its own map, or zoomed into it, it can be split.
        own = _cells(self._get(self.plain)["rows"], 24)["10.20.33.0/24"]
        self.assertEqual((own["state"], own["closed"]), ("free", None))
        zoom = _cells(self._get(self.root, within="10.20.32.0/20")["rows"], 24)
        self.assertIsNone(zoom["10.20.33.0/24"]["closed"])
        # A container has room; so has a prefix that is split already.
        Prefix.objects.filter(pk=self.plain.pk).update(
            status=status_for(self.tenant, "container"))
        self.assertEqual((cell()["closed"], cell()["room"]), (None, True))
        Prefix.objects.filter(pk=self.plain.pk).update(status=status_for(self.tenant))
        self._label("10.20.40.0/24", None)
        self.assertEqual((cell()["closed"], cell()["room"]), (None, True))

    def test_no_room_in_reserved_or_hidden_space(self):
        Prefix.objects.filter(pk=self.plain.pk).update(
            status=status_for(self.tenant, "reserved"))
        self._label("10.20.2.0/23", self.hall, site=self.far)
        self._reader()
        c24 = _cells(self._get(self.root)["rows"], 24)
        self.assertFalse(c24["10.20.33.0/24"]["room"])
        self.assertFalse(c24["10.20.2.0/24"]["room"])
        self.assertFalse(_cells(self._get(self.root)["rows"], 22)["10.20.0.0/22"]["room"])

    def test_closed_space_says_why(self):
        Prefix.objects.filter(pk=self.plain.pk).update(
            status=status_for(self.tenant, "reserved"), description="Later")
        self._label("10.20.2.0/23", self.hall, site=self.far)
        self._reader()
        rows = self._get(self.root)["rows"]
        c20, c24 = _cells(rows, 20), _cells(rows, 24)
        self.assertEqual((c20["10.20.32.0/20"]["closed"], c20["10.20.32.0/20"]["name"]),
                         ("reserved", "Later"))
        self.assertEqual(c24["10.20.33.0/24"]["closed"], "reserved")
        self.assertEqual(c24["10.20.2.0/24"]["closed"], "hidden")
        self.assertNotIn("name", c24["10.20.2.0/24"])
        self.assertIsNone(c24["10.20.4.0/24"]["closed"])

    def test_a_view_in_reserved_space_has_nothing_available(self):
        Prefix.objects.filter(pk=self.plain.pk).update(
            status=status_for(self.tenant, "reserved"))
        self._label("10.20.33.0/24", self.it)
        data = self._get(self.root, within="10.20.32.0/20", deeper=1)
        self.assertTrue(data["reserved"])
        self.assertEqual({r["available_count"] for r in data["rows"]}, {0})
        c24 = _cells(data["rows"], 24)
        self.assertEqual(c24["10.20.34.0/24"]["closed"], "reserved")
        # A prefix made there is still a prefix, here and from above.
        self.assertIsNone(c24["10.20.33.0/24"]["closed"])
        above = _cells(self._get(self.root)["rows"], 24)
        self.assertTrue(above["10.20.33.0/24"]["exact"])
        self.assertIsNone(above["10.20.33.0/24"]["closed"])

    def test_prefixes_without_a_role_are_named_while_few(self):
        hidden = self._label("10.20.48.0/24", None, site=self.far, description="Secret")
        self._reader()
        data = self._get(self.root)
        self.assertEqual([p["cidr"] for p in data["plain"]], ["10.20.32.0/20"])
        self.assertNotIn(str(hidden.pk), str(data))
        for i in range(24):
            self._label(f"10.20.{50 + i // 8}.{i % 8 * 32}/27", None)
        # Too many to name: the ones in no other prefix.
        self._label("10.20.33.0/24", None)
        plain = [p["cidr"] for p in self._get(self.root)["plain"]]
        self.assertEqual(len(plain), 25)
        self.assertIn("10.20.32.0/20", plain)
        self.assertNotIn("10.20.33.0/24", plain)

    def test_a_deep_row_tells_a_prefix_from_what_it_blocks(self):
        self._label("10.20.4.0/27", None)
        self._label("10.20.5.0/28", None)
        filled = self._get(self.root, deeper=1)["rows"][-1]["filled"]
        self.assertEqual([f[4] for f in filled if f[3] is None], [True, False])

    def test_deep_rows_count_like_the_cells(self):
        """A strip's available count and fills match what cells would say."""
        self._label("10.20.4.0/28", self.mgmt)
        self._label("10.20.33.0/24", self.it)
        self._label("10.20.48.0/22", self.hall, site=self.far)
        self._label("10.20.56.0/22", self.mgmt).__class__.objects.filter(
            cidr="10.20.56.0/22").update(status=status_for(self.tenant, "reserved"))
        self._reader()
        row = self._get(self.root, deeper=1)["rows"][-1]
        self.assertEqual(row["prefixlen"], 27)
        cells = []
        for block in ("10.20.0.0/19", "10.20.32.0/19"):
            cells += next(r for r in self._get(self.root, within=block)["rows"]
                          if r["prefixlen"] == 27)["cells"]
        self.assertEqual(row["available_count"],
                         sum(1 for c in cells if c["state"] == "free" or c["room"]))
        taken = {i for a, b, *_ in row["filled"] for i in range(a, b + 1)}
        self.assertEqual(taken, {i for i, c in enumerate(cells)
                                 if not (c["state"] == "free" or c["room"])})

    def test_an_address_makes_a_label_not_empty(self):
        IPAddress.objects.create(tenant=self.tenant, prefix=self.net_m, ip_address="10.20.1.9")
        self.assertFalse(self._get(self.root)["labels"][str(self.net_m.pk)]["empty"])

    def test_hidden_prefixes_are_unlabelled_and_uncounted(self):
        hidden = self._label("10.20.2.0/24", self.hall, site=self.far, description="Secret")
        # A role local to the far site on a prefix the reader may view shows.
        self._reader()
        data = self._get(self.root)
        text = str(data)
        for word in ("Secret", "Hall", str(hidden.pk)):
            self.assertNotIn(word, text)
        c = _cells(data["rows"], 24)["10.20.2.0/24"]
        self.assertEqual((c["state"], c["label"], c["taken"]), ("full", None, False))
        self.assertEqual(_cells(data["rows"], 25)["10.20.2.0/25"]["label"], None)
        self.assertEqual(data["labels"][str(self.net_it.pk)]["prefixes"], 1)
        # A label holding only a hidden prefix is not said to be empty.
        self.net_m.delete()
        got = self._get(self.root)["labels"][str(self.net_it.pk)]
        self.assertEqual((got["prefixes"], got["empty"]), (0, False))

    def test_the_zoomed_view_names_its_holders_role(self):
        data = self._get(self.root, within="10.20.0.0/20")
        self.assertEqual(data["context"]["role"]["name"], "IT")
        self.assertEqual(list(data["labels"]), [str(self.net_m.pk)])

    def test_deep_rows_carry_label_runs(self):
        self._label("10.20.3.0/24", self.hall, site=self.far)
        self._reader()
        row = self._get(self.root, deeper=1)["rows"][-1]
        self.assertEqual(row["prefixlen"], 27)
        it, m = str(self.it.pk), str(self.mgmt.pk)
        self.assertEqual(row["role_runs"], [
            [0, 7, it, False], [8, 15, m, False], [16, 23, it, False], [32, 255, it, False]])
        self.assertNotIn("role_runs", self._get(self.plain, deeper=1)["rows"][-1])

    def test_ipv6_and_another_vrf(self):
        v = VRF.objects.create(tenant=self.tenant, name="V")
        self._label("10.20.32.0/19", self.mgmt, vrf=v)
        self.assertEqual(len(self._get(self.root)["labels"]), 2)
        p = self._mk("2001:db8::/48")
        six = self._label("2001:db8::/52", self.it)
        data = self._get(p)
        cells = _cells(data["rows"], 56)
        self.assertEqual(cells["2001:db8::/56"]["label"], str(six.pk))
        self.assertIsNone(cells["2001:db8:0:1000::/56"]["label"])

    def test_labels_have_a_hard_cap_and_cells_keep_their_role(self):
        for i in range(8):
            self._label(f"10.20.40.{i * 4}/30", self.it)
        with mock.patch.object(views, "SPACE_MAP_MAX_LABELS", 2):
            data = self._get(self.plain, within="10.20.40.0/27", deeper=4)
        self.assertEqual((len(data["labels"]), data["labels_more"]), (2, 6))
        cells = _cells(data["rows"], 30)
        self.assertEqual({c["role"] for c in cells.values()}, {str(self.it.pk)})
        self.assertEqual(sum(c["label"] in data["labels"] for c in cells.values()), 2)

    def test_runs_of_one_role_are_one(self):
        for i in range(16):
            self._label(f"10.20.40.{i * 16}/28", self.it)
        rows = self._get(self.root, deeper=2)["rows"]
        self.assertEqual(rows[-1]["prefixlen"], 28)
        runs = [r for r in rows[-1]["role_runs"] if r[0] >= 512]
        self.assertEqual(runs, [[640, 655, str(self.it.pk), True]])

    def test_a_cell_names_every_role_before_a_second_of_one(self):
        for i in range(20):
            self._label(f"10.20.40.{i * 4}/30", self.it)
        self._label("10.20.41.0/32", self.mgmt)
        cell = _cells(self._get(self.root)["rows"], 20)["10.20.32.0/20"]
        self.assertEqual({s[2] for s in cell["role_spans"]},
                         {str(self.it.pk), str(self.mgmt.pk)})
        self.assertEqual(len(cell["role_spans"]), SPACE_MAP_MAX_SPANS)

    def test_reserved_is_that_of_the_prefix_holding_the_view(self):
        held = status_for(self.tenant, "reserved")
        Prefix.objects.filter(pk=self.plain.pk).update(status=held)
        self.assertFalse(self._get(self.root)["reserved"])
        self.assertTrue(self._get(self.root, within="10.20.40.0/24")["reserved"])
        self.assertTrue(self._get(self.plain)["reserved"])
        # An active prefix in it is in use, whatever holds it.
        self._mk("10.20.41.0/24")
        self.assertFalse(self._get(self.plain, within="10.20.41.0/25")["reserved"])

    def test_same_queries_however_many_labels(self):
        def measure():
            with CaptureQueriesContext(connection) as ctx:
                self._get(self.root)
            return len(ctx)

        measure()
        few = measure()
        for i in range(20):
            self._label(f"10.20.48.{i * 4}/30", self.it)
        self.assertEqual(measure(), few)
