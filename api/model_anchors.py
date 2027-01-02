"""Named anchors in an uploaded 3D model (``model_anchors``).

A model made to the export spec (docs/dcim/model-packs.md) names the nodes
Danbyte reads, exactly, in the glTF JSON:

* ``bay:<module bay name>`` - an empty where an installed module's origin
  goes; its transform is the module's pose in the chassis;
* ``empty:<module bay name>`` - the cover drawn while that bay is empty;
* ``port:<interface name>`` - a port, its local +Y pointing out of it
  (Blender's +Z after the exporter's +Y-up conversion). A module's ports keep
  their template's ``{module}`` token. A model is authored as stack member 1:
  ``port:Gi1/0/1`` matches the template ``Gi{position}/0/1`` and is member
  2's ``Gi2/0/1`` (api.anchor_names);
* ``led:<id>`` and ``led:port:<interface name>`` - status lights, each its
  own mesh with the material ``LED``;
* ``cover:port:<interface name>`` (export spec v1.5) - a removable blank or
  dust plug in a port, its own mesh, drawn while the port is not in use
  (api.port_covers). Matched to interfaces as ports are.

The names are read from the glTF JSON, never from a loader's object names:
three.js drops ``:`` and ``/`` and turns spaces into ``_``. gltfpack ``-kn``
keeps a named node and moves its mesh onto a child, so a node's meshes are
its own plus its descendants'.

``scan`` turns the JSON into the stored doc::

    {"v": 1,
     "box": [[minx, miny, minz], [maxx, maxy, maxz]],   # every mesh, as authored
     "bays": {"PS-0": {"node": 75, "m": [16 numbers, row-major]}},
     "empties": {"PS-0": 82},
     "ports": {"Te1/0/1": {"node": 145, "p": [x, y, z], "n": [x, y, z],
                           "s": [w, h], "r": r, "u": [x, y, z]}},
     "leds": {"SYS": {"node": 139, "led_material": true,
                      "box": [[minx, miny, minz], [maxx, maxy, maxz]]}},
     "port_covers": {"StackPort1/1": {"node": 160}},
     "empty_mode": "filler"}          # from a pack's YAML, kept on rescans

A model with parts that move (``part:<name>``, api.model_views) also has
``parts``, ``view_points``, ``clips`` and the pack's ``views``, and each bay,
port and LED in a part names it as ``"part"``. Everything is stored in the
closed pose. A camera's also has ``joints`` and ``lenses`` (api.cameras).

A port empty may carry its opening's exact size as glTF node ``extras``
(export spec v1.4): ``danbyte_w`` and ``danbyte_h``, the opening's width
and height in metres along the empty's local X and Y as seen from the
front (Blender's X / Y; glTF's X / Z after the +Y-up conversion), and an
optional corner radius ``danbyte_r``. The scan stores them as ``s`` and
``r`` in model units (the parents' scale applied, the empty's own not) with
``u``, the opening's width axis (local +X) in the model frame. Everything
that sizes a port box - the 3D markers (via ``port_doc``) and a face
image's ``image_ports`` (``opening`` / ``opening_extent``) - reads them
from here: one reader of the extras. A port without them has no ``s`` and
falls back to the standard size for its type.

``danbyte_outline`` (spec 1.17) is the opening's real shape when it is no
rectangle, such as an RJ45 with its latch notch: ``[x1, y1, x2, y2, …]`` in
metres from the empty. It is kept as ``o`` in shares of the width and the
height, so whatever scales those scales it too.

A port, LED or port cover inside an ``empty:`` cover also records
``"cover": <bay>``:
it shows only while that cover does. An LED's ``box`` is its meshes'
(descendants' too) as authored - what api.model_projection projects onto a
pack's rendered faces; LEDs scanned before it was recorded have none.

``port_doc`` builds the ``model_ports`` doc (api.model_ports) a device's
drawn model gets from these anchors: the chassis' ports plus each installed
module's, posed at its bay, in the chassis' upright frame.
"""
from __future__ import annotations

import math

from . import cameras, model_views
from .anchor_names import NameMatcher, lane_base
from .model_clips import HUGE, finite

ANCHORS_VERSION = 1
PREFIXES = ("bay:", "empty:", "port:", "led:", "cover:")
#: The one ``cover:`` form Danbyte reads.
PORT_COVER = "cover:port:"
EMPTY_MODES = ("filler", "hole", "nothing")
LED_MATERIAL = "LED"
#: The largest port opening (m) the size extras may name - a typo guard.
MAX_OPENING_M = 0.5
#: The corners an outline may have.
OUTLINE_CORNERS = (3, 24)
#: Warnings listed in an upload's answer at most; the rest are counted.
MAX_WARNINGS = 40

