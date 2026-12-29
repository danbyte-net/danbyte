"""Views with moving parts (api.model_views, api.model_clips): the YAML, the
``part:`` nodes in the scan, the pack checks, the import and what the viewer
is offered. The model is api.tests_moving_model."""
from __future__ import annotations

import copy
import json
import math
import shutil
import struct
import tempfile
from unittest import mock

import yaml
from django.core.exceptions import ValidationError
from django.test import SimpleTestCase, override_settings

from . import meshopt, model_clips, model_views
from . import tests_moving_model as sample
from .model_3d import check_budget, validate_glb
from .model_anchors import apply_point, port_doc, scan
from .model_pack_check import check_source
from .models import Device, DeviceType, materialize_device_components
from .tests_model_anchors import _Base, chassis


def views_of(text: str) -> list:
    return yaml.safe_load("x:\n" + text)["x"]["views"]


class ReadViewsTests(SimpleTestCase):
    GOOD = {"id": "mid-bay", "name": "Mid bay", "camera": "front",
            "move": [{"part": "Mid Bay", "turn": 28}]}

    def bad(self, text, **change):
        view = {**copy.deepcopy(self.GOOD), **change}
        views, notes = model_views.read_views([{k: v for k, v in view.items() if v is not None}])
        self.assertEqual(views, [], change)
        self.assertIn(text, " ".join(notes))

    def test_a_good_list(self):
        views, notes = model_views.read_views(views_of(sample.VIEWS + sample.PLAY))
        self.assertEqual(notes, [])
        self.assertEqual([v["id"] for v in views], ["mid-bay", "lid", "play"])
        self.assertEqual(views[0], {
            "id": "mid-bay", "name": "Mid bay", "camera": "front-high", "look_at": "Mid Bay",
            "pull_out_mm": 440.0,
            "move": [{"part": "Lid", "slide": 250.0, "hide": True},
                     {"part": "Mid Bay", "turn": 28.0, "step": 2}]})

    def test_none(self):
        self.assertEqual(model_views.read_views(None), ([], []))

    def test_what_is_refused(self):
        self.bad("unknown key: zoom", zoom=2)
        self.bad("the id may have", id="Mid Bay")
        self.bad("needs a name", name="")
        self.bad("camera 'below'", camera="below")
        self.bad("look_at 'Mid Bay'", look_at="Mid Bay")
        self.bad("pull_out_mm", pull_out_mm=0)
        self.bad("needs 'lid'", needs="lid")
        self.bad("needs move or play", move=None)
        self.bad("needs move or play", play="Open")
        for move, text in (
            ({"part": "A", "spin": 3, "turn": 1}, "unknown key in move: spin"),
            ({"turn": 3}, "has no part"),
            ({"part": "A", "turn": 3, "slide": 4}, "turn and slide together"),
            ({"part": "A", "turn": 0}, "turn 0"),
            ({"part": "A", "turn": float("nan")}, "turn nan"),
            ({"part": "A", "slide": 99999}, "slide 99999"),
            ({"part": "A"}, "needs turn, slide or hide"),
            ({"part": "A", "turn": 1, "then": "fold"}, "then 'fold'"),
            ({"part": "A", "turn": 1, "step": 5}, "step 5"),
        ):
            self.bad(text, move=[move])
        self.bad("in move twice", move=[{"part": "A", "turn": 1}, {"part": "A", "hide": True}])

    def test_the_same_id_twice_and_too_many(self):
        views, notes = model_views.read_views([self.GOOD, self.GOOD])
        self.assertEqual(len(views), 1)
        self.assertIn("twice", notes[0])
        many = [{**self.GOOD, "id": f"v{i}"} for i in range(9)]
        views, notes = model_views.read_views(many)
        self.assertEqual(len(views), 8)
        self.assertIn("9 views", notes[0])


