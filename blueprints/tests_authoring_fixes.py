"""Regressions for blueprint authoring: version numbers from files and
queries, the builder's dump limits, capture counts and text checks, saves
that take turns, and import's site choice (docs/features/blueprints.md)."""
from __future__ import annotations

from unittest import mock

from django.db import connection
from django.test.utils import CaptureQueriesContext

from api.models import (
    VRF,
    Cable,
    CableTermination,
    Device,
    Interface,
    InterfaceTemplate,
    IPAddress,
    Prefix,
    Rack,
    RackType,
)
from core.models import DeploymentSettings

from . import files, schema, tests_authoring, versions
from .api import BlueprintSerializer
from .models import Blueprint, BlueprintVersion
from .tests import BLUEPRINTS, BODY, Base


class VersionNumberTests(Base):
    def url(self, tail=""):
        return f"{BLUEPRINTS}{self.blueprint.pk}/{tail}"

    def head(self, version):
        return f"# Danbyte blueprint\n# name: N\n# version: {version}\n\n{BODY}"

    def test_file_version_is_ascii_digits_up_to_nine(self):
        self.assertEqual(files.read(self.head("12"))["version"], 12)
        self.assertEqual(files.read(self.head("123456789"))["version"], 123456789)
        for bad in ("\u00b2", "9" * 5000, "1234567890", "\u0663", "-1", "1.0"):
            self.assertIsNone(files.read(self.head(bad))["version"], bad)
        for bad in ("\u00b2", "9" * 5000):
            r = self.client.post(f"{BLUEPRINTS}import/",
                                 {"text": self.head(bad), "name": f"I{len(bad)}"},
                                 format="json")
            self.ok(r, 201)

    def test_diff_query_needs_a_short_ascii_number(self):
        for bad in ("%C2%B2", "1234567890", "9" * 5000, "", "-1"):
            r = self.client.get(self.url(f"versions/diff/?from={bad}&to=1"))
            self.assertEqual(r.status_code, 400, bad)
        self.assertEqual(self.client.get(self.url("versions/diff/?from=1&to=999999999"))
                         .status_code, 404)

    def test_long_version_routes_are_not_found(self):
        long = "9" * 5000
        self.assertEqual(self.client.get(self.url(f"versions/{long}/")).status_code, 404)
        self.assertEqual(self.client.post(self.url(f"versions/{long}/restore/")).status_code,
                         404)
        self.assertEqual(self.client.get(self.url("versions/999999999/")).status_code, 404)


class DumpLimitTests(Base):
    def dump(self, doc):
        return self.client.post(f"{BLUEPRINTS}dump/", {"document": doc}, format="json")

    def test_too_many_objects_or_parameters(self):
        doc = {"objects": [{"rack": {"name": f"r{i}"}} for i in range(schema.MAX_OBJECTS + 1)]}
        r = self.dump(doc)
        self.assertEqual(r.status_code, 400)
        self.assertIn(f"More than {schema.MAX_OBJECTS} objects", str(r.json()))
        params = {f"p{i}": {"type": "text"} for i in range(schema.MAX_PARAMETERS + 1)}
        r = self.dump({"parameters": params, "objects": []})
        self.assertEqual(r.status_code, 400)
        self.assertIn(f"At most {schema.MAX_PARAMETERS} parameters", str(r.json()))

    def test_too_deep(self):
        d = "x"
        for _ in range(200):
            d = {"a": d}
        r = self.dump({"objects": [d]})
        self.assertEqual(r.status_code, 400)
        self.assertIn("Nested deeper than", str(r.json()))

    def test_too_large(self):
        r = self.dump({"objects": [{"rack": {"name": "x" * (files.MAX_DOCUMENT + 1)}}]})
        self.assertEqual(r.status_code, 400)
        self.assertIn("larger than", str(r.json()))

    def test_ordinary_document_still_dumps(self):
        doc = schema.load(BODY)
        d = self.ok(self.dump(doc))
        self.assertEqual(d["errors"], [])
        self.assertEqual(schema.load(d["body"]), doc)

    def test_long_mapping_skips_one_line(self):
        out = files.dump({"objects": [{"rack": {"name": "x" * 80}}, {"rack": {"name": "y"}}]})
        self.assertIn("rack:\n", out)
        self.assertIn("{name: y}", out)


