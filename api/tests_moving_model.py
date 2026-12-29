"""A small 3D model with parts that move, for the tests of views
(api.model_views): a 2U box with a lid that slides back, and behind the front
a bay cage that turns up, with four bays, a port and a light in it. Its
geometry is real, so a viewer draws it.

Authored as the export spec says: metres, Y up, the front on +Z, the origin
at the bottom centre of the front, everything closed."""
from __future__ import annotations

import json
import math
import struct

S = math.sqrt(0.5)
#: A quarter turn about +X: an empty's arrow (local +Y) points along +Z.
OUT_FRONT = [S, 0, 0, S]
#: The arrow along -X: a positive turn lifts the front of the cage.
ALONG_MINUS_X = [0, 0, S, S]
#: The arrow along -Z: a positive slide goes to the rear.
TO_REAR = [-S, 0, 0, S]

W, H, D = 0.44, 0.0868, 0.7
#: The cage's axis: the bottom of its rear.
AXIS = [0, 0.012, -0.42]
CAGE = (0.40, 0.066, 0.13)
MATERIALS = {
    "Metal": [0.55, 0.57, 0.6], "Dark": [0.05, 0.05, 0.06], "Cage": [0.22, 0.32, 0.45],
    "Drive": [0.12, 0.12, 0.14], "LED": [0.02, 0.02, 0.02],
}
CLIP = "Mid Bay Open"
TURN = 28