class ScanTests(SimpleTestCase):
    def scan(self, data):
        return scan(validate_glb(data))

    def test_the_parts_their_axes_and_what_is_in_them(self):
        a, warnings = self.scan(sample.chassis())
        self.assertEqual(warnings, [])
        self.assertEqual(set(a["parts"]), {"Lid", "Mid Bay"})
        # An empty's arrow is its local +Y: Blender's +Z after the export.
        self.assertEqual(a["parts"]["Mid Bay"]["axis"], {"p": sample.AXIS, "d": [-1, 0, 0]})
        self.assertEqual(a["parts"]["Lid"]["axis"]["d"], [0, 0, -1])
        self.assertEqual({b for b, r in a["bays"].items() if r.get("part") == "Mid Bay"},
                         {"Drive 12", "Drive 13", "Drive 14", "Drive 15"})
        self.assertNotIn("part", a["bays"]["Drive 0"])
        self.assertEqual(a["ports"]["Mid"]["part"], "Mid Bay")
        self.assertEqual(a["leds"]["MID"]["part"], "Mid Bay")
        self.assertEqual(set(a["view_points"]), {"lid"})
        self.assertLess(a["view_points"]["lid"]["d"][1], 0)

    def test_a_part_in_a_part(self):
        def edit(g):
            cage = next(i for i, n in enumerate(g.nodes) if n.get("name") == "part:Mid Bay")
            door = g.node("part:Door", cage)
            g.node("bay:Behind", door)

        a, _ = self.scan(sample.chassis(edit=edit))
        self.assertEqual(a["parts"]["Door"]["part"], "Mid Bay")
        self.assertEqual(a["bays"]["Behind"]["part"], "Door")

    def test_a_model_without_parts_is_scanned_as_before(self):
        a, _ = self.scan(chassis())
        self.assertEqual(set(a), {"v", "box", "bays", "empties", "ports", "leds",
                                  "port_covers"})

    def test_ports_name_their_part(self):
        class Owner:
            model_anchors = self.scan(sample.chassis())[0]
            model_3d_up, model_3d_front = "y", "+z"

        mod = {"ports": {"X": {"node": 0, "p": [0, 0, 0], "n": [0, 0, 1]}}}
        doc = port_doc(Owner(), [("Drive 12", lambda n: "in 12", mod),
                                 ("Drive 0", lambda n: "in 0", mod)])
        self.assertEqual({p["name"]: p.get("part") for p in doc["ports"]},
                         {"Gi1": None, "Mid": "Mid Bay", "in 12": "Mid Bay", "in 0": None})

    def test_the_movement(self):
        up = model_views.moved({"turn": 90}, {"p": [0, 1, 0], "d": [-1, 0, 0]})
        # Right-handed about -X: what is in front of the axis comes up.
        for got, want in zip(apply_point(up, [0, 1, 2]), [0, 3, 0], strict=True):
            self.assertAlmostEqual(got, want)
        back = model_views.moved({"slide": 250}, {"p": [0, 0, 0], "d": [0, 0, -1]})
        self.assertEqual(apply_point(back, [1, 1, 1]), [1, 1, 0.75])


class PackCheckTests(SimpleTestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)

    def check(self, **kw):
        rep = check_source(sample.write(self.root, **kw))
        return rep, {lvl: "\n".join(f.message for f in rep.findings if f.level == lvl)
                     for lvl in ("error", "warning")}

    def error(self, text, **kw):
        _rep, got = self.check(**kw)
        self.assertIn(text, got["error"])

    def warns(self, text, **kw):
        rep, got = self.check(**kw)
        self.assertEqual(got["error"], "")
        self.assertIn(text, got["warning"])

    def test_the_sample_is_clean(self):
        rep, got = self.check()
        self.assertEqual((got["error"], got["warning"]), ("", ""))

    def test_a_part_that_is_not_there(self):
        self.error("view mid-bay: the model has no part:Mid Tray.",
                   views=sample.VIEWS.replace("part: Mid Bay", "part: Mid Tray"))
        self.error("the model has no part:Tray",
                   views=sample.VIEWS.replace("part:Mid Bay", "part:Tray"))

    def test_a_part_without_an_axis(self):
        self.error("part:Mid Bay has no axis", model=sample.chassis(axis=False),
                   views=sample.VIEWS)

    def test_no_camera(self):
        self.error("needs a camera, or an empty view:rear",
                   views=sample.VIEWS.replace("id: lid", "id: rear"))

    def test_the_form_is_an_error(self):
        self.error("unknown key: zoom",
                   views=sample.VIEWS.replace("name: Lid", "name: Lid\n      zoom: 2"))
        self.error("this id is there twice", views=sample.VIEWS.replace("id: lid", "id: mid-bay"))

    def test_the_inside_file(self):
        needs = sample.VIEWS.replace("name: Lid", "name: Lid\n      needs: inside")
        self.error("needs the inside file", views=needs)
        self.error("inside.glb is not in the pack",
                   views=needs + "  inside: models/Acme/inside.glb\n")
        rep, got = self.check(views=needs + "  inside: models/Acme/inside.glb\n",
                              files={"models/Acme/inside.glb": sample.drive()})
        self.assertEqual(got["error"], "")
        with mock.patch.object(model_views, "INSIDE_BUDGET", (10, 100)):
            _rep, got = self.check(views=needs + "  inside: models/Acme/inside.glb\n")
        self.assertIn("the inside budget is 10", got["error"])
        self.assertIn("the inside budget is 100", got["error"])

    def test_a_bay_twice(self):
        self.error("“bay:Drive 12” is in the model twice",
                   model=sample.chassis(edit=lambda g: g.node("bay:Drive 12")))

    def test_warnings(self):
        self.warns("part:Spare: no view moves it",
                   model=sample.chassis(edit=lambda g: g.node("part:Spare")))
        self.warns("ends more than 1 m outside",
                   views=sample.VIEWS.replace("slide: 250 }", "slide: 2500 }") + sample.PLAY)
        self.warns("part: nodes in the far model",
                   files={"models/Acme/MOVE-2U.far.glb": sample.chassis()})

    def test_a_module_type_has_no_views(self):
        self.error("only a device type has views", files={
            "module-types/Acme/HDD-1.yaml": sample.MODULE + sample.VIEWS})


