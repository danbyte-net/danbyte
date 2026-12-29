"""Cameras: the lenses of a device type, the joints of its 3D model, and the
aim of one placed on a floor plan.

``DeviceType.camera`` holds the YAML ``camera:`` block, normalised::

    {"lenses": [{"name": "1", "fov_h": 130, "fov_v": 72,
                 "fov_h_tele": 32, "fov_v_tele": 18}]}

``fov_h`` and ``fov_v`` are the lens's field of view across and up/down in
degrees; the ``_tele`` pair is the same zoomed in.

A camera's model (docs/dcim/model-packs/format.md) has up to three joints,
``joint:pan``, ``joint:tilt`` and ``joint:roll``, each inside the one before
it, and in the last one an empty ``fov`` (``fov:1``, ``fov:2`` with several
lenses) in the lens: local +Y is the way it looks, local -Z up in the
picture. ``scan`` keeps them in the model's anchors, everything in the
model's own frame with every joint at 0, where the model is saved::

    "joints": {"pan": {"node": 23, "p": [x, y, z], "a": [x, y, z],
                       "axis": "z", "min": -180, "max": 180, "rest": 0,
                       "endless": false}},
    "lenses": {"1": {"node": 15, "p": [...], "n": [...], "u": [...],
                     "h": 130, "v": 72}}

``p`` is a point on the joint's axis and ``a`` its direction: the lens is
where it goes when turned about roll, then tilt, then pan, each about the
axis as saved. A joint may be inside a ``part:``; the part's own movement
does not change the aim.

``aim_pan``, ``aim_tilt`` and ``aim_roll`` on a floor-plan tile are the
joints' degrees; null is the model's rest.
``frontend/src/components/floorplan/camera-pose.ts`` works out the lens's
place in the room from the same numbers.
"""
from __future__ import annotations

from django.core.exceptions import ValidationError

from .model_clips import finite

JOINTS = ("pan", "tilt", "roll")
#: The tile field each joint's angle is stored in.
AIM_FIELDS = {j: f"aim_{j}" for j in JOINTS}
FOV = "fov"
JOINT = "joint:"
MAX_LENSES = 8
#: The widest view a lens may have (degrees): an all-round camera.
MAX_FOV_DEG = 360
#: The furthest a joint may turn either way (degrees).
MAX_TURN_DEG = 360
LENS_KEYS = ("name", "fov_h", "fov_v", "fov_h_tele", "fov_v_tele")
_AXES = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}


# ── the type's lenses ───────────────────────────────────────────────────────

def _degrees(v) -> float | None:
    """A field of view as stored, or None when it is none."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    if not 0.1 <= v <= MAX_FOV_DEG:
        return None
    r = round(float(v), 1)
    return int(r) if r == int(r) else r


def normalise(raw) -> dict | None:
    """The stored shape of a ``camera`` block, or None for none. Raises
    ValidationError naming what can't be used."""
    if raw in (None, "", {}):
        return None
    if not isinstance(raw, dict):
        raise ValidationError("A mapping with lenses.")
    bad: list[str] = []
    unknown = sorted(set(map(str, raw)) - {"lenses"})
    if unknown:
        bad.append(f"Not a key Danbyte reads: {', '.join(unknown)}.")
    rows = raw.get("lenses")
    if rows is None:
        rows = []
    elif not isinstance(rows, list):
        bad.append("lenses: a list.")
        rows = []
    if len(rows) > MAX_LENSES:
        bad.append(f"lenses: at most {MAX_LENSES}.")
        rows = []
    lenses: list[dict] = []
    seen: set[str] = set()
    for n, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            bad.append(f"Lens {n}: a mapping with name, fov_h and fov_v.")
            continue
        unknown = sorted(set(map(str, row)) - set(LENS_KEYS))
        if unknown:
            bad.append(f"Lens {n}: not a key Danbyte reads: {', '.join(unknown)}.")
        name = row.get("name")
        name = str(n) if name in (None, "") else str(name).strip()
        if not name or len(name) > 32:
            bad.append(f"Lens {n}: a name of at most 32 characters.")
            continue
        if name in seen:
            bad.append(f"Lens {name} is there twice.")
            continue
        seen.add(name)
        out: dict = {"name": name}
        for key in LENS_KEYS[1:]:
            v = row.get(key)
            if v in (None, "") and key.endswith("_tele"):
                continue
            deg = _degrees(v)
            if deg is None:
                bad.append(f"Lens {name}: {key} is degrees from 0.1 to {MAX_FOV_DEG}.")
                continue
            out[key] = deg
        if ("fov_h_tele" in out) != ("fov_v_tele" in out):
            bad.append(f"Lens {name}: fov_h_tele and fov_v_tele go together.")
        for wide, tele in (("fov_h", "fov_h_tele"), ("fov_v", "fov_v_tele")):
            if out.get(tele, 0) > out.get(wide, MAX_FOV_DEG):
                bad.append(f"Lens {name}: {tele} is wider than {wide}.")
        lenses.append(out)
    if bad:
        raise ValidationError(bad)
    return {"lenses": lenses} if lenses else None