class Glb:
    """Nodes, one unit cube per material and animations, as a ``.glb``."""

    def __init__(self):
        self.nodes: list[dict] = []
        self.roots: list[int] = []
        self.blob = b""
        self.views: list[dict] = []
        self.accessors: list[dict] = []
        self.animations: list[dict] = []
        self.skins: list[dict] = []
        pos, nor, idx = [], [], []
        for axis in range(3):
            for sign in (1, -1):
                n = [0.0] * 3
                n[axis] = float(sign)
                u, v = (axis + 1) % 3, (axis + 2) % 3
                at = len(pos)
                for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                    p = [0.0] * 3
                    p[axis], p[u], p[v] = sign / 2, a / 2, b * sign / 2
                    pos.append(p)
                    nor.append(n)
                idx += [at, at + 1, at + 2, at, at + 2, at + 3]
        p = self.numbers([x for r in pos for x in r], "VEC3", bounds=([-0.5] * 3, [0.5] * 3))
        n = self.numbers([x for r in nor for x in r], "VEC3")
        i = self._add(struct.pack(f"<{len(idx)}H", *idx),
                      {"componentType": 5123, "count": len(idx), "type": "SCALAR"})
        self.meshes = [{"primitives": [{"attributes": {"POSITION": p, "NORMAL": n},
                                        "indices": i, "material": k}]}
                       for k in range(len(MATERIALS))]

    def _add(self, raw: bytes, accessor: dict) -> int:
        self.views.append({"buffer": 0, "byteOffset": len(self.blob), "byteLength": len(raw)})
        self.blob += raw + b"\0" * (-len(raw) % 4)
        self.accessors.append({"bufferView": len(self.views) - 1, **accessor})
        return len(self.accessors) - 1

    def numbers(self, values, type_: str, bounds=None) -> int:
        width = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}[type_]
        acc = {"componentType": 5126, "count": len(values) // width, "type": type_}
        if bounds:
            acc["min"], acc["max"] = bounds
        return self._add(struct.pack(f"<{len(values)}f", *values), acc)

    def node(self, name=None, parent=None, **fields) -> int:
        row = {k: v for k, v in fields.items() if v is not None}
        if name:
            row["name"] = name
        self.nodes.append(row)
        i = len(self.nodes) - 1
        if parent is None:
            self.roots.append(i)
        else:
            self.nodes[parent].setdefault("children", []).append(i)
        return i

    def box(self, material, center, size, parent=None, name=None) -> int:
        """A box; a name goes on a node of its own over the mesh, as
        ``gltfpack -kn`` writes it."""
        if name:
            parent = self.node(name, parent, translation=center)
            center = None
        return self.node(None, parent, mesh=list(MATERIALS).index(material),
                         translation=center, scale=list(size))

    def clip(self, name, tracks, seconds=1.2) -> None:
        """``tracks``: ``[(node, path, keys)]``, the keys spread evenly."""
        samplers, channels = [], []
        for node, path, keys in tracks:
            times = [seconds * k / (len(keys) - 1) for k in range(len(keys))]
            samplers.append({
                "input": self.numbers(times, "SCALAR", ([0.0], [seconds])),
                "output": self.numbers([x for k in keys for x in k],
                                       "VEC4" if path == "rotation" else "VEC3"),
                "interpolation": "LINEAR"})
            channels.append({"sampler": len(samplers) - 1,
                             "target": {"node": node, "path": path}})
        self.animations.append({"name": name, "samplers": samplers, "channels": channels})

    def bytes(self) -> bytes:
        doc = {
            "asset": {"version": "2.0"}, "scene": 0, "scenes": [{"nodes": self.roots}],
            "nodes": self.nodes, "meshes": self.meshes, "accessors": self.accessors,
            "bufferViews": self.views, "buffers": [{"byteLength": len(self.blob)}],
            "materials": [{"name": k, "pbrMetallicRoughness": {
                "baseColorFactor": [*c, 1], "metallicFactor": 0, "roughnessFactor": 0.6}}
                for k, c in MATERIALS.items()],
        }
        if self.animations:
            doc["animations"] = self.animations
        if self.skins:
            doc["skins"] = self.skins
        js = json.dumps(doc).encode()
        js += b" " * (-len(js) % 4)
        body = (struct.pack("<II", len(js), 0x4E4F534A) + js
                + struct.pack("<II", len(self.blob), 0x004E4942) + self.blob)
        return b"glTF" + struct.pack("<II", 2, 12 + len(body)) + body


def turned(degrees: float) -> list[float]:
    """The turn of the cage about its axis, as a quaternion."""
    a = math.radians(degrees) / 2
    return [-math.sin(a), 0, 0, math.cos(a)]


def chassis(*, axis: bool = True, clip: bool = True, clip_from: float = 0,
            clip_seconds: float = 1.2, loose: bool = False, bone: bool = False,
            skin: bool = False, edit=None) -> bytes:
    """The model. The switches break it one way each: no ``axis``, an
    animation that starts open, is too long or moves the shell too, a cage
    that hangs on a bone, a skin. ``edit`` changes the ``Glb`` last."""
    g = Glb()
    t = 0.0015
    for c, s in (
        ([0, t / 2, -D / 2], (W, t, D)),
        ([-W / 2, H / 2, -D / 2], (t, H, D)), ([W / 2, H / 2, -D / 2], (t, H, D)),
        ([0, H / 2, -D], (W, H, t)), ([0, H / 2, -0.001], (W, H, 0.002)),
        ([0, H - t / 2, -0.09], (W, t, 0.18)),
    ):
        shell = g.box("Metal", c, s, name="Shell" if c[1] < 0.01 else None)
    # The dark well under the lid.
    g.box("Dark", [0, 0.004, -0.36], (W - 0.01, 0.004, 0.5))
    # Two drives in front, as always.
    for i, x in ((0, -0.1), (1, 0.1)):
        g.node(f"bay:Drive {i}", translation=[x, 0.03, 0])
        g.box("Dark", [x, 0.043, 0.0005], (0.1, 0.026, 0.001), name=f"empty:Drive {i}")
    g.node("port:Gi1", translation=[0.19, 0.03, 0], rotation=OUT_FRONT,
           extras={"danbyte_w": 0.0142, "danbyte_h": 0.0095})
    g.box("LED", [0.19, 0.06, 0.0005], (0.006, 0.006, 0.001), name="led:SYS")

    lid = g.node("part:Lid", translation=[0, H - t / 2, -0.44])
    g.box("Metal", None, (W, t, 0.52), lid)
    g.node("axis", lid, rotation=TO_REAR)

    over = g.node("Bone", translation=AXIS) if bone else None
    cage = g.node("part:Mid Bay", over, translation=None if bone else AXIS)
    w, h, d = CAGE
    g.box("Cage", [0, 0.001, d / 2], (w, 0.002, d), cage)
    g.box("Cage", [0, h, d / 2], (w, 0.002, d), cage)
    for x in (-w / 2, w / 2):
        g.box("Cage", [x, h / 2, d / 2], (0.002, h, d), cage)
    if axis:
        g.node("axis.001", cage, rotation=ALONG_MINUS_X)
    for i in range(4):
        x, y = (-0.1 if i % 2 == 0 else 0.06), (0.004 if i < 2 else 0.034)
        g.node(f"bay:Drive {12 + i}", cage, translation=[x, y, d])
        g.box("Dark", [x, y + 0.013, d], (0.14, 0.026, 0.002), cage, name=f"empty:Drive {12 + i}")
    g.node("port:Mid", cage, translation=[0.165, 0.02, d + 0.001], rotation=OUT_FRONT,
           extras={"danbyte_w": 0.0142, "danbyte_h": 0.0095})
    g.box("Dark", [0.165, 0.033, d], (0.05, 0.06, 0.002), cage)
    g.box("LED", [0.165, 0.05, d + 0.0015], (0.006, 0.006, 0.001), cage, name="led:MID")
    # The camera of the lid view: over the rear, looking down and forward.
    a = math.radians(-145) / 2
    g.node("view:lid", translation=[0, 0.75, -1.15], rotation=[-math.sin(a), 0, 0, math.cos(a)])
    if clip:
        moving = over if bone else cage
        tracks = [
            (lid, "translation", [g.nodes[lid]["translation"], [0, H, -0.7], [0, H, -0.95]]),
            (moving, "rotation", [turned(clip_from), turned(0), turned(TURN)] if not clip_from
             else [turned(clip_from), turned(TURN)]),
        ]
        if loose:
            node = next(i for i, n in enumerate(g.nodes) if n.get("name") == "Shell")
            home = g.nodes[node]["translation"]
            tracks.append((node, "translation", [home, [0, 0.1, 0]]))
        g.clip(CLIP, tracks, clip_seconds)
    if skin:
        g.skins = [{"joints": [shell]}]
    if edit:
        edit(g)
    return g.bytes()


def drive() -> bytes:
    """A drive for the bays: its origin at the bottom centre of its front."""
    g = Glb()
    g.box("Drive", [0, 0.013, -0.045], (0.098, 0.025, 0.09), name="Body")
    g.box("Metal", [0, 0.013, 0.002], (0.09, 0.02, 0.004), name="Front")
    g.box("LED", [0.038, 0.013, 0.0045], (0.005, 0.005, 0.001), name="led:STATUS")
    return g.bytes()


BAYS = ["Drive 0", "Drive 1", *(f"Drive {12 + i}" for i in range(4))]

DEVICE = """\
manufacturer: Acme
model: MOVE-2U
part_number: MOVE-2U
u_height: 2
interfaces:
  - { name: Gi1, type: 10gbase-x-sfpp }
  - { name: Mid, type: 10gbase-x-sfpp }
module-bays:
""" + "".join(f"  - {{ name: {b}, position: '{b[6:]}' }}\n" for b in BAYS) + """\
model3d:
  file: models/Acme/MOVE-2U.glb
  far: models/Acme/MOVE-2U.far.glb
  leds:
    SYS: { source: device.status }
    MID: { source: device.status }
"""

VIEWS = """\
  views:
    - id: mid-bay
      name: Mid bay
      camera: front-high
      look_at: "part:Mid Bay"
      pull_out_mm: 440
      move:
        - { part: Lid, slide: 250, then: hide }
        - { part: Mid Bay, turn: 28, step: 2 }
    - id: lid
      name: Lid
      move:
        - { part: Lid, slide: 250 }
"""

PLAY = f"""\
    - id: play
      name: Mid bay, played
      camera: front-high
      look_at: "part:Mid Bay"
      play: {CLIP}
"""

MODULE = """\
manufacturer: Acme
model: HDD-1
part_number: HDD-1
model3d:
  file: models/Acme/HDD-1.glb
  leds:
    STATUS: { source: module.status }
"""

PACK = """\
name: Moving parts
id: moving-parts
version: 1.0.0
license: CC-BY-4.0
types:
  device: [MOVE-2U]
  module: [HDD-1]
"""


def far() -> bytes:
    """The far copy: one box, the names, no parts."""
    g = Glb()
    g.box("Metal", [0, H / 2, -D / 2], (W, H, D))
    for b in BAYS:
        g.node(f"bay:{b}")
        g.box("Dark", [0, 0.04, -0.3], (0.01, 0.01, 0.01), name=f"empty:{b}")
    for led in ("SYS", "MID"):
        g.box("LED", [0, 0.04, -0.3], (0.001, 0.001, 0.001), name=f"led:{led}")
    return g.bytes()


def write(root, *, views: str = VIEWS + PLAY, model: bytes | None = None, files=None) -> str:
    """The pack as a folder under ``root``."""
    import os

    for rel, data in {
        "pack.yaml": PACK, "device-types/Acme/MOVE-2U.yaml": DEVICE + views,
        "module-types/Acme/HDD-1.yaml": MODULE,
        "models/Acme/MOVE-2U.glb": model or chassis(), "models/Acme/MOVE-2U.far.glb": far(),
        "models/Acme/HDD-1.glb": drive(), **(files or {}),
    }.items():
        path = os.path.join(root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data.encode() if isinstance(data, str) else data)
    return str(root)