class ImportTests(_Base):
    def setUp(self):
        super().setUp()
        self.media = tempfile.mkdtemp()
        self.pack = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media, True)
        self.addCleanup(shutil.rmtree, self.pack, True)
        over = override_settings(MEDIA_ROOT=self.media)
        over.enable()
        self.addCleanup(over.disable)

    def load(self, **kw):
        from .model_pack import PackFiles, import_pack

        files = PackFiles(sample.write(self.pack, **kw))
        res = import_pack(self.tenant, files, dry_run=False)
        self.assertEqual(res.errors, 0)
        self.dt = DeviceType.objects.get(tenant=self.tenant, part_number="MOVE-2U")
        return [n for t in res.types for n in t.notes]

    def device(self):
        dev = Device.objects.create(tenant=self.tenant, name="mover", device_type=self.dt,
                                    site=self.site)
        materialize_device_components(dev)
        return dev

    def test_stored_and_offered(self):
        notes = self.load()
        self.assertFalse([n for n in notes if "views" in n])
        a = self.dt.model_anchors
        self.assertEqual(a["views"][0]["pull_out_mm"], 440)
        body = self.client.get(f"/api/device-types/{self.dt.id}/").json()
        self.assertEqual([v["id"] for v in body["model_3d_views"]], ["mid-bay", "lid", "play"])
        self.assertNotIn("pull_out_mm", body["model_3d_views"][0])
        row = self.client.get("/api/device-types/").json()["results"][0]
        self.assertEqual(row["model_3d_views"], [])

    def test_a_bad_view_is_left_out_with_a_note(self):
        notes = self.load(views=sample.VIEWS.replace("part: Mid Bay", "part: Mid Tray"))
        self.assertIn("model3d.views: view mid-bay: the model has no part:Mid Tray.", notes)
        self.assertEqual([v["id"] for v in self.dt.model_anchors["views"]], ["lid"])

    def test_a_view_that_needs_the_inside_is_kept_and_not_offered(self):
        self.load(views=sample.VIEWS.replace("name: Lid", "name: Lid\n      needs: inside")
                  + "  inside: models/Acme/inside.glb\n",
                  files={"models/Acme/inside.glb": sample.drive()})
        self.assertEqual(self.dt.model_anchors["inside"], "models/Acme/inside.glb")
        self.assertEqual(len(self.dt.model_anchors["views"]), 2)
        self.assertEqual([v["id"] for v in model_views.offered(self.dt.model_anchors)],
                         ["mid-bay"])

    def test_a_new_version_without_views_takes_them_away(self):
        self.load()
        self.load(views="")
        self.assertNotIn("views", self.dt.model_anchors)

    def test_an_uploaded_model_shows_the_views_it_can(self):
        self.load()
        self._upload(f"/api/device-types/{self.dt.id}/model/", chassis())
        self.dt.refresh_from_db()
        self.assertIn("views", self.dt.model_anchors)
        self.assertEqual(model_views.offered(self.dt.model_anchors), [])

    def test_the_device_names_the_view_of_each_bay(self):
        self.load()
        dev = self.device()
        eff = self.client.get(f"/api/devices/{dev.id}/").json()["model_3d_effective"]
        self.assertEqual([v["id"] for v in eff["views"]], ["mid-bay", "lid", "play"])
        opens = {b["name"]: b.get("view") for b in eff["bays"]}
        self.assertEqual(opens, {"Drive 0": None, "Drive 1": None, "Drive 12": "mid-bay",
                                 "Drive 13": "mid-bay", "Drive 14": "mid-bay",
                                 "Drive 15": "mid-bay"})
        fp = self.client.get(f"/api/devices/{dev.id}/face-ports/").json()
        self.assertEqual({p["name"]: p.get("part") for p in fp["model"]},
                         {"Gi1": None, "Mid": "Mid Bay"})

    def test_photos_leave_out_what_is_behind_the_front(self):
        from .model_projection import project_type

        self.load()
        got = project_type(self.dt)
        names = [m["name"] for face in ("front", "rear") for m in got["image_ports"][face]]
        self.assertEqual(names, ["Gi1"])
        leds = [m["name"] for face in ("front", "rear") for m in got["image_leds"][face]]
        self.assertEqual(leds, ["SYS"])

    def test_a_model_without_views_answers_as_before(self):
        self.load(views="", model=None)
        dev = self.device()
        self.assertNotIn("views", self.client.get(f"/api/devices/{dev.id}/").json()[
            "model_3d_effective"])