def read_yaml(raw, notes: list[str]) -> dict | None:
    """A device type YAML's ``camera:`` block for an import: the stored
    shape, or None (noted) when it can't be used."""
    try:
        return normalise(raw)
    except ValidationError as exc:
        notes.append(f"camera: {' '.join(exc.messages)} Not imported.")
        return None


# ── the model's joints and lenses ───────────────────────────────────────────

def _joint(node: dict, m) -> tuple[dict | None, str]:
    """One joint as stored, or why it can't turn."""
    from .model_anchors import apply_dir, apply_point, unit

    extras = node.get("extras")
    extras = extras if isinstance(extras, dict) else {}
    axis = str(extras.get("danbyte_axis") or "").strip().lower().removeprefix("+")
    if axis.removeprefix("-") not in _AXES:
        return None, "danbyte_axis is x, y or z, with or without a minus"
    lo, hi = finite(extras.get("danbyte_min")), finite(extras.get("danbyte_max"))
    if lo is None or hi is None or not -MAX_TURN_DEG <= lo < hi <= MAX_TURN_DEG:
        return None, ("danbyte_min and danbyte_max are degrees, the smaller first, "
                      f"within ±{MAX_TURN_DEG}")
    rest = finite(extras.get("danbyte_rest"))
    rest = min(hi, max(lo, 0.0)) if rest is None else rest
    if not lo <= rest <= hi:
        return None, "danbyte_rest is outside danbyte_min and danbyte_max"
    sign = -1.0 if axis.startswith("-") else 1.0
    local = [sign * c for c in _AXES[axis.removeprefix("-")]]
    out = {
        "p": [round(x, 6) for x in apply_point(m, [0, 0, 0])],
        "a": [round(x, 5) for x in unit(apply_dir(m, local))],
        "axis": axis, "min": round(lo, 2), "max": round(hi, 2), "rest": round(rest, 2),
        "endless": extras.get("danbyte_endless") is True,
    }
    return out, ""


