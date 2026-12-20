"""Local copies of global device and module types (api.type_copies,
api.type_copy_views): copy rights, files shared and safe on delete, the
diff and "origin updated", promote, merge back, and device and module moves
between a type and its copy - every path tenant and site scoped."""
from __future__ import annotations

import os
import shutil
import tempfile

from django.contrib.auth.models import User
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.db import connection
from django.test import override_settings
from django.test.utils import CaptureQueriesContext
from rest_framework.test import APITestCase

from api.models import (
    Cable,
    CableTermination,
    Device,
    DeviceType,
    Document,
    Interface,
    Manufacturer,
    Module,
    ModuleBay,
    ModuleType,
    Site,
    materialize_device_components,
)
from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile
from core.models import DeploymentSettings, Organization, Tenant

from .tests_model_3d import glb
from .type_copies import make_copy, snapshot


class _Base(APITestCase):
    def setUp(self):
        self.media = tempfile.mkdtemp()
        self._media = override_settings(MEDIA_ROOT=self.media)
        self._media.enable()
        org = Organization.objects.create(name="O", slug="o")
        self.tenant = Tenant.objects.create(org=org, name="T", slug="t")
        self.other = Tenant.objects.create(org=org, name="Other", slug="other")
        self.s1 = Site.objects.create(tenant=self.tenant, name="site-01")
        self.s2 = Site.objects.create(tenant=self.tenant, name="site-02")
        self.mfr = Manufacturer.objects.create(tenant=self.tenant, name="Cisco", slug="cisco")
        self.dt = DeviceType.objects.create(
            tenant=self.tenant, name="C9300-48P", manufacturer=self.mfr,
            part_number="C9300-48P", u_height=1, description="switch")
        for n in range(1, 5):
            self.dt.interface_templates.create(name=f"Gi1/0/{n}", type="1000base-t")
        rp = self.dt.rear_port_templates.create(name="R1", type="lc", positions=1)
        self.dt.front_port_templates.create(name="F1", type="lc", rear_port_template=rp)
        pp = self.dt.power_port_templates.create(name="PSU1")
        self.dt.power_outlet_templates.create(name="O1", power_port_template=pp)
        self.dt.model_3d.save("model.glb", ContentFile(glb()), save=False)
        self.dt.front_image.save("front.png", ContentFile(b"png"), save=False)
        self.dt.save()
        self.doc = Document.objects.create(
            tenant=self.tenant, object_type="api.devicetype", object_id=self.dt.pk,
            name="Manual", file=ContentFile(b"pdf", name="manual.pdf"))
        self.mt = ModuleType.objects.create(tenant=self.tenant, name="NM-8X",
                                            part_number="NM-8X", manufacturer=self.mfr)
        self.mt.interface_templates.create(name="Te1/1/{module}", type="10gbase-x-sfpp")
        self.s1only = self._user("s1only", sites=[self.s1])
        self.s12 = self._user("s12", sites=[self.s1, self.s2])
        self.hq = self._user("hq")
        self.viewer = self._user("viewer", actions=["view"])
        self.outsider = User.objects.create_user("outsider", password="x")
        UserProfile.objects.create(user=self.outsider).tenants.add(self.other)
        grant = ObjectPermission.objects.create(name="o", object_types=["*"],
                                                actions=["view", "add", "change", "delete"])
        grant.users.add(self.outsider)
        grant.tenants.add(self.other)
        dep = DeploymentSettings.load()
        dep.enhanced_site_separation = True
        dep.save()

    def tearDown(self):
        self._media.disable()
        shutil.rmtree(self.media, ignore_errors=True)

    def _user(self, name, *, sites=(), actions=("view", "add", "change", "delete")):
        user = User.objects.create_user(name, password="x")
        UserProfile.objects.create(user=user).tenants.add(self.tenant)
        grant = ObjectPermission.objects.create(name=name, object_types=["*"],
                                                actions=list(actions))
        grant.users.add(user)
        if sites:
            grant.sites.set(sites)
        return user

    def login(self, user, tenant=None):
        self.client.force_login(user)
        s = self.client.session
        s["current_tenant_id"] = str((tenant or self.tenant).id)
        s.save()

    def copy(self, obj=None, site=None, **extra):
        obj = obj or self.dt
        base = "module-types" if isinstance(obj, ModuleType) else "device-types"
        body = {"site_id": str(site.id) if site else None, **extra}
        return self.client.post(f"/api/{base}/{obj.id}/copy/", body, format="json")

    def exists(self, name):
        return os.path.exists(os.path.join(self.media, name))


