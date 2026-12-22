"""Device roles, platforms, device profiles and label templates are local or
global under enhanced site separation (0.22): a site editor writes only their
sites' local rows, never a global one or another site's; pickers show global
rows plus the site's own; "Make a local copy" gives a site its own entry; with
separation off nothing changes; another tenant's rows and sites are refused.
"""
from __future__ import annotations

import importlib
from pathlib import Path

from django.contrib.auth.models import User
from django.test import TestCase
from rest_framework.test import APITestCase

import auth_api.migrations
from api.models import (
    Device,
    DeviceRole,
    DeviceType,
    LabelTemplate,
    Manufacturer,
    Platform,
    Site,
    VirtualMachine,
)
from auth_api.api import assemble_site_role
from auth_api.models import ObjectPermission, UserProfile
from auth_api.site_paths import CATALOG_SITE_PATHS, site_path_for
from core.models import DeploymentSettings, Organization, Tag, Tenant
from customization.models import CustomField
from profiles.models import DeviceProfile, DeviceProfileAssignment

LOCAL = importlib.import_module("auth_api.migrations.0067_site_roles_local_catalogs")
# The newest migration that adds types to site roles, found and not named: a
# named one fell behind whenever another was added.
LATEST = importlib.import_module("auth_api.migrations." + max(
    p.stem for p in Path(auth_api.migrations.__file__).parent.glob("[0-9]*_site_roles_*.py")))
PREVIOUS = importlib.import_module("auth_api.migrations.0064_site_roles_planned_changes")


def _role(tenant, name, site=None):
    return DeviceRole.objects.create(tenant=tenant, name=name, slug=name.lower(),
                                     owning_site=site)


def _platform(tenant, name, site=None):
    return Platform.objects.create(tenant=tenant, name=name, slug=name.lower(),
                                   owning_site=site)


def _profile(tenant, name, site=None, **kw):
    return DeviceProfile.objects.create(tenant=tenant, name=name, slug=name.lower(),
                                        owning_site=site, **kw)


def _label(tenant, name, site=None, **kw):
    return LabelTemplate.objects.create(tenant=tenant, name=name, object_type="device",
                                        template_html="{{ device.name }}",
                                        owning_site=site, **kw)


# One entry per catalog: endpoint, model, a factory, and a create payload.
CATALOGS = [
    ("device-roles", DeviceRole, _role, lambda n: {"name": n}),
    ("platforms", Platform, _platform, lambda n: {"name": n}),
    ("device-profiles", DeviceProfile, _profile, lambda n: {"name": n}),
    ("label-templates", LabelTemplate, _label,
     lambda n: {"name": n, "object_type": "device", "template_html": "{{ device.name }}"}),
]


class _Base(APITestCase):
    flag_on = True

    def setUp(self):
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.a = Site.objects.create(tenant=self.tenant, name="A")
        self.b = Site.objects.create(tenant=self.tenant, name="B")
        self.other_tenant = Tenant.objects.create(org=org, name="T2", slug="t2")
        self.far = Site.objects.create(tenant=self.other_tenant, name="Far")
        dep = DeploymentSettings.load()
        dep.enhanced_site_separation = self.flag_on
        dep.save()
        # A one-click site editor of A (made with separation as set above),
        # and head office with every right.
        self.editor = self._user("editor-a")
        assemble_site_role(self.tenant, "editor", [self.a], user_ids=[self.editor.pk],
                           name="A")
        self.hq = self._user("hq")
        grant = ObjectPermission.objects.create(
            name="hq", object_types=["*"], actions=["view", "add", "change", "delete"])
        grant.users.add(self.hq)
        grant.tenants.set([self.tenant])

    def _user(self, name, tenant=None):
        u = User.objects.create_user(name, password="x")
        UserProfile.objects.create(user=u).tenants.add(tenant or self.tenant)
        return u

    def _login(self, user, tenant=None):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str((tenant or self.tenant).id)
        s.save()

    def _names(self, url):
        res = self.client.get(url)
        self.assertEqual(res.status_code, 200, res.content)
        return {r["name"] for r in res.json()["results"]}


