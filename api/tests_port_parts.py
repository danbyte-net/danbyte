"""Port parts (#544, api.port_parts): the pack's ``port-parts/index.yaml``
and its models in the checker, the import into a tenant's ``PortPart``
rows, the read API and its rights, and generated models laid out with
them - sizes, pitch, cut faces, anchors, covers and versions."""
from __future__ import annotations

import hashlib
import io
import os
import shutil
import tempfile

import yaml
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import SimpleTestCase

from audit.models import ChangeLogEntry
from auth_api.models import ObjectPermission, UserProfile

from . import model_generated as gen
from . import port_parts
from .model_generated_cases import PARTS
from .model_pack import PackFiles
from .model_pack_check import check_pack
from .models import (
    ConsolePortTemplate,
    Device,
    DeviceType,
    InterfaceTemplate,
    PortPart,
)
from .tests_model_3d import glb
from .tests_model_anchors import _Base, model
from .tests_model_pack_install import PackDir


def part_glb(depth=0.0153, w=0.0141, h=0.0137, cap=False) -> bytes:
    """A port part in its frame: a body behind the opening, a dust cap in
    front of it for an adapter."""
    nodes = [{"name": "PORT-body", "mesh": "Metal", "scale": [w, h, depth],
              "translation": [0, 0, -depth / 2]}]
    if cap:
        nodes.append({"name": "cover:cap", "mesh": "Metal", "scale": [w, h, 0.002],
                      "translation": [0, 0, 0.004]})
    return model(nodes, materials=("Metal",))


def entry(name, file, data, **kw) -> dict:
    out = {"name": name, "file": file, "opening_mm": [14.1, 13.7], "depth_mm": 15.3,
           "pitch_mm": [14.1, 13.7], "leds": [], "port_types": ["1000base-t", "10gbase-t"],
           "comments": "A jack.", "sha256": hashlib.sha256(data).hexdigest()}
    out.update(kw)
    return out


class _PartsPack(PackDir):
    """The checker's clean pack with an rj45 jack and an LC adapter."""

    def __init__(self):
        super().__init__()
        self.rj45 = part_glb()
        self.lc = part_glb(depth=0.021, w=0.0138, h=0.0098, cap=True)
        self.write("port-parts/rj45.glb", self.rj45)
        self.write("port-parts/lc-duplex.glb", self.lc)
        self.entries = [
            entry("rj45", "port-parts/rj45.glb", self.rj45),
            entry("lc-duplex", "port-parts/lc-duplex.glb", self.lc, opening_mm=[13.8, 9.8],
                  depth_mm=21, pitch_mm=[14, 12], port_types=["lc-duplex"]),
        ]
        self.index()

    def index(self, entries=None):
        self.write("port-parts/index.yaml",
                   yaml.safe_dump({"version": 1, "parts": entries or self.entries}))


# ── the index and the checker ───────────────────────────────────────────────