_IDENTITY = [[1.0, 0, 0, 0], [0, 1.0, 0, 0], [0, 0, 1.0, 0], [0, 0, 0, 1.0]]
# Normalised integer accessors: the divisor that maps them to -1..1 / 0..1.
_NORM = {5120: 127.0, 5121: 255.0, 5122: 32767.0, 5123: 65535.0}


# ── matrices (4x4, row-major nested lists) ─────────────────────────────────

def _mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]


def _num(v, default=0.0) -> float:
    got = finite(v)
    return default if got is None else got


def _vec(v, n, default):
    if isinstance(v, list) and len(v) == n:
        return [_num(x, d) for x, d in zip(v, default, strict=False)]
    return list(default)


def node_matrix(node: dict):
    """A glTF node's local transform: ``matrix`` (column-major) or T·R·S."""
    m = node.get("matrix")
    if isinstance(m, list) and len(m) == 16:
        c = [_num(x) for x in m]
        return [[c[j * 4 + i] for j in range(4)] for i in range(4)]
    tx, ty, tz = _vec(node.get("translation"), 3, (0.0, 0.0, 0.0))
    x, y, z, w = _vec(node.get("rotation"), 4, (0.0, 0.0, 0.0, 1.0))
    sx, sy, sz = _vec(node.get("scale"), 3, (1.0, 1.0, 1.0))
    r = [
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
    ]
    return [
        [r[0][0] * sx, r[0][1] * sy, r[0][2] * sz, tx],
        [r[1][0] * sx, r[1][1] * sy, r[1][2] * sz, ty],
        [r[2][0] * sx, r[2][1] * sy, r[2][2] * sz, tz],
        [0.0, 0.0, 0.0, 1.0],
    ]


def apply_point(m, p):
    return [m[i][0] * p[0] + m[i][1] * p[1] + m[i][2] * p[2] + m[i][3] for i in range(3)]


def apply_dir(m, d):
    return [m[i][0] * d[0] + m[i][1] * d[1] + m[i][2] * d[2] for i in range(3)]


def unit(v):
    length = math.sqrt(sum(x * x for x in v))
    if length < 1e-12:
        return [0.0, 0.0, 1.0]
    return [x / length for x in v]


def cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def _length(v) -> float:
    return math.sqrt(sum(x * x for x in v))


def flat(m) -> list:
    return [round(m[i][j], 7) for i in range(4) for j in range(4)]


def unflat(f) -> list:
    if not (isinstance(f, list) and len(f) == 16):
        return [row[:] for row in _IDENTITY]
    return [[_num(f[i * 4 + j]) for j in range(4)] for i in range(4)]


# ── the scan ────────────────────────────────────────────────────────────────

def _world(doc: dict) -> dict[int, list]:
    """Every node reachable from the default scene, with its world matrix.
    A malformed or cyclic hierarchy stops where it breaks."""
    nodes = doc.get("nodes") if isinstance(doc.get("nodes"), list) else []
    scenes = doc.get("scenes") if isinstance(doc.get("scenes"), list) else []
    idx = doc.get("scene", 0)
    scene = scenes[idx] if isinstance(idx, int) and 0 <= idx < len(scenes) else (
        scenes[0] if scenes else None)
    roots = scene.get("nodes") or [] if isinstance(scene, dict) else list(range(len(nodes)))
    out: dict[int, list] = {}
    stack = [(r, _IDENTITY) for r in roots if isinstance(r, int)]
    while stack:
        i, parent = stack.pop()
        if not (0 <= i < len(nodes)) or i in out or not isinstance(nodes[i], dict):
            continue
        m = _mul(parent, node_matrix(nodes[i]))
        if not all(abs(x) < HUGE for row in m for x in row):
            continue
        out[i] = m
        for c in nodes[i].get("children") or []:
            if isinstance(c, int):
                stack.append((c, m))
    return out


def _accessor_box(doc: dict, acc_index):
    accs = doc.get("accessors") or []
    if not isinstance(acc_index, int) or not (0 <= acc_index < len(accs)):
        return None
    acc = accs[acc_index]
    if not isinstance(acc, dict):
        return None
    lo, hi = acc.get("min"), acc.get("max")
    if not (isinstance(lo, list) and isinstance(hi, list) and len(lo) == 3 and len(hi) == 3):
        return None
    lo, hi = [_num(x) for x in lo], [_num(x) for x in hi]
    if acc.get("normalized"):
        div = _NORM.get(acc.get("componentType"))
        if div:
            lo = [max(x / div, -1.0) for x in lo]
            hi = [max(x / div, -1.0) for x in hi]
    return lo, hi


