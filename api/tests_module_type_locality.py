"""Module types are local or global under enhanced site separation, like
device types (#559): a site-limited user can't change a global module type
or another site's, its 3D model or its templates; creates land local; with
separation off nothing changes."""
from __future__ import annotations

import shutil
import tempfile

from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from rest_framework.test import APITestCase

from api.models import (
    Device,
    DeviceType,
    Module,
    ModuleBay,
    ModuleInterfaceTemplate,
    ModuleType,
    Site,
)
from auth_api.models import ObjectPermission, UserProfile
from core.models import DeploymentSettings, Organization, Tenant

from .tests_model_3d import glb


class _Base(APITestCase):
    flag_on = True

    def setUp(self):
        self.media = tempfile.mkdtemp()
        self._media = override_settings(MEDIA_ROOT=self.media)
        self._media.enable()
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.s1 = Site.objects.create(tenant=self.tenant, name="site-01")
        self.s2 = Site.objects.create(tenant=self.tenant, name="site-02")
        self.mt_global = ModuleType.objects.create(tenant=self.tenant, name="NM-G")
        self.mt_s2 = ModuleType.objects.create(
            tenant=self.tenant, name="NM-2", owning_site=self.s2)
        self.mt_s1 = ModuleType.objects.create(
            tenant=self.tenant, name="NM-1", owning_site=self.s1)
        # s1only: every right, limited to site-01 - the reporter's user.
        self.user = User.objects.create_user("s1only", password="x")
        UserProfile.objects.create(user=self.user).tenants.add(self.tenant)
        grant = ObjectPermission.objects.create(
            name="s1", object_types=["*"], actions=["view", "add", "change", "delete"])
        grant.users.add(self.user)
        grant.sites.set([self.s1])
        self.hq = User.objects.create_user("hq", password="x")
        UserProfile.objects.create(user=self.hq).tenants.add(self.tenant)
        hq = ObjectPermission.objects.create(
            name="hq", object_types=["*"], actions=["view", "add", "change", "delete"])
        hq.users.add(self.hq)
        dep = DeploymentSettings.load()
        dep.enhanced_site_separation = self.flag_on
        dep.save()

    def tearDown(self):
        self._media.disable()
        shutil.rmtree(self.media, ignore_errors=True)

    def _login(self, user):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str(self.tenant.id)
        s.save()

    def _patch(self, mt):
        return self.client.patch(
            f"/api/module-types/{mt.id}/", {"description": "x"}, format="json")

    def _upload(self, mt):
        f = SimpleUploadedFile("m.glb", glb(), content_type="model/gltf-binary")
        return self.client.post(
            f"/api/module-types/{mt.id}/model/", {"file": f}, format="multipart")

    def _add_template(self, mt):
        return self.client.post(
            "/api/module-interface-templates/",
            {"module_type_id": str(mt.id), "name": "eth{module}/1"}, format="json")