class CopyTests(_Base):
    def test_a_site_user_copies_a_global_type_to_their_site(self):
        self.login(self.s1only)
        res = self.copy(site=self.s1)
        self.assertEqual(res.status_code, 201, res.content)
        body = res.json()
        self.assertEqual(body["name"], "C9300-48P (site-01)")
        self.assertEqual(body["owning_site"]["id"], str(self.s1.id))
        self.assertEqual(body["copied_from"], {"id": str(self.dt.id), "name": "C9300-48P"})
        copy = DeviceType.objects.get(pk=body["id"])
        self.assertEqual(copy.part_number, "C9300-48P")
        self.assertEqual(snapshot(copy)["templates"], snapshot(self.dt)["templates"])
        f1 = copy.front_port_templates.get(name="F1")
        self.assertEqual(f1.rear_port_template.device_type_id, copy.pk)
        self.assertEqual(copy.power_outlet_templates.get().power_port_template.device_type_id,
                         copy.pk)
        # Files named, not duplicated.
        self.assertEqual(copy.model_3d.name, self.dt.model_3d.name)
        self.assertEqual(copy.front_image.name, self.dt.front_image.name)
        doc = Document.objects.get(object_type="api.devicetype", object_id=copy.pk)
        self.assertEqual(doc.file.name, self.doc.file.name)
        self.assertEqual(doc.object_site_id, self.s1.pk)
        # Logged with its cause.
        entry = ChangeLogEntry.objects.get(object_id=str(copy.pk), action="create")
        self.assertEqual(entry.cause, "Copy of C9300-48P")

    def test_a_site_user_cannot_copy_to_another_site(self):
        self.login(self.s1only)
        self.assertEqual(self.copy(site=self.s2).status_code, 403)
        sites = self.client.get(f"/api/device-types/{self.dt.id}/copy-sites/").json()
        self.assertEqual([s["id"] for s in sites["results"]], [str(self.s1.id)])
        self.assertFalse(DeviceType.objects.filter(copied_from=self.dt).exists())

    def test_a_person_with_several_sites_picks_one(self):
        self.login(self.s12)
        sites = self.client.get(f"/api/device-types/{self.dt.id}/copy-sites/").json()
        self.assertEqual({s["name"] for s in sites["results"]}, {"site-01", "site-02"})
        self.assertEqual(self.copy(site=None).status_code, 400)
        self.assertEqual(self.copy(site=self.s2).status_code, 201)

    def test_tenant_wide_people_copy_to_any_site_and_two_copies_coexist(self):
        self.login(self.hq)
        self.assertEqual(self.copy(site=self.s1).status_code, 201)
        self.assertEqual(self.copy(site=self.s2).status_code, 201)
        res = self.copy(site=self.s1)
        self.assertEqual(res.json()["name"], "C9300-48P (site-01) 2")
        copies = self.client.get(f"/api/device-types/{self.dt.id}/copies/").json()["results"]
        self.assertEqual(len(copies), 3)

    def test_reading_without_add_is_not_enough(self):
        self.login(self.viewer)
        self.assertEqual(self.copy(site=self.s1).status_code, 403)

    def test_another_tenant_never_sees_the_type(self):
        self.login(self.outsider, tenant=self.other)
        self.assertEqual(self.copy(site=self.s1).status_code, 404)
        self.assertEqual(
            self.client.get(f"/api/device-types/{self.dt.id}/copy-diff/").status_code, 404)

    def test_a_foreign_site_id_is_refused(self):
        foreign = Site.objects.create(tenant=self.other, name="far")
        self.login(self.hq)
        self.assertEqual(self.copy(site=foreign).status_code, 400)

    def test_only_global_types_that_are_not_copies(self):
        self.login(self.hq)
        copy = DeviceType.objects.get(pk=self.copy(site=self.s1).json()["id"])
        self.assertEqual(self.copy(copy, site=self.s2).status_code, 400)
        local = DeviceType.objects.create(tenant=self.tenant, name="L", owning_site=self.s1)
        self.assertEqual(self.copy(local, site=self.s2).status_code, 400)

    def test_names_are_unique_in_the_tenant(self):
        self.login(self.hq)
        res = self.copy(site=self.s1, name="c9300-48p")
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["name"], "Name already in use.")
        self.assertEqual(self.copy(site=self.s1, name="Our C9300").status_code, 201)

    def test_module_types_copy_too(self):
        self.login(self.s1only)
        res = self.copy(self.mt, site=self.s1)
        self.assertEqual(res.status_code, 201, res.content)
        copy = ModuleType.objects.get(pk=res.json()["id"])
        self.assertEqual(copy.copied_from_id, self.mt.pk)
        self.assertEqual(list(copy.interface_templates.values_list("name", flat=True)),
                         ["Te1/1/{module}"])

    def test_the_copy_is_the_site_users_to_edit_the_origin_is_not(self):
        self.login(self.s1only)
        cid = self.copy(site=self.s1).json()["id"]
        self.assertEqual(self.client.patch(f"/api/device-types/{cid}/",
                                           {"description": "ours"}, format="json").status_code,
                         200)
        self.assertIn(self.client.patch(f"/api/device-types/{self.dt.id}/",
                                        {"description": "x"}, format="json").status_code,
                      (403, 404))


