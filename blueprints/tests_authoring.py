"""Blueprint authoring: versions and restore, the builder's parse/dump round
trip, import and export files, and saving a site as a blueprint - with the
tenant fence and view scoping (docs/features/blueprints.md)."""
from __future__ import annotations

import importlib
from unittest import mock

from django.apps import apps as django_apps

from api.models import (
    VLAN,
    Cable,
    CableTermination,
    Device,
    Interface,
    InterfaceTemplate,
    IPAddress,
    Prefix,
    Rack,
)
from audit.models import ChangeLogEntry

from . import capture, files, schema
from .models import Blueprint, BlueprintDeployment, BlueprintVersion
from .tests import BLUEPRINTS, BODY, Base, _derived


class VersionTests(Base):
    def url(self, tail=""):
        return f"{BLUEPRINTS}{self.blueprint.pk}/{tail}"

    def test_every_body_change_keeps_a_version(self):
        self.assertEqual(list(self.blueprint.versions.values_list("version", flat=True)), [1])
        self.ok(self.client.patch(self.url(), {"description": "only text"}, format="json"))
        self.assertEqual(self.blueprint.versions.count(), 1)
        new = BODY.replace("u_height: 42", "u_height: 48")
        self.ok(self.client.patch(self.url(), {"body": new, "version_note": "Taller rack"},
                                  format="json"))
        rows = self.ok(self.client.get(self.url("versions/")))
        self.assertEqual([r["version"] for r in rows], [2, 1])
        self.assertEqual(rows[0]["note"], "Taller rack")
        self.assertEqual(rows[0]["created_by"]["username"], "blueprints-root")
        self.assertTrue(rows[0]["current"])
        self.assertNotIn("body", rows[0])
        one = self.ok(self.client.get(self.url("versions/1/")))
        self.assertEqual(one["body"], BODY)

    def test_diff_and_restore(self):
        new = BODY.replace("u_height: 42", "u_height: 48")
        self.ok(self.client.patch(self.url(), {"body": new}, format="json"))
        d = self.ok(self.client.get(self.url("versions/diff/?from=1&to=2")))
        self.assertEqual((d["added"], d["removed"]), (1, 1))
        self.assertIn("+  - rack: {ref: r1, name: \"{{ code }}-R1\", role: network, u_height: 48}",
                      d["diff"])
        self.assertEqual(self.client.get(self.url("versions/diff/?from=1&to=9")).status_code,
                         404)
        r = self.ok(self.client.post(self.url("versions/1/restore/")))
        self.assertEqual(r["version"], 3)
        self.blueprint.refresh_from_db()
        self.assertEqual(self.blueprint.body, BODY)
        v3 = self.blueprint.versions.get(version=3)
        self.assertEqual(v3.note, "Restored v1")
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_type="blueprints.blueprint", object_id=str(self.blueprint.pk),
            cause="Restored v1").exists())
        # The current body again: nothing to restore.
        self.assertEqual(self.client.post(self.url("versions/3/restore/")).status_code, 400)

    def test_restore_needs_change(self):
        viewer = self.member("bp-viewer", [(["blueprint"], ["view"])])
        self.login(viewer)
        self.ok(self.client.get(self.url("versions/")))
        self.assertEqual(self.client.post(self.url("versions/1/restore/")).status_code, 403)

    def test_other_tenants_see_nothing(self):
        other = self.member("bp-other", [(["blueprint"], ["view", "change"])],
                            tenant=self.other)
        self.login(other, self.other)
        self.assertEqual(self.client.get(self.url("versions/")).status_code, 404)
        self.assertEqual(self.client.post(self.url("versions/1/restore/")).status_code, 404)
        self.assertEqual(self.client.get(self.url("export/")).status_code, 404)

    def test_deployment_names_its_version(self):
        p = self.ok(self.plan())
        dep = self.ok(self.deploy(p["token"]), 201)["deployment"]
        self.assertEqual(dep["version"]["version"], 1)
        rows = self.ok(self.client.get(self.url("versions/")))
        self.assertEqual(rows[0]["deployments"], 1)
        # A body changed behind the versions' back matches no version.
        BlueprintDeployment.objects.filter(pk=dep["id"]).update(body="objects: []\n")
        d = self.ok(self.client.get(f"/api/blueprint-deployments/{dep['id']}/"))
        self.assertIsNone(d["version"])

    def test_migration_keeps_current_and_deployed_bodies(self):
        old = "objects:\n  - vlan: {vid: 5, name: five}\n"
        bp = Blueprint.objects.create(tenant=self.tenant, name="Old", slug="old",
                                      body=BODY, version=3, **_derived(BODY))
        BlueprintVersion.objects.filter(blueprint=bp).delete()
        BlueprintDeployment.objects.create(tenant=self.tenant, blueprint=bp,
                                           blueprint_name="Old", blueprint_version=2,
                                           body=old, site=self.site_a)
        mod = importlib.import_module("blueprints.migrations.0005_blueprint_versions")
        mod.keep_versions(django_apps, None)
        kept = dict(bp.versions.values_list("version", "body"))
        self.assertEqual(kept, {3: BODY, 2: old})
        mod.keep_versions(django_apps, None)  # idempotent
        self.assertEqual(bp.versions.count(), 2)