class IndexTests(SimpleTestCase):
    def setUp(self):
        self.data = part_glb()
        self.names = {"port-parts/rj45.glb", "port-parts/sfp.glb"}

    def read(self, *entries):
        return port_parts.read_index(yaml.safe_dump({"version": 1, "parts": list(entries)}),
                                     self.names)

    def test_a_good_entry(self):
        entries, findings = self.read(entry("rj45", "port-parts/rj45.glb", self.data,
                                            seat_mm=[-1.8, 0.09]))
        self.assertEqual(findings, [])
        [e] = entries
        self.assertEqual((e["name"], e["opening_mm"], e["depth_mm"], e["pitch_mm"],
                          e["seat_mm"], e["port_types"]),
                         ("rj45", [14.1, 13.7], 15.3, [14.1, 13.7], [-1.8, 0.09],
                          ["1000base-t", "10gbase-t"]))

    def test_names_unique_and_files_present(self):
        entries, findings = self.read(entry("rj45", "port-parts/rj45.glb", self.data),
                                      entry("rj45", "port-parts/sfp.glb", self.data),
                                      entry("usb-a", "port-parts/usb-a.glb", self.data))
        self.assertEqual([e["name"] for e in entries], ["rj45"])
        self.assertIn(("error", "rj45: named twice."), findings)
        self.assertIn(("error", "usb-a: port-parts/usb-a.glb is not in the pack."), findings)

    def test_insane_sizes_and_bad_fields(self):
        for bad, why in (({"opening_mm": [0, 13]}, "opening_mm"),
                         ({"opening_mm": [14, 500]}, "opening_mm"),
                         ({"depth_mm": -3}, "depth_mm"),
                         ({"pitch_mm": [14]}, "pitch_mm"),
                         ({"sha256": "abc"}, "sha256"),
                         ({"name": "RJ 45"}, "name"),
                         ({"file": "models/rj45.glb"}, "file"),
                         ({"port_types": "1000base-t"}, "port_types")):
            entries, findings = self.read({**entry("rj45", "port-parts/rj45.glb", self.data),
                                           **bad})
            self.assertEqual(entries, [], bad)
            self.assertEqual(findings[-1][0], "error", bad)
            self.assertIn(why, findings[-1][1], bad)

    def test_unknown_types_warn_and_a_claimed_type_goes_to_the_first(self):
        entries, findings = self.read(
            entry("rj45", "port-parts/rj45.glb", self.data,
                  port_types=["1000base-t", "lc-upc-duplex"]),
            entry("sfp", "port-parts/sfp.glb", self.data, port_types=["1000base-t"],
                  pitch_mm=[10, 13.7]))
        self.assertEqual(len(entries), 2)
        self.assertEqual(entries[0]["port_types"], ["1000base-t", "lc-upc-duplex"])
        self.assertEqual([lvl for lvl, _m in findings], ["warning"] * 3)
        msgs = " ".join(m for _l, m in findings)
        self.assertIn("lc-upc-duplex is not a port type Danbyte knows", msgs)
        self.assertIn("port type 1000base-t is also rj45's", msgs)
        self.assertIn("pitch_mm x 10 is smaller than the opening", msgs)

    def test_the_library_polish_types_are_known(self):
        # The 9500 pack's simplex adapters list every polish of their connector.
        self.names |= {"port-parts/lc.glb", "port-parts/sc.glb"}
        entries, findings = self.read(
            entry("lc", "port-parts/lc.glb", self.data,
                  port_types=["lc", "lc-pc", "lc-upc", "lc-apc"]),
            entry("sc", "port-parts/sc.glb", self.data,
                  port_types=["sc", "sc-pc", "sc-upc", "sc-apc"]))
        self.assertEqual(len(entries), 2)
        self.assertEqual(findings, [])
        parts = {e["name"]: {"types": e["port_types"]} for e in entries}
        self.assertEqual(port_parts.part_for(parts, "lc-pc"), "lc")
        self.assertEqual(port_parts.part_for(parts, "sc-upc"), "sc")