class ClipTests(SimpleTestCase):
    def problems(self, **kw):
        data = sample.chassis(**kw)
        return " ".join(model_clips.clip_problems(validate_glb(data), data)[sample.CLIP])

    def test_length_and_parts(self):
        a, _ = scan(validate_glb(sample.chassis()))
        self.assertEqual(a["clips"], {sample.CLIP: {"s": 1.2, "parts": ["Lid", "Mid Bay"]}})
        self.assertEqual(self.problems(), "")

    def test_a_part_on_a_bone(self):
        data = sample.chassis(bone=True)
        a, _ = scan(validate_glb(data))
        self.assertEqual(a["clips"][sample.CLIP]["parts"], ["Lid", "Mid Bay"])
        self.assertEqual(self.problems(bone=True), "")

    def test_what_is_refused(self):
        self.assertIn("4.00 s long", self.problems(clip_seconds=4))
        self.assertIn("0.10 s long", self.problems(clip_seconds=0.1))
        self.assertIn("outside a part: Shell", self.problems(loose=True))
        self.assertIn("a skin or shape keys", self.problems(skin=True))
        self.assertIn("first frame is not the closed model (part:Mid Bay)",
                      self.problems(clip_from=5))

    def test_a_bay_on_something_that_moves_in_a_part(self):
        def edit(g):
            cage = next(i for i, n in enumerate(g.nodes) if n.get("name") == "part:Mid Bay")
            latch = g.node("Latch", cage)
            g.node("bay:On latch", latch)
            g.clip("Latch", [(latch, "translation", [[0, 0, 0], [0, 0.01, 0]])])

        data = sample.chassis(edit=edit)
        got = model_clips.clip_problems(validate_glb(data), data)["Latch"]
        self.assertIn("bay:On latch", " ".join(got))

    def test_the_check_names_the_view(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root, True)

        def errors(**kw):
            return "\n".join(f.message for f in check_source(sample.write(root, **kw)).findings)

        self.assertIn("view play: the model has no animation “Open”",
                      errors(views=sample.VIEWS + sample.PLAY.replace(sample.CLIP, "Open")))
        self.assertIn("view play: animation “Mid Bay Open”: it is 5.00 s long",
                      errors(model=sample.chassis(clip_seconds=5)))
        self.assertIn("animation “Mid Bay Open”: no view plays it", errors(views=sample.VIEWS))


