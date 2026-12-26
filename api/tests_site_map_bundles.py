"""Many cables between the same two sites, or inside one, are one line with a
number, and are not loaded until somebody opens it (api.site_map_cables)."""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext

from auth_api.models import ObjectPermission, UserProfile

from .models import Cable, CableRoute, CableTermination, Device, Interface, Site
from .site_map_cables import EACH_UP_TO
from .tests_cable_routes import WAYPOINTS, _Base

URL = "/api/site-map/cables/"
MANY = EACH_UP_TO + 2


class BundleTests(_Base):
    def setUp(self):
        super().setUp()
        self.a, self.b = (Site.objects.create(
            tenant=self.tenant, name=name, latitude=lat, longitude=12) for name, lat in (
            ("A", 55), ("B", 56)))
        self.dev_a, self.dev_a2 = self.device("a1", self.a), self.device("a2", self.a)
        self.dev_b = self.device("b1", self.b)

    def device(self, name, site, **values):
        return Device.objects.create(tenant=self.tenant, name=name, site=site, **values)

    def wire(self, left, right, many=1):
        out = []
        for _n in range(many):
            n = Interface.objects.count()
            cable = Cable.objects.create(tenant=self.tenant, label=f"c{n}")
            for end, device in (("A", left), ("B", right)):
                CableTermination.objects.create(cable=cable, end=end, interface=(
                    Interface.objects.create(device=device, name=f"p{n}{end}")))
            out.append(cable)
        return out

    def ask(self, **params):
        r = self.client.get(URL, params)
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_a_handful_is_drawn_cable_by_cable(self):
        self.wire(self.dev_a, self.dev_a2, EACH_UP_TO)
        got = self.ask()
        self.assertEqual((len(got["cables"]), got["bundles"]), (EACH_UP_TO, []))

    def test_more_are_counted_whichever_way_they_run(self):
        self.wire(self.dev_a, self.dev_b, MANY - 3)
        self.wire(self.dev_b, self.dev_a2, 3)
        self.wire(self.dev_a, self.dev_a2, MANY)
        got = self.ask()
        self.assertEqual(got["cables"], [])
        self.assertEqual({(frozenset((b["a"]["name"], b["z"]["name"])), b["count"])
                          for b in got["bundles"]},
                         {(frozenset("AB"), MANY), (frozenset("A"), MANY)})
        for bundle in got["bundles"]:
            listed = self.ask(between=f"{bundle['z']['site_id']},{bundle['a']['site_id']}",
                              include="capacity")
            self.assertEqual((len(listed["cables"]), listed["bundles"]), (MANY, []))
            self.assertIn("capacity", listed["cables"][0])
        self.assertEqual(len(self.ask(between=str(self.a.pk))["cables"]), MANY)

    def test_what_is_set_apart_keeps_its_own_line(self):
        cables = self.wire(self.dev_a, self.dev_a2, MANY + 1)
        route = CableRoute.objects.create(tenant=self.tenant, name="duct", waypoints=WAYPOINTS)
        route.cables.add(cables[0])
        mast = self.device("mast", self.a, latitude=55.1, longitude=12.1)
        (own,) = self.wire(mast, self.dev_a)
        got = self.ask()
        self.assertEqual({c["id"] for c in got["cables"]}, {str(cables[0].pk), str(own.pk)})
        self.assertEqual([b["count"] for b in got["bundles"]], [MANY])
        # A counted one can still be asked for, to follow it on the map.
        (one,) = self.ask(cable=str(cables[5].pk))["cables"]
        self.assertEqual(one["label"], cables[5].label)

    def test_only_what_the_reader_may_view_is_counted(self):
        self.wire(self.dev_a, self.dev_b, MANY)
        self.wire(self.dev_a, self.dev_a2, MANY)
        user = get_user_model().objects.create_user("site-a", password="x")
        UserProfile.objects.create(user=user, role="custom").tenants.add(self.tenant)
        perm = ObjectPermission.objects.create(
            name="a", object_types=["site", "device", "cable"], actions=["view"])
        perm.users.add(user)
        perm.tenants.add(self.tenant)
        perm.sites.add(self.a)
        self.client.force_login(user)
        session = self.client.session
        session["current_tenant_id"] = str(self.tenant.id)
        session.save()
        got = self.ask()
        self.assertEqual([(b["a"]["name"], b["z"]["name"], b["count"]) for b in got["bundles"]],
                         [("A", "A", MANY)])
        self.assertEqual(self.ask(between=f"{self.a.pk},{self.b.pk}")["cables"], [])

    def test_the_cables_inside_a_site_are_never_loaded(self):
        self.wire(self.dev_a, self.dev_a2, MANY)
        for url in (URL, URL + "?include=capacity", "/api/site-map/connections/",
                    "/api/site-map/connections/?include=capacity"):
            with CaptureQueriesContext(connection) as asked:
                self.assertEqual(self.client.get(url).status_code, 200)
            self.assertFalse([q["sql"] for q in asked if '"api_cable"."label"' in q["sql"]], url)

    def test_bad_ids(self):
        self.assertEqual(self.client.get(URL, {"between": "x"}).status_code, 400)