class FileTests(_Base):
    def test_files_stay_while_a_copy_still_names_them(self):
        copy = make_copy(self.dt, self.s1)
        model = self.dt.model_3d.name
        self.login(self.hq)
        self.assertEqual(self.client.delete(f"/api/device-types/{self.dt.id}/model/").status_code,
                         204)
        self.assertTrue(self.exists(model))
        copy.refresh_from_db()
        self.assertEqual(copy.model_3d.name, model)
        self.assertEqual(self.client.delete(f"/api/device-types/{copy.id}/model/").status_code,
                         204)
        self.assertFalse(self.exists(model))

    def test_deleting_the_origin_keeps_the_copys_files_and_documents(self):
        copy = make_copy(self.dt, self.s1)
        model, front = self.dt.model_3d.name, self.dt.front_image.name
        self.login(self.hq)
        res = self.client.delete(f"/api/documents/{self.doc.id}/")
        self.assertEqual(res.status_code, 204, res.content)
        self.assertTrue(self.exists(self.doc.file.name))
        self.dt.delete()
        copy.refresh_from_db()
        self.assertIsNone(copy.copied_from_id)
        for name in (model, front):
            self.assertTrue(self.exists(name))
        mine = Document.objects.get(object_id=copy.pk)
        res = self.client.delete(f"/api/documents/{mine.id}/")
        self.assertEqual(res.status_code, 204)
        self.assertFalse(self.exists(mine.file.name))

    def test_a_replaced_model_keeps_the_file_the_copy_shows(self):
        from .model_3d import store

        copy = make_copy(self.dt, self.s1)
        old = self.dt.model_3d.name
        store(self.dt, glb())
        self.assertNotEqual(self.dt.model_3d.name, old)
        self.assertTrue(self.exists(old))
        copy.refresh_from_db()
        self.assertEqual(copy.model_3d.name, old)