class ModuleTypeSeparationOnTests(_Base):
    def test_global_and_foreign_types_refused(self):
        self._login(self.user)
        for mt in (self.mt_global, self.mt_s2):
            with self.subTest(mt=mt.name):
                self.assertIn(self._patch(mt).status_code, (403, 404))
                self.assertIn(self._upload(mt).status_code, (403, 404))
                self.assertIn(self._add_template(mt).status_code, (400, 403))
                self.assertIn(
                    self.client.delete(f"/api/module-types/{mt.id}/").status_code,
                    (403, 404))
                mt.refresh_from_db()
                self.assertEqual(mt.description, "")
                self.assertFalse(mt.model_3d)
                self.assertFalse(mt.interface_templates.exists())

    def test_global_type_read_only_flag_and_foreign_invisible(self):
        self._login(self.user)
        names = {r["name"] for r in self.client.get(
            "/api/module-types/?page_size=100").json()["results"]}
        self.assertEqual(names, {"NM-G", "NM-1"})
        row = self.client.get(f"/api/module-types/{self.mt_global.id}/").json()
        self.assertIsNone(row["owning_site"])
        self.assertFalse(row["permissions"]["change"])

    def test_own_local_type_editable(self):
        self._login(self.user)
        self.assertEqual(self._patch(self.mt_s1).status_code, 200)
        self.assertEqual(self._upload(self.mt_s1).status_code, 200)
        self.assertEqual(self._add_template(self.mt_s1).status_code, 201)
        tpl = ModuleInterfaceTemplate.objects.get(module_type=self.mt_s1)
        res = self.client.patch(
            f"/api/module-interface-templates/{tpl.id}/", {"name": "x"}, format="json")
        self.assertEqual(res.status_code, 200, res.content)

    def test_foreign_template_untouchable(self):
        tpl = ModuleInterfaceTemplate.objects.create(module_type=self.mt_global, name="g")
        self._login(self.user)
        res = self.client.patch(
            f"/api/module-interface-templates/{tpl.id}/", {"name": "x"}, format="json")
        self.assertIn(res.status_code, (403, 404))
        res = self.client.delete(f"/api/module-interface-templates/{tpl.id}/")
        self.assertIn(res.status_code, (403, 404))
        self.assertTrue(ModuleInterfaceTemplate.objects.filter(pk=tpl.pk, name="g").exists())

    def test_template_cannot_move_onto_a_global_type(self):
        tpl = ModuleInterfaceTemplate.objects.create(module_type=self.mt_s1, name="a")
        self._login(self.user)
        res = self.client.patch(
            f"/api/module-interface-templates/{tpl.id}/",
            {"module_type_id": str(self.mt_global.id)}, format="json")
        self.assertIn(res.status_code, (400, 403))
        tpl.refresh_from_db()
        self.assertEqual(tpl.module_type_id, self.mt_s1.id)

    def test_create_lands_local(self):
        self._login(self.user)
        res = self.client.post("/api/module-types/", {"name": "NM-new"}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(ModuleType.objects.get(name="NM-new").owning_site_id, self.s1.id)
        self.assertEqual(res.json()["owning_site"]["id"], str(self.s1.id))

    def test_cannot_create_global_or_foreign(self):
        self._login(self.user)
        for site in (None, str(self.s2.id)):
            res = self.client.post(
                "/api/module-types/", {"name": f"NM-{site}", "owning_site_id": site},
                format="json")
            self.assertIn(res.status_code, (400, 403), res.content)
        self.assertFalse(ModuleType.objects.filter(name__startswith="NM-N").exists())

    def test_module_cannot_use_foreign_local_type(self):
        dt = DeviceType.objects.create(tenant=self.tenant, name="SW", model="SW",
                                       owning_site=self.s1)
        dev = Device.objects.create(tenant=self.tenant, name="d1", device_type=dt,
                                    site=self.s1)
        bay = ModuleBay.objects.create(device=dev, name="1")
        self._login(self.user)
        res = self.client.post(
            "/api/modules/",
            {"module_bay_id": str(bay.id), "module_type_id": str(self.mt_s2.id)},
            format="json")
        self.assertEqual(res.status_code, 400, res.content)
        self.assertFalse(Module.objects.exists())

    def test_promote_and_assign_site_for_tenant_wide_editors(self):
        self._login(self.user)
        self.assertEqual(
            self.client.post(f"/api/module-types/{self.mt_s1.id}/promote/").status_code, 403)
        self._login(self.hq)
        res = self.client.post(f"/api/module-types/{self.mt_s1.id}/promote/")
        self.assertEqual(res.status_code, 200, res.content)
        self.mt_s1.refresh_from_db()
        self.assertIsNone(self.mt_s1.owning_site_id)
        res = self.client.post(f"/api/module-types/{self.mt_global.id}/assign-site/",
                               {"site_id": str(self.s2.id)}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        self.mt_global.refresh_from_db()
        self.assertEqual(self.mt_global.owning_site_id, self.s2.id)

    def test_yaml_import_lands_local(self):
        from .devicetype_import import import_moduletype_yaml

        rep = import_moduletype_yaml(
            self.tenant, "manufacturer: Acme\nmodel: NM-yaml\n", owning_site=self.s1)
        self.assertTrue(rep["ok"], rep)
        self.assertEqual(ModuleType.objects.get(name="NM-yaml").owning_site_id, self.s1.id)


class ModuleTypeSeparationOffTests(_Base):
    flag_on = False

    def test_site_user_edits_tenant_wide_catalog(self):
        self._login(self.user)
        names = {r["name"] for r in self.client.get(
            "/api/module-types/?page_size=100").json()["results"]}
        self.assertEqual(names, {"NM-G", "NM-1", "NM-2"})
        self.assertEqual(self._patch(self.mt_global).status_code, 200)
        self.assertEqual(self._add_template(self.mt_s2).status_code, 201)

    def test_create_lands_global(self):
        self._login(self.user)
        res = self.client.post("/api/module-types/", {"name": "NM-off"}, format="json")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertIsNone(ModuleType.objects.get(name="NM-off").owning_site_id)