class CaptureFixTests(Base):
    post = tests_authoring.CaptureTests.post

    def setUp(self):
        super().setUp()
        tests_authoring.capture_site(self)

    def captured(self, **kw):
        return self.ok(self.post(**kw))

    def test_cap_is_checked_before_addresses_are_read(self):
        # rack, 2 devices, VLAN and prefix (5), Vlan10 (6), the cable (7);
        # the address makes 8.
        with mock.patch.object(schema, "MAX_OBJECTS", 7), \
                CaptureQueriesContext(connection) as ctx:
            r = self.post()
        self.assertEqual(r.status_code, 400)
        reads = [q["sql"] for q in ctx.captured_queries
                 if 'FROM "api_ipaddress"' in q["sql"] and "COUNT(" not in q["sql"]]
        self.assertEqual(reads, [])

    def test_loose_addresses_are_not_counted_or_read(self):
        IPAddress.objects.bulk_create([
            IPAddress(tenant=self.tenant, prefix=self.prefix, ip_address=f"10.9.0.{i}")
            for i in range(100, 140)])
        d = self.ok(self.client.get(f"{BLUEPRINTS}capture/?site={self.site_a.pk}"))
        self.assertEqual(d["counts"]["ip"], 1)
        with mock.patch.object(schema, "MAX_OBJECTS", 8):
            self.assertEqual(self.captured()["counts"]["ip"], 1)

    def test_available_reads_counts_only(self):
        with CaptureQueriesContext(connection) as ctx:
            self.ok(self.client.get(f"{BLUEPRINTS}capture/?site={self.site_a.pk}"))
        for table in ("api_interface", "api_ipaddress", "api_cable", "api_device"):
            reads = [q["sql"] for q in ctx.captured_queries
                     if f'FROM "{table}"' in q["sql"].split("WHERE")[0]
                     and "COUNT(" not in q["sql"]]
            self.assertEqual(reads, [], table)

    def test_device_type_model_with_braces_leaves_the_device_out(self):
        self.dt.model = "C{{ site.name }}"
        self.dt.save(update_fields=["model"])
        d = self.captured(include=["device"])
        self.assertNotIn("device", d["counts"])
        self.assertTrue(any("type's model" in n for n in d["notes"]), d["notes"])
        d = self.captured(include=["device"], as_parameters=True)
        self.assertNotIn("device", d["counts"])

    def test_rack_type_name_with_braces_is_left_out(self):
        rt = RackType.objects.create(tenant=self.tenant, name="R{{ x }}")
        Rack.objects.filter(pk=self.rack.pk).update(rack_type=rt)
        d = self.captured(include=["rack"])
        rack = schema.load(d["body"])["objects"][0]["rack"]
        self.assertNotIn("rack_type", rack)
        self.assertTrue(any("rack type" in n for n in d["notes"]), d["notes"])

    def test_vrf_name_with_braces_is_left_out(self):
        vrf = VRF.objects.create(tenant=self.tenant, name="V{{ x }}")
        Prefix.objects.filter(pk=self.prefix.pk).update(vrf=vrf)
        d = self.captured(include=["prefix"])
        self.assertNotIn("vrf", schema.load(d["body"])["objects"][0]["prefix"])
        self.assertTrue(any("VRF's name" in n for n in d["notes"]), d["notes"])

    def test_vrf_comes_along_only_when_viewable(self):
        vrf = VRF.objects.create(tenant=self.tenant, name="Blue")
        Prefix.objects.filter(pk=self.prefix.pk).update(vrf=vrf)
        self.assertEqual(
            schema.load(self.captured(include=["prefix"])["body"])["objects"][0]["prefix"]
            ["vrf"], "Blue")
        user = self.member("cap-novrf", [
            (["blueprint"], ["view", "add"]), (["site", "prefix"], ["view"])])
        self.login(user)
        d = self.captured(include=["prefix"])
        self.assertNotIn("vrf", schema.load(d["body"])["objects"][0]["prefix"])
        self.assertTrue(any("VRF is not one you can view" in n for n in d["notes"]))

    def test_cable_port_name_with_braces_leaves_the_cable_out(self):
        InterfaceTemplate.objects.create(device_type=self.dt, name="P{{1}}", type="10gbase-x-sfpp")
        cable = Cable.objects.create(tenant=self.tenant, type="cat6")
        for end, dev in (("A", self.sw1), ("B", self.sw2)):
            iface = Interface.objects.create(device=dev, name="P{{1}}", type="10gbase-x-sfpp")
            CableTermination.objects.create(cable=cable, end=end, interface=iface)
        d = self.captured(include=["device", "cable"])
        self.assertEqual(d["counts"]["cable"], 1)
        self.assertTrue(any(n.startswith("Cable ") for n in d["notes"]), d["notes"])

    def test_cable_off_the_captured_devices_is_noted(self):
        other = Device.objects.create(tenant=self.tenant, site=self.site_b, name="Other",
                                      device_type=self.dt, role=self.role)
        a = Interface.objects.create(device=other, name="X1", type="virtual")
        cable = Cable.objects.create(tenant=self.tenant, type="cat6")
        CableTermination.objects.create(cable=cable, end="A", interface=a)
        CableTermination.objects.create(
            cable=cable, end="B", interface=self.sw1.interfaces.get(name="Gi1/0/1"))
        d = self.captured(include=["device", "cable"])
        self.assertEqual(d["counts"]["cable"], 1)
        self.assertTrue(any("off the captured devices" in n for n in d["notes"]), d["notes"])


