"""The files of a deleted tenant go with it, and nobody else's."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from unittest import mock

from django.contrib.auth.models import User
from django.contrib.contenttypes.models import ContentType
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import transaction
from django.test import override_settings
from rest_framework.test import APITestCase

from api.models import (
    Device,
    DeviceType,
    Document,
    FloorPlan,
    FloorPlanDrawing,
    FloorPlanMap,
    ImageAttachment,
    Manufacturer,
    Site,
)
from core.models import Organization, Tenant
from core.tenant_delete import force_delete_tenant
from scripting.models import Script, ScriptOutput, ScriptRun


class TenantFilesTests(APITestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name)
        self.media = self.top / "media"
        self.media.mkdir()
        settings = override_settings(MEDIA_ROOT=str(self.media))
        settings.enable()
        self.addCleanup(settings.disable)
        self.org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=self.org, name="Gone", slug="gone")
        self.other = Tenant.objects.create(org=self.org, name="Kept", slug="kept")
        self.client.force_login(User.objects.create_superuser("root", "r@a.c", "pw"))

    def file(self, name="a.bin"):
        return ContentFile(b"x", name=name)

    def on_disk(self) -> set[str]:
        return {str(p.relative_to(self.media)) for p in self.media.rglob("*") if p.is_file()}

    def document(self, tenant, name="") -> str:
        return Document.objects.create(
            tenant=tenant, name="d", object_type="api.site",
            object_id="11111111-1111-1111-1111-111111111111",
            file=name or self.file("d.pdf")).file.name

    def fill(self, tenant) -> set[str]:
        """A row of each kind with files, and the names of the files."""
        names = {self.document(tenant)}
        maker = Manufacturer.objects.create(tenant=tenant, name="M", slug="m")
        kind = DeviceType.objects.create(
            tenant=tenant, manufacturer=maker, model="SW", front_image=self.file("f.png"),
            rear_image=self.file("r.png"), model_3d=self.file("m.glb"))
        names |= {kind.front_image.name, kind.rear_image.name, kind.model_3d.name}
        site = Site.objects.create(tenant=tenant, name="A")
        device = Device.objects.create(tenant=tenant, name="d1", device_type=kind, site=site)
        photo = ImageAttachment.objects.create(
            tenant=tenant, content_type=ContentType.objects.get_for_model(Device),
            object_id=device.pk, image=self.file("p.jpg"), thumbnail=self.file("t.jpg"))
        names |= {photo.image.name, photo.thumbnail.name}
        under = FloorPlanMap.objects.create(tenant=tenant, site=site, image=self.file("map.png"),
                                            bbox=[0, 0, 1, 1])
        plan = FloorPlan.objects.create(tenant=tenant, site=site, name="P", base_map=under,
                                        background_image=self.file("bg.png"))
        drawing = FloorPlanDrawing.objects.create(
            tenant=tenant, floor_plan=plan, source=self.file("s.dxf"),
            rendered=self.file("s.svg"))
        names |= {under.image.name, plan.background_image.name, drawing.source.name,
                  drawing.rendered.name}
        run = ScriptRun.objects.create(script=Script.objects.create(tenant=tenant, name="s"))
        names.add(ScriptOutput.objects.create(run=run, name="o", file=self.file("o.csv")).file.name)
        return names

    def delete(self, tenant=None):
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.delete(f"/api/tenants/{(tenant or self.tenant).pk}/")
        self.assertEqual(r.status_code, 204, r.content)

    def test_its_files_go_and_the_rest_stays(self):
        gone, kept = self.fill(self.tenant), self.fill(self.other)
        default_storage.save("documents/nobody/left.pdf", self.file())
        self.assertEqual(self.on_disk(), gone | kept | {"documents/nobody/left.pdf"})
        self.delete()
        self.assertEqual(self.on_disk(), kept | {"documents/nobody/left.pdf"})

    def test_a_delete_that_is_rolled_back_keeps_them(self):
        names = self.fill(self.tenant)
        with self.captureOnCommitCallbacks(execute=True) as called, \
                self.assertRaises(KeyError), transaction.atomic():
            force_delete_tenant(self.tenant)
            raise KeyError
        self.assertEqual(called, [])
        self.assertTrue(Tenant.objects.filter(pk=self.tenant.pk).exists())
        self.assertEqual(self.on_disk(), names)

    def test_nothing_goes_before_the_commit(self):
        names = self.fill(self.tenant)
        with self.captureOnCommitCallbacks():
            force_delete_tenant(self.tenant)
        self.assertEqual(self.on_disk(), names)

    def test_a_file_two_tenants_use_stays_until_the_last(self):
        """Also when another model names it."""
        shared = self.document(self.tenant)
        self.document(self.other, shared)
        plan_map = FloorPlanMap.objects.create(
            tenant=self.tenant, site=Site.objects.create(tenant=self.tenant, name="A"),
            image=self.file("map.png"), bbox=[0, 0, 1, 1]).image.name
        site = Site.objects.create(tenant=self.other, name="A")
        FloorPlan.objects.create(tenant=self.other, site=site, name="P",
                                 background_image=plan_map)
        self.delete()
        self.assertEqual(self.on_disk(), {shared, plan_map})
        self.delete(self.other)
        self.assertEqual(self.on_disk(), set())

    def test_two_tenants_at_once(self):
        shared = self.document(self.tenant)
        self.document(self.other, shared)
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post("/api/tenants/bulk-delete/", {
                "ids": [str(self.tenant.pk), str(self.other.pk)]}, format="json")
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(self.on_disk(), set())

    def test_nothing_outside_the_media_folder(self):
        """Neither with ``..``, nor a full path, nor through a folder that is
        a link, nor a neighbour's file under another spelling."""
        outside = self.top / "secret"
        outside.mkdir()
        (outside / "a.pdf").write_bytes(b"x")
        os.symlink(outside, self.media / "linked")
        theirs = self.document(self.other)
        for name in ("../secret/a.pdf", str(outside / "a.pdf"), "linked/a.pdf",
                     "documents/../" + theirs, "documents"):
            self.document(self.tenant, name)
        with self.assertLogs("danbyte.files", "WARNING") as logged:
            self.delete()
        self.assertEqual(len(logged.output), 5)
        self.assertTrue((outside / "a.pdf").exists())
        self.assertIn(theirs, self.on_disk())

    def test_a_file_that_cannot_be_deleted_is_logged(self):
        first, second = sorted((self.document(self.tenant), self.document(self.tenant)))
        real = default_storage.delete

        def refuse(name):
            if name == first:
                raise PermissionError("read-only")
            real(name)

        with mock.patch.object(default_storage, "delete", refuse), \
                self.assertLogs("danbyte.files", "WARNING") as logged:
            self.delete()
        self.assertIn(first, logged.output[0])
        self.assertEqual(self.on_disk(), {first})

    def test_a_file_that_is_gone_already(self):
        os.remove(default_storage.path(self.document(self.tenant)))
        self.delete()
        self.assertFalse(Tenant.objects.filter(pk=self.tenant.pk).exists())