class CheckerTests(SimpleTestCase):
    def setUp(self):
        self.p = _PartsPack()

    def tearDown(self):
        self.p.cleanup()

    def check(self):
        files = PackFiles(self.p.root)
        try:
            return check_pack(files)
        finally:
            files.close()

    def msgs(self, rep):
        return [f"{f.level} {f.path}: {f.message}" for f in rep.findings]

    def test_a_pack_with_port_parts_passes_clean(self):
        rep = self.check()
        self.assertTrue(rep.ok, self.msgs(rep))
        self.assertEqual(rep.warnings, 0, self.msgs(rep))
        rows = {p.part: p for p in rep.parts if p.kind == "port-part"}
        self.assertEqual(sorted(rows), ["lc-duplex", "rj45"])
        self.assertEqual(rows["rj45"].triangles, 1)

    def test_a_bad_sha_is_an_error(self):
        self.p.entries[0]["sha256"] = "0" * 64
        self.p.index()
        rep = self.check()
        self.assertFalse(rep.ok)
        self.assertTrue(any(m.startswith("error port-parts/rj45.glb: sha256 in the index is "
                                         "000000000000") for m in self.msgs(rep)),
                        self.msgs(rep))

    def test_an_unknown_type_warns(self):
        self.p.entries[1]["port_types"] = ["lc-duplex", "lc-upc-duplex"]
        self.p.index()
        rep = self.check()
        self.assertTrue(rep.ok)
        self.assertIn("warning port-parts/index.yaml: lc-duplex: port_types lc-upc-duplex is "
                      "not a port type Danbyte knows; no port takes it for now.", self.msgs(rep))

    def test_a_crafted_model_is_refused(self):
        bad = glb({"asset": {"version": "2.0"}, "buffers": [{"uri": "file:///etc/passwd"}]})
        self.p.write("port-parts/rj45.glb", bad)
        self.p.entries[0]["sha256"] = hashlib.sha256(bad).hexdigest()
        self.p.index()
        rep = self.check()
        self.assertIn("error port-parts/rj45.glb: The model refers to external files. Export "
                      "it as one self-contained .glb.", self.msgs(rep))

    def test_a_part_no_entry_names_and_a_missing_index(self):
        self.p.write("port-parts/usb-c.glb", part_glb())
        rep = self.check()
        self.assertIn("warning port-parts/usb-c.glb: No port-parts/index.yaml entry names "
                      "this part.", self.msgs(rep))
        self.assertFalse(any("No YAML names" in m for m in self.msgs(rep)))
        os.remove(os.path.join(self.p.root, "port-parts/index.yaml"))
        rep = self.check()
        self.assertIn("error port-parts/index.yaml: port-parts/ has no index.yaml.",
                      self.msgs(rep))

    def test_a_part_out_of_its_frame_warns(self):
        mm = part_glb(depth=15.3, w=14.1, h=13.7)
        self.p.write("port-parts/rj45.glb", mm)
        self.p.entries[0]["sha256"] = hashlib.sha256(mm).hexdigest()
        self.p.index()
        rep = self.check()
        self.assertTrue(any("parts are in metres" in m for m in self.msgs(rep)), self.msgs(rep))


# ── the import ──────────────────────────────────────────────────────────────

class ImportTests(_Base):
    def setUp(self):
        super().setUp()
        self.p = _PartsPack()

    def tearDown(self):
        self.p.cleanup()
        super().tearDown()

    def run_import(self, *extra, tenant="t") -> str:
        out = io.StringIO()
        call_command("import_model_pack", self.p.root, "--tenant", tenant, *extra, stdout=out)
        return out.getvalue()

    def test_dry_run_keeps_nothing(self):
        out = self.run_import()
        self.assertIn("port part rj45: created (port-parts/rj45.glb)", out)
        self.assertIn("  - 14.1 x 13.7 mm, 1 triangles, for 1000base-t, 10gbase-t.", out)
        self.assertFalse(PortPart.objects.exists())

    def test_apply_creates_then_updates_by_name(self):
        self.run_import("--apply")
        rj = PortPart.objects.get(tenant=self.tenant, name="rj45")
        lc = PortPart.objects.get(tenant=self.tenant, name="lc-duplex")
        self.assertEqual((rj.opening_mm, rj.depth_mm, rj.pitch_mm, rj.port_types, rj.covers),
                         ([14.1, 13.7], 15.3, [14.1, 13.7], ["1000base-t", "10gbase-t"], []))
        self.assertEqual(lc.covers, ["cap"])
        self.assertEqual(rj.pack_import, {"pack": {"name": "Acme test", "version": "1.1.0",
                                                   "id": "acme-test"},
                                          "file": "port-parts/rj45.glb"})
        with rj.model_3d.open("rb") as fh:
            self.assertEqual(fh.read(), self.p.rj45)
        self.assertTrue(ChangeLogEntry.objects.filter(object_repr="rj45").exists())
        file_name = rj.model_3d.name
        # Re-imported: matched by name, its facts follow the index; the same
        # model is not stored again.
        self.p.entries[0]["pitch_mm"] = [15.5, 14]
        self.p.index()
        out = self.run_import("--apply")
        self.assertIn("port part rj45: matched", out)
        rj2 = PortPart.objects.get(tenant=self.tenant, name="rj45")
        self.assertEqual((rj2.pk, rj2.pitch_mm, rj2.model_3d.name),
                         (rj.pk, [15.5, 14], file_name))
        # A new model replaces the file.
        new = part_glb(depth=0.016)
        self.p.write("port-parts/rj45.glb", new)
        self.p.entries[0]["sha256"] = hashlib.sha256(new).hexdigest()
        self.p.index()
        self.run_import("--apply")
        rj3 = PortPart.objects.get(pk=rj.pk)
        self.assertNotEqual(rj3.model_3d.name, file_name)
        self.assertEqual(PortPart.objects.filter(tenant=self.tenant).count(), 2)
        self.assertFalse(PortPart.objects.filter(tenant=self.other).exists())

    def test_a_pack_without_port_parts_leaves_them(self):
        self.run_import("--apply")
        shutil.rmtree(os.path.join(self.p.root, "port-parts"))
        out = self.run_import("--apply")
        self.assertNotIn("port part", out)
        self.assertEqual(PortPart.objects.filter(tenant=self.tenant).count(), 2)

    def test_a_bad_part_is_an_error_row_and_the_rest_import(self):
        self.p.entries[0]["sha256"] = "1" * 64
        self.p.index()
        out = self.run_import("--apply")
        self.assertIn("port part rj45: error", out)
        self.assertEqual(list(PortPart.objects.values_list("name", flat=True)), ["lc-duplex"])

    def test_other_tenants_import_their_own(self):
        self.run_import("--apply")
        self.run_import("--apply", tenant="other")
        self.assertEqual(PortPart.objects.filter(tenant=self.other).count(), 2)
        self.assertEqual(PortPart.objects.filter(tenant=self.tenant).count(), 2)