class BuilderTests(Base):
    def test_kinds_come_from_the_schema(self):
        d = self.ok(self.client.get(f"{BLUEPRINTS}kinds/"))
        self.assertEqual(set(d["kinds"]), set(schema.KINDS))
        self.assertEqual(d["kinds"]["device"]["fields"]["rack"], "ref:rack")
        self.assertEqual(d["kinds"]["device"]["required"], ["name", "device_type", "role"])
        self.assertIn("pattern", d["parameter_keys"]["text"])

    def test_parse_and_dump_round_trip(self):
        doc = self.ok(self.client.post(f"{BLUEPRINTS}parse/", {"body": BODY},
                                       format="json"))["document"]
        self.assertEqual(doc["objects"][0]["rack"]["ref"], "r1")
        out = self.ok(self.client.post(f"{BLUEPRINTS}dump/", {"document": doc},
                                       format="json"))
        self.assertEqual(out["errors"], [])
        self.assertEqual(schema.load(out["body"]), schema.load(BODY))
        self.assertEqual(out["summary"], schema.analyse(BODY)["summary"])

    def test_parse_reports_unreadable_yaml(self):
        d = self.ok(self.client.post(f"{BLUEPRINTS}parse/", {"body": "a: *x"},
                                     format="json"))
        self.assertIsNone(d["document"])
        self.assertTrue(d["error"])

    def test_dump_checks_with_the_server_check(self):
        doc = {"objects": [{"rack": {"ref": "r1"}}]}
        out = self.ok(self.client.post(f"{BLUEPRINTS}dump/", {"document": doc},
                                       format="json"))
        self.assertIn("name is required", out["errors"][0]["message"])
        r = self.client.post(f"{BLUEPRINTS}dump/", {"document": {"widgets": []}},
                             format="json")
        self.assertEqual(r.status_code, 400)

    def test_unknown_entries_survive_the_round_trip(self):
        body = "objects:\n  - gizmo: {colour: red}\n  - vlan: {vid: 5, name: x, hue: 1}\n"
        doc = self.ok(self.client.post(f"{BLUEPRINTS}parse/", {"body": body},
                                       format="json"))["document"]
        out = self.ok(self.client.post(f"{BLUEPRINTS}dump/", {"document": doc},
                                       format="json"))
        self.assertEqual(schema.load(out["body"]), schema.load(body))


