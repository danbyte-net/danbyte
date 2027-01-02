"""The list of cable managers (/api/cable-managers/): which rows are in it,
what it says about each, and who may see what."""
from __future__ import annotations

from django.contrib.auth.models import User
from django.db import connection
from django.test.utils import CaptureQueriesContext

from auth_api.models import ObjectPermission, UserProfile

from .models import AccessoryType, Rack, RackPathway, RackType
from .tests_manager_cables import _Manager


class ListTests(_Manager):
    def rows(self, query="", code=200):
        r = self.client.get(f"/api/cable-managers/?view=table&page_size=100{query}")
        self.assertEqual(r.status_code, code, r.content)
        return r.json().get("results")

    def member(self, *types):
        user = User.objects.create_user(f"m{User.objects.count()}")
        UserProfile.objects.create(user=user, role="custom").tenants.add(self.tenant)
        perm = ObjectPermission.objects.create(
            name=user.username, object_types=list(types), actions=["view"])
        perm.users.add(user)
        perm.tenants.add(self.tenant)
        self.client.force_login(user)

    def test_a_row(self):
        (row,) = self.rows()
        self.assertEqual(row["id"], self.hm["id"])
        self.assertEqual((row["name"], row["rack"]["name"], row["site"]["name"]),
                         ("CM U39 rear", "R1", self.site.name))
        self.assertEqual((row["kind"], row["u_from"], row["u_to"], row["face"]),
                         ("horizontal", 39, 39, "rear"))
        self.assertEqual(row["accessory_type"], {"id": str(self.model.pk), "name": "CM"})
        self.assertEqual(row["key"], f"manual:{self.hm['id']}")
        self.assertEqual(row["cables"], 2)
        self.assertGreater(row["full_pct"], 0)

    def test_which_pathways_are_managers(self):
        """Hidden ones, entries, 0U channels and the plain channels between
        the posts are not; a channel with a model and a rack type's are."""
        make = RackPathway.objects.create
        make(tenant=self.tenant, rack=self.rack2, kind="horizontal", u_from=3, hidden=True)
        make(tenant=self.tenant, rack=self.rack2, kind="entry", surface="top")
        make(tenant=self.tenant, rack=self.rack2, key="path:vertical:left:front")
        self.assertEqual(len(self.rows()), 1)
        tall = AccessoryType.objects.create(tenant=self.tenant, name="Tall",
                                            kind="cable-manager", pathway={"kind": "finger"})
        make(tenant=self.tenant, rack=self.rack2, key="path:vertical:right:front",
             accessory_type=tall)
        of_type = make(tenant=self.tenant, rack_type=self.rt, kind="horizontal", face="front",
                       u_from=1, name="Every rack")
        make(tenant=self.tenant, rack=self.rack2, key=f"type:{of_type.pk}")
        rows = self.rows()
        self.assertEqual(
            sorted((r["kind"], (r["rack"] or r["rack_type"])["name"], r["name"]) for r in rows),
            [("horizontal", "Cab", "Every rack"), ("horizontal", "R1", "CM U39 rear"),
             ("horizontal", "R2", "Every rack"), ("vertical", "R2", "Right front")])
        self.assertEqual([r["name"] for r in self.rows("&f_kind=vertical")], ["Right front"])
        self.assertEqual([r["name"] for r in self.rows(f"&accessory_type={tall.pk}")],
                         ["Right front"])
        self.assertEqual(len(self.rows(f"&rack={self.rack.pk}")), 1)
        self.assertEqual(len(self.rows("&search=tall")), 1)
        for column in ("rack", "-site", "units", "-kind", "accessory_type"):
            self.assertEqual(len(self.rows(f"&ordering={column}")), 4)
        facets = self.client.get("/api/cable-managers/facets/").json()["facets"]
        self.assertEqual({b["value"]: b["count"] for b in facets["kind"]},
                         {"horizontal": 3, "vertical": 1})

    def test_who_sees_what(self):
        self.member("rackpathway")
        self.assertEqual(self.rows(), [])
        self.assertNotIn(self.site.name.encode(),
                         self.client.get("/api/cable-managers/facets/").content)
        self.member("rackpathway", "rack")
        (row,) = self.rows()
        self.assertEqual((row["cables"], row["full_pct"]), (None, None))
        self.member("rackpathway", "rack", "cableway")
        self.assertEqual(self.rows()[0]["cables"], 0)
        self.member("rack")
        self.rows(code=403)

    def test_another_tenants_are_left_out(self):
        rt = RackType.objects.create(tenant=self.other, name="X", frame="cabinet")
        RackPathway.objects.create(tenant=self.other, rack_type=rt, kind="horizontal", u_from=1)
        self.assertEqual(len(self.rows()), 1)

    def test_it_only_reads(self):
        self.post("/api/cable-managers/", {}, 405)
        r = self.client.delete(f"/api/cable-managers/{self.hm['id']}/")
        self.assertEqual(r.status_code, 405)
        r = self.client.get(f"/api/cable-managers/{self.hm['id']}/")
        self.assertEqual(r.json()["name"], "CM U39 rear")

    def test_more_racks_ask_no_more(self):
        def add(n):
            for i in range(n):
                rack = Rack.objects.create(tenant=self.tenant, name=f"N{Rack.objects.count()}",
                                           site=self.site, rack_type=self.rt)
                RackPathway.objects.create(tenant=self.tenant, rack=rack, kind="horizontal",
                                           face="front", u_from=i + 1,
                                           accessory_type=self.model)

        add(2)
        self.rows()
        with CaptureQueriesContext(connection) as few:
            self.rows()
        add(6)
        with CaptureQueriesContext(connection) as many:
            self.assertEqual(len(self.rows()), 9)
        self.assertLessEqual(len(many), len(few))

    def test_a_model_in_a_rack_is_in_use(self):
        url = f"/api/accessory-types/{self.model.pk}/"
        self.assertEqual(self.client.get(url).json()["in_use"], 1)
        (row,) = self.client.get("/api/accessory-types/?kind=cable-manager").json()["results"]
        self.assertEqual(row["in_use"], 1)
        self.assertEqual(self.client.delete(url).status_code, 409)
        RackPathway.objects.filter(pk=self.hm["id"]).delete()
        self.assertEqual(self.client.delete(url).status_code, 204)