# ── the API ─────────────────────────────────────────────────────────────────

def make_part(tenant, name):
    from django.core.files.base import ContentFile

    data = part_glb()
    p = PortPart(tenant=tenant, name=name, opening_mm=[14.1, 13.7], depth_mm=15.3,
                 pitch_mm=[14.1, 13.7], port_types=["1000base-t"],
                 sha256=hashlib.sha256(data).hexdigest())
    p.model_3d.save("model.glb", ContentFile(data), save=False)
    p.save()
    return p


class ApiTests(_Base):
    def setUp(self):
        super().setUp()
        self.rj = make_part(self.tenant, "rj45")
        self.theirs = make_part(self.other, "sfp")

    def _reader(self, types):
        user = User.objects.create_user("u", password="x")
        UserProfile.objects.create(user=user).tenants.add(self.tenant)
        grant = ObjectPermission.objects.create(name="r", object_types=types, actions=["view"])
        grant.users.add(user)
        grant.tenants.add(self.tenant)
        self._login(user)

    def test_list_and_detail_are_the_tenants(self):
        res = self.client.get("/api/port-parts/")
        self.assertEqual(res.status_code, 200, res.content)
        rows = res.json()["results"]
        self.assertEqual([r["name"] for r in rows], ["rj45"])
        self.assertEqual(rows[0]["seat_mm"], [-1.8, 0.09])
        self.assertEqual(rows[0]["model_url"],
                         f"/api/port-parts/{self.rj.pk}/model/?v={self.rj.sha256[:12]}")
        self.assertEqual(self.client.get(f"/api/port-parts/{self.theirs.pk}/").status_code, 404)
        self.assertEqual(self.client.get(
            "/api/port-parts/?port_type=10gbase-t").json()["results"], [])
        res = self.client.get(f"/api/port-parts/{self.rj.pk}/model/")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(b"".join(res.streaming_content), part_glb())
        self.assertEqual(self.client.get(f"/api/port-parts/{self.theirs.pk}/model/").status_code,
                         404)

    def test_read_only(self):
        self.assertEqual(self.client.delete(f"/api/port-parts/{self.rj.pk}/").status_code, 405)
        self.assertEqual(self.client.post("/api/port-parts/", {}).status_code, 405)

    def test_a_device_type_reader_reads_them(self):
        self._reader(["devicetype"])
        self.assertEqual(self.client.get("/api/port-parts/").status_code, 200)
        self.assertEqual(self.client.get(f"/api/port-parts/{self.rj.pk}/model/").status_code,
                         200)

    def test_without_type_view_only_through_the_device(self):
        dev = Device.objects.create(tenant=self.tenant, name="d1", device_type=self.dt,
                                    site=self.site)
        self._reader(["device"])
        self.assertEqual(self.client.get("/api/port-parts/").status_code, 403)
        self.assertEqual(self.client.get(f"/api/port-parts/{self.rj.pk}/model/").status_code,
                         403)
        res = self.client.get(f"/api/devices/{dev.pk}/port-part/{self.rj.pk}/")
        self.assertEqual(res.status_code, 200)
        res = self.client.get(f"/api/devices/{dev.pk}/port-part/{self.theirs.pk}/")
        self.assertEqual(res.status_code, 404)

    def test_a_module_type_reader_gets_the_model(self):
        self._reader(["moduletype"])
        self.assertEqual(self.client.get("/api/port-parts/").status_code, 403)
        self.assertEqual(self.client.get(f"/api/port-parts/{self.rj.pk}/model/").status_code,
                         200)