class DiffTests(_Base):
    def diff(self, copy):
        res = self.client.get(f"/api/device-types/{copy.id}/copy-diff/")
        self.assertEqual(res.status_code, 200, res.content)
        return res.json()

    def test_a_fresh_copy_differs_in_nothing(self):
        copy = make_copy(self.dt, self.s1)
        self.login(self.s1only)
        d = self.diff(copy)
        self.assertEqual(d["local"], [])
        self.assertFalse(d["origin_updated"])
        self.assertTrue(d["same_shape"])
        self.assertEqual(d["origin"]["id"], str(self.dt.id))

    def test_what_the_copy_changed(self):
        copy = make_copy(self.dt, self.s1)
        copy.description = "ours"
        copy.save()
        copy.interface_templates.create(name="Gi1/0/5", type="1000base-t")
        t = copy.interface_templates.get(name="Gi1/0/1")
        t.type = "10gbase-t"
        t.save()
        copy.front_port_templates.get(name="F1").delete()
        self.login(self.s1only)
        d = self.diff(copy)
        keys = {i["key"]: i for i in d["local"]}
        self.assertEqual(keys["field:description"]["after"], "ours")
        self.assertEqual(keys["tpl:interface_templates:Gi1/0/5"]["change"], "added")
        self.assertEqual(keys["tpl:interface_templates:Gi1/0/1"]["attrs"],
                         [{"field": "type", "before": "1000base-t", "after": "10gbase-t"}])
        self.assertEqual(keys["tpl:front_port_templates:F1"]["change"], "removed")
        self.assertFalse(d["origin_updated"])
        self.assertFalse(d["same_shape"])

    def test_origin_updated_since_the_copy(self):
        copy = make_copy(self.dt, self.s1)
        self.dt.description = "new"
        self.dt.save()
        self.dt.interface_templates.create(name="Gi1/0/9")
        self.login(self.s1only)
        d = self.diff(copy)
        self.assertTrue(d["origin_updated"])
        self.assertEqual({i["key"] for i in d["origin_changes"]},
                         {"field:description", "tpl:interface_templates:Gi1/0/9"})
        self.assertEqual(d["local"], [])

    def test_both_sides_changing_one_field_is_a_conflict(self):
        copy = make_copy(self.dt, self.s1)
        copy.description = "ours"
        copy.save()
        self.dt.description = "theirs"
        self.dt.save()
        self.login(self.s1only)
        d = self.diff(copy)
        self.assertEqual([c["key"] for c in d["conflicts"]], ["field:description"])
        self.assertEqual(d["conflicts"][0]["local"], "ours")
        self.assertEqual(d["conflicts"][0]["origin"], "theirs")

    def test_the_diff_reads_a_fixed_number_of_queries(self):
        copy = make_copy(self.dt, self.s1)
        self.login(self.s1only)
        self.diff(copy)
        with CaptureQueriesContext(connection) as small:
            self.diff(copy)
        for n in range(5, 60):
            copy.interface_templates.create(name=f"Gi1/0/{n}")
            self.dt.interface_templates.create(name=f"Gi2/0/{n}")
        with CaptureQueriesContext(connection) as big:
            self.diff(copy)
        self.assertEqual(len(big), len(small))
        self.assertLess(len(small), 90)

    def test_not_a_copy(self):
        self.login(self.hq)
        self.assertEqual(
            self.client.get(f"/api/device-types/{self.dt.id}/copy-diff/").status_code, 400)

    def test_another_sites_copy_is_invisible(self):
        copy = make_copy(self.dt, self.s2)
        self.login(self.s1only)
        self.assertEqual(
            self.client.get(f"/api/device-types/{copy.id}/copy-diff/").status_code, 404)


