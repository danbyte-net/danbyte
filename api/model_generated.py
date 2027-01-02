"""Generated 3D models (#544): a device or module type without an uploaded
model drawn from what the type records.

A type whose ``model_3d`` is empty still draws as a model: its body at its
real size (``width_mm`` / ``height_mm`` / ``depth_mm``, else the rack face -
19 inches by its units), rack ears where it has them, and on its faces an
opening for every component that takes a cable, laid out in tidy blocks as a
faceplate is. Module bays become slots with a blank plate; an installed
module without a model of its own is generated to fit its slot.

The layout is worked out here, once, so the server and the browser agree on
it: ``layout`` turns a plain spec (``spec_of``) into the doc the browser
draws (frontend floorplan3d/model-generated: every part is an axis-aligned
box) and ``anchors`` into the same anchors doc a scanned model stores
(api.model_anchors): ``port:<name>`` with its opening size, ``bay:<name>``
and ``empty:<name>``. Everything that reads anchors - the room's port
markers and cable ends (api.model_ports), the face-ports payload, plugs in
cabled ports, the assembly of installed modules, the studio's photo ports -
treats a generated model as any other.

The frame is a model's: metres, Y up, the front face on z = 0 facing -Z,
the body running back to z = depth, centred on X. A module's origin is its
mount point, the middle of its front face's bottom edge.

Openings are the studio table's port boxes (lib/studio-projection.json,
api.model_projection) - an RJ45 jack's housing, an SFP cage, an IEC inlet.
When a face is too small for its ports at their size they close up first,
then shrink together; the anchors carry the size drawn.

With the tenant's **port parts** (api.port_parts) a port whose type a part
lists is laid out at the part's opening and pitch instead, and carries the
part's name, its origin on the face plane (``c``) and up (``v``); the body
is drawn hollow, its face plates cut for every part and slot, and the
browser places a copy of the part's model in each opening. The anchor sits
where a plug seats in the part. The parts' ids and sha256 are in the
layout, so a part's change gives every generated model a new version, and
the tenant's parts revision is part of the memo's key.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import time
import uuid

#: 2: port parts (api.port_parts), and port frames as a scan's (X = up ×
#: out, so a plug seats upright on the front too). 3: rear ports behind the
#: front ports that map to them; a patch panel's ports spread over its face.
GENERATOR_VERSION = 3
#: A generated model is fitted as authored: its own size, in metres.
OPTIONS = {"fit": "native", "up": "y", "front": "-z"}

# ── rack geometry (mm) ──────────────────────────────────────────────────────
RACK_FACE_MM = 482.6
#: The opening between a 19-inch rack's rails: the widest a body can be.
RACK_OPENING_MM = 450.0
#: A recorded width this wide is across the ears, not the body.
EAR_FRAME_MIN_MM = 470.0
RACK_BODY_MM = 440.0
HALF_BODY_MM = 217.0
U_MM = 44.45
#: A unit's gear is this much shorter than its pitch.
U_CLEARANCE_MM = 0.8
EAR_MM_DEFAULT = 2.0
#: Desktop / 0U gear with no recorded size.
DESKTOP_H_MM = 44.0
DESKTOP_MIN_W_MM = 160.0
#: Default depths by what the type is.
DEPTH_PANEL_MM = 100.0
DEPTH_1U_MM = 350.0
DEPTH_TALL_MM = 500.0
DEPTH_DESKTOP_MM = 200.0
DEPTH_MODULE_MM = 150.0
#: A module with no slot to fill.
MODULE_H_MM = 40.0
MODULE_MIN_W_MM = 80.0

# ── faceplate details (mm) ──────────────────────────────────────────────────
#: How far a port's housing and its mouth stand out of their face.
RIM_PROUD = 0.6
MOUTH_PROUD = 0.7
#: A slot's frame, its blank plate, and how far an installed module's face
#: stands out (so its ports end where the frame does).
FRAME_PROUD = 1.0
FRAME_MM = 1.0
PLATE_PROUD = 0.8
MODULE_SET_OUT = 0.3
#: A hollow body's walls and face plates (port parts run in behind them).
HOLLOW_WALL_MM = 1.0
LABEL_MM = 2.0
#: A port or status light (w x h) and how far it stands out.
LED_MM = (2.4, 1.4)
LED_PROUD = 0.3
LABEL_BAND_MM = 3.2
#: Horizontal gap between ports, the gap between blocks and the extra gap
#: every six columns on a patch panel - loose, tight and tightest.
GAP_LEVELS = ((2.0, 8.0, 3.0), (1.0, 5.0, 0.0), (0.4, 3.0, 0.0))
ROW_GAP_MM = 1.0
#: A patch panel with room spreads its ports towards a real panel's pitch
#: and gap between groups of six, filling up to this share of its width,
#: and puts one row in each unit when it has a unit per row.
PANEL_PITCH_MM = 17.5
PANEL_GANG_MM = 10.0
PANEL_FILL = 0.9
BAY_GAP_MM = 2.0
BAY_MIN_W_MM = 30.0
BAY_MIN_H_MM = 12.0
#: The bays' share of a face shared with ports: at least this wide each.
BAY_WANT_W_MM = 50.0

#: Interface types with no opening on the box.
_NO_OPENING_GROUPS = ("Wireless", "Cellular")

#: Per opening kind: the mouth inside the housing, as shares of its size,
#: and the housing's material.
_GLYPHS = {
    "rj45": ("rim_dark", "rj45"),
    "sfp": ("rim_metal", "cage"),
    "qsfp": ("rim_metal", "cage"),
    "osfp": ("rim_metal", "cage"),
    "cfp": ("rim_metal", "cage"),
    "usb": ("rim_metal", "cage"),
    "usbc": ("rim_metal", "pill"),
    "serial": ("rim_metal", "serial"),
    "lc": ("rim_fiber", "duplex"),
    "mpo": ("rim_fiber", "slit"),
    "coax": ("rim_metal", "round"),
    "iec": ("rim_dark", "inlet"),
    "iec_c20": ("rim_dark", "inlet"),
    "stack": ("rim_metal", "slit"),
    "mrj21": ("rim_metal", "slit"),
    "punch": ("rim_dark", "strip"),
    "other": ("rim_dark", "cage"),
}
#: A punch-down port is a strip of its positions side by side, up to this
#: many (one patch panel row).
PUNCH_MAX_POSITIONS = 24

#: The faces each component kind goes on, by owner kind.
FRONT = "front"
REAR = "rear"
_DEVICE_KINDS = (
    ("interface", "interface_templates", FRONT),
    ("front-port", "front_port_templates", FRONT),
    ("console-port", "console_port_templates", FRONT),
    ("console-server-port", "console_server_port_templates", FRONT),
    ("aux-port", "aux_port_templates", FRONT),
    ("power-outlet", "power_outlet_templates", FRONT),
    ("rear-port", "rear_port_templates", REAR),
    ("power-port", "power_port_templates", REAR),
)
_MODULE_KINDS = (
    ("interface", "interface_templates", FRONT),
    ("front-port", "front_port_templates", FRONT),
    ("power-port", "power_port_templates", FRONT),
    ("rear-port", "rear_port_templates", REAR),
)
_KIND_ORDER = {k: i for i, (k, _r, _f) in enumerate(_DEVICE_KINDS)}

_TRAILING = re.compile(r"(\d+)\D*$")


def _no_opening_types() -> frozenset:
    from .dcim_choices import INTERFACE_TYPE_CHOICES, VIRTUAL_INTERFACE_TYPES

    out = set(VIRTUAL_INTERFACE_TYPES)
    for group, opts in INTERFACE_TYPE_CHOICES:
        if group in _NO_OPENING_GROUPS and isinstance(opts, (list, tuple)):
            out.update(v for v, _ in opts)
    return frozenset(out)


# ── the spec: what a type records ───────────────────────────────────────────

def spec_of(owner) -> dict:
    """The plain spec ``layout`` reads, from a device type's or module
    type's templates. Interfaces with no opening (virtual, wireless,
    cellular) and grounding aux points are left out."""
    from .models import ModuleType
    from .natural import natural_key

    module = isinstance(owner, ModuleType)
    skip = _no_opening_types()
    rears = {r.id: r.name for r in owner.rear_port_templates.all()}
    ports = []
    for kind, rel, face in (_MODULE_KINDS if module else _DEVICE_KINDS):
        rows = sorted(getattr(owner, rel).all(), key=lambda r: natural_key(r.name))
        for r in rows:
            t = str(getattr(r, "type", "") or "")
            if kind == "interface" and t in skip:
                continue
            if kind == "aux-port" and t == "grounding":
                continue
            port = {"kind": kind, "name": r.name, "type": t, "face": face,
                    "mgmt": bool(getattr(r, "mgmt_only", False))}
            if kind in ("front-port", "rear-port"):
                port["positions"] = int(getattr(r, "positions", 1) or 1)
            if kind == "front-port" and r.rear_port_template_id in rears:
                port["rear"] = rears[r.rear_port_template_id]
                port["rear_position"] = int(r.rear_port_position or 1)
            ports.append(port)
    if module:
        return {"kind": "module", "ports": ports, "bays": []}
    bays = sorted(owner.module_bay_templates.all(), key=lambda b: natural_key(b.name))
    mount = owner.rack_mount if isinstance(owner.rack_mount, dict) else None
    return {
        "kind": "device",
        "u": int(owner.u_height or 0),
        "din": bool(owner.din_profiles),
        "rack_width": owner.rack_width or "full",
        "width_mm": float(owner.width_mm) if owner.width_mm else None,
        "height_mm": float(owner.height_mm) if owner.height_mm else None,
        "depth_mm": float(owner.depth_mm) if owner.depth_mm else None,
        # Loose brackets are not part of the box.
        "ears": mount.get("ears") and not mount.get("ears_loose") if mount else None,
        "ear_mm": mount.get("ear_mm") if mount else None,
        "ports": ports,
        "bays": [{"name": b.name, "position": b.position or ""} for b in bays],
    }


# ── small geometry helpers ──────────────────────────────────────────────────

def _r(v: float) -> float:
    return round(v, 6)


class _Face:
    """A face's 2D frame: layout coordinates (``lx`` along its long side
    from its start, ``ly`` up its short side) to the model frame. A face
    taller than it is wide (a 0U strip) is laid out along its height,
    top down."""

    def __init__(self, face: str, w: float, h: float, z: float, y0: float = 0.0):
        self.face = face
        self.w, self.h, self.z, self.y0 = w, h, z, y0
        self.vertical = h > w * 1.6
        self.length = h if self.vertical else w
        self.short = w if self.vertical else h
        # Out of the face, and which way world X runs as the viewer reads
        # left to right: on the front that is -X.
        self.out = -1.0 if face == FRONT else 1.0
        self.xdir = -1.0 if face == FRONT else 1.0

    def rect(self, lx: float, ly: float, w: float, h: float):
        """A layout rect (centre and size, mm) → world ``(cx, cy, w, h)``
        (m) on the face plane."""
        lx, ly, w, h = lx / 1000, ly / 1000, w / 1000, h / 1000
        if self.vertical:
            cx = self.xdir * (ly - self.short / 2)
            cy = self.y0 + self.h - lx
            return cx, cy, h, w
        return self.xdir * (lx - self.length / 2), self.y0 + ly, w, h

    def local(self, cx: float, cy: float) -> tuple[float, float]:
        """A world point on a wide face (m) → layout ``(lx, ly)`` (mm)."""
        return (cx / self.xdir + self.length / 2) * 1000, (cy - self.y0) * 1000

    def local_rect(self, rect) -> tuple[float, float, float, float]:
        """A world rect on a wide face → layout ``(x0, y0, x1, y1)`` (mm)."""
        cx, cy, w, h = rect
        lx, ly = self.local(cx, cy)
        return lx - w * 500, ly - h * 500, lx + w * 500, ly + h * 500

    def slab(self, mat, rect, near: float, far: float = 0.0):
        """A box on the face: ``rect`` (world centre and size) from ``far``
        to ``near`` mm out of the face."""
        cx, cy, w, h = rect
        z0 = self.z + self.out * far / 1000
        z1 = self.z + self.out * near / 1000
        return [mat, _r(cx - w / 2), _r(cy - h / 2), _r(min(z0, z1)),
                _r(cx + w / 2), _r(cy + h / 2), _r(max(z0, z1))]

    @property
    def normal(self):
        return [0.0, 0.0, self.out]

    def across(self, flip: bool = False):
        """A port's local X: along the opening's width (the long side),
        with its up (``up``) and the face normal a right-handed frame, as a
        scanned model's port empties are: X = up × normal - on the front
        (facing -Z) that is -X. Turned 180 degrees (``flip``) it reverses."""
        s = -1.0 if flip else 1.0
        if self.vertical:
            return [0.0, s, 0.0]
        return [s * self.out, 0.0, 0.0]

    def up(self, flip: bool = False):
        """A port's up (its part's +Y): world up on a wide face; on a 0U
        strip, where openings run up the face, across it."""
        s = -1.0 if flip else 1.0
        if self.vertical:
            return [-s * self.out, 0.0, 0.0]
        return [0.0, s, 0.0]


def _mm(v: float) -> float:
    return v / 1000.0


# ── port blocks ─────────────────────────────────────────────────────────────

def _box_of(kind: str, type_: str, positions: int = 1,
            parts: dict | None = None) -> tuple[str, float, float, str | None]:
    """A port's opening, its size (mm) and the port part it takes (or
    None). A port part's opening is its index's ``opening_mm``; a
    punch-down block's box is one position: the strip is as wide as its
    positions (a strip of several takes no part)."""
    from .model_projection import port_box_kind, table
    from .port_parts import part_for

    box = port_box_kind(kind, type_)
    name = part_for(parts, type_) if parts else None
    if name and not (box == "punch" and int(positions or 1) > 1):
        w, h = parts[name]["opening"]
        return box, float(w), float(h), name
    w, h = table()["port_box_mm"][box]
    if box == "punch":
        w *= min(max(int(positions or 1), 1), PUNCH_MAX_POSITIONS)
    return box, float(w), float(h), None


def _groups(ports: list[dict], panel: bool, parts: dict | None = None) -> list[dict]:
    """Ports in blocks: one per component kind and opening (and strip
    length, and port part), in kind order then first appearance;
    management interfaces in their own block. A block of port parts is
    spaced at the part's pitch (``gap`` / ``row_gap``), as real gear is."""
    out: dict = {}
    for p in ports:
        box, w, h, part = _box_of(p["kind"], p["type"], p.get("positions", 1), parts)
        key = (p["kind"], box, w, p["mgmt"], part)
        g = out.get(key)
        if g is None:
            g = out[key] = {"kind": p["kind"], "box": box, "w": w, "h": h,
                            "mgmt": p["mgmt"], "ports": [], "part": part,
                            "gap": None, "row_gap": ROW_GAP_MM}
            if part:
                px, py = parts[part]["pitch"]
                g["gap"] = max(px - w, 0.0)
                g["row_gap"] = max(py - h, 0.0)
        g["ports"].append(p)
    groups = sorted(out.values(), key=lambda g: (
        g["mgmt"], _KIND_ORDER.get(g["kind"], 99)))
    for g in groups:
        n = len(g["ports"])
        # A patch panel reads in rows of up to 24, left to right; a switch's
        # jacks pair up top and bottom (1 over 2).
        g["row_major"] = panel or g["kind"] in ("front-port", "rear-port", "power-outlet")
        if g["row_major"]:
            g["natural"] = max(1, math.ceil(n / 24))
        elif g["kind"] == "interface" and n >= 10:
            g["natural"] = 2
        else:
            g["natural"] = 1
    return groups