# ── generated models with port parts ────────────────────────────────────────

def _ports(kind, n, type_, face="front", fmt="{}"):
    return [{"kind": kind, "name": fmt.format(i + 1), "type": type_, "face": face,
             "mgmt": False} for i in range(n)]


def _spec(ports=(), bays=(), **kw):
    spec = {"kind": "device", "u": 1, "rack_width": "full", "width_mm": None,
            "height_mm": None, "depth_mm": None, "ears": None, "ear_mm": None,
            "ports": list(ports), "bays": [{"name": b, "position": p} for b, p in bays]}
    spec.update(kw)
    return spec


SWITCH = _spec(_ports("interface", 24, "1000base-t", fmt="Gi1/0/{}")
               + _ports("interface", 4, "10gbase-x-sfpp", fmt="Te1/1/{}")
               + _ports("console-port", 1, "rj-45", fmt="con{}"))


class LayoutTests(SimpleTestCase):
    def test_ports_take_their_part_at_its_size_and_pitch(self):
        doc = gen.layout(SWITCH, None, PARTS)
        gi = [doc["ports"][f"Gi1/0/{i}"] for i in range(1, 25)]
        te = [doc["ports"][f"Te1/1/{i}"] for i in range(1, 5)]
        self.assertTrue(all(p["part"] == "rj45" for p in gi))
        self.assertTrue(all(p["part"] == "sfp" for p in te))
        # No part for the console's rj-45 type here: drawn as before.
        self.assertNotIn("part", doc["ports"]["con1"])
        self.assertEqual(gi[0]["s"], [0.0141, 0.0137])
        self.assertEqual(te[0]["s"], [0.01415, 0.0095])
        # Columns at the jack's 14.1 mm pitch, rows at 13.7 mm (1 over 2).
        self.assertAlmostEqual(abs(gi[0]["c"][0] - gi[2]["c"][0]), 0.0141, places=6)
        self.assertAlmostEqual(gi[0]["c"][1] - gi[1]["c"][1], 0.0137, places=6)
        self.assertAlmostEqual(abs(te[0]["c"][0] - te[1]["c"][0]), 0.01424, places=6)
        self.assertEqual(sorted(doc["parts"]), ["rj45", "sfp"])
        self.assertEqual(doc["parts"]["rj45"], {"id": PARTS["rj45"]["id"],
                                                "sha256": PARTS["rj45"]["sha256"],
                                                "covers": []})

    def test_anchors_seat_plugs_and_the_lower_row_turns_over(self):
        doc = gen.layout(SWITCH, None, PARTS)
        top, low = doc["ports"]["Gi1/0/1"], doc["ports"]["Gi1/0/2"]
        # On the front face (z = 0, facing -Z) the frame is a scan's: X = up
        # x out, so -X; the lower row's part turned 180 degrees.
        self.assertEqual((top["n"], top["u"], top["v"]),
                         ([0.0, 0.0, -1.0], [-1.0, 0.0, 0.0], [0.0, 1.0, 0.0]))
        self.assertEqual((low["u"], low["v"]), ([1.0, 0.0, 0.0], [0.0, -1.0, 0.0]))
        # The RJ45 plug seats 1.8 mm behind the face and 0.09 mm up; an SFP
        # 0.7 mm behind.
        self.assertEqual(top["c"][2], 0.0)
        self.assertAlmostEqual(top["p"][2], 0.0018, places=6)
        self.assertAlmostEqual(top["p"][1] - top["c"][1], 0.00009, places=6)
        self.assertAlmostEqual(low["p"][1] - low["c"][1], -0.00009, places=6)
        self.assertAlmostEqual(doc["ports"]["Te1/1/1"]["p"][2], 0.0007, places=6)
        a = gen.anchors(doc)
        self.assertEqual(a["ports"]["Gi1/0/1"]["p"], top["p"])
        self.assertEqual(a["port_covers"], {})

    def test_the_face_is_cut_for_every_part(self):
        doc = gen.layout(SWITCH, None, PARTS)
        # No box on the front face plate (z from 0 into the body) covers a
        # part's opening; the console's housing is still drawn.
        plate = [b for b in doc["boxes"] if b[0] == "body" and b[3] == 0.0]
        self.assertTrue(plate)
        for name, p in doc["ports"].items():
            if "part" not in p:
                continue
            x, y = p["c"][0], p["c"][1]
            for b in plate:
                inside = b[1] + 1e-6 < x < b[4] - 1e-6 and b[2] + 1e-6 < y < b[5] - 1e-6
                self.assertFalse(inside, (name, b))
        rims = [b for b in doc["boxes"] if b[0] == "rim_dark"]
        self.assertEqual(len(rims), 1)
        # The walls and plates still close the body's box.
        self.assertEqual(doc["box"][1][2], gen.layout(SWITCH)["box"][1][2])

    def test_adapters_with_caps_get_port_covers(self):
        doc = gen.layout(_spec(_ports("front-port", 12, "lc-duplex")), None, PARTS)
        self.assertEqual(doc["parts"]["lc-duplex"]["covers"], ["cap"])
        self.assertEqual(sorted(gen.anchors(doc)["port_covers"]),
                         sorted(str(i) for i in range(1, 13)))
        # The collar stands 8.12 mm proud: the box holds it.
        self.assertAlmostEqual(doc["box"][0][2], -0.00812, places=6)
        # A fibre plug seats at the collar's end, 4.5 mm proud.
        self.assertAlmostEqual(doc["ports"]["1"]["p"][2], -0.0045, places=6)

    def test_without_a_fitting_part_the_boxes_stay(self):
        plain = gen.layout(SWITCH)
        self.assertEqual(gen.layout(SWITCH, None, {}), plain)
        self.assertNotIn("parts", plain)
        doc = gen.layout(SWITCH, None, {"usb": {**PARTS["rj45"], "types": ["usb-a"]}})
        self.assertNotIn("parts", doc)
        self.assertEqual(doc["boxes"], plain["boxes"])

    def test_a_part_change_moves_the_version(self):
        a = gen.version(gen.layout(SWITCH, None, PARTS))
        changed = {**PARTS, "rj45": {**PARTS["rj45"], "sha256": "d" * 64}}
        self.assertNotEqual(gen.version(gen.layout(SWITCH, None, changed)), a)
        self.assertEqual(gen.version(gen.layout(SWITCH, None, PARTS)), a)