class PromoteAndMergeTests(_Base):
    def setUp(self):
        super().setUp()
        self.c = make_copy(self.dt, self.s1)

    def merge(self, **body):
        return self.client.post(f"/api/device-types/{self.c.id}/merge/", body, format="json")

    def test_promote_keeps_the_link_to_the_origin(self):
        self.login(self.s1only)
        self.assertEqual(
            self.client.post(f"/api/device-types/{self.c.id}/promote/").status_code, 403)
        self.login(self.hq)
        res = self.client.post(f"/api/device-types/{self.c.id}/promote/")
        self.assertEqual(res.status_code, 200)
        self.c.refresh_from_db()
        self.assertIsNone(self.c.owning_site_id)
        self.assertEqual(self.c.copied_from_id, self.dt.pk)

    def test_site_users_cannot_merge(self):
        self.login(self.s1only)
        self.assertEqual(self.merge(dry_run=True).status_code, 403)

    def test_merge_back_applies_the_copys_changes(self):
        self.c.description = "better"
        self.c.save()
        self.c.interface_templates.create(name="Gi1/0/5", type="1000base-t")
        self.c.interface_templates.filter(name="Gi1/0/4").delete()
        rp = self.c.rear_port_templates.create(name="R2", type="lc", positions=1)
        self.c.front_port_templates.create(name="F2", type="lc", rear_port_template=rp)
        self.login(self.hq)
        preview = self.merge(dry_run=True).json()
        self.assertEqual(len(preview["apply"]), 5)
        self.assertEqual(self.dt.interface_templates.count(), 4)  # nothing written
        res = self.merge()
        self.assertEqual(res.status_code, 200, res.content)
        self.dt.refresh_from_db()
        self.assertEqual(self.dt.description, "better")
        names = set(self.dt.interface_templates.values_list("name", flat=True))
        self.assertIn("Gi1/0/5", names)
        self.assertNotIn("Gi1/0/4", names)
        f2 = self.dt.front_port_templates.get(name="F2")
        self.assertEqual(f2.rear_port_template.device_type_id, self.dt.pk)
        self.c.refresh_from_db()
        d = self.client.get(f"/api/device-types/{self.c.id}/copy-diff/").json()
        self.assertEqual(d["local"], [])
        self.assertFalse(d["origin_updated"])
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_id=str(self.dt.pk), cause=f"Merge of {self.c.name}").exists())

    def test_conflicts_wait_for_a_choice(self):
        self.c.description = "ours"
        self.c.u_height = 2
        self.c.save()
        self.dt.description = "theirs"
        self.dt.save()
        self.login(self.hq)
        res = self.merge()
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["missing"], ["field:description"])
        res = self.merge(choices={"field:description": "origin"})
        self.assertEqual(res.status_code, 200, res.content)
        self.dt.refresh_from_db()
        self.assertEqual((self.dt.description, self.dt.u_height), ("theirs", 2))

    def test_conflict_taken_from_the_copy(self):
        self.c.description = "ours"
        self.c.save()
        self.dt.description = "theirs"
        self.dt.save()
        self.login(self.hq)
        self.assertEqual(self.merge(choices={"field:description": "local"}).status_code, 200)
        self.dt.refresh_from_db()
        self.assertEqual(self.dt.description, "ours")

    def test_merge_moves_devices_and_deletes_the_copy(self):
        dev = Device.objects.create(tenant=self.tenant, name="sw1", site=self.s1,
                                    device_type=self.c)
        materialize_device_components(dev)
        ifaces = set(dev.interfaces.values_list("pk", flat=True))
        self.login(self.hq)
        self.assertEqual(self.merge(delete_copy=True).status_code, 400)
        res = self.merge(move=True, delete_copy=True)
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["moved"], 1)
        dev.refresh_from_db()
        self.assertEqual(dev.device_type_id, self.dt.pk)
        self.assertEqual(set(dev.interfaces.values_list("pk", flat=True)), ifaces)
        self.assertFalse(DeviceType.objects.filter(pk=self.c.pk).exists())


