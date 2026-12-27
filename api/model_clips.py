"""Animations in a 3D model that a view plays (``play:`` in ``model3d:
views:``, api.model_views): how long each one is and which ``part:`` nodes it
moves, and the checks a pack gets - it starts at the closed model, moves only
parts, and has no skin or shape keys.

The names come from the glTF JSON. The first frame is read from the file
itself, plain or packed by gltfpack (api.meshopt).
"""
from __future__ import annotations

import math
import struct

#: An animation's length (s).
CLIP_SECONDS = (0.3, 3.0)
#: How far an animation's first frame may be from the closed pose: place
#: (m), turn (degrees), size.
START_TOL = (0.0005, 0.25, 0.002)


# ── names, lengths and parts ────────────────────────────────────────────────

def _number(v) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return float(v)


def _clip_rows(doc: dict):
    """``(name, [(node, path, sampler)])`` of each named animation; the
    first of a name counts."""
    seen: set[str] = set()
    for a in doc.get("animations") or []:
        if not isinstance(a, dict):
            continue
        name = a.get("name")
        if not isinstance(name, str) or not name.strip() or name.strip() in seen:
            continue
        seen.add(name.strip())
        samplers = a.get("samplers") if isinstance(a.get("samplers"), list) else []
        rows = []
        for c in a.get("channels") or []:
            target = c.get("target") if isinstance(c, dict) else None
            s = c.get("sampler") if isinstance(c, dict) else None
            if not isinstance(target, dict) or not isinstance(s, int) or \
                    not 0 <= s < len(samplers) or not isinstance(samplers[s], dict):
                continue
            rows.append((target.get("node"), target.get("path"), samplers[s]))
        yield name.strip(), rows


def _accessor(doc: dict, i) -> dict | None:
    accs = doc.get("accessors") or []
    if isinstance(i, bool) or not isinstance(i, int) or not 0 <= i < len(accs):
        return None
    return accs[i] if isinstance(accs[i], dict) else None


def _clip_seconds(doc: dict, rows) -> float:
    lo, hi = math.inf, -math.inf
    for _n, _p, s in rows:
        acc = _accessor(doc, s.get("input")) or {}
        a, b = acc.get("min"), acc.get("max")
        if isinstance(a, list) and isinstance(b, list) and a and b:
            a0, b0 = _number(a[0]), _number(b[0])
            if a0 is not None and b0 is not None:
                lo, hi = min(lo, a0), max(hi, b0)
    return hi - lo if hi > lo else 0.0


def scan_clips(doc: dict) -> dict:
    """The model's animations by name: how long each is and the parts it
    moves, a part that hangs on an animated bone included."""
    from .model_anchors import _subtree
    from .model_views import PART, named

    out: dict[str, dict] = {}
    for name, rows in _clip_rows(doc):
        # What moves is a part, holds one (a bone), or sits in one (a latch,
        # which leaves its part where it is).
        parts = {p for n in {r[0] for r in rows if isinstance(r[0], int)}
                 for i in _subtree(doc, n)
                 if (p := named(doc["nodes"], i, PART)) is not None}
        out[name] = {"s": round(_clip_seconds(doc, rows), 3), "parts": sorted(parts)}
    return out


# ── an animation's first frame ──────────────────────────────────────────────

_FMT = {5120: ("b", 1), 5121: ("B", 1), 5122: ("h", 2), 5123: ("H", 2), 5126: ("f", 4)}
_NORM = {5120: 127.0, 5121: 255.0, 5122: 32767.0, 5123: 65535.0}


def _bin(data: bytes) -> bytes:
    """The binary chunk of a ``.glb`` that validated."""
    n = struct.unpack_from("<I", data, 12)[0]
    at = 20 + n + (-n % 4)
    if at + 8 > len(data):
        return b""
    return data[at + 8:at + 8 + struct.unpack_from("<I", data, at)[0]]


def _first_values(doc: dict, blob: bytes, index, width: int, at: int = 0) -> list[float] | None:
    """Element ``at`` of an accessor, plain or packed by gltfpack; None when
    it can't be read."""
    from . import meshopt

    acc = _accessor(doc, index)
    views = doc.get("bufferViews") or []
    bv = acc.get("bufferView") if acc else None
    if acc is None or not isinstance(bv, int) or not 0 <= bv < len(views):
        return None
    view = views[bv]
    fmt = _FMT.get(acc.get("componentType"))
    if fmt is None or not isinstance(view, dict):
        return None
    size = fmt[1] * width
    packed = (view.get("extensions") or {}).get("EXT_meshopt_compression")
    offset = int(acc.get("byteOffset") or 0)
    try:
        if isinstance(packed, dict):
            if packed.get("buffer", 0) != 0:
                return None
            stride = packed["byteStride"]
            start = int(packed.get("byteOffset") or 0)
            i = offset // stride + at
            rows = meshopt.decode_attributes(
                blob[start:start + packed["byteLength"]], packed["count"], stride,
                packed.get("filter") or "NONE", limit=i + 1)
            raw = rows[i * stride + offset % stride:][:size]
        else:
            if view.get("buffer", 0) != 0:
                return None
            stride = view.get("byteStride") or size
            start = int(view.get("byteOffset") or 0) + offset + at * stride
            raw = blob[start:start + size]
        values = struct.unpack(f"<{width}{fmt[0]}", raw)
    except (struct.error, ValueError, KeyError, IndexError, TypeError):
        return None
    div = _NORM.get(acc.get("componentType")) if acc.get("normalized") else None
    return [max(v / div, -1.0) for v in values] if div else [float(v) for v in values]