def scan(doc: dict, world: dict) -> tuple[dict, dict, list[str]]:
    """``(joints, lenses, warnings)`` of a parsed glTF JSON; ``world`` the
    matrices of the nodes in its default scene."""
    from .model_anchors import apply_dir, apply_point, unit

    nodes = doc.get("nodes") if isinstance(doc.get("nodes"), list) else []
    parent = {c: i for i in world for c in nodes[i].get("children") or []
              if isinstance(c, int)}

    def above(i: int) -> list[int]:
        out: list[int] = []
        while i in parent and len(out) <= len(nodes):
            i = parent[i]
            out.append(i)
        return out

    notes: list[str] = []
    joints: dict[str, dict] = {}
    lenses: dict[str, dict] = {}
    for i in sorted(world):
        name = nodes[i].get("name")
        if not isinstance(name, str):
            continue
        if name.startswith(JOINT):
            key = name[len(JOINT):]
            if key not in JOINTS:
                notes.append(f"“{name}” is not a joint Danbyte turns "
                             f"({', '.join(JOINT + j for j in JOINTS)}); it is ignored.")
                continue
            if key in joints:
                notes.append(f"“{name}” is in the model twice; the first one counts.")
                continue
            got, why = _joint(nodes[i], world[i])
            if got is None:
                notes.append(f"“{name}” does not turn: {why}.")
                continue
            joints[key] = {"node": i, **got}
        elif name == FOV or name.startswith(f"{FOV}:"):
            key = name[len(FOV) + 1:] or "1"
            if key in lenses:
                notes.append(f"“{name}” is in the model twice; the first one counts.")
                continue
            m = world[i]
            extras = nodes[i].get("extras")
            extras = extras if isinstance(extras, dict) else {}
            row = {
                "node": i,
                "p": [round(x, 6) for x in apply_point(m, [0, 0, 0])],
                "n": [round(x, 5) for x in unit(apply_dir(m, [0, 1, 0]))],
                "u": [round(x, 5) for x in unit(apply_dir(m, [0, 0, -1]))],
            }
            for out, extra in (("h", "danbyte_fov_h"), ("v", "danbyte_fov_v")):
                deg = _degrees(finite(extras.get(extra)))
                if deg is not None:
                    row[out] = deg
            lenses[key] = row
    # Each joint is inside the one before it, and every lens in the last:
    # what turns the model and what turns the cone are then the same.
    order = [j for j in JOINTS if j in joints]
    for a, b in zip(order, order[1:], strict=False):
        if joints[a]["node"] not in above(joints[b]["node"]):
            notes.append(f"“{JOINT}{b}” is not inside “{JOINT}{a}”.")
    for key, row in lenses.items():
        if order and joints[order[-1]]["node"] not in above(row["node"]):
            notes.append(f"“{FOV}:{key}” is not inside “{JOINT}{order[-1]}”.")
    return joints, lenses, notes


def far_mismatches(near: dict | None, far: dict) -> list[str]:
    """What turns or looks differently in a far model."""
    out = []
    for key, prefix in (("joints", JOINT), ("lenses", f"{FOV}:")):
        mine, theirs = (near or {}).get(key) or {}, far.get(key) or {}
        for name, row in mine.items():
            other = theirs.get(name)
            if other is None:
                out.append(f"The far model has no {prefix}{name}.")
            elif key == "joints" and any(
                row.get(k) != other.get(k) for k in ("axis", "min", "max", "rest", "endless")
            ):
                out.append(f"The far model's {prefix}{name} turns differently.")
    return out


def lens_findings(data: dict, anchors: dict) -> list[str]:
    """What the YAML's lenses and the model's do not agree on."""
    try:
        block = normalise(data.get("camera"))
    except ValidationError:
        return []
    named = [r["name"] for r in (block or {}).get("lenses") or []]
    placed = anchors.get("lenses") or {}
    if len(named) == 1 and len(placed) == 1:
        return []
    out = [f"Lens {n} has no {FOV}:{n} in the model." for n in named if n not in placed]
    out += [f"{FOV}:{n} has no lens in the YAML and no degrees of its own."
            for n, r in placed.items() if n not in named and not ("h" in r and "v" in r)]
    return out


# ── what a view draws ───────────────────────────────────────────────────────

def _joints_of(device) -> dict:
    """The joints of the model ``device`` draws, by name."""
    from .model_3d import effective_owner

    owner = effective_owner(device) if device is not None else None
    return ((owner.model_anchors or {}).get("joints") or {}) if owner is not None else {}


def camera_of(device) -> dict | None:
    """What a view needs of ``device``'s camera, or None when neither its
    type nor its model names a lens or a joint: ``camera_doc`` of both."""
    from .model_3d import effective_owner

    if device is None:
        return None
    return camera_doc(device.device_type if device.device_type_id else None,
                      effective_owner(device))