class MoveTests(_Base):
    def setUp(self):
        super().setUp()
        self.c = make_copy(self.dt, self.s1)
        self.d1 = Device.objects.create(tenant=self.tenant, name="sw1", site=self.s1,
                                        device_type=self.dt)
        self.d2 = Device.objects.create(tenant=self.tenant, name="sw2", site=self.s2,
                                        device_type=self.dt)
        for d in (self.d1, self.d2):
            materialize_device_components(d)
        peer = Device.objects.create(tenant=self.tenant, name="peer", site=self.s1)
        self.cable = Cable.objects.create(tenant=self.tenant, label="c1")
        CableTermination.objects.create(cable=self.cable, end="A",
                                        interface=self.d1.interfaces.get(name="Gi1/0/1"))
        CableTermination.objects.create(cable=self.cable, end="B",
                                        interface=Interface.objects.create(device=peer,
                                                                           name="eth0"))

    def move(self, source, target, ids):
        return self.client.post(f"/api/device-types/{source.id}/move-devices/",
                                {"to": str(target.id), "ids": ids}, format="json")

    def test_both_ways_keep_components_and_cables(self):
        before = set(self.d1.interfaces.values_list("pk", flat=True))
        self.login(self.s1only)
        res = self.move(self.dt, self.c, [str(self.d1.id)])
        self.assertEqual(res.status_code, 200, res.content)
        self.d1.refresh_from_db()
        self.assertEqual(self.d1.device_type_id, self.c.pk)
        self.assertEqual(set(self.d1.interfaces.values_list("pk", flat=True)), before)
        self.assertEqual(self.cable.terminations.count(), 2)
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_id=str(self.d1.pk), cause=f"Moved from C9300-48P to {self.c.name}").exists())
        res = self.move(self.c, self.dt, "all")
        self.assertEqual(res.status_code, 200, res.content)
        self.d1.refresh_from_db()
        self.assertEqual(self.d1.device_type_id, self.dt.pk)

    def test_a_site_user_moves_only_their_sites_devices(self):
        self.login(self.s1only)
        res = self.move(self.dt, self.c, [str(self.d1.id), str(self.d2.id)])
        self.assertIn(res.status_code, (400, 403))
        self.d1.refresh_from_db()
        self.assertEqual(self.d1.device_type_id, self.dt.pk)

    def test_a_copy_takes_only_devices_at_its_site(self):
        self.login(self.hq)
        res = self.move(self.dt, self.c, [str(self.d2.id)])
        self.assertEqual(res.status_code, 400)
        self.assertIn("not at site-01", res.json()["detail"])

    def test_refused_once_the_shapes_differ(self):
        self.c.interface_templates.create(name="Gi1/0/5")
        self.login(self.hq)
        res = self.move(self.dt, self.c, [str(self.d1.id)])
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["problems"], [f"Interface: Gi1/0/5 only on {self.c.name}."])

    def test_only_between_a_type_and_its_copy(self):
        other = DeviceType.objects.create(tenant=self.tenant, name="Other")
        self.login(self.hq)
        self.assertEqual(self.move(self.dt, other, [str(self.d1.id)]).status_code, 400)

    def test_a_site_user_cannot_target_another_sites_copy(self):
        c2 = make_copy(self.dt, self.s2)
        self.login(self.s1only)
        res = self.move(self.dt, c2, [str(self.d1.id)])
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["to"], "Choose a type you can see.")

    def test_ids_of_another_type_are_refused(self):
        stray = Device.objects.create(tenant=self.tenant, name="x", site=self.s1)
        self.login(self.hq)
        self.assertEqual(self.move(self.dt, self.c, [str(stray.id)]).status_code, 400)

    def test_modules_move_with_their_components(self):
        mc = make_copy(self.mt, self.s1)
        bay = ModuleBay.objects.create(device=self.d1, name="NM", position="1")
        module = Module.objects.create(device=self.d1, module_bay=bay, module_type=self.mt)
        from api.models import install_module

        install_module(module)
        iface = Interface.objects.get(device=self.d1, module=module)
        self.login(self.s1only)
        res = self.client.post(f"/api/module-types/{self.mt.id}/move-modules/",
                               {"to": str(mc.id), "ids": [str(module.id)]}, format="json")
        self.assertEqual(res.status_code, 200, res.content)
        module.refresh_from_db()
        iface.refresh_from_db()
        self.assertEqual(module.module_type_id, mc.pk)
        self.assertEqual(iface.module_template.module_type_id, mc.pk)


class MembersAndSeparationOffTests(_Base):
    def test_members_lists_what_the_reader_sees_and_may_change(self):
        Device.objects.create(tenant=self.tenant, name="sw1", site=self.s1, device_type=self.dt)
        Device.objects.create(tenant=self.tenant, name="sw2", site=self.s2, device_type=self.dt)
        viewer2 = self._user("v2", sites=[self.s1, self.s2], actions=["view"])
        grant = ObjectPermission.objects.create(name="c1", object_types=["*"],
                                                actions=["change"])
        grant.users.add(viewer2)
        grant.sites.set([self.s1])
        self.login(viewer2)
        rows = self.client.get(f"/api/device-types/{self.dt.id}/members/").json()["results"]
        self.assertEqual({(r["name"], r["can_change"]) for r in rows},
                         {("sw1", True), ("sw2", False)})
        self.login(self.s1only)
        rows = self.client.get(f"/api/device-types/{self.dt.id}/members/").json()["results"]
        self.assertEqual([r["name"] for r in rows], ["sw1"])

    def test_with_separation_off_a_site_limit_still_picks_the_site(self):
        dep = DeploymentSettings.load()
        dep.enhanced_site_separation = False
        dep.save()
        self.login(self.s1only)
        self.assertEqual(self.copy(site=self.s2).status_code, 403)
        res = self.copy(site=self.s1)
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(res.json()["owning_site"]["id"], str(self.s1.id))