def _starts_closed(doc: dict, blob: bytes, node: dict, path: str, sampler: dict) -> bool | None:
    """Whether a channel's first key is the node's own pose; None when it
    can't be read."""
    key, width, rest = {
        "translation": ("translation", 3, [0.0, 0.0, 0.0]),
        "rotation": ("rotation", 4, [0.0, 0.0, 0.0, 1.0]),
        "scale": ("scale", 3, [1.0, 1.0, 1.0]),
    }[path]
    if isinstance(node.get("matrix"), list):
        return False  # glTF: an animated node has no matrix.
    raw = node.get(key)
    if isinstance(raw, list) and len(raw) == width:
        rest = [float(_number(v) or 0.0) for v in raw]
    # A cubic key is three elements: tangent, value, tangent.
    at = 1 if sampler.get("interpolation") == "CUBICSPLINE" else 0
    got = _first_values(doc, blob, sampler.get("output"), width, at)
    if got is None:
        return None
    place, turn, size = START_TOL
    if path == "rotation":
        length = math.sqrt(sum(v * v for v in got)) * math.sqrt(sum(v * v for v in rest))
        if length < 1e-9:
            return False
        dot = min(1.0, abs(sum(a * b for a, b in zip(got, rest, strict=True))) / length)
        return math.degrees(2 * math.acos(dot)) <= turn
    tol = place if path == "translation" else size
    return all(abs(a - b) <= tol for a, b in zip(got, rest, strict=True))


def _loose(doc: dict, n: int, inside: dict[int, str]) -> list[str]:
    """The names of what node ``n`` takes along that Danbyte would lose track
    of: a mesh or a name it reads in no part, and a bay or port whose part
    stays behind."""
    from .model_anchors import PREFIXES, _subtree
    from .model_views import PART, named

    nodes = doc["nodes"]
    under = _subtree(doc, n)
    moving = {p for i in under if (p := named(nodes, i, PART)) is not None}
    parent = {c: i for i, row in enumerate(nodes) for c in row.get("children") or []}
    out = []
    for i in under:
        name = str(nodes[i].get("name") or "")
        if i not in inside:
            if isinstance(nodes[i].get("mesh"), int) or name.startswith(PREFIXES):
                # gltfpack hangs a named node's mesh on a child without a name.
                out.append(name or str(nodes[parent.get(i, i)].get("name") or f"node {i}"))
        elif name.startswith(("bay:", "port:")) and inside[i] not in moving:
            out.append(name)
    return out


def clip_problems(doc: dict, data: bytes) -> dict[str, list[str]]:
    """What is wrong with each animation, by name."""
    from .model_anchors import _world
    from .model_views import part_nodes

    nodes = doc.get("nodes") or []
    world = _world(doc)
    inside = part_nodes(doc, world)
    soft = bool(doc.get("skins")) or any(
        isinstance(p, dict) and p.get("targets")
        for m in doc.get("meshes") or [] if isinstance(m, dict)
        for p in m.get("primitives") or [])
    blob = _bin(data)
    out: dict[str, list[str]] = {}
    for name, rows in _clip_rows(doc):
        bad = out.setdefault(name, [])
        if soft or any(p == "weights" for _n, p, _s in rows):
            bad.append("the model has a skin or shape keys. Hang the parts on the bones "
                       "without weights.")
        rows = [r for r in rows if r[1] in ("translation", "rotation", "scale")
                and isinstance(r[0], int) and r[0] in world]
        if not rows:
            bad.append("it moves nothing.")
            continue
        seconds = _clip_seconds(doc, rows)
        if not CLIP_SECONDS[0] - 0.02 <= seconds <= CLIP_SECONDS[1] + 0.02:
            bad.append(f"it is {seconds:.2f} s long; {CLIP_SECONDS[0]} to "
                       f"{CLIP_SECONDS[1]:g} s is allowed.")
        loose = sorted({x for n in {r[0] for r in rows} for x in _loose(doc, n, inside)})
        if loose:
            bad.append(f"it moves something outside a part: {', '.join(loose[:3])}.")
        off = sorted({str(nodes[n].get("name") or f"node {n}") for n, p, s in rows
                      if _starts_closed(doc, blob, nodes[n], p, s) is False})
        if off:
            bad.append(f"its first frame is not the closed model ({', '.join(off[:3])}).")
    return out