def _mesh_box(doc: dict, mesh_index):
    meshes = doc.get("meshes") or []
    if not isinstance(mesh_index, int) or not (0 <= mesh_index < len(meshes)):
        return None
    lo, hi = [math.inf] * 3, [-math.inf] * 3
    for prim in (meshes[mesh_index] or {}).get("primitives") or []:
        attrs = prim.get("attributes") if isinstance(prim, dict) else None
        box = _accessor_box(doc, (attrs or {}).get("POSITION"))
        if box is None:
            continue
        lo = [min(a, b) for a, b in zip(lo, box[0], strict=False)]
        hi = [max(a, b) for a, b in zip(hi, box[1], strict=False)]
    return (lo, hi) if lo[0] <= hi[0] else None


def _corners(lo, hi):
    return [[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]


#: The node of a desktop box's loose rack brackets (``rack_mount.ears_loose``):
#: shown only in a rack, and no part of the model's size.
LOOSE_EARS = "Rack_Ears_Loose"


def _loose_ears(doc: dict, world: dict) -> set[int]:
    """The nodes of the loose brackets, if the model has them."""
    nodes = doc.get("nodes") or []
    return {n for i in world if nodes[i].get("name") == LOOSE_EARS
            for n in _subtree(doc, i)}


def scene_box(doc: dict, world: dict | None = None):
    """The bounding box of every mesh as authored (each mesh's accessor box
    through its world matrix) - what three's ``Box3.setFromObject`` gives
    the loaded scene - without its loose brackets. None when the file has
    no meshes."""
    world = _world(doc) if world is None else world
    nodes = doc.get("nodes") or []
    lo, hi = [math.inf] * 3, [-math.inf] * 3
    loose = _loose_ears(doc, world)
    for i, m in world.items():
        if i in loose:
            continue
        box = _mesh_box(doc, nodes[i].get("mesh"))
        if box is None:
            continue
        for c in _corners(*box):
            p = apply_point(m, c)
            lo = [min(a, b) for a, b in zip(lo, p, strict=False)]
            hi = [max(a, b) for a, b in zip(hi, p, strict=False)]
    if lo[0] > hi[0]:
        return None
    return [[round(x, 6) for x in lo], [round(x, 6) for x in hi]]


def _subtree(doc: dict, i: int) -> list[int]:
    nodes = doc.get("nodes") or []
    out: list[int] = []
    seen: set[int] = set()
    stack = [i]
    while stack:
        n = stack.pop()
        if n in seen or not (0 <= n < len(nodes)) or not isinstance(nodes[n], dict):
            continue
        seen.add(n)
        out.append(n)
        stack.extend(c for c in nodes[n].get("children") or [] if isinstance(c, int))
    return out


def subtree_box(doc: dict, i: int, world: dict):
    """The box of node ``i``'s meshes and its descendants', as authored."""
    nodes = doc.get("nodes") or []
    lo, hi = [math.inf] * 3, [-math.inf] * 3
    for n in _subtree(doc, i):
        if n not in world:
            continue
        box = _mesh_box(doc, nodes[n].get("mesh"))
        if box is None:
            continue
        for c in _corners(*box):
            p = apply_point(world[n], c)
            lo = [min(a, b) for a, b in zip(lo, p, strict=False)]
            hi = [max(a, b) for a, b in zip(hi, p, strict=False)]
    if lo[0] > hi[0]:
        return None
    return [[round(x, 6) for x in lo], [round(x, 6) for x in hi]]


def _covers(doc: dict, world: dict) -> dict[int, str]:
    """Each node under an ``empty:<bay>`` node, with that bay's name."""
    nodes = doc.get("nodes") or []
    out: dict[int, str] = {}
    for i in world:
        name = nodes[i].get("name")
        if isinstance(name, str) and name.startswith("empty:") and len(name) > 6:
            for n in _subtree(doc, i):
                out.setdefault(n, name[6:])
    return out


def _materials_under(doc: dict, i: int) -> set[str]:
    """The material names of node ``i``'s meshes and its descendants' (a
    ``-kn`` export moves a named node's mesh onto a child)."""
    nodes, meshes = doc.get("nodes") or [], doc.get("meshes") or []
    mats = doc.get("materials") or []
    out: set[str] = set()
    seen: set[int] = set()
    stack = [i]
    while stack:
        n = stack.pop()
        if n in seen or not (0 <= n < len(nodes)) or not isinstance(nodes[n], dict):
            continue
        seen.add(n)
        mi = nodes[n].get("mesh")
        if isinstance(mi, int) and 0 <= mi < len(meshes):
            for prim in (meshes[mi] or {}).get("primitives") or []:
                k = prim.get("material") if isinstance(prim, dict) else None
                name = ""
                if isinstance(k, int) and 0 <= k < len(mats) and isinstance(mats[k], dict):
                    name = str(mats[k].get("name") or "")
                out.add(name)
        stack.extend(c for c in nodes[n].get("children") or [] if isinstance(c, int))
    return out


def _extra(extras: dict, key: str):
    return finite(extras.get(key))


def _outline(extras: dict, w: float, h: float) -> list[float] | None:
    """The ``danbyte_outline`` extra in shares of the opening's size,
    counter-clockwise, or None when it is no shape."""
    raw = extras.get("danbyte_outline")
    if not isinstance(raw, list) or len(raw) % 2 or not (
            OUTLINE_CORNERS[0] <= len(raw) // 2 <= OUTLINE_CORNERS[1]):
        return None
    if any(finite(v) is None
           or abs(v) > MAX_OPENING_M for v in raw):
        return None
    points = [(raw[i] / w, raw[i + 1] / h) for i in range(0, len(raw), 2)]
    area = sum(a[0] * b[1] - b[0] * a[1]
               for a, b in zip(points, points[1:] + points[:1], strict=True))
    if abs(area) < 1e-3:
        return None
    if area < 0:
        points.reverse()
    return [round(v, 4) for p in points for v in p]


def _opening(node: dict, m) -> dict | None:
    """A port empty's opening from its ``danbyte_w`` / ``danbyte_h`` /
    ``danbyte_r`` extras, in model units: ``{"s": [w, h], "r": r, "u":
    width axis}``. None without both sizes, or with one out of range."""
    extras = node.get("extras")
    if not isinstance(extras, dict):
        return None
    w, h = _extra(extras, "danbyte_w"), _extra(extras, "danbyte_h")
    if w is None or h is None or not (0 < w <= MAX_OPENING_M and 0 < h <= MAX_OPENING_M):
        return None
    r = _extra(extras, "danbyte_r")
    # The extras are in the empty's own frame; its parents' scale carries
    # them into model units, its own scale (an empty's display size) not.
    local = node_matrix(node)
    own_x = _length([local[k][0] for k in range(3)]) or 1.0
    own_z = _length([local[k][2] for k in range(3)]) or 1.0
    wx = apply_dir(m, [1, 0, 0])
    hz = apply_dir(m, [0, 0, 1])
    sw, sh = _length(wx) / own_x, _length(hz) / own_z
    if sw < 1e-12 or sh < 1e-12:
        return None
    out = {"s": [round(w * sw, 7), round(h * sh, 7)],
           "u": [round(x, 5) for x in unit(wx)]}
    if r is not None and r > 0:
        out["r"] = round(min(r, w / 2, h / 2) * min(sw, sh), 7)
    o = _outline(extras, w, h)
    if o:
        out["o"] = o
    return out


def opening(anchor) -> tuple[float, float, float, list, list] | None:
    """A stored port anchor's opening: ``(w, h, r, u, n)`` in model units -
    width, height, corner radius, width axis, outward normal - or None when
    the model gave no size (the caller's per-type table applies)."""
    if not isinstance(anchor, dict):
        return None
    s = anchor.get("s")
    if not (isinstance(s, list) and len(s) == 2):
        return None
    w, h = _num(s[0]), _num(s[1])
    if w <= 0 or h <= 0:
        return None
    n = unit(_vec(anchor.get("n"), 3, (0.0, 0.0, 1.0)))
    u = _vec(anchor.get("u"), 3, (1.0, 0.0, 0.0))
    # Keep the width axis in the opening's plane.
    d = sum(a * b for a, b in zip(u, n, strict=False))
    u = unit([a - d * b for a, b in zip(u, n, strict=False)])
    return w, h, max(0.0, _num(anchor.get("r"))), u, n


def opening_extent(u, n, w: float, h: float) -> tuple[float, float]:
    """The opening's axis-aligned extent on a face seen along Z (its X and
    Y spans): a rectangle ``w`` along ``u`` by ``h`` along ``n × u``, turned
    however the port is. A face image's ``image_ports`` box is this over the
    face frame (with ``u``/``n`` in the frame the face is projected in)."""
    v = unit(cross(n, u))
    return (abs(u[0]) * w + abs(v[0]) * h, abs(u[1]) * w + abs(v[1]) * h)


def scan(doc: dict) -> tuple[dict, list[str]]:
    """The anchors of a parsed glTF JSON (``api.model_3d.validate_glb``'s
    result), and warnings about the names themselves (duplicates, LEDs
    without the LED material). Only nodes in the default scene count."""
    nodes = doc.get("nodes") if isinstance(doc.get("nodes"), list) else []
    world = _world(doc)
    covers = _covers(doc, world)
    out = {"v": ANCHORS_VERSION, "box": scene_box(doc, world),
           "bays": {}, "empties": {}, "ports": {}, "leds": {}, "port_covers": {}}
    warnings: list[str] = []
    for i in sorted(world):
        name = nodes[i].get("name")
        if not isinstance(name, str) or not name.startswith(PREFIXES):
            continue
        prefix, _, rest = name.partition(":")
        if prefix == "cover":
            if not name.startswith(PORT_COVER):
                warnings.append(f"“{name}” is not a port cover ({PORT_COVER}<interface>); "
                                "it is ignored.")
                continue
            rest = name[len(PORT_COVER):]
        if not rest:
            warnings.append(f"“{name}” has no name after the prefix.")
            continue
        key = {"bay": "bays", "empty": "empties", "port": "ports", "led": "leds",
               "cover": "port_covers"}[prefix]
        if rest in out[key]:
            warnings.append(f"“{name}” is in the model twice; the first one counts.")
            continue
        m = world[i]
        if key == "bays":
            out["bays"][rest] = {"node": i, "m": flat(m)}
        elif key == "empties":
            out["empties"][rest] = i
        elif key == "port_covers":
            out["port_covers"][rest] = {"node": i}
            if i in covers:
                out["port_covers"][rest]["cover"] = covers[i]
        elif key == "ports":
            out["ports"][rest] = {
                "node": i,
                "p": [round(x, 6) for x in apply_point(m, [0, 0, 0])],
                "n": [round(x, 5) for x in unit(apply_dir(m, [0, 1, 0]))],
                **(_opening(nodes[i], m) or {}),
            }
            if i in covers:
                out["ports"][rest]["cover"] = covers[i]
        else:
            mats = _materials_under(doc, i)
            ok = mats == {LED_MATERIAL}
            out["leds"][rest] = {"node": i, "led_material": ok}
            box = subtree_box(doc, i, world)
            if box is not None:
                out["leds"][rest]["box"] = box
            if i in covers:
                out["leds"][rest]["cover"] = covers[i]
            if not ok:
                warnings.append(f"“{name}” does not use the material “{LED_MATERIAL}”.")
    warnings += model_views.add_to(out, doc, world)
    joints, lenses, notes = cameras.scan(doc, world)
    if joints:
        out["joints"] = joints
    if lenses:
        out["lenses"] = lenses
    warnings += notes
    return out, warnings


#: The printable field on a module's face Danbyte prints the bay's label
#: in (docs/dcim/model-packs/format.md#bay-labels).
LABEL_BAY = "label:bay"
#: Where Danbyte prints the serial number, on a device's or a module's
#: sticker (docs/dcim/model-packs/format.md#serial-labels).
LABEL_SERIAL = "label:serial"
LABELS = (LABEL_BAY, LABEL_SERIAL)
#: The largest printable field (m) the size extras may name - a typo guard.
MAX_LABEL_M = 0.5


def label_findings(doc: dict, kind: str) -> list[tuple[str, str]]:
    """``(level, message)`` for a model's ``label:`` nodes: ``label:bay`` and
    ``label:serial``, each an empty (no mesh on it or under it) with positive
    ``danbyte_w`` / ``danbyte_h`` extras, once; ``label:bay`` on a module
    type's model. ``kind`` is ``module-type`` or ``device-type``. Only nodes
    in the default scene count."""
    nodes = doc.get("nodes") if isinstance(doc.get("nodes"), list) else []
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for i in sorted(_world(doc)):
        name = nodes[i].get("name")
        if not isinstance(name, str) or not name.startswith("label:"):
            continue
        if name not in LABELS:
            out.append(("warning", f"“{name}” is not a label Danbyte prints "
                                   f"({', '.join(LABELS)}); it is ignored."))
            continue
        if name in seen:
            out.append(("warning", f"“{name}” is in the model twice; the first one "
                                   "counts."))
            continue
        seen.add(name)
        if name == LABEL_BAY and kind != "module-type":
            out.append(("warning", f"“{LABEL_BAY}” on a device type: Danbyte prints bay "
                                   "labels on installed modules only."))
        if any(isinstance(nodes[n].get("mesh"), int) for n in _subtree(doc, i)):
            out.append(("error", f"“{name}” has a mesh; it must be an empty."))
        extras = nodes[i].get("extras")
        extras = extras if isinstance(extras, dict) else {}
        for key in ("danbyte_w", "danbyte_h"):
            v = _extra(extras, key)
            if v is None:
                out.append(("error", f"“{name}” has no {key} (the printable size in "
                                      "metres)."))
            elif not 0 < v <= MAX_LABEL_M:
                out.append(("error", f"“{name}” {key} {v:g} is not a size between 0 "
                                      f"and {MAX_LABEL_M:g} m."))
    return out


def counts(anchors: dict | None) -> dict:
    a = anchors or {}
    return {k: len(a.get(k) or {})
            for k in ("bays", "empties", "ports", "leds", "port_covers")}


def summary(anchors: dict | None) -> str:
    """``"7 bays, 53 ports, 54 LEDs"`` - what the upload found (and ``, 4
    port covers`` when it has any)."""
    c = counts(anchors)
    parts = []
    for key, one, many in (("bays", "bay", "bays"), ("ports", "port", "ports"),
                           ("leds", "LED", "LEDs"),
                           ("port_covers", "port cover", "port covers")):
        n = c[key]
        if key == "port_covers" and not n:
            continue
        parts.append(f"{n} {one if n == 1 else many}")
    return ", ".join(parts)


# ── checking against the type ───────────────────────────────────────────────

def template_names(obj) -> tuple[list[str] | None, list[str]]:
    """The module bay names (None on a module type: it has no bays) and
    interface names the model's anchors should match, for a device type, a
    module type or a device with its own model."""
    from .models import Device, DeviceType, ModuleType

    if isinstance(obj, DeviceType):
        return (list(obj.module_bay_templates.values_list("name", flat=True)),
                list(obj.interface_templates.values_list("name", flat=True)))
    if isinstance(obj, ModuleType):
        return None, list(obj.interface_templates.values_list("name", flat=True))
    if isinstance(obj, Device):
        return (list(obj.module_bays.values_list("name", flat=True)),
                list(obj.interfaces.values_list("name", flat=True)))
    return [], []


def interface_matcher(obj, interface_names) -> NameMatcher:
    """What a ``port:`` anchor of ``obj``'s model is matched against
    (api.anchor_names): its interface names; on a stack member with its own
    model also its type's ``{position}`` templates, so a model authored as
    member 1 (``Gi1/0/1``) finds member 2's ``Gi2/0/1``."""
    from .models import Device, render_component_name

    aliases = {}
    if isinstance(obj, Device) and obj.vc_position is not None and obj.device_type_id:
        have = set(interface_names or [])
        for t in obj.device_type.interface_templates.values_list("name", flat=True):
            rendered = render_component_name(t, obj.vc_position)
            if rendered in have and rendered != t:
                aliases[t] = rendered
    # A console port's, power inlet's or other port-like component's anchor
    # (port:con 0, a PSU's port:PSU{module}) matches it; it is not counted
    # among the interfaces it lacks.
    for p in other_port_names(obj):
        aliases.setdefault(p, p)
    return NameMatcher(interface_names or [], aliases)


def other_port_names(obj) -> list[str]:
    """The port-like component (template) names other than interfaces a
    ``port:`` anchor may also name (api.anchor_names.OTHER_PORT_KINDS)."""
    from .anchor_names import OTHER_PORT_KINDS, other_port_names as of_type
    from .models import Device, DeviceType, ModuleType

    if isinstance(obj, DeviceType):
        return [n for names in of_type(obj, "dt").values() for n in names]
    if isinstance(obj, ModuleType):
        return [n for names in of_type(obj, "mt").values() for n in names]
    if isinstance(obj, Device):
        out = []
        for _kind, rel, _mt in OTHER_PORT_KINDS:
            out += getattr(obj, rel.replace("_templates", "s")).values_list("name", flat=True)
        return out
    return []


def mismatches(anchors: dict, bay_names, interface_names) -> list[str]:
    """Names in the model with nothing to match in the type, and the type's
    bays the model has no anchor for. Warnings only: a model may cover part
    of a type, and the names can be fixed on either side. ``interface_names``
    (a list, or a ``NameMatcher``) match as api.anchor_names says: a model
    authored as stack member 1 matches ``{position}`` templates, and an
    anchor matching several names is ambiguous."""
    out: list[str] = []
    bays = anchors.get("bays") or {}
    empties = anchors.get("empties") or {}
    ports = anchors.get("ports") or {}
    leds = anchors.get("leds") or {}
    port_covers = anchors.get("port_covers") or {}
    names = (interface_names if isinstance(interface_names, NameMatcher)
             else NameMatcher(interface_names or []))
    if bay_names is None:
        for b in bays:
            out.append(f"bay:{b} - a module's model holds no bays; it is ignored.")
    else:
        known = set(bay_names)
        for b in bays:
            if b not in known:
                out.append(f"bay:{b} matches no module bay.")
        for b in bay_names:
            if b not in bays:
                out.append(f"Module bay “{b}” has no bay:{b} anchor.")
    for e in empties:
        if e not in bays:
            out.append(f"empty:{e} has no bay:{e} beside it.")
    def check(label: str, name: str) -> str | None:
        found = names.candidates(name)
        if not found:
            out.append(f"{label} matches no interface.")
            return None
        if len(found) > 1:
            shown = ", ".join(found[:3]) + (", …" if len(found) > 3 else "")
            out.append(f"{label} matches more than one interface ({shown}).")
            return None
        return found[0]

    covered = {check(f"port:{p}", p) for p in ports}
    if ports:
        missing = [i for i in names.names if i not in covered]
        if missing:
            n = len(missing)
            out.append(f"{n} interface{'s' if n != 1 else ''} without a port: anchor "
                       f"(first: {missing[0]}).")
    for led in leds:
        if led.startswith("port:"):
            # A breakout lane's light, ``port:<name>:<n>``, is its port's.
            check(f"led:{led}", lane_base(led[5:], lambda n: bool(names.candidates(n))))
    for c in port_covers:
        check(f"{PORT_COVER}{c}", c)
    return out


def far_mismatches(near: dict | None, far: dict) -> list[str]:
    """What a far LOD lacks of the full model's bays, covers and LEDs."""
    out = []
    for key, prefix in (("bays", "bay"), ("empties", "empty"), ("leds", "led")):
        mine = (near or {}).get(key) or {}
        theirs = far.get(key) or {}
        for name in mine:
            if name not in theirs:
                out.append(f"The far model has no {prefix}:{name}.")
    return out + cameras.far_mismatches(near, far)


def capped(warnings: list[str]) -> list[str]:
    if len(warnings) <= MAX_WARNINGS:
        return warnings
    rest = len(warnings) - MAX_WARNINGS
    return warnings[:MAX_WARNINGS] + [f"…and {rest} more."]


def scan_result(obj, doc: dict, *, far: bool = False) -> tuple[dict, dict]:
    """The anchors to store for ``obj``'s new model (``doc`` its parsed JSON)
    and the upload's report ``{summary, counts, warnings}``. A far LOD is
    compared with the full model instead of the type."""
    anchors, warnings = scan(doc)
    if far:
        warnings += far_mismatches(obj.model_anchors, anchors)
    else:
        kind = "module-type" if type(obj).__name__ == "ModuleType" else "device-type"
        warnings += [m for _level, m in label_findings(doc, kind)]
        bay_names, ifaces = template_names(obj)
        warnings += mismatches(anchors, bay_names, interface_matcher(obj, ifaces))
        mode = (obj.model_anchors or {}).get("empty_mode")
        if mode in EMPTY_MODES:
            anchors["empty_mode"] = mode
        # The views of the pack stay with a model uploaded in its place; the
        # viewer offers those it can show (model_views.offered).
        for key in ("views", "inside"):
            if (obj.model_anchors or {}).get(key):
                anchors[key] = obj.model_anchors[key]
    report = {"summary": summary(anchors), "counts": counts(anchors),
              "warnings": capped(warnings)}
    return anchors, report


def report_for(obj) -> dict | None:
    """The stored model's report, recomputed against the type as it is now."""
    anchors = obj.model_anchors
    if not anchors or not obj.model_3d:
        return None
    bay_names, ifaces = template_names(obj)
    return {"summary": summary(anchors), "counts": counts(anchors),
            "warnings": capped(mismatches(anchors, bay_names,
                                          interface_matcher(obj, ifaces)))}


# ── ports from anchors ──────────────────────────────────────────────────────

def _upright(up: str, front: str):
    """The room's up/front turn as a 4x4 (api.model_ports._rotation)."""
    from .model_ports import _rotation

    r = _rotation(up, front)
    return [r[0] + [0.0], r[1] + [0.0], r[2] + [0.0], [0.0, 0.0, 0.0, 1.0]]


def _port_points(anchors):
    """``(name, place, normal, opening, outline, part)`` of each port."""
    ports = (anchors or {}).get("ports")
    for name, a in (ports.items() if isinstance(ports, dict) else ()):
        if isinstance(a, dict):
            yield (str(name), _vec(a.get("p"), 3, (0.0, 0.0, 0.0)),
                   _vec(a.get("n"), 3, (0.0, 0.0, 1.0)), opening(a), a.get("o"),
                   a.get("part"))


def posed_opening(m, op):
    """An ``opening`` carried through a transform ``m`` (a module's bay)."""
    if op is None:
        return None
    w, h, r, u, n = op
    v = unit(cross(n, u))
    su, sv = _length(apply_dir(m, u)), _length(apply_dir(m, v))
    return w * su, h * sv, r * min(su, sv), unit(apply_dir(m, u)), unit(apply_dir(m, n))


def port_doc(owner, parts, rename=None) -> dict | None:
    """The ``model_ports`` doc the anchors give ``owner``'s model (a device
    type's or a device's own) with ``parts`` installed: ``[(bay_name,
    render, module_anchors)]``, ``render`` turning a module's anchor name
    into the device's interface name as ``rename`` does the chassis' (both
    api.anchor_names: a stack member's real names). Either may return
    ``(kind, name)`` instead of a name - a power inlet's anchor is a
    ``power-port`` (spec 1.6); a bare name is an interface. None when no
    port anchor applies or the model's box is unknown."""
    anchors = owner.model_anchors or {}
    box = anchors.get("box")
    if not (isinstance(box, list) and len(box) == 2):
        return None
    points: list[tuple[str, list, list, tuple | None, list | None, str | None]] = []
    for name, p, n, op, o, part in _port_points(anchors):
        points.append((rename(name) if rename is not None else name, p, n, op, o, part))
    # A renamer may answer (kind, name); a bare name is an interface.
    bays = anchors.get("bays") or {}
    for bay_name, render, mod in parts:
        bay = bays.get(bay_name)
        if not isinstance(bay, dict):
            continue
        m = unflat(bay.get("m"))
        for name, p, n, op, o, _part in _port_points(mod):
            # A module moves with the part its bay is in.
            points.append((render(name), apply_point(m, p), apply_dir(m, n),
                           posed_opening(m, op), o, bay.get("part")))
    if not points:
        return None
    r = _upright(owner.model_3d_up or "y", owner.model_3d_front or "+z")
    box = (_vec(box[0], 3, (0.0, 0.0, 0.0)), _vec(box[1], 3, (0.0, 0.0, 0.0)))
    corners = [apply_point(r, c) for c in _corners(*box)]
    lo = [min(c[i] for c in corners) for i in range(3)]
    hi = [max(c[i] for c in corners) for i in range(3)]
    size = [b - a for a, b in zip(lo, hi, strict=False)]
    if min(size) <= 0:
        return None
    longest = max(size)
    ports, seen = [], set()
    for named, p, n, op, o, part in points:
        kind, name = named if isinstance(named, tuple) else ("interface", named)
        if not name or len(name) > 64 or name in seen:
            continue
        seen.add(name)
        q = apply_point(r, p)
        entry = {
            "kind": kind, "name": name,
            "p": [round(min(1.0, max(0.0, (q[i] - lo[i]) / size[i])), 5) for i in range(3)],
            "n": [round(x, 5) for x in unit(apply_dir(r, n))],
        }
        if op is not None:
            w, h, rad, u, _n = op
            # Shares of the upright box's longest edge: the model is fitted
            # with one uniform scale, so the room turns them into metres
            # with its fitted size alone.
            entry["s"] = [round(w / longest, 6), round(h / longest, 6)]
            entry["u"] = [round(x, 5) for x in unit(apply_dir(r, u))]
            if rad > 0:
                entry["r"] = round(rad / longest, 6)
            if o:
                entry["o"] = o
        if part:
            entry["part"] = part
        ports.append(entry)
    return {"bounds": [round(s, 6) for s in size], "ports": ports}