class GeneratedWithPartsTests(_Base):
    """A tenant's parts reach its generated models: served with their URLs,
    and a part's change lays them out afresh."""

    def setUp(self):
        super().setUp()
        self.sw = DeviceType.objects.create(tenant=self.tenant, name="SW", u_height=1,
                                            manufacturer=self.mfr, model_3d_generate=True)
        for i in range(1, 5):
            InterfaceTemplate.objects.create(device_type=self.sw, name=f"Gi1/0/{i}",
                                             type="1000base-t")
        ConsolePortTemplate.objects.create(device_type=self.sw, name="con0", type="rj-45")
        with self.captureOnCommitCallbacks(execute=True):
            self.rj = make_part(self.tenant, "rj45")
            make_part(self.other, "rj45-theirs")

    def test_the_layout_places_the_tenants_part(self):
        built = gen.generated(self.sw)
        self.assertEqual(sorted(built["doc"]["parts"]), ["rj45"])
        self.assertEqual(built["doc"]["parts"]["rj45"]["id"], str(self.rj.pk))
        res = self.client.get(f"/api/device-types/{self.sw.id}/model-generated/")
        self.assertEqual(res.json()["parts"]["rj45"]["url"],
                         f"/api/port-parts/{self.rj.pk}/model/?v={self.rj.sha256[:12]}")
        dev = Device.objects.create(tenant=self.tenant, name="sw1", device_type=self.sw,
                                    site=self.site)
        res = self.client.get(f"/api/devices/{dev.id}/model-generated/")
        self.assertEqual(res.json()["parts"]["rj45"]["url"],
                         f"/api/devices/{dev.id}/port-part/{self.rj.pk}/?v="
                         f"{self.rj.sha256[:12]}")

    def test_a_part_change_bumps_the_version(self):
        from unittest import mock

        old = gen.generated(self.sw)
        other_worker = dict(gen._MEMO)
        with self.captureOnCommitCallbacks(execute=True):
            PortPart.objects.filter(pk=self.rj.pk).update(sha256="e" * 64)
            PortPart.objects.get(pk=self.rj.pk).save()
        with mock.patch.object(gen, "_MEMO", other_worker):
            new = gen.generated(self.sw)
        self.assertNotEqual(new["version"], old["version"])
        self.assertEqual(new["doc"]["parts"]["rj45"]["sha256"], "e" * 64)
        url = gen.type_url(self.sw)
        self.assertTrue(url.endswith(f"v={new['version']}"))
        with self.captureOnCommitCallbacks(execute=True):
            PortPart.objects.filter(pk=self.rj.pk).delete()
        self.assertNotIn("parts", gen.generated(self.sw)["doc"])