def packed(rows: list[bytes]) -> bytes:
    """``rows`` as gltfpack packs them, every group raw (mode 3)."""
    stride = len(rows[0])
    base = rows[0]
    out = bytearray(b"\xa0")
    groups = (len(rows) + 15) // 16
    for k in range(stride):
        out += bytes([0xFF]) * ((groups + 3) // 4)
        last = base[k]
        deltas = []
        for r in rows:
            d = (r[k] - last + 128) % 256 - 128
            deltas.append((d << 1) ^ (d >> 7) if d >= 0 else ((-d << 1) - 1))
            last = r[k]
        out += bytes(x & 0xFF for x in deltas) + b"\0" * (groups * 16 - len(rows))
    return bytes(out) + b"\0" * max(0, 32 - stride) + base


class MeshoptTests(SimpleTestCase):
    def test_raw_groups(self):
        rows = [struct.pack("<3f", i * 0.5, -i, 3) for i in range(20)]
        self.assertEqual(meshopt.decode_attributes(packed(rows), 20, 12), b"".join(rows))

    def test_packed_groups(self):
        # Four bytes wide: +1 each in 2 bits, a sentinel, 4 bits, zeros.
        base = bytes([10, 20, 30, 40])
        src = bytes([0xA0,
                     0x01, *[0b10101010] * 3, 0b10101011, 9,
                     0x02, *[0x22] * 8,
                     0x00, 0x00]) + b"\0" * 28 + base
        got = meshopt.decode_attributes(src, 16, 4)
        self.assertEqual(got[0::4], bytes([*range(11, 26), 25 - 5]))
        self.assertEqual(got[1::4], bytes(range(21, 37)))
        self.assertEqual(got[2:4], bytes([30, 40]))

    def test_filters(self):
        exp = struct.pack("<i", (-3 << 24) | 12)
        got = meshopt.decode_attributes(packed([exp] * 4), 4, 4, "EXPONENTIAL")
        self.assertEqual(struct.unpack("<4f", got), (1.5,) * 4)
        # A quarter turn about +X, the largest number (w) left out.
        one = 2047
        q = struct.pack("<4h", round(0.5 * math.sqrt(2) * one), 0, 0, one)
        self.assertEqual(one & 3, 3)
        x, y, z, w = struct.unpack("<4h", meshopt.decode_attributes(
            packed([q]), 1, 8, "QUATERNION"))
        self.assertAlmostEqual(x / 32767, 0.5, 2)
        self.assertEqual((y, z), (0, 0))
        self.assertAlmostEqual(w / 32767, math.sqrt(0.75), 2)

    def test_not_that_format(self):
        for src in (b"", b"\xa1" + b"\0" * 64):
            with self.assertRaises(ValueError):
                meshopt.decode_attributes(src, 1, 4)

    def test_a_packed_animation_that_starts_open(self):
        data = sample.chassis(clip_from=5)
        doc = validate_glb(data)
        # Pack the cage's turn as gltfpack does and point the reader at it.
        blob = model_clips._bin(data)
        sampler = doc["animations"][0]["samplers"][1]
        acc = doc["accessors"][sampler["output"]]
        view = doc["bufferViews"][acc["bufferView"]]
        raw = blob[view["byteOffset"]:view["byteOffset"] + view["byteLength"]]
        rows = [raw[i:i + 16] for i in range(0, len(raw), 16)]
        doc["bufferViews"][acc["bufferView"]] = {
            "buffer": 1, "byteLength": len(raw), "extensions": {"EXT_meshopt_compression": {
                "buffer": 0, "byteOffset": len(blob), "byteLength": len(packed(rows)),
                "byteStride": 16, "count": len(rows), "mode": "ATTRIBUTES"}}}
        self.assertEqual(
            model_clips._first_values(doc, model_clips._Unpacked(blob + packed(rows)), sampler["output"], 4),
            list(struct.unpack("<4f", rows[0])))

    def test_a_file_that_declares_too_much_is_not_read(self):
        """Each track and packed byte costs time on import."""
        track = {"target": {"node": 1, "path": "translation"}, "sampler": 0}
        doc = {
            "scene": 0, "scenes": [{"nodes": [0]}],
            "nodes": [{"name": "r", "children": [1]}, {"name": "part:A"}],
            "accessors": [{"bufferView": 0, "componentType": 5126, "count": 2, "type": "VEC3",
                           "min": [0], "max": [1]}],
            "animations": [{"name": f"c{i}", "samplers": [{"input": 0, "output": 0}],
                            "channels": [track] * (model_clips.MAX_TRACKS + 1 if i == 0 else 1)}
                           for i in range(model_clips.MAX_CLIPS + 5)],
        }
        self.assertEqual(len(model_clips.scan_clips(doc)), model_clips.MAX_CLIPS)
        with mock.patch.object(model_clips, "_bin", return_value=b""):
            bad = model_clips.clip_problems(doc, b"")
        self.assertIn("more than", bad["c0"][0])
        row = {"count": model_clips.MAX_UNPACKED, "byteStride": 4, "byteLength": 8}
        with mock.patch.object(meshopt, "decode_attributes") as decode:
            with self.assertRaises(ValueError):
                model_clips._Unpacked(b"\xa0" * 8).view(0, row)
        decode.assert_not_called()

    def test_a_damaged_animation_is_never_an_error(self):
        """Each of these is a file that somebody can upload."""
        data = sample.chassis()
        for what, damage in {
            "channels": lambda d: d["animations"][0].update(channels={"a": 1}),
            "samplers": lambda d: d["animations"][0].update(samplers="ab"),
            "animations": lambda d: d.update(animations=7),
            "accessors": lambda d: d.update(accessors={"0": {}}),
            "a huge time": lambda d: [a.update(min=[-10**400], max=[1.7e308])
                                      for a in d["accessors"]],
            "an endless time": lambda d: [a.update(min=[-1.7e308], max=[1.7e308])
                                          for a in d["accessors"]],
            "a huge place": lambda d: [v.update(byteOffset=10**400, byteStride=10**400)
                                       for v in d["bufferViews"]],
            "a text for a size": lambda d: [
                v.update(extensions={"EXT_meshopt_compression": {
                    "count": "aa", "byteStride": 2, "byteLength": 8}})
                for v in d["bufferViews"]],
            "too large packed values": lambda d: [
                v.update(extensions={"EXT_meshopt_compression": {
                    "count": float("inf"), "byteStride": 4, "byteLength": 8}})
                for v in d["bufferViews"]],
        }.items():
            with self.subTest(what):
                doc = validate_glb(data)
                damage(doc)
                clips = model_clips.scan_clips(doc)
                json.dumps(clips, allow_nan=False)
                model_clips.clip_problems(doc, data)

    def test_a_malformed_file_is_refused(self):
        data = sample.chassis()
        for damage in (
            lambda d: d["animations"][0].update(channels={"a": 1}),
            lambda d: d["meshes"].append(3),
            lambda d: d["meshes"][0].update(primitives=[7]),
            lambda d: d["accessors"][0].update(componentType=[5126]),
            lambda d: d["bufferViews"][0].update(extensions=[1]),
        ):
            doc = validate_glb(data)
            damage(doc)
            with self.assertRaises(ValidationError):
                check_budget(doc, data)

    def test_absurd_numbers_are_no_place(self):
        doc = validate_glb(sample.chassis())
        for node in doc["nodes"]:
            node.pop("matrix", None)
            node.update(translation=[10**400, 1e308, 0], scale=[1e308, 1e11, 1])
        anchors, _ = scan(doc)
        json.dumps(anchors, allow_nan=False)

    def test_many_tracks_over_many_nodes(self):
        """Each node is looked at once per animation, not once per track."""
        n = 3000
        nodes = [{"name": f"b{i}", "children": [i + 1]}
                 for i in range(n - 1)] + [{"name": "part:End"}]
        doc = {
            "scene": 0, "scenes": [{"nodes": [0]}], "nodes": nodes,
            "accessors": [{"bufferView": 0, "componentType": 5126, "count": 2, "type": "VEC3",
                           "min": [0], "max": [1]}],
            "animations": [{"name": f"c{i}", "samplers": [{"input": 0, "output": 0}],
                            "channels": [{"target": {"node": k, "path": "translation"},
                                          "sampler": 0} for k in range(model_clips.MAX_TRACKS)]}
                           for i in range(model_clips.MAX_CLIPS)],
        }
        looked = 0
        real = model_clips._list

        def count(d, key):
            nonlocal looked
            looked += key == "children"
            return real(d, key)

        with mock.patch.object(model_clips, "_list", side_effect=count), \
                mock.patch.object(model_clips, "_bin", return_value=b""):
            self.assertEqual(model_clips.scan_clips(doc)["c0"]["parts"], ["End"])
            model_clips.clip_problems(doc, b"")
        self.assertLessEqual(looked, n * (2 * model_clips.MAX_CLIPS + 1))

    def test_a_packed_view_is_unpacked_once(self):
        rows = [bytes([i]) * 12 for i in range(20)]
        src = packed(rows)
        files = model_clips._Unpacked(src)
        row = {"count": 20, "byteStride": 12, "byteLength": len(src)}
        with mock.patch.object(meshopt, "decode_attributes",
                               wraps=meshopt.decode_attributes) as decode:
            self.assertEqual(files.view(0, row), files.view(0, row))
        self.assertEqual(decode.call_count, 1)
