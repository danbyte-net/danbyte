"""Prefix roles and the site address plan (docs/ipam/prefixes.md#address-plan).

A prefix role is global or local to a site; a prefix carries a global role or
one of its own site's, in its own tenant. A site editor writes local roles at
their site and labels only their site's prefixes. The site-plan endpoint lists
a site's top-level blocks, their children and the unsplit gaps; the Sites
overview names each site's blocks and role split from one query.
"""
from __future__ import annotations

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APITestCase

from api.address_plan import nest, size_label
from api.models import IPAddress, Prefix, PrefixRole, Site
from auth_api.api import assemble_site_role
from auth_api.models import ObjectPermission, UserProfile
from core.models import DeploymentSettings, Organization, Tenant

PLAN = "/api/prefixes/site-plan/"
OVERVIEW = "/api/sites/overview/"


class _Base(APITestCase):
    separation = True

    def setUp(self):
        cache.clear()
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.other = Tenant.objects.create(org=org, name="T2", slug="t2")
        self.a = Site.objects.create(tenant=self.tenant, name="A")
        self.b = Site.objects.create(tenant=self.tenant, name="B")
        dep = DeploymentSettings.load()
        dep.enhanced_site_separation = self.separation
        dep.save()
        self.it = PrefixRole.objects.create(tenant=self.tenant, name="IT", slug="it",
                                            color="#2563eb")
        self.ot = PrefixRole.objects.create(tenant=self.tenant, name="OT", slug="ot",
                                            color="#ea580c")
        self.lab_a = PrefixRole.objects.create(tenant=self.tenant, name="Lab", slug="lab",
                                               owning_site=self.a)
        self.lab_b = PrefixRole.objects.create(tenant=self.tenant, name="Hall", slug="hall",
                                               owning_site=self.b)
        self.foreign = PrefixRole.objects.create(tenant=self.other, name="X", slug="x")
        self.admin = User.objects.create_superuser("root", password="x")
        UserProfile.objects.create(user=self.admin).tenants.add(self.tenant, self.other)
        self.editor = self.user("editor-a")
        assemble_site_role(self.tenant, "editor", [self.a], user_ids=[self.editor.pk],
                           name="A")
        self.login(self.admin)

    def user(self, name):
        u = User.objects.create_user(name, password="x")
        UserProfile.objects.create(user=u).tenants.add(self.tenant)
        return u

    def login(self, user):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def prefix(self, cidr, site=None, role=None, **kw):
        return Prefix.objects.create(tenant=kw.pop("tenant", self.tenant), cidr=cidr,
                                     site=site, role=role, **kw)