class SaveOrderTests(Base):
    def test_record_runs_twice_without_a_second_row(self):
        self.assertIsNone(versions.record(self.blueprint))
        self.assertEqual(BlueprintVersion.objects.filter(blueprint=self.blueprint).count(), 1)

    def test_a_stale_save_raises_the_version_from_the_saved_one(self):
        stale = Blueprint.objects.get(pk=self.blueprint.pk)
        two = BODY.replace("u_height: 42", "u_height: 48")
        self.ok(self.client.patch(f"{BLUEPRINTS}{self.blueprint.pk}/", {"body": two},
                                  format="json"))
        three = BODY.replace("u_height: 42", "u_height: 44")
        ser = BlueprintSerializer(stale, data={"body": three}, partial=True)
        self.assertTrue(ser.is_valid(), ser.errors)
        with mock.patch.object(Blueprint.objects, "select_for_update",
                               wraps=Blueprint.objects.select_for_update) as lock:
            ser.save()
        lock.assert_called()
        self.blueprint.refresh_from_db()
        self.assertEqual(self.blueprint.version, 3)
        kept = dict(self.blueprint.versions.values_list("version", "body"))
        self.assertEqual(kept, {1: BODY, 2: two, 3: three})

    def test_a_stale_text_save_keeps_the_saved_body(self):
        stale = Blueprint.objects.get(pk=self.blueprint.pk)
        two = BODY.replace("u_height: 42", "u_height: 48")
        self.ok(self.client.patch(f"{BLUEPRINTS}{self.blueprint.pk}/", {"body": two},
                                  format="json"))
        ser = BlueprintSerializer(stale, data={"description": "x"}, partial=True)
        self.assertTrue(ser.is_valid(), ser.errors)
        ser.save()
        self.blueprint.refresh_from_db()
        self.assertEqual((self.blueprint.body, self.blueprint.version), (two, 2))

    def test_restore_locks_the_row(self):
        two = BODY.replace("u_height: 42", "u_height: 48")
        self.ok(self.client.patch(f"{BLUEPRINTS}{self.blueprint.pk}/", {"body": two},
                                  format="json"))
        with mock.patch.object(Blueprint.objects, "select_for_update",
                               wraps=Blueprint.objects.select_for_update) as lock:
            r = self.ok(self.client.post(f"{BLUEPRINTS}{self.blueprint.pk}/versions/1/restore/"))
        lock.assert_called()
        self.assertEqual(r["version"], 3)


class ImportSiteTests(Base):
    #: A site editor: changes devices at their sites, adds blueprints.
    SITE_EDITOR = [(["blueprint"], ["view", "add", "change"]), (["site"], ["view"]),
                   (["device"], ["view", "change"])]

    def setUp(self):
        super().setUp()
        dep = DeploymentSettings.load()
        dep.enhanced_site_separation = True
        dep.save()

    def test_multi_site_editor_picks_the_site(self):
        user = self.member("ms", self.SITE_EDITOR, sites=[self.site_a, self.site_b])
        self.login(user)
        r = self.client.post(f"{BLUEPRINTS}import/", {"text": BODY, "name": "MS"},
                             format="json")
        self.assertEqual(r.status_code, 403)
        d = self.ok(self.client.post(f"{BLUEPRINTS}import/", {
            "text": BODY, "name": "MS", "owning_site_id": str(self.site_a.pk)},
            format="json"), 201)
        self.assertEqual(d["owning_site"]["id"], str(self.site_a.pk))

    def test_site_outside_scope_or_tenant_is_refused(self):
        user = self.member("one", self.SITE_EDITOR, sites=[self.site_a])
        self.login(user)
        r = self.client.post(f"{BLUEPRINTS}import/", {
            "text": BODY, "name": "X", "owning_site_id": str(self.site_x.pk)}, format="json")
        self.assertEqual(r.status_code, 400)
        r = self.client.post(f"{BLUEPRINTS}import/", {
            "text": BODY, "name": "B", "owning_site_id": str(self.site_b.pk)}, format="json")
        self.assertIn(r.status_code, (400, 403))
        self.assertFalse(Blueprint.objects.filter(name__in=["X", "B"]).exists())