class FileTests(Base):
    def test_export_then_import(self):
        self.blueprint.description = "Two switches\nand a rack"
        self.blueprint.save()
        r = self.client.get(f"{BLUEPRINTS}{self.blueprint.pk}/export/")
        self.assertEqual(r.status_code, 200)
        self.assertIn('filename="branch.yaml"', r["Content-Disposition"])
        text = r.content.decode()
        self.assertTrue(text.startswith("# Danbyte blueprint\n# name: Branch\n# version: 1\n"))
        self.assertEqual(schema.analyse(text)["errors"], [])  # pastes as a body
        r = self.client.post(f"{BLUEPRINTS}import/", {"text": text}, format="json")
        self.assertEqual(r.status_code, 400)  # the name is taken
        d = self.ok(self.client.post(f"{BLUEPRINTS}import/",
                                     {"text": text, "name": "Branch copy"}, format="json"), 201)
        made = Blueprint.objects.get(pk=d["id"])
        self.assertEqual(made.body, BODY)
        self.assertEqual(made.description, "Two switches\nand a rack")
        self.assertEqual(made.versions.get().note, "Imported from a file (v1)")
        self.assertTrue(ChangeLogEntry.objects.filter(
            object_id=str(made.pk), cause="Imported from a file").exists())

    def test_import_checks_the_body_and_size(self):
        r = self.client.post(f"{BLUEPRINTS}import/",
                             {"text": "objects:\n  - widget: {}\n", "name": "W"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertIn("body", r.json())
        r = self.client.post(f"{BLUEPRINTS}import/",
                             {"text": "# " + "x" * files.MAX_FILE, "name": "Big"},
                             format="json")
        self.assertEqual(r.status_code, 400)
        r = self.client.post(f"{BLUEPRINTS}import/",
                             {"text": "a: &x [1]\nb: *x\n", "name": "Alias"}, format="json")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Blueprint.objects.count(), 1)

    def test_import_needs_add(self):
        viewer = self.member("bp-viewer2", [(["blueprint"], ["view"])])
        self.login(viewer)
        r = self.client.post(f"{BLUEPRINTS}import/", {"text": BODY, "name": "N"},
                             format="json")
        self.assertEqual(r.status_code, 403)

    def test_header_reading(self):
        f = files.read("# Danbyte blueprint\n# name: A\n# description: one\n#   two\n\nobjects: []\n")
        self.assertEqual((f["name"], f["description"], f["body"]),
                         ("A", "one\ntwo", "objects: []\n"))
        self.assertEqual(files.read("objects: []\n")["name"], "")


def capture_site(self):
    """A site to capture: a rack, two switches cabled together, an extra
    interface, a VLAN, a prefix and two addresses."""
    self.site_a.code = "AMS"
    self.site_a.save(update_fields=["code"])
    self.rack = Rack.objects.create(tenant=self.tenant, site=self.site_a, name="AMS-R1",
                                    role=self.rack_role, u_height=42)
    self.sw1 = Device.objects.create(tenant=self.tenant, site=self.site_a, rack=self.rack,
                                     name="AMS-SW01", device_type=self.dt, role=self.role,
                                     position=1, face="front")
    self.sw2 = Device.objects.create(tenant=self.tenant, site=self.site_a, rack=self.rack,
                                     name="AMS-SW02", device_type=self.dt, role=self.role,
                                     position=2, face="front")
    for d in (self.sw1, self.sw2):
        for t in InterfaceTemplate.objects.filter(device_type=self.dt):
            Interface.objects.get_or_create(device=d, name=t.name,
                                            defaults={"type": t.type})
    self.vlan_if = Interface.objects.create(device=self.sw1, name="Vlan10", type="virtual")
    cable = Cable.objects.create(tenant=self.tenant, type="cat6")
    for end, dev in (("A", self.sw1), ("B", self.sw2)):
        CableTermination.objects.create(
            cable=cable, end=end, interface=dev.interfaces.get(name="Gi1/0/48"))
    self.vlan = VLAN.objects.create(tenant=self.tenant, site=self.site_a, vlan_id=10,
                                    name="AMS-users")
    self.prefix = Prefix.objects.create(tenant=self.tenant, site=self.site_a,
                                        cidr="10.9.0.0/24", vlan=self.vlan)
    IPAddress.objects.filter(prefix=self.prefix).delete()
    IPAddress.objects.create(tenant=self.tenant, prefix=self.prefix,
                             ip_address="10.9.0.10", assigned_interface=self.vlan_if)
    IPAddress.objects.create(tenant=self.tenant, prefix=self.prefix,
                             ip_address="10.9.0.99")
    # Another site's rows never come along.
    Rack.objects.create(tenant=self.tenant, site=self.site_b, name="Spare-R1")


class CaptureTests(Base):
    def setUp(self):
        super().setUp()
        capture_site(self)

    def post(self, include=capture.KINDS, **kw):
        return self.client.post(f"{BLUEPRINTS}capture/", {
            "site_id": str(self.site_a.pk), "include": list(include), **kw}, format="json")

    def test_available_counts(self):
        d = self.ok(self.client.get(f"{BLUEPRINTS}capture/?site={self.site_a.pk}"))
        self.assertEqual(d["counts"], {"rack": 1, "device": 2, "vlan": 1, "prefix": 1,
                                       "interface": 1, "cable": 1, "ip": 1})

    def test_capture_writes_a_body_that_deploys_again(self):
        d = self.ok(self.post())
        self.assertEqual(d["errors"], [])
        self.assertEqual(d["counts"], {"rack": 1, "device": 2, "interface": 1, "cable": 1,
                                       "vlan": 1, "prefix": 1, "ip": 1})
        body = schema.load(d["body"])
        rack = body["objects"][0]["rack"]
        self.assertEqual(rack["name"], "{{ site.short_name }}-R1")
        dev = body["objects"][1]["device"]
        self.assertEqual((dev["name"], dev["device_type"], dev["role"], dev["rack"],
                          dev["position"]),
                         ("{{ site.short_name }}-SW01", "C9300", "access", rack["ref"], 1))
        self.assertEqual(Blueprint.objects.count(), 1)  # nothing saved
        # Deploy it at Berlin, short name BER.
        self.site_b.code = "BER"
        self.site_b.save(update_fields=["code"])
        bp = Blueprint.objects.create(tenant=self.tenant, name="Cap", slug="cap",
                                      body=d["body"], **_derived(d["body"]))
        Prefix.objects.filter(pk=self.prefix.pk).delete()
        target = {"site_id": str(self.site_b.pk), "values": {}}
        p = self.ok(self.plan(blueprint=bp, **target))
        self.assertTrue(p["ok"], p)
        self.ok(self.deploy(p["token"], blueprint=bp, body=target), 201)
        self.assertTrue(Device.objects.filter(name="BER-SW02", site=self.site_b).exists())
        self.assertTrue(Interface.objects.filter(device__name="BER-SW01",
                                                 name="Vlan10").exists())
        self.assertEqual(Cable.objects.count(), 2)

    def test_types_and_roles_as_parameters(self):
        d = self.ok(self.post(include=["device"], as_parameters=True))
        body = schema.load(d["body"])
        self.assertEqual(body["parameters"]["type_c9300"]["object"], "devicetype")
        self.assertEqual(body["parameters"]["role_access"]["object"], "devicerole")
        self.assertEqual(body["objects"][0]["device"]["device_type"], "{{ type_c9300 }}")
        self.assertNotIn("rack", body["objects"][0]["device"])

    def test_only_viewable_rows(self):
        user = self.member("cap-user", [
            (["blueprint"], ["view", "add"]),
            (["site", "rack", "vlan", "prefix", "ipaddress", "interface", "cable"], ["view"]),
        ])
        self.login(user)
        d = self.ok(self.post())
        self.assertNotIn("device", d["counts"])
        self.assertNotIn("cable", d["counts"])
        self.assertEqual(d["counts"]["rack"], 1)

    def test_site_must_be_viewable_and_in_tenant(self):
        self.assertEqual(self.client.post(f"{BLUEPRINTS}capture/", {
            "site_id": str(self.site_x.pk), "include": ["rack"]}, format="json").status_code,
            400)
        user = self.member("cap-nosite", [(["blueprint"], ["view", "add"])])
        self.login(user)
        self.assertEqual(self.post().status_code, 400)

    def test_cap(self):
        with mock.patch.object(schema, "MAX_OBJECTS", 3):
            r = self.post()
        self.assertEqual(r.status_code, 400)
        self.assertIn("at most 3", str(r.json()))

    def test_name_templating_keeps_other_names(self):
        names = capture._Names(self.site_a)
        self.assertEqual(names.template("AMS-SW01"), "{{ site.short_name }}-SW01")
        self.assertEqual(names.template("Amsterdam core"), "{{ site.name }} core")
        self.assertEqual(names.template("AMSTEL-1"), "AMSTEL-1")
        self.assertEqual(names.template("core"), "core")