def camera_doc(dt, owner) -> dict | None:
    """The camera of device type ``dt`` drawn with ``owner``'s model (either
    may be None)::

        {"bounds": [w, h, d] | null, "fit": "auto", "joints": [...],
         "lenses": [...]}

    ``bounds`` is the model's upright box in its own units and ``fit`` how it
    is sized (``model_3d_fit``); places are shares
    of it and directions are in that upright frame, as ``model_ports``. A
    lens has ``name``, ``h`` and ``v`` (the YAML's, else the model's), the
    ``h_tele`` and ``v_tele`` of a zoom, and ``p``, ``n`` and ``u``, null
    when the model does not have it."""
    from .model_anchors import _corners, _upright, _vec, apply_dir, apply_point, unit

    listed = ((dt.camera if dt is not None else None) or {}).get("lenses") or []
    anchors = (owner.model_anchors or {}) if owner is not None else {}
    joints, placed = anchors.get("joints") or {}, anchors.get("lenses") or {}
    if not listed and not joints and not placed:
        return None

    bounds, lo, size, r = None, [], [], None
    box = anchors.get("box")
    if isinstance(box, list) and len(box) == 2:
        r = _upright(owner.model_3d_up or "y", owner.model_3d_front or "+z")
        corners = [apply_point(r, c) for c in _corners(
            _vec(box[0], 3, (0.0, 0.0, 0.0)), _vec(box[1], 3, (0.0, 0.0, 0.0)))]
        lo = [min(c[i] for c in corners) for i in range(3)]
        size = [max(c[i] for c in corners) - lo[i] for i in range(3)]
        if min(size) > 0:
            bounds = [round(s, 6) for s in size]
    if bounds is None:
        joints, placed = {}, {}

    def share(p):
        q = apply_point(r, p)
        return [round((q[i] - lo[i]) / size[i], 5) for i in range(3)]

    def turn(d):
        return [round(x, 5) for x in unit(apply_dir(r, d))]

    by_name = {row["name"]: row for row in listed}
    # One lens in each: the same one, whatever they call it.
    if len(listed) == 1 and len(placed) == 1:
        by_name = {next(iter(placed)): listed[0]}
    lenses = []
    for name, row in placed.items():
        own = by_name.get(name) or {}
        h, v = own.get("fov_h", row.get("h")), own.get("fov_v", row.get("v"))
        if h is None or v is None:
            continue
        lenses.append({
            "name": own.get("name", name), "h": h, "v": v,
            "h_tele": own.get("fov_h_tele"), "v_tele": own.get("fov_v_tele"),
            "p": share(row["p"]), "n": turn(row["n"]), "u": turn(row["u"]),
        })
    if not placed:
        lenses = [{
            "name": row["name"], "h": row["fov_h"], "v": row["fov_v"],
            "h_tele": row.get("fov_h_tele"), "v_tele": row.get("fov_v_tele"),
            "p": None, "n": None, "u": None,
        } for row in listed]
    return {
        "bounds": bounds,
        "fit": (owner.model_3d_fit or "auto") if owner is not None else "auto",
        "joints": [
            {"name": j, "p": share(joints[j]["p"]), "a": turn(joints[j]["a"]),
             **{k: joints[j][k] for k in ("axis", "min", "max", "rest", "endless")}}
            for j in JOINTS if j in joints
        ],
        "lenses": lenses,
    }


# ── a tile's aim ────────────────────────────────────────────────────────────

_VERB = {"pan": "turn", "tilt": "tilt", "roll": "rotate"}


def check_aim(attrs: dict, tile, device, *, relinked: bool) -> None:
    """``attrs``' aim against the joints of the model ``device`` draws; the
    aim of a tile given another device goes. Values as they were may always
    be sent back: a model changed since keeps no plan from being saved.
    Raises ValidationError keyed by field."""
    if relinked:
        for field in AIM_FIELDS.values():
            attrs.setdefault(field, None)
    sent = {j: attrs[f] for j, f in AIM_FIELDS.items() if attrs.get(f) is not None}
    if not sent:
        return
    joints = _joints_of(device)
    errors = {}
    for j, deg in sent.items():
        field = AIM_FIELDS[j]
        if tile is not None and not relinked and getattr(tile, field) == deg:
            continue
        row = joints.get(j)
        if row is None:
            errors[field] = f"This device does not {_VERB[j]}."
            continue
        if finite(deg) is None:
            errors[field] = "A number of degrees."
            continue
        if row.get("endless"):
            deg = (deg + 180) % 360 - 180
        if not row["min"] <= deg <= row["max"]:
            errors[field] = f"Between {row['min']:g} and {row['max']:g} degrees."
            continue
        attrs[field] = round(deg, 1)
    if errors:
        raise ValidationError(errors)