def _row_gap(g: dict) -> float:
    return g.get("row_gap", ROW_GAP_MM)


def _col_gap(g: dict, level: int) -> float:
    """The gap between a block's columns: a port part's pitch, else the
    level's."""
    return GAP_LEVELS[level][0] if g.get("gap") is None else g["gap"]


def _block_h(g: dict, rows: int, labels: bool) -> float:
    rg = _row_gap(g)
    if not labels:
        return rows * g["h"] + (rows - 1) * rg
    if g["row_major"]:
        return rows * (g["h"] + LABEL_BAND_MM) + (rows - 1) * rg
    bands = 2 if rows > 1 else 1
    return rows * g["h"] + (rows - 1) * rg + bands * LABEL_BAND_MM


def _block_w(g: dict, rows: int, level: int) -> float:
    _gap, _block, gang = GAP_LEVELS[level]
    gap = _col_gap(g, level)
    cols = math.ceil(len(g["ports"]) / rows)
    w = cols * g["w"] + (cols - 1) * gap
    if g["row_major"] and gang:
        w += ((cols - 1) // 6) * gang
    return w


def _rows_max(g: dict, height: float, labels: bool) -> int:
    """The most rows that fit ``height`` (at least one)."""
    n = len(g["ports"])
    r = 0
    while r < n and _block_h(g, r + 1, labels) <= height:
        r += 1
    return max(r, 1)


def _plan_with(groups: list[dict], width: float, height: float, with_labels: bool) -> dict:
    caps = [_rows_max(g, height, with_labels) for g in groups]
    best = None
    for level in range(len(GAP_LEVELS)):
        rows = [min(g["natural"], cap) for g, cap in zip(groups, caps, strict=True)]

        def total(rows=rows, level=level):
            return (sum(_block_w(g, r, level) for g, r in zip(groups, rows, strict=True))
                    + GAP_LEVELS[level][1] * (len(groups) - 1))

        while total() > width:
            grow = [i for i in range(len(groups)) if rows[i] < caps[i]]
            if not grow:
                break
            i = max(grow, key=lambda i: _block_w(groups[i], rows[i], level))
            rows[i] += 1
        best = (level, rows, total())
        if best[2] <= width:
            break
    level, rows, w = best
    labels = [with_labels and _block_h(g, rows[i], True) <= height
              for i, g in enumerate(groups)]
    h = max(_block_h(g, rows[i], labels[i]) for i, g in enumerate(groups))
    scale = min(1.0, width / w if w > 0 else 1.0, height / h if h > 0 else 1.0)
    return {"rows": rows, "labels": labels, "level": level, "scale": scale,
            "width": w * scale, "height": h * scale}


def _plan(groups: list[dict], width: float, height: float) -> dict:
    """Rows, gaps and scale for ``groups`` in a ``width`` x ``height`` band:
    each block at its natural rows, more rows for the widest while the band
    is too narrow, then tighter gaps, then everything shrunk to fit. The
    printed numbers go first when dropping them saves shrinking."""
    if not groups:
        return {"rows": [], "labels": [], "level": 0, "scale": 1.0, "width": 0.0,
                "height": 0.0}
    plan = _plan_with(groups, width, height, True)
    if plan["scale"] < 1.0:
        bare = _plan_with(groups, width, height, False)
        if bare["scale"] > plan["scale"] + 1e-6:
            return bare
    return plan


def _label_of(name: str, index: int) -> str:
    m = _TRAILING.search(name)
    return m.group(1) if m else str(index + 1)


class _Builder:
    """Collects a model's boxes, covers, labels, ports and bays."""

    def __init__(self, parts: dict | None = None, hollow: bool = False):
        self.boxes: list = []
        self.covers: dict[str, list] = {}
        self.labels: list = []
        self.planes: list = []
        self.ports: dict[str, dict] = {}
        self.bays: dict[str, dict] = {}
        self.leds: dict[str, list] = {}
        self.parts = parts or {}
        #: The body is drawn as walls, its faces as plates with an opening
        #: cut for every port part and slot (``holes``, world rects).
        self.hollow = hollow
        self.holes: dict[str, list] = {FRONT: [], REAR: []}
        self.used: set[str] = set()
        #: Every opening drawn, by face (world rects).
        self.rects: dict[str, list] = {FRONT: [], REAR: []}

    def merge(self, other: _Builder, face: str):
        """What ``other`` laid out on ``face`` (its ports, openings and
        numbers), added to this model."""
        self.boxes.extend(other.boxes)
        self.holes[face].extend(other.holes[face])
        self.rects[face].extend(other.rects[face])
        self.labels.extend(other.labels)
        self.used |= other.used
        for name, entry in other.ports.items():
            self.ports.setdefault(name, entry)

    def port(self, face: _Face, p: dict, box: str, lx: float, ly: float,
             w: float, h: float, part: str | None = None, flip: bool = False):
        """One opening and its anchor: its housing and mouth drawn as boxes,
        or - with a port part - the opening cut in the face for the part
        the browser places there. ``flip``: the part turned 180 degrees
        about the face normal (a two-row bank's lower row)."""
        rect = face.rect(lx, ly, w, h)
        cx, cy, _w, _h = rect
        up = face.up(flip)
        self.rects[face.face].append(rect)
        if part:
            self.holes[face.face].append(rect)
        else:
            rim_mat, glyph = _GLYPHS.get(box, _GLYPHS["other"])
            self.boxes.append(face.slab(rim_mat, rect, RIM_PROUD))
            for gx, gy, gw, gh in _mouths(glyph, w, h):
                self.boxes.append(face.slab("mouth", face.rect(lx + gx, ly + gy, gw, gh),
                                            MOUTH_PROUD, RIM_PROUD - 0.05))
        if p["name"] in self.ports:
            return
        entry = {"kind": p["kind"], "box": box,
                 "p": [_r(cx), _r(cy), _r(face.z + face.out * _mm(RIM_PROUD))],
                 "n": face.normal, "s": [_r(_mm(w)), _r(_mm(h))], "u": face.across(flip),
                 "v": up}
        if part:
            # The part's origin on the face plane; the anchor where a plug
            # seats in it, at the part's scale on this face.
            info = self.parts[part]
            k = w / info["opening"][0] if info["opening"][0] else 1.0
            sz, sy = (_mm(v) * k for v in info["seat"])
            centre = [cx, cy, face.z]
            entry["part"] = part
            entry["c"] = [_r(v) for v in centre]
            entry["p"] = [_r(centre[i] + face.normal[i] * sz + up[i] * sy) for i in range(3)]
            if abs(k - 1.0) > 1e-6:
                entry["k"] = _r(k)
            self.used.add(part)
        self.ports[p["name"]] = entry

    def led(self, face: _Face, led_id: str, lx: float, ly: float, w: float, h: float):
        """A status light: its own small box (material ``LED``)."""
        if led_id in self.leds:
            return
        _m, *box = face.slab("led", face.rect(lx, ly, w, h), LED_PROUD)
        self.leds[led_id] = box

    def label(self, face: _Face, text: str, lx: float, ly: float, size: float):
        cx, cy, _w, _h = face.rect(lx, ly, 0, 0)
        self.labels.append([face.face, text, _r(cx), _r(cy), _r(_mm(size))])


def _mouths(glyph: str, w: float, h: float) -> list[tuple[float, float, float, float]]:
    """A glyph's dark openings inside its housing (mm, centre offsets and
    sizes)."""
    if glyph == "rj45":
        mw, mh = w * 0.84, h * 0.6
        return [(0, h * 0.06, mw, mh), (0, h * 0.06 - mh / 2 - h * 0.07, w * 0.4, h * 0.14)]
    if glyph == "duplex":
        return [(-w * 0.22, 0, w * 0.34, h * 0.62), (w * 0.22, 0, w * 0.34, h * 0.62)]
    if glyph == "slit":
        return [(0, 0, w * 0.74, h * 0.34)]
    if glyph == "round":
        return [(0, 0, w * 0.5, h * 0.5)]
    if glyph == "pill":
        return [(0, 0, w * 0.82, h * 0.6)]
    if glyph == "serial":
        return [(0, 0, w * 0.78, h * 0.6)]
    if glyph == "inlet":
        return [(0, 0, w * 0.72, h * 0.66)]
    if glyph == "strip":
        # A slot per position, each as wide as the box is tall.
        n = max(1, round(w / (h * 13 / 8)))
        pitch = w / n
        return [(-w / 2 + pitch * (i + 0.5), 0, pitch * 0.6, h * 0.36) for i in range(n)]
    inset = min(1.6, w * 0.15, h * 0.15)
    return [(0, 0, w - 2 * inset, h - 2 * inset)]


def _spread_steps(g: dict, rows: int, level: int) -> tuple[float, float]:
    """How much a panel block's column pitch and gap between groups of six
    can grow (mm) towards a real panel's."""
    if not g["row_major"]:
        return 0.0, 0.0
    gang = GAP_LEVELS[level][2]
    return (max(0.0, PANEL_PITCH_MM - g["w"] - _col_gap(g, level)),
            max(0.0, PANEL_GANG_MM - gang) if gang else 0.0)


def _spread_gain(g: dict, rows: int, level: int) -> float:
    cols = math.ceil(len(g["ports"]) / rows)
    dp, dg = _spread_steps(g, rows, level)
    return (cols - 1) * dp + ((cols - 1) // 6) * dg


def _place_ports(b: _Builder, face: _Face, groups: list[dict], x0: float, y0: float,
                 width: float, height: float, centre: bool, leds: bool = False,
                 spread: bool = False):
    """``groups`` laid out in the band from ``(x0, y0)``, ``width`` x
    ``height`` (layout mm): blocks left to right, each centred up the
    band. ``spread`` (a patch panel's face): with room to spare, the
    columns spread towards a real panel's pitch and the rows one to a unit.
    Returns the width used."""
    plan = _plan(groups, width, height)
    if not groups:
        return 0.0
    s = plan["scale"]
    _gap, block_gap, gang = (v * s for v in GAP_LEVELS[plan["level"]])
    used, t = plan["width"], 0.0
    spread = spread and not face.vertical and plan["scale"] >= 1.0 and plan["level"] == 0
    if spread:
        grow = sum(_spread_gain(g, r, 0) for g, r in zip(groups, plan["rows"], strict=True))
        room = min(width, PANEL_FILL * face.length * 1000) - used
        if grow > 0 and room > 0:
            t = min(1.0, room / grow)
            used += t * grow
    units = int((face.short * 1000 + U_CLEARANCE_MM) / U_MM + 1e-6)
    x = x0 + ((width - used) / 2 if centre else 0.0)
    for g, rows, labels in zip(groups, plan["rows"], plan["labels"], strict=True):
        n = len(g["ports"])
        cols = math.ceil(n / rows)
        pw, ph = g["w"] * s, g["h"] * s
        dp, dg = _spread_steps(g, rows, plan["level"]) if spread else (0.0, 0.0)
        gap = _col_gap(g, plan["level"]) * s + t * dp
        g_gang = gang + t * dg
        row_gap = _row_gap(g) * s
        band = LABEL_BAND_MM * s if labels else 0.0
        bh = _block_h(g, rows, labels) * s
        pitch_y = ph + band + row_gap
        top = y0 + (height + bh) / 2
        if spread and g["row_major"] and 1 < rows <= units:
            # One row to a unit, where the face has them: the openings
            # (not their numbers) centred, so each sits mid-unit.
            tall = (rows - 1) * max(pitch_y, U_MM) + ph + band
            if tall + band <= height + 1e-9:
                pitch_y = max(pitch_y, U_MM)
                top = y0 + (height + tall + band) / 2
        bw = _block_w(g, rows, plan["level"]) * s + (
            t * _spread_gain(g, rows, plan["level"]) if spread else 0.0)
        for i, p in enumerate(g["ports"]):
            if g["row_major"]:
                row, col = divmod(i, cols)
            else:
                col, row = divmod(i, rows)
            gangs = (col // 6) * g_gang if g["row_major"] and gang else 0.0
            lx = x + col * (pw + gap) + gangs + pw / 2
            if g["row_major"]:
                cy = top - row * pitch_y - band - ph / 2
            else:
                cy = top - band - row * (ph + row_gap) - ph / 2
            # A switch's two-row bank: the lower row's parts turned over,
            # latch to the gap between the rows, as real jacks and cages are.
            flip = bool(g.get("part")) and not g["row_major"] and rows == 2 and row == 1
            b.port(face, p, g["box"], lx, cy, pw, ph, g.get("part"), flip)
            if labels:
                text = _label_of(p["name"], i)
                size = LABEL_MM * s
                above = g["row_major"] or row == 0
                ly = None
                if above:
                    ly = cy + ph / 2 + band / 2
                elif row == rows - 1:
                    ly = cy - ph / 2 - band / 2
                if ly is not None:
                    b.label(face, text, lx, ly, size)
                    # A switch's port light, at the cell's edge beside its
                    # number.
                    if leds and g["kind"] == "interface":
                        lw, lh = LED_MM[0] * s, LED_MM[1] * s
                        b.led(face, f"port:{p['name']}", lx - pw / 2 + lw / 2 + 0.3 * s,
                              ly, lw, lh)
        x += bw + block_gap
    return used


# ── bays ────────────────────────────────────────────────────────────────────

def _bay_grid(n: int, width: float, height: float) -> tuple[int, int]:
    """Rows and columns for ``n`` slots in a ``width`` x ``height`` region:
    slots about three times as wide as tall, as line cards and inserts are."""
    best, score = (1, n), None
    for rows in range(1, n + 1):
        cols = math.ceil(n / rows)
        w = (width - (cols - 1) * BAY_GAP_MM) / cols
        h = (height - (rows - 1) * BAY_GAP_MM) / rows
        if w < BAY_MIN_W_MM or h < BAY_MIN_H_MM:
            continue
        s = abs(math.log((w / h) / 3.0))
        if score is None or s < score - 1e-9:
            best, score = (rows, cols), s
    return best


def _place_bays(b: _Builder, face: _Face, bays: list[dict], x0: float, y0: float,
                width: float, height: float, depth: float):
    rows, cols = _bay_grid(len(bays), width, height)
    # A face too small for its slots closes the gaps up.
    gx = min(BAY_GAP_MM, width / (4 * cols))
    gy = min(BAY_GAP_MM, height / (4 * rows))
    sw = max((width - (cols - 1) * gx) / cols, 1.0)
    sh = max((height - (rows - 1) * gy) / rows, 1.0)
    for i, bay in enumerate(bays):
        row, col = divmod(i, cols)
        lx = x0 + col * (sw + gx) + sw / 2
        ly = y0 + height - row * (sh + gy) - sh / 2
        rect = face.rect(lx, ly, sw, sh)
        cx, cy, w, h = rect
        # The slot: a dark hole, framed. In a hollow body (port parts) it is
        # cut through the face - a module's parts run in behind its face -
        # with its dark back on the far wall.
        if b.hollow:
            b.holes[face.face].append(rect)
            back = depth - _mm(HOLLOW_WALL_MM)
            b.boxes.append(face.slab("slot", rect, -back * 1000 + 0.05, -back * 1000))
        else:
            b.boxes.append(face.slab("slot", rect, 0.05))
        f = FRAME_MM
        for fr in ((cx, cy + h / 2 + f / 2 / 1000, w + 2 * f / 1000, f / 1000),
                   (cx, cy - h / 2 - f / 2 / 1000, w + 2 * f / 1000, f / 1000),
                   (cx - w / 2 - f / 2 / 1000, cy, f / 1000, h),
                   (cx + w / 2 + f / 2 / 1000, cy, f / 1000, h)):
            b.boxes.append(face.slab("frame", fr, FRAME_PROUD))
        # Its blank plate, with a thumb screw at each end.
        plate = (cx, cy, w - 0.001, h - 0.001)
        screw = min(0.004, h * 0.4)
        cover = [face.slab("plate", plate, PLATE_PROUD, 0.1)]
        if w > 4 * screw:
            for sx in (cx - w / 2 + screw * 1.25, cx + w / 2 - screw * 1.25):
                cover.append(face.slab("screw", (sx, cy, screw, screw), FRAME_PROUD,
                                       PLATE_PROUD))
        b.covers[bay["name"]] = cover
        # An installed module's mount point: the middle of its face's bottom
        # edge, standing a little out of the slot. It fills the slot.
        tz = face.z + face.out * _mm(MODULE_SET_OUT)
        ty = cy - h / 2 + 0.0005
        b.bays[bay["name"]] = {
            "m": [1.0, 0.0, 0.0, _r(cx), 0.0, 1.0, 0.0, _r(ty), 0.0, 0.0, 1.0, _r(tz),
                  0.0, 0.0, 0.0, 1.0],
            "slot": [round(max(w * 1000 - 1, 1.0), 1), round(max(h * 1000 - 1, 1.0), 1),
                     round(max(depth * 1000 - MODULE_SET_OUT - 0.2, 10.0), 1)],
        }


# ── the layout ──────────────────────────────────────────────────────────────

def _finish(spec: dict) -> str:
    if spec["kind"] == "module":
        return "module"
    kinds = {p["kind"] for p in spec["ports"]}
    if "interface" not in kinds and kinds & {"front-port", "rear-port"}:
        return "panel"
    # A modular panel's ports all come with its inserts: a chassis of bays
    # with no interface, console or power port of its own is a panel. A
    # modular switch has at least a management port, console or inlet.
    if not kinds and spec.get("bays"):
        return "panel"
    return "switch"


def _needed_width(groups: list[dict], height: float) -> float:
    """What ``groups`` take at loose gaps and natural rows (mm)."""
    if not groups:
        return 0.0
    rows = [min(g["natural"], _rows_max(g, height, True)) for g in groups]
    return (sum(_block_w(g, r, 0) for g, r in zip(groups, rows, strict=True))
            + GAP_LEVELS[0][1] * (len(groups) - 1))


def _size(spec: dict, finish: str, slot, parts: dict | None = None) -> dict:
    """Body width, height, depth (mm), the frame across the ears (or None)
    and the ear plate's thickness. Rack gear (``u`` > 0) never draws
    taller than its units or wider than the rack face (#560), whatever
    size the type records."""
    front = [p for p in spec["ports"] if p["face"] == FRONT]
    if spec["kind"] == "module":
        if slot:
            w, h, d = slot
            return {"w": w, "h": h, "d": d, "frame": None, "ear": 0.0, "margin": 3.0}
        groups = _groups(front, False, parts)
        need = _needed_width(groups, MODULE_H_MM - 3)
        return {"w": max(MODULE_MIN_W_MM, need + 6), "h": MODULE_H_MM,
                "d": DEPTH_MODULE_MM, "frame": None, "ear": 0.0, "margin": 3.0}
    u = spec["u"]
    # DIN-rail gear is not racked by its units, whatever u_height it has.
    rack = u > 0 and not spec.get("din")
    half = spec["rack_width"] == "half"
    wmm = spec["width_mm"]
    ears = spec["ears"]
    if ears is None:
        ears = rack and not half and (not wmm or wmm >= 430)
    face = RACK_FACE_MM / 2 if half else RACK_FACE_MM
    across_ears = bool(ears and wmm and wmm >= EAR_FRAME_MIN_MM)
    frame = None
    if ears:
        frame = wmm if across_ears else face
    if wmm and not across_ears:
        w = wmm
    elif rack or ears:
        w = HALF_BODY_MM if half else RACK_BODY_MM
    else:
        h0 = spec["height_mm"] or DESKTOP_H_MM
        groups = _groups(front, finish == "panel", parts)
        w = max(DESKTOP_MIN_W_MM, _needed_width(groups, h0 - 4) + 16)
    if rack:
        # Between the rails, the ears no wider than the rack face.
        w = min(w, RACK_OPENING_MM / 2 if half else RACK_OPENING_MM)
        if frame is not None:
            frame = min(frame, face)
    if frame is not None and frame <= w:
        frame = None
    if rack:
        # Its units, a little shorter, at most: a recorded height that is
        # taller (a typo) is not drawn over the units above.
        h = u * U_MM - U_CLEARANCE_MM
        if spec["height_mm"]:
            h = min(spec["height_mm"], h)
    elif spec["height_mm"]:
        h = spec["height_mm"]
    else:
        h = DESKTOP_H_MM
    if spec["depth_mm"]:
        d = spec["depth_mm"]
    elif finish == "panel" and u > 0:
        d = DEPTH_PANEL_MM
    elif u == 0:
        d = DEPTH_DESKTOP_MM
    elif u >= 2:
        d = DEPTH_TALL_MM
    else:
        d = DEPTH_1U_MM
    ear = float(spec.get("ear_mm") or EAR_MM_DEFAULT) if frame else 0.0
    margin = 6.0 if w >= 200 else 3.0
    return {"w": w, "h": h, "d": d, "frame": frame, "ear": ear, "margin": margin}


def _ears(b: _Builder, size: dict):
    w, h, frame, t = (_mm(size["w"]), _mm(size["h"]), _mm(size["frame"]),
                      _mm(size["ear"]))
    for sign in (1.0, -1.0):
        x0, x1 = sorted((sign * w / 2, sign * frame / 2))
        b.boxes.append(["ear", _r(x0), 0.0, _r(-t), _r(x1), _r(h), 0.0])
        # The flange bent back along the side.
        fx0, fx1 = sorted((sign * w / 2, sign * (w / 2 + t)))
        b.boxes.append(["ear", _r(fx0), 0.0, 0.0, _r(fx1), _r(h), _r(min(0.025, _mm(size["d"])))])
        # A mounting slot near the top and bottom of every unit.
        cx = sign * (w + frame) / 4
        units = max(1, round((size["h"] + U_CLEARANCE_MM) / U_MM))
        for k in range(units):
            for off in (6.35, U_MM - 6.35):
                cy = _mm(k * U_MM + off)
                if cy > h - 0.003:
                    continue
                b.boxes.append(["mouth", _r(cx - 0.0045), _r(cy - 0.0032), _r(-t - 0.0001),
                                _r(cx + 0.0045), _r(cy + 0.0032), _r(-t)])


def _lay_face(b: _Builder, face: _Face, ports: list[dict], bays: list[dict],
              size: dict, finish: str):
    m = size["margin"]
    my = 1.5 if size["h"] < 60 else 3.0
    length = face.length * 1000 - 2 * m
    short = face.short * 1000 - 2 * my
    if length <= 0 or short <= 0:
        return
    groups = _groups(ports, finish == "panel", b.parts)
    centre = finish in ("panel", "module")
    leds = finish == "switch" and face.face == FRONT
    if leds and groups:
        # The system light, in the left margin.
        b.led(face, "SYS", m / 2, my + short - LED_MM[1], LED_MM[0], LED_MM[1])
    if not bays:
        _place_ports(b, face, groups, m, my, length, short, centre, leds, finish == "panel")
        return
    if not groups:
        _place_bays(b, face, bays, m, my, length, short, _mm(size["d"]))
        return
    need = _needed_width(groups, short)
    want = len(bays) * BAY_WANT_W_MM + (len(bays) - 1) * BAY_GAP_MM
    if need + GAP_LEVELS[0][1] + want <= length:
        used = _place_ports(b, face, groups, m, my, need, short, False, leds)
        x = m + used + GAP_LEVELS[0][1]
        _place_bays(b, face, bays, x, my, m + length - x, short, _mm(size["d"]))
        return
    top = _plan(groups, length, short / 2)
    if short / 2 >= BAY_MIN_H_MM and top["scale"] >= 1.0:
        ph = top["height"]
        _place_ports(b, face, groups, m, my + short - ph, length, ph, centre, leds)
        bh = short - ph - BAY_GAP_MM
        _place_bays(b, face, bays, m, my, length, bh, _mm(size["d"]))
        return
    # The ports get what the slots leave, at least 40%; the slots at least
    # a fifth.
    width = min(max(length - want - GAP_LEVELS[0][1], length * 0.4),
                length * 0.8 - GAP_LEVELS[0][1])
    used = _place_ports(b, face, groups, m, my, width, short, False, leds)
    x = m + used + GAP_LEVELS[0][1]
    _place_bays(b, face, bays, x, my, m + length - x, short, _mm(size["d"]))


#: A rear port that can't sit right behind its fronts looks this finely for
#: the nearest free spot.
BEHIND_STEP_MM = 0.5


def _behind(spec: dict) -> dict[str, list[dict]]:
    """The front ports that map to each rear port, by the rear port's name."""
    out: dict[str, list[dict]] = {}
    for p in spec["ports"]:
        if p["kind"] == "front-port" and p.get("rear"):
            out.setdefault(p["rear"], []).append(p)
    return out


def _clear(r, rects, eps: float = 1e-6) -> bool:
    """``r`` overlaps none of ``rects`` (they may touch, as parts at their
    pitch do)."""
    return not any(r[0] < o[2] - eps and o[0] < r[2] - eps
                   and r[1] < o[3] - eps and o[1] < r[3] - eps for o in rects)


def _lay_rear(b: _Builder, face: _Face, ports: list[dict], size: dict, finish: str,
              behind: dict[str, list[dict]]):
    """The rear face. A rear port that front ports map to sits right behind
    them, as on a real panel: at its front port's X (a trunk centred behind
    its fronts' span), its row's height, else the nearest free spot along
    the row. The rear ports nothing maps to are blocks in what is left. A
    face with no such ports, or one where they can't all fit, is laid out
    in blocks as the front is."""
    if not (behind and not face.vertical and _lay_behind(b, face, ports, size, finish, behind)):
        _lay_face(b, face, ports, [], size, finish)


def _lay_behind(b: _Builder, face: _Face, ports: list[dict], size: dict, finish: str,
                behind: dict[str, list[dict]]) -> bool:
    m = size["margin"]
    my = 1.5 if size["h"] < 60 else 3.0
    length = face.length * 1000 - 2 * m
    short = face.short * 1000 - 2 * my
    if length <= 0 or short <= 0:
        return False
    mapped, rest = [], []
    for p in ports:
        fronts = [f for f in behind.get(p["name"], ())
                  if p["kind"] == "rear-port" and f["name"] in b.ports]
        if fronts:
            mapped.append((p, fronts))
        else:
            rest.append(p)
    if not mapped:
        return False
    placed, rects = [], []
    for p, fronts in mapped:
        box, w, h, part = _box_of(p["kind"], p["type"], p.get("positions", 1), b.parts)
        # At the scale the fronts were drawn (a crowded front shrinks).
        k, spans, ys = 1.0, [], []
        for f in fronts:
            entry = b.ports[f["name"]]
            fw = _box_of(f["kind"], f["type"], f.get("positions", 1), b.parts)[1]
            if fw > 0:
                k = min(k, entry["s"][0] * 1000 / fw)
            cx, cy = (entry.get("c") or entry["p"])[:2]
            spans += [cx - entry["s"][0] / 2, cx + entry["s"][0] / 2]
            ys.append(cy)
        w, h = w * k, h * k
        if w > length or h > short:
            return False
        tx, ty = face.local((min(spans) + max(spans)) / 2, sum(ys) / len(ys))
        ty = min(max(ty, my + h / 2), my + short - h / 2)
        lo, hi = m + w / 2, m + length - w / 2
        spot = None
        for i in range(int(length / BEHIND_STEP_MM) * 2 + 1):
            lx = tx + BEHIND_STEP_MM * ((i + 1) // 2) * (1 if i % 2 else -1)
            if lx < lo - 1e-9 or lx > hi + 1e-9:
                continue
            r = (lx - w / 2, ty - h / 2, lx + w / 2, ty + h / 2)
            if _clear(r, rects):
                spot = lx
                break
        if spot is None:
            return False
        rects.append((spot - w / 2, ty - h / 2, spot + w / 2, ty + h / 2))
        placed.append((p, box, spot, ty, w, h, part, k))
    if rest:
        # The rest in blocks: centred, else at the left or right end, where
        # they clear the ports behind the fronts.
        groups = _groups(rest, finish == "panel", b.parts)
        plan = _plan(groups, length, short)
        extra = None
        for x0, width, centre in ((m, length, True), (m, plan["width"], False),
                                  (m + length - plan["width"], plan["width"], False)):
            trial = _Builder(b.parts, b.hollow)
            _place_ports(trial, face, groups, x0, my, width, short, centre)
            theirs = [face.local_rect(r) for r in trial.rects[face.face]]
            if all(_clear(r, rects) for r in theirs):
                extra = trial
                break
        if extra is None:
            return False
        rects += [face.local_rect(r) for r in extra.rects[face.face]]
    for p, box, lx, ly, w, h, part, _k in placed:
        b.port(face, p, box, lx, ly, w, h, part)
    if rest:
        b.merge(extra, face.face)
    # A printed number above each, where it has the room.
    for i, (p, _box, lx, ly, w, h, _part, k) in enumerate(placed):
        band = LABEL_BAND_MM * k
        r = (lx - w / 2, ly + h / 2, lx + w / 2, ly + h / 2 + band)
        if r[3] <= my + short + 1e-9 and _clear(r, rects):
            b.label(face, _label_of(p["name"], i), lx, ly + h / 2 + band / 2, LABEL_MM * k)
    return True


def _intervals(spans: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Overlapping or touching spans merged, in order."""
    out: list[list[float]] = []
    for a, z in sorted(spans):
        if out and a <= out[-1][1] + 1e-9:
            out[-1][1] = max(out[-1][1], z)
        else:
            out.append([a, z])
    return [(a, z) for a, z in out]


def _plate(mat: str, x0: float, y0: float, x1: float, y1: float, z0: float, z1: float,
           holes: list) -> list:
    """A face plate from ``(x0, y0)`` to ``(x1, y1)`` (m), ``z0`` to ``z1``
    thick, with every hole (world rects: centre and size) cut through: the
    plate as boxes, band by band between the holes' edges, a column of
    equal bands merged into one."""
    rects = []
    for cx, cy, w, h in holes:
        hx0, hx1 = max(cx - w / 2, x0), min(cx + w / 2, x1)
        hy0, hy1 = max(cy - h / 2, y0), min(cy + h / 2, y1)
        if hx1 - hx0 > 1e-9 and hy1 - hy0 > 1e-9:
            rects.append((hx0, hy0, hx1, hy1))
    ys = sorted({y0, y1, *(r[1] for r in rects), *(r[3] for r in rects)})
    cells: list[list[float]] = []
    open_cols: dict[tuple, list[float]] = {}
    for ya, yb in zip(ys, ys[1:], strict=False):
        if yb - ya <= 1e-9:
            continue
        cut = _intervals([(r[0], r[2]) for r in rects if r[1] < yb - 1e-9 and r[3] > ya + 1e-9])
        gaps, x = [], x0
        for a, z in cut:
            if a - x > 1e-9:
                gaps.append((x, a))
            x = max(x, z)
        if x1 - x > 1e-9:
            gaps.append((x, x1))
        now: dict[tuple, list[float]] = {}
        for g in gaps:
            key = (round(g[0], 9), round(g[1], 9))
            cell = open_cols.get(key)
            if cell is not None and abs(cell[3] - ya) < 1e-9:
                cell[3] = yb
            else:
                cell = [g[0], ya, g[1], yb]
                cells.append(cell)
            now[key] = cell
        open_cols = now
    return [[mat, _r(c[0]), _r(c[1]), _r(min(z0, z1)), _r(c[2]), _r(c[3]), _r(max(z0, z1))]
            for c in cells]


def _hollow_body(b: _Builder, mat: str, w: float, h: float, d: float):
    """The body as walls - top, bottom, sides - and its front and rear as
    plates with the port parts' and slots' openings cut through, so what a
    part draws behind the face shows through its opening."""
    t = min(_mm(HOLLOW_WALL_MM), d / 4, h / 4, w / 4)
    x0, x1 = -w / 2, w / 2
    b.boxes.extend(_plate(mat, x0, 0.0, x1, h, 0.0, t, b.holes[FRONT]))
    b.boxes.extend(_plate(mat, x0, 0.0, x1, h, d - t, d, b.holes[REAR]))
    for box in ((x0, h - t, t, x1, h, d - t), (x0, 0.0, t, x1, t, d - t),
                (x0, t, t, x0 + t, h - t, d - t), (x1 - t, t, t, x1, h - t, d - t)):
        b.boxes.append([mat, *(_r(v) for v in box)])


def _uses_parts(spec: dict, parts: dict | None) -> bool:
    return bool(parts) and any(
        _box_of(p["kind"], p["type"], p.get("positions", 1), parts)[3] for p in spec["ports"])


def layout(spec: dict, slot=None, parts: dict | None = None) -> dict:
    """The generated model for ``spec``: ``{v, finish, size, boxes, covers,
    labels, planes, ports, bays, leds, box, parts}``. Lengths in metres; a
    box is ``[material, x0, y0, z0, x1, y1, z1]``. A module given ``slot``
    (``[w, h, d]`` mm, from its host's ``bays``) fills it. ``parts`` - the
    tenant's port parts (api.port_parts.catalog) - lay each port that has
    one out at the part's opening and pitch: the port carries the part's
    name, its origin ``c`` and up ``v``, and the faces are cut for it; the
    browser places the part. The same spec and parts always give the same
    layout."""
    finish = _finish(spec)
    size = _size(spec, finish, slot, parts)
    w, h, d = _mm(size["w"]), _mm(size["h"]), _mm(size["d"])
    hollow = bool(parts) and (_uses_parts(spec, parts) or bool(spec.get("bays")))
    b = _Builder(parts, hollow)
    body = "face" if spec["kind"] == "module" else "body"
    if not hollow:
        b.boxes.append([body, _r(-w / 2), 0.0, 0.0, _r(w / 2), _r(h), _r(d)])
    if size["frame"]:
        _ears(b, size)
    front = _Face(FRONT, w, h, 0.0)
    rear = _Face(REAR, w, h, d)
    _lay_face(b, front, [p for p in spec["ports"] if p["face"] == FRONT],
              spec.get("bays") or [], size, finish)
    _lay_rear(b, rear, [p for p in spec["ports"] if p["face"] == REAR], size, finish,
              _behind(spec))
    if hollow:
        _hollow_body(b, body, w, h, d)
    # One printed sheet per face that has numbers, just off the face.
    for face in (front, rear):
        if any(lab[0] == face.face for lab in b.labels):
            z = _r(face.z + face.out * 0.0001)
            b.planes.append([face.face, _r(-w / 2), 0.0, _r(w / 2), _r(h), z])
    lo, hi = [math.inf] * 3, [-math.inf] * 3
    parts = (list(b.boxes) + [c for cover in b.covers.values() for c in cover]
             + [["led", *box] for box in b.leds.values()])
    for _m, *v in parts:
        lo = [min(lo[i], v[i]) for i in range(3)]
        hi = [max(hi[i], v[i + 3]) for i in range(3)]
    for _f, x0, y0, x1, y1, z in b.planes:
        lo = [min(lo[0], x0), min(lo[1], y0), min(lo[2], z)]
        hi = [max(hi[0], x1), max(hi[1], y1), max(hi[2], z)]
    # What the placed parts draw: each copy's box, posed at its port.
    for port in b.ports.values():
        box = (b.parts.get(port.get("part")) or {}).get("box") if port.get("part") else None
        for corner in _corners(box) if box else ():
            pt = _part_point(port, corner)
            lo = [min(lo[i], pt[i]) for i in range(3)]
            hi = [max(hi[i], pt[i]) for i in range(3)]
    doc = {
        "v": GENERATOR_VERSION, "generated": True, "finish": finish,
        "size": [_r(w), _r(h), _r(d)],
        "boxes": b.boxes, "covers": b.covers, "labels": b.labels, "planes": b.planes,
        "ports": b.ports, "bays": b.bays, "leds": b.leds,
        "box": [[_r(x) for x in lo], [_r(x) for x in hi]],
    }
    if b.used:
        doc["parts"] = {name: {"id": b.parts[name]["id"], "sha256": b.parts[name]["sha256"],
                               "covers": list(b.parts[name].get("covers") or [])}
                        for name in sorted(b.used)}
    return doc


def _corners(box) -> list:
    (x0, y0, z0), (x1, y1, z1) = box
    return [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]


def _part_point(port: dict, p) -> list[float]:
    """A point of a part's own frame where the port places it: origin at
    ``c``, X along ``u``, Y along ``v``, Z out along ``n``, scaled ``k``."""
    k = port.get("k", 1.0)
    u, v, n, c = port["u"], port["v"], port["n"], port["c"]
    return [c[i] + k * (p[0] * u[i] + p[1] * v[i] + p[2] * n[i]) for i in range(3)]


def anchors(doc: dict) -> dict:
    """The anchors doc a scan of the generated model would store
    (api.model_anchors.scan): its ports with their openings, its bays and
    their covers, its lights, and a port cover for each port whose part
    has dust caps (``cover:port:<name>``, hidden while it is in use)."""
    out = {"v": 1, "box": doc["box"], "bays": {}, "empties": {}, "ports": {},
           "leds": {}, "port_covers": {}, "generated": True, "empty_mode": "filler"}
    node = 0
    for name, bay in doc["bays"].items():
        out["bays"][name] = {"node": node, "m": bay["m"]}
        out["empties"][name] = node + 1
        node += 2
    capped = {n for n, p in (doc.get("parts") or {}).items() if p.get("covers")}
    for name, p in doc["ports"].items():
        out["ports"][name] = {"node": node, "p": p["p"], "n": p["n"], "s": p["s"],
                              "u": p["u"]}
        node += 1
        if p.get("part") in capped:
            out["port_covers"][name] = {"node": node}
            node += 1
    for led_id, box in (doc.get("leds") or {}).items():
        out["leds"][led_id] = {"node": node, "led_material": True,
                               "box": [box[:3], box[3:]]}
        node += 1
    return out


#: What a generated switch's lights show (api.led_state): the system light
#: the device's status, each port light its interface.
LED_BINDINGS = {"SYS": {"source": "device.status"},
                "port:*": {"source": "interface.oper_status"}}


def version(doc: dict) -> str:
    raw = json.dumps(doc, sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


# ── per type, memoised ──────────────────────────────────────────────────────

#: A type's layout is memoised per process under its **revision** (#561): a
#: token in the shared cache (Redis) that a save or delete of the type or
#: one of its templates replaces once its transaction commits (``forget``).
#: Every worker reads the revision on each call, so none serves an older
#: layout after a change; layouts under an old revision are never read
#: again. A layout is kept briefly even within a revision - a room asks for
#: the same types many times in one request - so a write that sends no
#: signal (a bulk update) still shows within ``MEMO_SECONDS``. Without the
#: shared cache nothing is memoised.
_MEMO: dict = {}
_MEMO_LOCK = threading.Lock()
MEMO_SECONDS = 30.0
MEMO_MAX = 1024
REV_PREFIX = "model-generated:rev"


def _key(owner) -> tuple:
    return (owner._meta.label_lower, str(owner.pk))


def _rev_key(key: tuple) -> str:
    return f"{REV_PREFIX}:{key[0]}:{key[1]}"


def revision(key: tuple) -> str | None:
    """The owner's current revision, or None when the shared cache can't be
    read. Read once per ``revision_scope.scope()`` (#571)."""
    from . import revision_scope

    name = _rev_key(key)
    return revision_scope.revision(name, lambda: _read_revision(name))


def _read_revision(name: str) -> str | None:
    from django.core.cache import cache

    try:
        rev = cache.get(name)
        if rev is None:
            rev = uuid.uuid4().hex
            # add() so two cold readers agree on one revision.
            if not cache.add(name, rev, None):
                rev = cache.get(name) or rev
        return rev
    except Exception:  # noqa: BLE001 - no shared cache: no memo
        return None


def _drop(key: tuple) -> None:
    with _MEMO_LOCK:
        for k in [k for k in _MEMO if k[:2] == key]:
            del _MEMO[k]


def _bump(key: tuple) -> None:
    from django.core.cache import cache

    try:
        cache.set(_rev_key(key), uuid.uuid4().hex, None)
    except Exception:  # noqa: BLE001 - a cache outage must not fail a save
        pass
    _drop(key)


def forget(owner_or_key) -> None:
    """A new revision for the owner once the current transaction commits
    (at once outside one): every worker then lays it out afresh. This
    process forgets its copy at once too."""
    from django.db import transaction

    key = owner_or_key if isinstance(owner_or_key, tuple) else _key(owner_or_key)
    _drop(key)
    transaction.on_commit(lambda: _bump(key))


def _clean_slot(slot) -> tuple | None:
    if not slot:
        return None
    try:
        w, h, d = (float(v) for v in slot)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (w, h, d)):
        return None
    # A real slot: a few mm to a couple of metres.
    if not (5 <= w <= 2000 and 5 <= h <= 2000 and 5 <= d <= 2000):
        return None
    return (round(w, 1), round(h, 1), round(d, 1))


def generated(owner, slot=None, fresh: bool = False) -> dict:
    """``{"doc": layout, "anchors": anchors doc, "version": token}`` for a
    device or module type, memoised under its revision; ``fresh`` lays it
    out from the database whatever the memo holds."""
    from . import port_parts, revision_scope

    slot = _clean_slot(slot)
    rev = revision(_key(owner))
    tenant_id = getattr(owner, "tenant_id", None)
    # The tenant's port parts have a revision of their own: a part's change
    # lays every generated model of the tenant out afresh, and its new
    # sha256 in the layout moves their versions.
    parts_rev = port_parts.revision(tenant_id) if tenant_id else ""
    key = (*_key(owner), slot, rev, parts_rev)
    # Within a request scope (a room's scene) a type is laid out once, even
    # without the shared cache (#571).
    scoped = ("model-generated", *key)
    if not fresh:
        hit = revision_scope.built(scoped)
        if hit is not None:
            return hit
    now = time.monotonic()
    if rev is not None and parts_rev is not None and not fresh:
        with _MEMO_LOCK:
            hit = _MEMO.get(key)
            if hit is not None and hit[0] > now:
                revision_scope.keep(scoped, hit[1])
                return hit[1]
    doc = layout(spec_of(owner), slot, port_parts.catalog(tenant_id))
    out = {"doc": doc, "anchors": anchors(doc), "version": version(doc)}
    revision_scope.keep(scoped, out)
    if rev is None or parts_rev is None:
        return out
    with _MEMO_LOCK:
        if len(_MEMO) >= MEMO_MAX:
            for k in [k for k, v in _MEMO.items() if v[0] <= now] or list(_MEMO)[:MEMO_MAX // 2]:
                _MEMO.pop(k, None)
        _MEMO[key] = (now + MEMO_SECONDS, out)
    return out


# ── which types generate ────────────────────────────────────────────────────

def generates(dt) -> bool:
    """Whether a device type draws a generated model: its **Generate 3D
    model** is ticked, it has no uploaded model, and no front face uploaded
    by hand or from the library - a type with a real photo keeps drawing its
    photo box. Generated and pack faces don't count (a generated model's own
    images leave it generated). Off by default: not every device is
    something to draw."""
    if dt is None or dt.model_3d or not getattr(dt, "model_3d_generate", False):
        return False
    if not dt.u_height and not (dt.width_mm or dt.height_mm or dt.depth_mm):
        # A 0U type needs a recorded size to be drawn at all.
        return False
    if dt.front_image:
        made = dt.images_generated if isinstance(dt.images_generated, dict) else {}
        if "front" not in made:
            return False
    return True


class GeneratedOwner:
    """What a model's owner offers the anchor readers (api.model_ports,
    api.led_state, api.port_plugs) for a generated model."""

    generated = True
    model_3d = None
    model_3d_far = None
    model_3d_fit = OPTIONS["fit"]
    model_3d_up = OPTIONS["up"]
    model_3d_front = OPTIONS["front"]
    model_ports = None

    def __init__(self, dt, built: dict):
        self.type = dt
        self.pk = dt.pk
        self.id = dt.id
        self.built = built
        self.model_anchors = built["anchors"]
        self.model_leds = LED_BINDINGS if self.model_anchors.get("leds") else None

    @property
    def version(self) -> str:
        return self.built["version"]


def generated_owner(device):
    """The generated model a device draws, or None: a device with no model
    of its own whose type generates."""
    if device.model_3d:
        return None
    dt = device.device_type
    if not generates(dt):
        return None
    cache = device.__dict__.setdefault("_generated_owner", {})
    if "owner" not in cache:
        cache["owner"] = GeneratedOwner(dt, generated(dt))
    return cache["owner"]


def slot_of(owner, bay_name: str):
    """The slot ``[w, h, d]`` (mm) a generated chassis has for a bay."""
    bay = (owner.built["doc"].get("bays") or {}).get(bay_name) if owner else None
    return bay.get("slot") if bay else None


def module_anchors(owner, module_type, bay_name: str) -> dict:
    """A module type's anchors as the model a bay draws: its uploaded
    model's, else - in a generated chassis - the one generated for the
    bay's slot."""
    if module_type is None:
        return {}
    if module_type.model_3d:
        return module_type.model_anchors or {}
    if not getattr(owner, "generated", False):
        return {}
    slot = slot_of(owner, bay_name)
    return generated(module_type, slot)["anchors"] if slot else {}


def slot_param(slot) -> str:
    return ",".join(f"{v:g}" for v in slot)


def type_url(dt) -> str:
    return f"/api/device-types/{dt.pk}/model-generated/?v={generated(dt)['version']}"


def module_url(mt, slot=None) -> str:
    built = generated(mt, slot)
    q = f"slot={slot_param(slot)}&" if slot else ""
    return f"/api/module-types/{mt.pk}/model-generated/?{q}v={built['version']}"


def parse_slot(raw) -> tuple | None:
    if not raw:
        return None
    return _clean_slot(str(raw).split(",")) if len(str(raw)) < 64 else None


def with_part_urls(doc: dict, device=None) -> dict:
    """``doc`` with each port part's model URL: the tenant-wide one
    (``/api/port-parts/<id>/model/``, for a reader who may view device or
    module types), else - served through a device - the device's. The URL
    names the part's sha256, so it changes with the part; the layout's
    version already does."""
    from . import port_parts

    parts = doc.get("parts")
    if not parts:
        return doc
    out = {}
    for name, p in parts.items():
        url = (port_parts.device_url(device.pk, p["id"], p["sha256"]) if device is not None
               else port_parts.model_url(p["id"], p["sha256"]))
        out[name] = {**p, "url": url}
    return {**doc, "parts": out}


def respond(request, owner, slot=None, built: dict | None = None, device=None):
    """``owner``'s layout as a JSON answer: the browser builds the model from
    it. ``?v=`` names the version the URL was made for (#561): a version
    the memo doesn't hold is laid out afresh, and only the version asked
    for is cached by the browser - another version (the type changed since)
    is sent ``no-store``, an unversioned read ``no-cache``. Port parts'
    URLs go through ``device`` when the layout is read through it."""
    from rest_framework.response import Response

    want = request.query_params.get("v")
    if built is None:
        built = generated(owner, slot)
    if want and want != built["version"]:
        built = generated(owner, slot, fresh=True)
    resp = Response(with_part_urls(built["doc"], device))
    if not want:
        resp["Cache-Control"] = "private, no-cache"
    elif want == built["version"]:
        # The URL names this layout: it never changes under it (#571).
        resp["Cache-Control"] = "private, max-age=86400, immutable"
    else:
        resp["Cache-Control"] = "no-store"
    return resp


def connect_signals() -> None:
    """Forget a type's layout when one of its templates or its size
    changes."""
    from django.db.models.signals import post_delete, post_save

    from . import models as m

    def owner_of(instance):
        for attr in ("device_type", "module_type"):
            if getattr(instance, f"{attr}_id", None):
                label = "api.devicetype" if attr == "device_type" else "api.moduletype"
                return (label, str(getattr(instance, f"{attr}_id")))
        return None

    def on_template(sender, instance, **kwargs):
        key = owner_of(instance)
        if key:
            forget(key)

    def on_type(sender, instance, **kwargs):
        forget(instance)

    templates = [
        m.InterfaceTemplate, m.FrontPortTemplate, m.RearPortTemplate,
        m.ConsolePortTemplate, m.ConsoleServerPortTemplate, m.AuxPortTemplate,
        m.PowerPortTemplate, m.PowerOutletTemplate, m.ModuleBayTemplate,
        m.ModuleInterfaceTemplate, m.ModulePowerPortTemplate,
        m.ModuleRearPortTemplate, m.ModuleFrontPortTemplate,
    ]
    for model in templates:
        post_save.connect(on_template, sender=model, weak=False,
                          dispatch_uid=f"model_generated:{model.__name__}:save")
        post_delete.connect(on_template, sender=model, weak=False,
                            dispatch_uid=f"model_generated:{model.__name__}:delete")
    for model in (m.DeviceType, m.ModuleType):
        post_save.connect(on_type, sender=model, weak=False,
                          dispatch_uid=f"model_generated:{model.__name__}:save")