class CapCoverTests(_Base):
    """A generated fibre panel's dust caps are port covers: a patched port's
    cap hides."""

    def test_a_cabled_front_port_hides_its_cap(self):
        from .models import (
            Cable,
            CableTermination,
            FrontPort,
            FrontPortTemplate,
            RearPortTemplate,
            materialize_device_components,
        )

        panel = DeviceType.objects.create(tenant=self.tenant, name="FP", u_height=1,
                                          manufacturer=self.mfr, model_3d_generate=True)
        for i in range(1, 4):
            rp = RearPortTemplate.objects.create(device_type=panel, name=f"R{i}",
                                                 type="lc-duplex")
            FrontPortTemplate.objects.create(device_type=panel, name=str(i), type="lc-duplex",
                                             rear_port_template=rp)
        with self.captureOnCommitCallbacks(execute=True):
            lc = make_part(self.tenant, "lc-duplex")
            PortPart.objects.filter(pk=lc.pk).update(port_types=["lc-duplex"], covers=["cap"])
            PortPart.objects.get(pk=lc.pk).save()
        dev = Device.objects.create(tenant=self.tenant, name="fp1", device_type=panel,
                                    site=self.site)
        materialize_device_components(dev)
        anchors = gen.generated(panel)["anchors"]
        self.assertEqual(sorted(anchors["port_covers"]),
                         ["1", "2", "3", "R1", "R2", "R3"])
        cable = Cable.objects.create(tenant=self.tenant, type="smf")
        CableTermination.objects.create(cable=cable, end="A",
                                        front_port=FrontPort.objects.get(device=dev, name="2"))
        res = self.client.get("/api/device-leds/", {"devices": str(dev.id)})
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(res.json()["devices"][str(dev.id)]["covers"], ["2"])


class PackInstallCarriesPartsTests(_Base):
    """The in-app installer imports through api.model_pack.import_pack:
    a pack's port parts come with it."""

    def test_import_pack_returns_port_part_rows(self):
        from .model_pack import import_pack

        p = _PartsPack()
        try:
            files = PackFiles(p.zip(os.path.join(tempfile.mkdtemp(), "p.zip")))
            try:
                result = import_pack(self.tenant, files, dry_run=False)
            finally:
                files.close()
        finally:
            p.cleanup()
        rows = [t for t in result.types if t.kind == "port-part"]
        self.assertEqual(sorted((t.name, t.action) for t in rows),
                         [("lc-duplex", "created"), ("rj45", "created")])
        self.assertEqual(PortPart.objects.filter(tenant=self.tenant).count(), 2)