class RoleLocalityTests(_Base):
    def test_global_and_own_site_roles_are_accepted(self):
        res = self.client.post("/api/prefixes/", {
            "cidr": "10.20.0.0/18", "site_id": str(self.a.pk), "role_id": str(self.it.pk),
        }, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.json()["role"]["name"], "IT")
        res = self.client.patch(f"/api/prefixes/{res.json()['id']}/",
                                {"role_id": str(self.lab_a.pk)}, format="json")
        self.assertEqual(res.status_code, 200, res.content)

    def test_another_sites_local_role_is_refused(self):
        res = self.client.post("/api/prefixes/", {
            "cidr": "10.20.0.0/18", "site_id": str(self.a.pk),
            "role_id": str(self.lab_b.pk),
        }, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("role_id", res.json())
        # A site-less prefix takes no local role either.
        res = self.client.post("/api/prefixes/", {
            "cidr": "10.30.0.0/18", "role_id": str(self.lab_a.pk)}, format="json")
        self.assertEqual(res.status_code, 400, res.content)

    def test_moving_a_prefix_away_from_its_roles_site_is_refused(self):
        p = self.prefix("10.20.0.0/18", self.a, self.lab_a)
        res = self.client.patch(f"/api/prefixes/{p.pk}/", {"site_id": str(self.b.pk)},
                                format="json")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("site_id", res.json())

    def test_another_tenants_role_is_refused(self):
        res = self.client.post("/api/prefixes/", {
            "cidr": "10.20.0.0/18", "site_id": str(self.a.pk),
            "role_id": str(self.foreign.pk),
        }, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("role_id", res.json())

    def test_model_clean_covers_imports(self):
        p = Prefix(tenant=self.tenant, cidr="10.20.0.0/18", site=self.a, role=self.lab_b)
        with self.assertRaises(ValidationError):
            p.full_clean()
        p.role = self.foreign
        with self.assertRaises(ValidationError):
            p.full_clean()
        p.role = self.lab_a
        p.full_clean()

    def test_bulk_edit_keeps_the_rule(self):
        p = self.prefix("10.20.0.0/18", self.a)
        q = self.prefix("10.30.0.0/18", self.b)
        url = "/api/prefixes/bulk-update/"
        res = self.client.post(url, {"ids": [str(p.pk), str(q.pk)],
                                     "fields": {"role_id": str(self.lab_a.pk)}}, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        res = self.client.post(url, {"ids": [str(p.pk), str(q.pk)],
                                     "fields": {"role_id": str(self.ot.pk)}}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(Prefix.objects.filter(role=self.ot).count(), 2)
        res = self.client.post(url, {"ids": [str(p.pk)],
                                     "fields": {"role_id": str(self.foreign.pk)}},
                               format="json")
        self.assertEqual(res.status_code, 400, res.content)
        res = self.client.post(url, {"ids": [str(p.pk)], "fields": {"role_id": None}},
                               format="json")
        self.assertEqual(res.status_code, 200, res.content)
        p.refresh_from_db()
        self.assertIsNone(p.role_id)

    def test_rehoming_a_role_in_use_elsewhere_is_refused(self):
        self.prefix("10.30.0.0/18", self.b, self.it)
        res = self.client.post(f"/api/prefix-roles/{self.it.pk}/assign-site/",
                               {"site_id": str(self.a.pk)}, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        res = self.client.post(f"/api/prefix-roles/{self.lab_a.pk}/promote/")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertIsNone(res.json()["owning_site"])

    def test_filters(self):
        self.prefix("10.20.0.0/19", self.a, self.it)
        self.prefix("10.20.32.0/19", self.a, self.ot)
        self.prefix("10.20.64.0/19", self.a)

        def cidrs(q):
            res = self.client.get(f"/api/prefixes/?{q}")
            self.assertEqual(res.status_code, 200, res.content)
            return sorted(r["cidr"] for r in res.json()["results"])

        self.assertEqual(cidrs(f"role={self.it.pk}"), ["10.20.0.0/19"])
        self.assertEqual(cidrs(f"role={self.it.pk},{self.ot.pk}"),
                         ["10.20.0.0/19", "10.20.32.0/19"])
        self.assertEqual(cidrs("role__isnull=true"), ["10.20.64.0/19"])
        self.assertEqual(len(cidrs("role__isnull=false")), 2)
        self.assertEqual(self.client.get("/api/prefixes/?role=nope").status_code, 400)

    def test_catalog_lists_usage_and_usable_at(self):
        self.prefix("10.20.0.0/19", self.a, self.it)
        res = self.client.get(f"/api/prefix-roles/?usable_at={self.a.pk}")
        self.assertEqual(res.status_code, 200, res.content)
        rows = {r["name"]: r for r in res.json()["results"]}
        self.assertEqual(set(rows), {"IT", "OT", "Lab"})
        self.assertEqual(rows["IT"]["usage_count"], 1)


class SiteEditorTests(_Base):
    def test_editor_writes_local_roles_at_their_site_only(self):
        self.login(self.editor)
        res = self.client.post("/api/prefix-roles/", {"name": "Plant", "owning_site_id":
                                                      str(self.a.pk)}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.json()["owning_site"]["id"], str(self.a.pk))
        res = self.client.post("/api/prefix-roles/", {"name": "Other", "owning_site_id":
                                                      str(self.b.pk)}, format="json")
        self.assertIn(res.status_code, (400, 403), res.content)
        res = self.client.post("/api/prefix-roles/", {"name": "Global",
                                                      "owning_site_id": None}, format="json")
        self.assertIn(res.status_code, (400, 403), res.content)
        res = self.client.patch(f"/api/prefix-roles/{self.it.pk}/", {"name": "IT2"},
                                format="json")
        self.assertIn(res.status_code, (403, 404), res.content)
        res = self.client.patch(f"/api/prefix-roles/{self.lab_a.pk}/", {"color": "#111111"},
                                format="json")
        self.assertEqual(res.status_code, 200, res.content)
        res = self.client.post(f"/api/prefix-roles/{self.lab_a.pk}/promote/")
        self.assertEqual(res.status_code, 403, res.content)

    def test_editor_labels_their_sites_prefixes_only(self):
        mine = self.prefix("10.20.0.0/18", self.a)
        theirs = self.prefix("10.30.0.0/18", self.b)
        self.login(self.editor)
        res = self.client.patch(f"/api/prefixes/{mine.pk}/", {"role_id": str(self.lab_a.pk)},
                                format="json")
        self.assertEqual(res.status_code, 200, res.content)
        res = self.client.patch(f"/api/prefixes/{mine.pk}/", {"role_id": str(self.lab_b.pk)},
                                format="json")
        self.assertEqual(res.status_code, 400, res.content)
        res = self.client.patch(f"/api/prefixes/{theirs.pk}/", {"role_id": str(self.it.pk)},
                                format="json")
        self.assertIn(res.status_code, (403, 404), res.content)
        theirs.refresh_from_db()
        self.assertIsNone(theirs.role_id)

    def test_editor_sees_global_and_own_local_roles(self):
        self.login(self.editor)
        res = self.client.get("/api/prefix-roles/?picker=1")
        self.assertEqual(res.status_code, 200, res.content)
        names = {r["name"] for r in res.json()["results"]}
        self.assertLessEqual({"IT", "OT", "Lab"}, names)
        self.assertNotIn("X", names)


class SitePlanTests(_Base):
    def setUp(self):
        super().setUp()
        self.block = self.prefix("10.20.0.0/18", self.a)
        self.it_net = self.prefix("10.20.0.0/19", self.a, self.it, description="Office")
        self.ot_net = self.prefix("10.20.32.0/20", self.a, self.ot)
        self.deep = self.prefix("10.20.0.0/24", self.a)
        self.unsplit = self.prefix("10.21.0.0/22", self.a)
        self.elsewhere = self.prefix("10.30.0.0/18", self.b)
        for i in range(1, 5):
            IPAddress.objects.create(tenant=self.tenant, ip_address=f"10.20.0.{i}",
                                     prefix=self.deep)

    def plan(self, **params):
        res = self.client.get(PLAN, {"site": str(self.a.pk), **params})
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()

    def test_blocks_children_and_gaps(self):
        data = self.plan()
        self.assertEqual([b["cidr"] for b in data["blocks"]],
                         ["10.20.0.0/18", "10.21.0.0/22"])
        block = data["blocks"][0]
        kids = [(r["kind"], r["cidr"]) for r in block["children"]]
        self.assertEqual(kids, [
            ("prefix", "10.20.0.0/19"), ("prefix", "10.20.32.0/20"),
            ("gap", "10.20.48.0/20"),
        ])
        self.assertEqual(block["used_pct"], 75.0)
        self.assertEqual(block["used_by"], "prefixes")
        self.assertEqual(block["largest_free"], "/20")
        it = block["children"][0]
        self.assertEqual(it["role"]["name"], "IT")
        self.assertEqual(it["description"], "Office")
        self.assertTrue(it["permissions"]["change"])
        # The /24 inside the /19 is a grandchild: not listed, but it fills.
        self.assertEqual(it["used_by"], "prefixes")
        unsplit = data["blocks"][1]
        self.assertEqual(unsplit["children"], [{
            "kind": "gap", "cidr": "10.21.0.0/22", "prefixlen": 22, "family": 4,
            "whole": True}])
        self.assertTrue(data["unlabelled"])

    def test_a_reader_sees_only_what_they_may_view(self):
        viewer = self.user("v")
        grant = ObjectPermission.objects.create(name="v", object_types=["prefix"],
                                                actions=["view"])
        grant.users.add(viewer)
        grant.tenants.set([self.tenant])
        grant.sites.set([self.b])
        self.login(viewer)
        self.assertEqual(self.plan()["blocks"], [])
        res = self.client.get(PLAN, {"site": str(self.b.pk)})
        self.assertEqual([b["cidr"] for b in res.json()["blocks"]], ["10.30.0.0/18"])
        self.assertFalse(res.json()["blocks"][0]["permissions"]["change"])

    def test_editor_may_change_and_split_their_blocks(self):
        self.login(self.editor)
        block = self.plan()["blocks"][0]
        self.assertTrue(block["permissions"]["change"])
        self.assertTrue(block["permissions"]["add_child"])
        res = self.client.get(PLAN, {"site": str(self.b.pk)})
        self.assertEqual(res.status_code, 200)
        for b in res.json()["blocks"]:
            self.assertFalse(b["permissions"]["change"])

    def test_bad_and_foreign_sites(self):
        self.assertEqual(self.client.get(PLAN).status_code, 400)
        self.assertEqual(self.client.get(PLAN, {"site": "nope"}).status_code, 404)
        far = Site.objects.create(tenant=self.other, name="Far")
        self.assertEqual(self.client.get(PLAN, {"site": str(far.pk)}).status_code, 404)

    def test_needs_prefix_view(self):
        nobody = self.user("n")
        self.login(nobody)
        self.assertEqual(self.client.get(PLAN, {"site": str(self.a.pk)}).status_code, 403)


class OverviewColumnTests(_Base):
    def rows(self):
        res = self.client.get(OVERVIEW)
        self.assertEqual(res.status_code, 200, res.content)
        return {r["name"]: r for r in res.json()["results"]}

    def test_blocks_used_and_role_split(self):
        self.prefix("10.20.0.0/18", self.a)
        self.prefix("10.20.0.0/19", self.a, self.it)
        self.prefix("10.20.32.0/19", self.a, self.ot)
        self.prefix("10.20.0.0/24", self.a, self.it)
        self.prefix("172.16.0.0/16", self.a)
        rows = self.rows()
        got = rows["A"]["address_space"]
        self.assertEqual(got["first"], "10.20.0.0/18")
        self.assertEqual(got["blocks"], 2)
        self.assertEqual(got["used_pct"], round(100 * 16384 / (16384 + 65536), 1))
        self.assertEqual([(r["name"], r["size"]) for r in got["roles"]],
                         [("IT", "/19"), ("OT", "/19")])
        self.assertTrue(got["unlabelled"])
        self.assertEqual(rows["B"]["address_space"]["blocks"], 0)
        self.assertFalse(rows["B"]["address_space"]["unlabelled"])

    def test_fully_labelled_site(self):
        self.prefix("10.20.0.0/18", self.a)
        self.prefix("10.20.0.0/19", self.a, self.it)
        self.prefix("10.20.32.0/19", self.a, self.ot)
        self.assertFalse(self.rows()["A"]["address_space"]["unlabelled"])

    def test_counts_follow_the_grants(self):
        self.prefix("10.20.0.0/18", self.a, self.it)
        self.prefix("10.30.0.0/18", self.b, self.ot)
        reader = self.user("r")
        for i, (types, sites) in enumerate(((["site", "device"], []),
                                             (["prefix"], [self.a]))):
            p = ObjectPermission.objects.create(name=f"r{i}", object_types=types,
                                                actions=["view"])
            p.users.add(reader)
            p.tenants.set([self.tenant])
            p.sites.set(sites)
        self.login(reader)
        rows = self.rows()
        self.assertEqual(rows["A"]["address_space"]["first"], "10.20.0.0/18")
        self.assertIsNone(rows["B"]["address_space"])

    def test_tenant_isolation(self):
        self.prefix("10.20.0.0/18", None, tenant=self.other)
        far = Site.objects.create(tenant=self.other, name="Far")
        self.prefix("10.40.0.0/18", far, tenant=self.other)
        rows = self.rows()
        self.assertNotIn("Far", rows)
        self.assertEqual(rows["A"]["address_space"]["blocks"], 0)

    def test_same_queries_for_3_and_30_sites(self):
        Site.objects.all().delete()

        def fill(start, n):
            for i in range(start, start + n):
                site = Site.objects.create(tenant=self.tenant, name=f"S{i}")
                self.prefix(f"10.{i}.0.0/18", site)
                self.prefix(f"10.{i}.0.0/19", site, self.it)
                self.prefix(f"10.{i}.32.0/19", site, self.ot)

        def measure():
            cache.clear()
            with CaptureQueriesContext(connection) as ctx:
                res = self.client.get(OVERVIEW)
            self.assertEqual(res.status_code, 200)
            return len(res.json()["results"]), len(ctx)

        fill(0, 3)
        measure()
        n3, q3 = measure()
        fill(3, 27)
        n30, q30 = measure()
        self.assertEqual((n3, n30), (3, 30))
        self.assertEqual(q3, q30)


class HelperTests(APITestCase):
    def test_size_label(self):
        self.assertEqual(size_label(8192, 32), "/19")
        self.assertEqual(size_label(8192 + 4096, 32), "/19 + /20")
        self.assertEqual(size_label(8192 + 4096 + 256, 32), "≈/19")
        self.assertEqual(size_label(0, 32), "")

    def test_nest(self):
        import ipaddress

        n = ipaddress.ip_network
        rows = [("a", None, n("10.0.0.0/16")), ("b", None, n("10.0.1.0/24")),
                ("c", None, n("10.0.1.0/25")), ("d", "v", n("10.0.1.0/24")),
                ("e", None, n("10.1.0.0/24"))]
        self.assertEqual(nest(rows), {"a": None, "b": "a", "c": "b", "d": None, "e": None})