class SeparationOnTests(_Base):
    def setUp(self):
        super().setUp()
        self.rows = {}
        for url, _model, make, _payload in CATALOGS:
            self.rows[url] = (make(self.tenant, f"G-{url}"),
                              make(self.tenant, f"A-{url}", self.a),
                              make(self.tenant, f"B-{url}", self.b))

    def test_engine_scopes_the_four_catalogs(self):
        for slug in ("devicerole", "platform", "deviceprofile", "labeltemplate"):
            self.assertEqual(CATALOG_SITE_PATHS[slug], "owning_site")
            self.assertEqual(site_path_for(slug, self.tenant), "owning_site")

    def test_editor_role_writes_these_catalogs_at_its_site(self):
        grant = ObjectPermission.objects.get(name="A - site edit")
        for slug in ("devicerole", "platform", "deviceprofile", "labeltemplate"):
            self.assertIn(slug, grant.object_types)
        self.assertNotIn("exporttemplate", grant.object_types)

    def test_editor_reads_all_and_picks_global_and_own(self):
        """A site editor reads the whole tenant (its read-all grant); the
        picker for a row at their site offers global entries and theirs."""
        self._login(self.editor)
        for url, *_ in CATALOGS:
            with self.subTest(url=url):
                self.assertEqual(self._names(f"/api/{url}/?page_size=100"),
                                 {f"G-{url}", f"A-{url}", f"B-{url}"})
                pick = "" if url == "label-templates" else "picker=1&"
                self.assertEqual(
                    self._names(f"/api/{url}/?{pick}usable_at={self.a.id}&page_size=100"),
                    {f"G-{url}", f"A-{url}"})
        res = self.client.get("/api/device-roles/?usable_at=nope")
        self.assertEqual(res.status_code, 400)

    def test_silo_editor_and_viewer_see_global_and_own_only(self):
        silo = self._user("silo-a")
        assemble_site_role(self.tenant, "editor", [self.a], user_ids=[silo.pk],
                           name="SA", silo=True)
        viewer = self._user("viewer-a")
        assemble_site_role(self.tenant, "viewer", [self.a], user_ids=[viewer.pk], name="VA")
        for user in (silo, viewer):
            self._login(user)
            for url, *_ in CATALOGS:
                if user is viewer and url == "label-templates":
                    continue  # a site viewer's role reads no label templates
                with self.subTest(user=user.username, url=url):
                    want = {f"G-{url}", f"A-{url}"}
                    self.assertEqual(self._names(f"/api/{url}/?page_size=100"), want)
                    if url != "label-templates":
                        self.assertEqual(
                            self._names(f"/api/{url}/?picker=1&page_size=100"), want)
                    other = self.rows[url][2]
                    self.assertEqual(self.client.get(f"/api/{url}/{other.id}/").status_code,
                                     404)

    def test_picker_rows_carry_their_scope(self):
        self._login(self.editor)
        for url in ("device-roles", "platforms", "device-profiles"):
            with self.subTest(url=url):
                rows = self.client.get(f"/api/{url}/?picker=1").json()["results"]
                scope = {r["name"]: r["owning_site"] for r in rows}
                self.assertIsNone(scope[f"G-{url}"])
                self.assertEqual(scope[f"A-{url}"], {"id": str(self.a.id), "name": "A"})

    def test_create_lands_local_to_the_editors_site(self):
        self._login(self.editor)
        for url, model, _make, payload in CATALOGS:
            with self.subTest(url=url):
                res = self.client.post(f"/api/{url}/", payload(f"New {url}"), format="json")
                self.assertEqual(res.status_code, 201, res.content)
                row = model.objects.get(name=f"New {url}")
                self.assertEqual(row.owning_site_id, self.a.id)
                self.assertEqual(res.json()["owning_site"]["id"], str(self.a.id))
                self.assertTrue(res.json()["permissions"]["change"])

    def test_cannot_create_global_or_at_another_site(self):
        self._login(self.editor)
        for url, model, _make, payload in CATALOGS:
            for site in (None, str(self.b.id), str(self.far.id)):
                with self.subTest(url=url, site=site):
                    body = {**payload(f"X {url} {site}"), "owning_site_id": site}
                    res = self.client.post(f"/api/{url}/", body, format="json")
                    self.assertIn(res.status_code, (400, 403), res.content)
                    self.assertFalse(model.objects.filter(name=body["name"]).exists())

    def test_global_rows_are_read_only(self):
        self._login(self.editor)
        for url, _model, *_ in CATALOGS:
            glob = self.rows[url][0]
            with self.subTest(url=url):
                row = self.client.get(f"/api/{url}/{glob.id}/").json()
                self.assertIsNone(row["owning_site"])
                self.assertFalse(row["permissions"]["change"])
                self.assertFalse(row["permissions"]["delete"])
                res = self.client.patch(f"/api/{url}/{glob.id}/", {"description": "x"},
                                        format="json")
                self.assertIn(res.status_code, (403, 404))
                res = self.client.delete(f"/api/{url}/{glob.id}/")
                self.assertIn(res.status_code, (403, 404))
                glob.refresh_from_db()
                self.assertEqual(glob.description, "")

    def test_another_sites_rows_are_read_only(self):
        self._login(self.editor)
        for url, _model, *_ in CATALOGS:
            other = self.rows[url][2]
            with self.subTest(url=url):
                row = self.client.get(f"/api/{url}/{other.id}/").json()
                self.assertFalse(row["permissions"]["change"])
                res = self.client.patch(f"/api/{url}/{other.id}/", {"description": "x"},
                                        format="json")
                self.assertIn(res.status_code, (403, 404))
                self.assertIn(self.client.delete(f"/api/{url}/{other.id}/").status_code,
                              (403, 404))
                other.refresh_from_db()
                self.assertEqual(other.description, "")

    def test_own_local_rows_are_editable(self):
        self._login(self.editor)
        for url, _model, *_ in CATALOGS:
            mine = self.rows[url][1]
            with self.subTest(url=url):
                res = self.client.patch(f"/api/{url}/{mine.id}/", {"description": "ok"},
                                        format="json")
                self.assertEqual(res.status_code, 200, res.content)
                mine.refresh_from_db()
                self.assertEqual(mine.description, "ok")

    def test_cannot_move_own_row_to_global_or_another_site(self):
        self._login(self.editor)
        for url, _model, *_ in CATALOGS:
            mine = self.rows[url][1]
            for site in (None, str(self.b.id)):
                with self.subTest(url=url, site=site):
                    res = self.client.patch(f"/api/{url}/{mine.id}/",
                                            {"owning_site_id": site}, format="json")
                    self.assertIn(res.status_code, (400, 403), res.content)
                    mine.refresh_from_db()
                    self.assertEqual(mine.owning_site_id, self.a.id)

    def test_bulk_endpoints_skip_global_rows(self):
        self._login(self.editor)
        for url in ("platforms", "label-templates"):
            glob, mine, _ = self.rows[url]
            with self.subTest(url=url):
                self.client.post(f"/api/{url}/bulk-update/",
                                 {"ids": [str(glob.id), str(mine.id)],
                                  "fields": {"description": "bulk"}}, format="json")
                glob.refresh_from_db()
                self.assertEqual(glob.description, "")
                self.client.post(f"/api/{url}/bulk-delete/", {"ids": [str(glob.id)]},
                                 format="json")
                self.assertTrue(type(glob).objects.filter(pk=glob.pk).exists())

    def test_promote_and_assign_site_are_head_office_only(self):
        for url, _model, *_ in CATALOGS:
            glob, mine, _ = self.rows[url]
            with self.subTest(url=url):
                self._login(self.editor)
                self.assertEqual(
                    self.client.post(f"/api/{url}/{mine.id}/promote/").status_code, 403)
                self.assertEqual(self.client.post(
                    f"/api/{url}/{glob.id}/assign-site/", {"site_id": str(self.a.id)},
                    format="json").status_code, 403)
                self._login(self.hq)
                res = self.client.post(f"/api/{url}/{mine.id}/promote/")
                self.assertEqual(res.status_code, 200, res.content)
                mine.refresh_from_db()
                self.assertIsNone(mine.owning_site_id)
                res = self.client.post(f"/api/{url}/{glob.id}/assign-site/",
                                       {"site_id": str(self.far.id)}, format="json")
                self.assertEqual(res.status_code, 400)

    def test_device_and_vm_pick_only_usable_roles_and_platforms(self):
        role_b = self.rows["device-roles"][2]
        plat_b = self.rows["platforms"][2]
        dt = DeviceType.objects.create(tenant=self.tenant, name="DT", model="DT")
        self._login(self.editor)
        res = self.client.post("/api/devices/", {
            "name": "d1", "site_id": str(self.a.id), "device_type_id": str(dt.id),
            "role_id": str(role_b.id), "platform_id": str(plat_b.id)}, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("role_id", res.json())
        self.assertIn("platform_id", res.json())
        self.assertFalse(Device.objects.filter(name="d1").exists())
        res = self.client.post("/api/virtual-machines/", {
            "name": "vm1", "site_id": str(self.a.id), "role_id": str(role_b.id),
            "platform_id": str(plat_b.id)}, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertFalse(VirtualMachine.objects.filter(name="vm1").exists())


class LocalCopyTests(_Base):
    def test_editor_copies_a_global_entry_to_their_site(self):
        tag = Tag.objects.create(tenant=self.tenant, name="t-global", slug="t-global")
        tag_b = Tag.objects.create(tenant=self.tenant, name="t-b", slug="t-b",
                                   owning_site=self.b)
        maker_b = Manufacturer.objects.create(tenant=self.tenant, name="M-B", slug="m-b",
                                              owning_site=self.b)
        role = _role(self.tenant, "Core")
        role.color = "#112233"
        role.save()
        role.tags.set([tag, tag_b])
        plat = _platform(self.tenant, "IOS")
        plat.manufacturer = maker_b
        plat.target_version = "17.9"
        plat.save()
        self._login(self.editor)
        sites = self.client.get(f"/api/device-roles/{role.id}/copy-sites/").json()["results"]
        self.assertEqual([s["name"] for s in sites], ["A"])
        self.assertEqual(sites[0]["name_suggestion"], "Core (A)")
        res = self.client.post(f"/api/device-roles/{role.id}/copy/",
                               {"site_id": str(self.a.id)}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        copy = DeviceRole.objects.get(name="Core (A)")
        self.assertEqual((copy.owning_site_id, copy.color), (self.a.id, "#112233"))
        self.assertEqual(copy.slug, "core-a")
        self.assertEqual(list(copy.tags.values_list("name", flat=True)), ["t-global"])
        res = self.client.post(f"/api/platforms/{plat.id}/copy/",
                               {"site_id": str(self.a.id), "name": "IOS here"},
                               format="json")
        self.assertEqual(res.status_code, 201, res.content)
        copy = Platform.objects.get(name="IOS here")
        self.assertEqual(copy.target_version, "17.9")
        self.assertIsNone(copy.manufacturer_id)  # B's manufacturer is not A's to use

    def test_copy_refuses_other_sites_and_local_origins(self):
        role = _role(self.tenant, "Core")
        local = _role(self.tenant, "Mine", self.a)
        self._login(self.editor)
        for site in (self.b, self.far):
            res = self.client.post(f"/api/device-roles/{role.id}/copy/",
                                   {"site_id": str(site.id)}, format="json")
            self.assertIn(res.status_code, (400, 403), res.content)
        res = self.client.post(f"/api/device-roles/{local.id}/copy/",
                               {"site_id": str(self.a.id)}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(self.client.get(
            f"/api/device-roles/{local.id}/copy-sites/").json()["results"], [])
        res = self.client.post(f"/api/device-roles/{role.id}/copy/",
                               {"site_id": str(self.a.id), "name": "core"}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(DeviceRole.objects.count(), 2)

    def test_profile_and_label_copies_keep_what_the_site_may_use(self):
        role_b = _role(self.tenant, "RB", self.b)
        role_g = _role(self.tenant, "RG")
        lt = _label(self.tenant, "Asset", is_default=True)
        lt.roles.set([role_b, role_g])
        prof = _profile(self.tenant, "Web", cf_values={"owner": "x"})
        CustomField.objects.create(tenant=self.tenant, key="owner", label="Owner",
                                   type="text", applies_to=["device"])
        self._login(self.editor)
        res = self.client.post(f"/api/label-templates/{lt.id}/copy/",
                               {"site_id": str(self.a.id)}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        copy = LabelTemplate.objects.get(name="Asset (A)")
        self.assertEqual(list(copy.roles.all()), [role_g])
        self.assertFalse(copy.is_default)
        self.assertEqual(copy.template_html, lt.template_html)
        res = self.client.post(f"/api/device-profiles/{prof.id}/copy/",
                               {"site_id": str(self.a.id)}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(DeviceProfile.objects.get(name="Web (A)").cf_values, {"owner": "x"})


class ProfileLocalityTests(_Base):
    def setUp(self):
        super().setUp()
        dt = DeviceType.objects.create(tenant=self.tenant, name="DT", model="DT")
        self.dev_a = Device.objects.create(tenant=self.tenant, name="da", device_type=dt,
                                           site=self.a)
        self.dev_b = Device.objects.create(tenant=self.tenant, name="db", device_type=dt,
                                           site=self.b)
        self.tag_a = Tag.objects.create(tenant=self.tenant, name="ta", slug="ta",
                                        owning_site=self.a)
        self.tag_b = Tag.objects.create(tenant=self.tenant, name="tb", slug="tb",
                                        owning_site=self.b)

    def test_local_profile_takes_own_tags_global_takes_none(self):
        self._login(self.hq)
        res = self.client.post("/api/device-profiles/", {
            "name": "G", "add_tag_ids": [self.tag_a.id]}, format="json")
        self.assertEqual(res.status_code, 400)
        self.assertIn("add_tag_ids", res.json())
        res = self.client.post("/api/device-profiles/", {
            "name": "L", "owning_site_id": str(self.a.id),
            "add_tag_ids": [self.tag_a.id]}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        res = self.client.post("/api/device-profiles/", {
            "name": "L2", "owning_site_id": str(self.a.id),
            "add_tag_ids": [self.tag_b.id]}, format="json")
        self.assertEqual(res.status_code, 400)

    def test_editor_create_takes_their_site_tags(self):
        """The site is filled in for a one-site editor before the check."""
        self._login(self.editor)
        res = self.client.post("/api/device-profiles/", {
            "name": "Mine", "add_tag_ids": [self.tag_a.id]}, format="json")
        self.assertEqual(res.status_code, 201, res.content)

    def test_parent_and_platform_follow_the_rule(self):
        parent_b = _profile(self.tenant, "PB", self.b)
        plat_b = _platform(self.tenant, "PlatB", self.b)
        self._login(self.hq)
        for body in ({"parent_id": str(parent_b.id)}, {"platform_id": str(plat_b.id)}):
            for site in (None, str(self.a.id)):
                res = self.client.post("/api/device-profiles/", {
                    "name": f"X{site}", "owning_site_id": site, **body}, format="json")
                self.assertEqual(res.status_code, 400, (body, site, res.content))
        self.assertFalse(DeviceProfile.objects.filter(name__startswith="X").exists())

    def test_local_profile_goes_only_on_its_sites_hosts(self):
        prof = _profile(self.tenant, "PA", self.a)
        self._login(self.hq)
        res = self.client.post("/api/device-profile-assignments/", {
            "profile_id": str(prof.id), "device_id": str(self.dev_b.id)}, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        res = self.client.post("/api/device-profile-assignments/", {
            "profile_id": str(prof.id), "device_id": str(self.dev_a.id)}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        res = self.client.post("/api/device-profile-assignments/set/", {
            "device_id": str(self.dev_b.id), "profile_ids": [str(prof.id)]}, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertEqual(DeviceProfileAssignment.objects.count(), 1)

    def test_rehoming_checks_assignments_and_children(self):
        prof = _profile(self.tenant, "PA", self.a)
        DeviceProfileAssignment.objects.create(tenant=self.tenant, profile=prof,
                                               device=self.dev_a)
        self._login(self.hq)
        res = self.client.post(f"/api/device-profiles/{prof.id}/assign-site/",
                               {"site_id": str(self.b.id)}, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        glob = _profile(self.tenant, "G")
        _profile(self.tenant, "child", self.a, parent=glob)
        res = self.client.post(f"/api/device-profiles/{glob.id}/assign-site/",
                               {"site_id": str(self.b.id)}, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        local_parent = _profile(self.tenant, "LP", self.a)
        kid = _profile(self.tenant, "kid", self.a, parent=local_parent)
        res = self.client.post(f"/api/device-profiles/{kid.id}/promote/")
        self.assertEqual(res.status_code, 400, res.content)
        kid.refresh_from_db()
        self.assertEqual(kid.owning_site_id, self.a.id)


class LabelTemplateLocalityTests(_Base):
    def test_default_is_per_scope(self):
        glob = _label(self.tenant, "G", is_default=True)
        self._login(self.editor)
        res = self.client.post("/api/label-templates/", {
            "name": "Mine", "object_type": "device", "template_html": "x",
            "is_default": True}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        glob.refresh_from_db()
        self.assertTrue(glob.is_default)
        self.assertTrue(LabelTemplate.objects.get(name="Mine").is_default)

    def test_promote_clears_the_default(self):
        _label(self.tenant, "G", is_default=True)
        mine = _label(self.tenant, "Mine", self.a, is_default=True)
        self._login(self.hq)
        self.assertEqual(self.client.post(
            f"/api/label-templates/{mine.id}/promote/").status_code, 200)
        mine.refresh_from_db()
        self.assertFalse(mine.is_default)
        self.assertTrue(LabelTemplate.objects.get(name="G").is_default)

    def test_targets_are_usable_where_the_template_is(self):
        role_b = _role(self.tenant, "RB", self.b)
        self._login(self.hq)
        res = self.client.post("/api/label-templates/", {
            "name": "L", "object_type": "device", "template_html": "x",
            "owning_site_id": str(self.a.id), "role_ids": [str(role_b.id)]}, format="json")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertIn("role_ids", res.json())

    def test_render_is_the_readers_view(self):
        """A site's template renders only rows its reader may view."""
        dt = DeviceType.objects.create(tenant=self.tenant, name="DT", model="DT")
        dev_b = Device.objects.create(tenant=self.tenant, name="secret-b", device_type=dt,
                                      site=self.b)
        viewer = self._user("viewer-a")
        assemble_site_role(self.tenant, "viewer", [self.a], user_ids=[viewer.pk], name="VA")
        mine = _label(self.tenant, "Mine", self.a)
        self._login(viewer)
        res = self.client.get(f"/api/label-templates/{mine.id}/render/?ids={dev_b.id}")
        self.assertEqual(res.status_code, 200)
        self.assertNotIn("secret-b", res.content.decode())


class SeparationOffTests(_Base):
    flag_on = False

    def test_catalogs_stay_tenant_wide(self):
        rows = {url: (make(self.tenant, f"G-{url}"), make(self.tenant, f"B-{url}", self.b))
                for url, _m, make, _p in CATALOGS}
        # Separation off: a site-limited grant on every type, as a site editor
        # made with it off has no catalog write at all.
        user = self._user("star-a")
        grant = ObjectPermission.objects.create(
            name="star", object_types=["*"], actions=["view", "add", "change", "delete"])
        grant.users.add(user)
        grant.sites.set([self.a])
        self._login(user)
        for url, model, _make, payload in CATALOGS:
            with self.subTest(url=url):
                self.assertEqual(self._names(f"/api/{url}/?page_size=100"),
                                 {f"G-{url}", f"B-{url}"})
                res = self.client.post(f"/api/{url}/", payload(f"Off {url}"), format="json")
                self.assertEqual(res.status_code, 201, res.content)
                self.assertIsNone(model.objects.get(name=f"Off {url}").owning_site_id)
                glob = rows[url][0]
                res = self.client.patch(f"/api/{url}/{glob.id}/", {"description": "x"},
                                        format="json")
                self.assertEqual(res.status_code, 200, res.content)
        for slug in ("devicerole", "platform", "deviceprofile", "labeltemplate"):
            self.assertIsNone(site_path_for(slug, self.tenant))

    def test_editor_role_made_with_separation_off_has_no_catalog_write(self):
        grant = ObjectPermission.objects.get(name="A - site edit")
        for slug in ("devicerole", "platform", "deviceprofile", "labeltemplate"):
            self.assertNotIn(slug, grant.object_types)

    def test_local_profile_assigns_anywhere(self):
        dt = DeviceType.objects.create(tenant=self.tenant, name="DT", model="DT")
        dev_b = Device.objects.create(tenant=self.tenant, name="db", device_type=dt,
                                      site=self.b)
        prof = _profile(self.tenant, "PA", self.a)
        self._login(self.hq)
        res = self.client.post("/api/device-profile-assignments/", {
            "profile_id": str(prof.id), "device_id": str(dev_b.id)}, format="json")
        self.assertEqual(res.status_code, 201, res.content)


class OtherTenantTests(_Base):
    def test_other_tenant_rows_and_sites_are_refused(self):
        for url, _model, make, payload in CATALOGS:
            far_row = make(self.other_tenant, f"F-{url}")
            with self.subTest(url=url):
                self._login(self.hq)
                self.assertNotIn(f"F-{url}", self._names(f"/api/{url}/?page_size=100"))
                self.assertEqual(self.client.get(f"/api/{url}/{far_row.id}/").status_code, 404)
                for verb in ("promote", "copy"):
                    res = self.client.post(f"/api/{url}/{far_row.id}/{verb}/",
                                           {"site_id": str(self.a.id)}, format="json")
                    self.assertEqual(res.status_code, 404)
                res = self.client.post(f"/api/{url}/", {**payload(f"Y {url}"),
                                       "owning_site_id": str(self.far.id)}, format="json")
                self.assertEqual(res.status_code, 400, res.content)


class RoleUpgradeTests(TestCase):
    """0066 records the four catalogs and writes nothing: an editor role
    built earlier keeps its grant; one made now is still known as a role to
    the migrations after it."""

    def test_frozen_lists(self):
        self.assertEqual(LOCAL.CATALOG_TYPES,
                         {"devicerole", "platform", "deviceprofile", "labeltemplate"})
        self.assertEqual(LOCAL.KNOWN, PREVIOUS.KNOWN | LOCAL.CATALOG_TYPES)
        self.assertEqual(LOCAL.Migration.operations, [])

    def test_roles_made_now_are_known(self):
        org = Organization.objects.create(name="O", slug="o")
        tenant = Tenant.objects.create(org=org, name="T", slug="t")
        site = Site.objects.create(tenant=tenant, name="S")
        dep = DeploymentSettings.load()
        dep.enhanced_site_separation = True
        dep.save()
        made = assemble_site_role(tenant, "editor", [site], name="S")
        edit = next(p for p in made if p.name == "S - site edit")
        # The newest frozen list, which builds on this one.
        self.assertLessEqual(set(edit.object_types), LATEST.KNOWN)
        self.assertLessEqual(LOCAL.KNOWN, LATEST.KNOWN)
        self.assertFalse(set(edit.object_types) <= PREVIOUS.KNOWN)
