"""Prefix roles and the site address plan (docs/features/prefix-crud.md#address-plan).

A prefix role is global or local to a site; a prefix carries a global role or
one of its own site's, in its own tenant. A site editor writes local roles at
their site and labels only their site's prefixes. The site-plan endpoint lists
a site's top-level blocks, their children and the unsplit gaps; the Sites
overview names each site's blocks and role split from one query.
"""
from __future__ import annotations

from unittest import mock

from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.db import connection
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APITestCase

from api import address_plan
from api.address_plan import nest, size_label
from api.models import VRF, IPAddress, Location, Prefix, PrefixRole, Site
from api.test_utils import status_for
from audit.models import ChangeLogEntry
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


class LocationSiteTests(_Base):
    """A location decides its prefix's site, so it decides which local roles
    the prefix may carry."""

    def setUp(self):
        super().setUp()
        self.la = Location.objects.create(tenant=self.tenant, site=self.a, name="LA", slug="la")
        self.lb = Location.objects.create(tenant=self.tenant, site=self.b, name="LB", slug="lb")
        self.p = self.prefix("10.20.0.0/18", self.a, location=self.la)

    def patch(self, **body):
        return self.client.patch(f"/api/prefixes/{self.p.pk}/", body, format="json")

    def bulk(self, **fields):
        return self.client.post("/api/prefixes/bulk-update/", {
            "ids": [str(self.p.pk)], "fields": fields}, format="json")

    def test_single_edit_reads_the_existing_location(self):
        res = self.patch(site_id=str(self.b.pk), role_id=str(self.lab_b.pk))
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("role_id", res.json())
        # Moving to a location at the role's site is fine, and so is dropping
        # the location with it.
        res = self.patch(location_id=str(self.lb.pk), role_id=str(self.lab_b.pk))
        self.assertEqual(res.status_code, 200, res.content)
        res = self.patch(location_id=str(self.la.pk))
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("location_id", res.json())
        res = self.patch(location_id=None, site_id=str(self.a.pk), role_id=str(self.lab_a.pk))
        self.assertEqual(res.status_code, 200, res.content)

    def test_bulk_edit_reads_the_existing_location(self):
        res = self.bulk(site_id=str(self.b.pk), role_id=str(self.lab_b.pk))
        self.assertEqual(res.status_code, 400, res.content)
        res = self.bulk(site_id=str(self.b.pk))
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("location", str(res.json()["site_id"]))
        self.assertEqual(self.bulk(role_id=str(self.lab_b.pk)).status_code, 400)
        res = self.bulk(site_id=str(self.a.pk), role_id=str(self.lab_a.pk))
        self.assertEqual(res.status_code, 200, res.content)
        self.p.refresh_from_db()
        self.assertEqual((self.p.site, self.p.role), (self.a, self.lab_a))

    def test_a_location_with_locally_labelled_prefixes_stays(self):
        Prefix.objects.filter(pk=self.p.pk).update(role=self.lab_a)
        url = f"/api/locations/{self.la.pk}/"
        res = self.client.patch(url, {"site_id": str(self.b.pk)}, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("site_id", res.json())
        self.la.site = self.b
        with self.assertRaises(ValidationError):
            self.la.full_clean()
        # Other edits, and the move once the label is global, go through.
        self.assertEqual(self.client.patch(url, {"description": "x"}, format="json").status_code,
                         200)
        Prefix.objects.filter(pk=self.p.pk).update(role=self.it)
        res = self.client.patch(url, {"site_id": str(self.b.pk)}, format="json")
        self.assertEqual(res.status_code, 200, res.content)

    def test_an_unchecked_save_drops_the_other_sites_role(self):
        Prefix.objects.filter(pk=self.p.pk).update(role=self.lab_a)
        Location.objects.filter(pk=self.la.pk).update(site=self.b)
        self.p.refresh_from_db()
        self.assertEqual(self.bulk(role_id=str(self.lab_b.pk)).status_code, 400)
        res = self.patch(description="x")
        self.assertEqual(res.status_code, 200, res.content)
        self.p.refresh_from_db()
        self.assertEqual((self.p.site, self.p.role), (self.b, None))

    def test_netbox_update_existing_drops_the_other_sites_role(self):
        from integrations.tests_netbox_import import run_import

        Prefix.objects.filter(pk=self.p.pk).update(role=self.lab_a, location=None)
        kept = self.prefix("10.30.0.0/18", self.a, self.it)
        graph = {
            "dcim/sites": [{"id": 1, "name": "B"}],
            "ipam/prefixes": [
                {"id": 1, "prefix": "10.20.0.0/18", "site": {"id": 1}},
                {"id": 2, "prefix": "10.30.0.0/18", "site": {"id": 1}},
            ],
        }
        run_import(self.tenant, graph, update_existing=True)
        self.p.refresh_from_db()
        kept.refresh_from_db()
        self.assertEqual((self.p.site, self.p.role), (self.b, None))
        self.assertEqual((kept.site, kept.role), (self.b, self.it))


class CsvRoleTests(_Base):
    def apply(self, slug, user, site="A", cidr="10.77.0.0/24"):
        from api.io import io_for

        return io_for("prefix").apply(
            None, {"cidr": cidr, "site": site, "role": slug}, self.tenant, user)[0]

    def test_another_sites_role_reads_as_missing(self):
        with self.assertRaises(ValidationError) as hidden:
            self.apply("hall", self.editor)
        with self.assertRaises(ValidationError) as missing:
            self.apply("nope", self.editor)
        self.assertEqual(str(hidden.exception).replace("hall", "nope"),
                         str(missing.exception))
        self.assertNotIn("Hall", str(hidden.exception))

    def test_own_and_global_roles_import(self):
        self.assertEqual(self.apply("lab", self.editor).role, self.lab_a)
        self.assertEqual(self.apply("it", self.editor).role, self.it)
        self.assertEqual(self.apply("hall", self.admin, site="B").role, self.lab_b)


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
        kids = [(r["kind"], r["cidr"]) for r in block["children"] if r["depth"] == 1]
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
        # The /24 inside the /19 is a grandchild, and fills it.
        self.assertEqual(it["used_by"], "prefixes")
        unsplit = data["blocks"][1]
        self.assertEqual(unsplit["children"], [{
            "kind": "gap", "cidr": "10.21.0.0/22", "prefixlen": 22, "family": 4,
            "whole": True, "depth": 1}])
        self.assertTrue(data["unlabelled"])

    def test_a_reader_sees_only_what_they_may_view(self):
        viewer = self.user("v")
        grant = ObjectPermission.objects.create(name="v", object_types=["prefix"],
                                                actions=["view"])
        grant.users.add(viewer)
        grant.tenants.set([self.tenant])
        grant.sites.set([self.b])
        self.login(viewer)
        # Neither the site nor a prefix at it: not even its name.
        res = self.client.get(PLAN, {"site": str(self.a.pk)})
        self.assertEqual(res.status_code, 404, res.content)
        site_view = ObjectPermission.objects.create(name="s", object_types=["site"],
                                                    actions=["view"])
        site_view.users.add(viewer)
        site_view.tenants.set([self.tenant])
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

    def test_caps_blocks_and_rows_before_the_costly_reads(self):
        for i in range(6):
            self.prefix(f"10.40.{i}.0/24", self.a)
        with (
            mock.patch.object(address_plan, "MAX_BLOCKS", 3),
            mock.patch.object(address_plan, "MAX_ROWS", 1),
            mock.patch.object(address_plan.fs, "load_spaces",
                              wraps=address_plan.fs.load_spaces) as load,
        ):
            data = self.plan()
        self.assertEqual([b["cidr"] for b in data["blocks"]],
                         ["10.20.0.0/18", "10.21.0.0/22", "10.40.0.0/24"])
        self.assertEqual(data["blocks_more"], 5)
        self.assertEqual(data["blocks"][0]["children_more"], 2)
        # Three blocks and one child.
        self.assertEqual(len(load.call_args.args[1]), 4)
        self.assertEqual(self.plan()["blocks_more"], 0)

    def test_a_64_holding_one_link_is_not_full(self):
        self.prefix("2001:db8::/64", self.a)
        self.prefix("2001:db8::/127", self.a)
        self.prefix("2001:db8:1::/48", self.a)
        self.prefix("2001:db8:1::/127", self.a)
        rows = {b["cidr"]: b for b in self.plan()["blocks"]}
        got = rows["2001:db8::/64"]
        self.assertEqual((got["used_pct"], got["largest_free"]), (0.0, "/65"))
        self.assertTrue(any(c["kind"] == "gap" for c in got["children"]))
        # Above a /64 used space still rounds out, as on the prefix pages.
        self.assertEqual(rows["2001:db8:1::/48"]["children"][1]["cidr"], "2001:db8:1:1::/64")

    def test_a_host_prefix_takes_no_child(self):
        for cidr in ("192.0.2.9/32", "2001:db8:a::1/128", "192.0.2.0/31"):
            self.prefix(cidr, self.a)
        rows = {b["cidr"]: b for b in self.plan()["blocks"]}
        for cidr in ("192.0.2.9/32", "2001:db8:a::1/128"):
            self.assertFalse(rows[cidr]["permissions"]["add_child"], cidr)
            self.assertTrue(rows[cidr]["permissions"]["change"], cidr)
            self.assertEqual(rows[cidr]["children"], [], cidr)
        self.assertTrue(rows["192.0.2.0/31"]["permissions"]["add_child"])

    def test_a_child_names_its_own_site(self):
        self.prefix("10.21.0.0/24", self.b)
        self.prefix("10.21.1.0/24")
        kids = {c["cidr"]: c for c in self.plan()["blocks"][1]["children"]}
        self.assertEqual(kids["10.21.0.0/24"]["site_id"], str(self.b.pk))
        self.assertEqual(kids["10.21.0.0/24"]["site"]["name"], "B")
        self.assertIsNone(kids["10.21.1.0/24"]["site_id"])

    def test_needs_prefix_view(self):
        nobody = self.user("n")
        self.login(nobody)
        self.assertEqual(self.client.get(PLAN, {"site": str(self.a.pk)}).status_code, 403)


class SitePlanSpaceTests(_Base):
    """The plan's joined blocks, second level, reserved space and totals."""

    def setUp(self):
        super().setUp()
        self.reserved = status_for(self.tenant, "reserved")

    def plan(self):
        cache.clear()
        res = self.client.get(PLAN, {"site": str(self.a.pk)})
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()

    def test_touching_blocks_join_in_their_vrf(self):
        v = VRF.objects.create(tenant=self.tenant, name="V")
        a = self.prefix("10.20.64.0/19", self.a)
        b = self.prefix("10.20.96.0/20", self.a)
        c = self.prefix("10.40.0.0/20", self.a)
        d = self.prefix("10.20.112.0/20", self.a, vrf=v)
        six = [self.prefix(f"2001:db8:{i}::/48", self.a) for i in (0, 1)]
        got = [(g["first"], g["last"], g["blocks"], g["size"], g["vrf"] and g["vrf"]["name"])
               for g in self.plan()["groups"]]
        self.assertEqual(got, [
            ("10.20.64.0", "10.20.111.255", [str(a.pk), str(b.pk)], "/19 + /20", None),
            ("10.40.0.0", "10.40.15.255", [str(c.pk)], "/20", None),
            ("2001:db8::", "2001:db8:1:ffff:ffff:ffff:ffff:ffff",
             [str(p.pk) for p in six], "/47", None),
            ("10.20.112.0", "10.20.127.255", [str(d.pk)], "/20", "V"),
        ])

    def test_two_levels_of_children(self):
        self.prefix("10.20.0.0/18", self.a)
        self.prefix("10.20.0.0/19", self.a, self.it)
        self.prefix("10.20.1.0/24", self.a, self.ot, description="Switches")
        self.prefix("10.20.1.0/26", self.a)
        self.prefix("10.20.32.0/20", self.a, self.ot)
        data = self.plan()
        rows = data["blocks"][0]["children"]
        self.assertEqual([(r["cidr"], r["depth"], r["kind"]) for r in rows], [
            ("10.20.0.0/19", 1, "prefix"), ("10.20.1.0/24", 2, "prefix"),
            ("10.20.32.0/20", 1, "prefix"), ("10.20.48.0/20", 1, "gap")])
        # An empty prefix is all free, and nothing of it is used.
        self.assertEqual([(r["empty"], r["used_pct"], r["largest_free"]) for r in rows[:3]],
                         [(False, 3.1, "/20"), (False, 25.0, "/25"), (True, 0, "/20")])
        self.assertEqual(data["groups"][0]["free"], "/20")

    def test_reserved_space_is_out_of_the_figures(self):
        self.prefix("10.20.0.0/18", self.a)
        self.prefix("10.20.0.0/19", self.a, self.it)
        # Inside a block, and a block of its own with a prefix in it.
        self.prefix("10.20.32.0/20", self.a, self.ot, status=self.reserved)
        far = self.prefix("10.99.0.0/20", self.a, self.ot, status=self.reserved)
        self.prefix("10.99.0.0/24", self.a, self.it)
        data = self.plan()
        self.assertEqual(data["totals"], [{
            "family": 4, "size": "/19 + /20", "split_pct": 66.7, "free": "/20",
            "reserved": "/19"}])
        self.assertEqual([(r["name"], r["size"]) for r in data["roles"]], [("IT", "/19")])
        block, ext = data["blocks"]
        self.assertEqual((block["used_pct"], block["largest_free"]), (66.7, "/20"))
        self.assertEqual(ext["id"], str(far.pk))
        self.assertTrue(ext["reserved"])
        self.assertFalse(ext["permissions"]["add_child"])
        self.assertTrue(ext["permissions"]["change"])
        self.assertEqual((ext["used_pct"], ext["largest_free"]), (None, None))
        self.assertEqual([c["kind"] for c in ext["children"]], ["prefix"])
        # The overview reads the same.
        rows = {r["name"]: r for r in self.client.get(OVERVIEW).json()["results"]}
        got = rows["A"]["address_space"]
        self.assertEqual((got["first"], got["blocks"], got["used_pct"], got["reserved"]),
                         ("10.20.0.0/18", 2, 66.7, "/19"))
        self.assertEqual([(r["name"], r["size"]) for r in got["roles"]], [("IT", "/19")])

    def test_reserved_is_the_status_not_its_name(self):
        self.prefix("10.20.0.0/18", self.a, status=status_for(self.tenant, "active"))
        self.reserved.name = "Later"
        self.reserved.save()
        self.prefix("10.30.0.0/18", self.a, status=self.reserved)
        look = status_for(self.tenant, "held")
        look.name = "Reserved!"
        look.save()
        self.prefix("10.40.0.0/18", self.a, status=look)
        self.assertEqual([b["reserved"] for b in self.plan()["blocks"]], [False, True, False])

    def test_only_reserved_space_needs_no_label(self):
        self.prefix("10.30.0.0/18", self.a, status=self.reserved)
        data = self.plan()
        self.assertFalse(data["unlabelled"])
        self.assertEqual(data["totals"][0]["split_pct"], None)

    def test_a_block_full_of_addresses_is_not_free(self):
        p = self.prefix("10.20.0.0/24", self.a)
        self.assertEqual(self.plan()["totals"][0]["free"], "/24")
        IPAddress.objects.create(tenant=self.tenant, ip_address="10.20.0.9", prefix=p)
        data = self.plan()
        self.assertEqual(data["totals"][0]["free"], "")
        self.assertFalse(data["blocks"][0]["empty"])

    def test_totals_cover_the_blocks_past_the_cap(self):
        self.prefix("10.20.0.0/18", self.a)
        self.prefix("10.20.0.0/19", self.a, self.it)
        self.prefix("10.30.0.0/18", self.a)
        self.prefix("10.30.0.0/19", self.a)
        self.prefix("10.40.0.0/18", self.a)
        self.prefix("10.40.0.0/19", self.a, status=self.reserved)
        whole = self.plan()["totals"]
        with mock.patch.object(address_plan, "MAX_BLOCKS", 1):
            data = self.plan()
        self.assertEqual((len(data["blocks"]), data["blocks_more"]), (1, 2))
        self.assertEqual(data["totals"], whole)

    def test_the_second_level_takes_what_the_caps_leave(self):
        for n in (20, 21):
            self.prefix(f"10.{n}.0.0/18", self.a)
            self.prefix(f"10.{n}.0.0/19", self.a)
            for i in range(3):
                self.prefix(f"10.{n}.{i}.0/24", self.a, self.it)

        def listed():
            return [([c["depth"] for c in b["children"] if c["kind"] == "prefix"],
                     b["children_more"]) for b in self.plan()["blocks"]]

        self.assertEqual(listed(), [([1, 2, 2, 2], 0)] * 2)
        with mock.patch.object(address_plan, "MAX_CHILDREN", 2):
            self.assertEqual(listed(), [([1, 2], 2)] * 2)
        # Every block's first level before anyone's second.
        with mock.patch.object(address_plan, "MAX_ROWS", 3):
            self.assertEqual(listed(), [([1, 2], 2), ([1], 3)])

    def test_free_space_and_prefixes_have_their_own_caps(self):
        self.prefix("10.20.0.0/18", self.a)
        for i in range(0, 12, 2):
            self.prefix(f"10.20.{i}.0/24", self.a)
        with (mock.patch.object(address_plan, "MAX_CHILDREN", 2),
              mock.patch.object(address_plan, "MAX_GAPS", 3)):
            block = self.plan()["blocks"][0]
        kinds = [c["kind"] for c in block["children"]]
        self.assertEqual((kinds.count("prefix"), kinds.count("gap")), (2, 3))
        self.assertEqual((block["children_more"], block["gaps_more"]), (4, 3))

    def test_hidden_prefixes_take_space_unnamed(self):
        self.prefix("10.20.0.0/18", self.a)
        self.prefix("10.20.0.0/19", self.a, self.it)
        hidden = self.prefix("10.20.32.0/20", self.b, self.lab_b, description="Secret")
        below = self.prefix("10.20.4.0/24", self.b, self.lab_b, description="Secret")
        viewer = self.user("v")
        grant = ObjectPermission.objects.create(name="v", object_types=["prefix"],
                                                actions=["view"])
        grant.users.add(viewer)
        grant.tenants.set([self.tenant])
        grant.sites.set([self.a])
        self.login(viewer)
        res = self.client.get(PLAN, {"site": str(self.a.pk)})
        data = res.json()
        text = res.content.decode()
        for word in ("Secret", "Hall", str(hidden.pk), str(below.pk), "10.20.32.0/20"):
            self.assertNotIn(word, text)
        block = data["blocks"][0]
        self.assertEqual([c["cidr"] for c in block["children"]],
                         ["10.20.0.0/19", "10.20.48.0/20"])
        self.assertFalse(block["children"][0]["empty"])
        self.assertEqual([r["name"] for r in data["roles"]], ["IT"])
        # The whole /18 less what is taken, seen or not.
        self.assertEqual((data["totals"][0]["split_pct"], data["totals"][0]["free"]),
                         (75.0, "/20"))

    def test_same_queries_for_a_small_and_a_large_site(self):
        def measure():
            cache.clear()
            with CaptureQueriesContext(connection) as ctx:
                self.plan()
            return len(ctx)

        def fill(start, n):
            for i in range(start, start + n):
                self.prefix(f"10.{i}.0.0/18", self.a)
                self.prefix(f"10.{i}.0.0/19", self.a, self.it)
                self.prefix(f"10.{i}.1.0/24", self.a, self.ot)
                self.prefix(f"10.{i}.32.0/20", self.a, status=self.reserved)

        fill(0, 1)
        measure()
        few = measure()
        fill(1, 20)
        self.assertEqual(measure(), few)


SPACE = "/api/prefixes/site-space/"


class SiteSpaceTests(_Base):
    def post(self, space, status=None, **body):
        res = self.client.post(SPACE, {"site_id": str(self.a.pk), "space": space, **body},
                               format="json")
        if status:
            self.assertEqual(res.status_code, status, res.content)
        return res.json()

    def test_a_range_becomes_the_fewest_aligned_prefixes(self):
        got = self.post("10.20.64.0 - 10.20.111.255", 200)
        self.assertEqual(got["cidrs"], ["10.20.64.0/19", "10.20.96.0/20"])
        self.assertEqual((got["size"], got["dry_run"]), ("/19 + /20", True))
        self.assertFalse(Prefix.objects.exists())
        self.assertEqual(self.post("10.20.0.0/18", 200)["cidrs"], ["10.20.0.0/18"])
        self.assertEqual(self.post("10.0.0.1-10.0.0.4", 200)["cidrs"],
                         ["10.0.0.1/32", "10.0.0.2/31", "10.0.0.4/32"])
        self.assertEqual(self.post("2001:db8:: \u2013 2001:db8:2:ffff:ffff:ffff:ffff:ffff",
                                   200)["cidrs"], ["2001:db8::/47", "2001:db8:2::/48"])

    def test_bad_input(self):
        for space in ("", "10.20.64.0", "10.20.64.1/19", "10.2.0.0 - 10.1.0.0",
                      "10.0.0.0 - 2001:db8::", "10.0.0.0 - 10.0.0.9 - 10.0.0.12", "a - b"):
            self.assertIn("space", self.post(space, 400), space)
        far = Site.objects.create(tenant=self.other, name="Far")
        v = VRF.objects.create(tenant=self.other, name="V")
        self.assertIn("site_id", self.post("10.0.0.0/8", 400, site_id=str(far.pk)))
        self.assertIn("vrf_id", self.post("10.0.0.0/8", 400, vrf_id=str(v.pk)))

    def test_the_cap_names_both_numbers(self):
        got = self.post("10.0.0.1 - 10.255.255.254", 400)
        self.assertIn("46 prefixes; the most is 32", got["space"][0])

    def test_creates_them_all_with_the_fields_and_an_audit_row(self):
        v = VRF.objects.create(tenant=self.tenant, name="V")
        held = status_for(self.tenant, "reserved")
        got = self.post("10.20.64.0 - 10.20.111.255", 201, dry_run=False, vrf_id=str(v.pk),
                        status_id=str(held.pk), role_id=str(self.lab_a.pk), description="Later")
        rows = Prefix.objects.filter(site=self.a, vrf=v, status=held, role=self.lab_a,
                                     description="Later", tenant=self.tenant)
        self.assertEqual({str(p.pk) for p in rows}, {c["id"] for c in got["created"]})
        self.assertEqual(rows.count(), 2)
        self.assertEqual(ChangeLogEntry.objects.filter(
            object_id__in=[c["id"] for c in got["created"]], action="create").count(), 2)

    def test_one_refused_block_creates_none(self):
        self.prefix("10.20.96.0/20", self.b)
        for dry in (True, False):
            got = self.post("10.20.64.0 - 10.20.111.255", 400, dry_run=dry)
            self.assertEqual(got["space"], ["10.20.96.0/20 already exists."])
        # Another site's local role: refused on its field, nothing written.
        got = self.post("10.30.64.0 - 10.30.111.255", 400, dry_run=False,
                        role_id=str(self.lab_b.pk))
        self.assertIn("role_id", got)
        self.assertEqual(Prefix.objects.count(), 1)

    def test_a_late_refusal_rolls_back(self):
        from api.viewsets import PrefixViewSet

        real, seen = PrefixViewSet._space_create, []

        def second_fails(view, data):
            seen.append(data["cidr"])
            if len(seen) == 2:
                from rest_framework.exceptions import ValidationError as Refused
                raise Refused({"cidr": ["No."]})
            return real(view, data)

        with mock.patch.object(PrefixViewSet, "_space_create", second_fails):
            got = self.post("10.20.64.0 - 10.20.111.255", 400, dry_run=False)
        self.assertEqual(got["space"], ["10.20.96.0/20: cidr: No."])
        self.assertFalse(Prefix.objects.exists())

    def test_a_site_editor_stays_in_their_scope(self):
        self.prefix("10.50.0.0/16", self.b, description="B")
        self.prefix("10.60.0.0/16", None)
        self.login(self.editor)
        for dry in (True, False):
            self.post("10.70.0.0/18", 403, site_id=str(self.b.pk), dry_run=dry)
            for space in ("10.50.0.0/18", "10.60.0.0/18", "10.48.0.0 - 10.51.255.255"):
                got = self.post(space, 403, dry_run=dry)
                self.assertNotIn("10.50.0.0/16", str(got))
        self.assertEqual(Prefix.objects.count(), 2)
        self.post("10.70.0.0/18", 201, dry_run=False)
        self.assertEqual(Prefix.objects.get(cidr="10.70.0.0/18").site, self.a)

    def test_the_preview_refuses_what_the_create_does(self):
        def refused(space, status, **body):
            for dry in (True, False):
                yield self.post(space, status, dry_run=dry, **body)

        for body in ({"role_id": str(self.lab_b.pk)}, {"role_id": "nope"},
                     {"status_id": str(self.lab_b.pk)}):
            key = next(iter(body))
            first, second = refused("10.70.0.0/18", 400, **body)
            self.assertIn(key, first)
            self.assertEqual(first, second)
        # A grant on some rows only.
        dep = DeploymentSettings.load()
        dep.enhanced_site_separation = False
        dep.save()
        cache.clear()
        some = self.user("rows")
        grant = ObjectPermission.objects.create(
            name="rows", object_types=["prefix"], actions=["view", "add"],
            constraints={"cidr__startswith": "10.20."})
        grant.users.add(some)
        grant.tenants.set([self.tenant])
        self.login(some)
        first, second = refused("10.20.0.0 - 10.21.1.255", 403)
        self.assertEqual(first, second)
        self.assertEqual(self.post("10.20.0.0/18", 200)["created"], [])
        self.assertFalse(Prefix.objects.exists())

    def test_the_preview_leaves_nothing_behind(self):
        holder = self.prefix("10.80.0.0/16", self.a)
        ip = IPAddress.objects.create(tenant=self.tenant, ip_address="10.80.0.9",
                                      prefix=holder)
        before = ChangeLogEntry.objects.count()
        with self.captureOnCommitCallbacks() as waiting:
            self.post("10.80.0.0 - 10.80.2.255", 200)
        self.assertEqual(waiting, [])
        self.assertEqual(ChangeLogEntry.objects.count(), before)
        self.assertEqual(Prefix.objects.count(), 1)
        ip.refresh_from_db()
        self.assertEqual(ip.prefix_id, holder.pk)

    def test_address_space_gets_no_gateway(self):
        self.a.gateway_policy = "first"
        self.a.save()
        got = self.post("10.80.0.0/23", 201, dry_run=False)
        self.assertFalse(IPAddress.objects.exists())
        self.assertFalse(Prefix.objects.get(pk=got["created"][0]["id"]).auto_gateway)
        # A prefix made the normal way still does.
        res = self.client.post("/api/prefixes/", {
            "cidr": "10.81.0.0/24", "site_id": str(self.a.pk)}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(IPAddress.objects.get().ip_address, "10.81.0.1")

    def test_a_zone_id_is_refused_on_its_field(self):
        for space in ("fe80::%eth0/64", "fe80::1%eth0 - fe80::ff%eth0"):
            self.assertIn("zone id", self.post(space, 400)["space"][0])
        res = self.client.post("/api/prefixes/", {"cidr": "fe80::%eth0/64"}, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("zone id", res.json()["cidr"][0])
        p = self.prefix("2001:db8::/64")
        res = self.client.patch(f"/api/prefixes/{p.pk}/", {"cidr": "fe80::%eth0/64"},
                                format="json")
        self.assertEqual(res.status_code, 400, res.content)

    def test_the_cost_does_not_follow_the_vrf(self):
        """Neither overlap check, nor taking addresses in, reads the VRF's
        other prefixes."""
        holder = self.prefix("10.0.0.0/8", self.a)
        Prefix.objects.bulk_create([
            Prefix(tenant=self.tenant, site=self.a, cidr=f"10.9.{i}.0/24", numid=9000 + i)
            for i in range(200)])
        IPAddress.objects.create(tenant=self.tenant, ip_address="10.200.0.9", prefix=holder)
        self.login(self.editor)
        read = []
        real = Prefix.network.fget
        with mock.patch.object(Prefix, "network",
                               property(lambda p: read.append(p.cidr) or real(p))):
            self.post("10.70.0.0 - 10.70.2.255", 201, dry_run=False)
        self.assertEqual([c for c in read if c.startswith("10.9.")], [])

    def test_a_duplicate_with_host_bits_is_the_same_network(self):
        p = self.prefix("10.70.0.0/24")
        Prefix.objects.filter(pk=p.pk).update(cidr="10.70.0.5/24")
        res = self.client.post("/api/prefixes/", {"cidr": "10.70.0.0/24"}, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertEqual(res.json()["cidr"], ["10.70.0.0/24 already exists in the Global VRF."])
        for cidr in ("10.70.0.0/25", "10.70.0.0/23"):
            res = self.client.post("/api/prefixes/", {"cidr": cidr}, format="json")
            self.assertEqual(res.status_code, 201, res.content)

    def test_needs_add(self):
        reader = self.user("r")
        grant = ObjectPermission.objects.create(name="r", object_types=["prefix"],
                                                actions=["view"])
        grant.users.add(reader)
        grant.tenants.set([self.tenant])
        self.login(reader)
        self.post("10.70.0.0/18", 403)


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

    def space(self):
        cache.clear()
        return self.rows()["A"]["address_space"]

    def sizes(self):
        return [(r["name"], r["size"]) for r in self.space()["roles"]]

    def test_each_vrf_is_its_own_space(self):
        v = VRF.objects.create(tenant=self.tenant, name="V")
        self.prefix("10.0.0.0/18", self.a, self.it)
        other = self.prefix("10.0.0.0/18", self.a, vrf=v)
        self.assertTrue(self.space()["unlabelled"])
        Prefix.objects.filter(pk=other.pk).update(role=self.it)
        got = self.space()
        self.assertFalse(got["unlabelled"])
        self.assertEqual((got["blocks"], got["used_pct"]), (2, 0.0))
        self.assertEqual([r["size"] for r in got["roles"]], ["/17"])
        self.prefix("10.0.0.0/19", self.a, self.it)
        self.prefix("10.0.0.0/19", self.a, self.it, vrf=v)
        self.assertEqual(self.space()["used_pct"], 50.0)

    def test_an_address_counts_for_its_most_specific_role(self):
        self.prefix("10.0.0.0/18", self.a, self.it)
        self.prefix("10.0.0.0/19", self.a, self.ot)
        self.assertEqual(self.sizes(), [("IT", "/19"), ("OT", "/19")])
        self.prefix("10.0.32.0/19", self.a, self.ot)
        self.assertEqual(self.sizes(), [("OT", "/18")])
        self.assertFalse(self.space()["unlabelled"])

    def test_unlabelled_ipv6_shows_beside_labelled_ipv4(self):
        self.prefix("10.0.0.0/18", self.a, self.it)
        six = self.prefix("2001:db8::/48", self.a)
        self.assertTrue(self.space()["unlabelled"])
        Prefix.objects.filter(pk=six.pk).update(role=self.ot)
        self.assertFalse(self.space()["unlabelled"])
        self.assertEqual(self.sizes(), [("IT", "/18"), ("OT", "/48")])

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
        self.assertEqual(size_label(8192 + 2048 + 256, 32), "≈/19")
        self.assertEqual(size_label(8192 - 256, 32), "≈/19")
        self.assertEqual(size_label(0, 32), "")

    def test_nest(self):
        import ipaddress

        n = ipaddress.ip_network
        rows = [("a", None, n("10.0.0.0/16")), ("b", None, n("10.0.1.0/24")),
                ("c", None, n("10.0.1.0/25")), ("d", "v", n("10.0.1.0/24")),
                ("e", None, n("10.1.0.0/24"))]
        self.assertEqual(nest(rows), {"a": None, "b": "a", "c": "b", "d": None, "e": None})
