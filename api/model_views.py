"""Named views of a 3D model with moving parts (``model3d: views:``,
docs/dcim/model-packs/format.md#views).

A pack's YAML lists the views of a device type; its ``.glb`` holds the parts
that move (``part:<name>`` nodes, each with a child empty ``axis``) and, for
a view with ``play``, the animation (api.model_clips). This module reads the
YAML (``read_views``) and the glTF side (``scan_parts``,
``scan_view_points``), and holds the two against each other
(``view_problems``).

Everything ends up in the type's ``model_anchors`` (api.model_anchors), each
key only when the model has any::

    "parts": {"Mid Bay": {"node": 12, "axis": {"p": [x, y, z], "d": [x, y, z]},
                          "part": "Outer"}},       # the part it sits in
    "view_points": {"mid-bay": {"p": [x, y, z], "d": [x, y, z]}},
    "clips": {"Mid Bay Open": {"s": 1.2, "parts": ["Mid Bay"]}},
    "views": [{"id": "mid-bay", "name": "Mid bay", "camera": "front-high",
               "look_at": "Mid Bay", "move": [{"part": "Mid Bay", "turn": 28}]}],
    "inside": "models/Dell/R760xd2.inside.glb"

``offered`` is what the viewer gets: the views the stored model can show. A
view that needs the inside file is stored and not offered.

An empty comes out of Blender's exporter turned: its local +Z in Blender is
the node's local +Y. ``axis`` and ``view:`` are read along +Y, as ``port:``
and ``hinge`` are.
"""
from __future__ import annotations

import math
import re

from . import model_clips

MAX_VIEWS = 8
MAX_PARTS = 24
MAX_STEP = 4
MAX_TURN_DEG = 360
MAX_SLIDE_MM = 3000
MAX_PULL_OUT_MM = 2000
CAMERAS = ("front", "rear", "top", "left", "right", "front-high", "rear-high")
VIEW_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
VIEW_KEYS = ("id", "name", "camera", "look_at", "pull_out_mm", "needs", "move", "play")
MOVE_KEYS = ("part", "turn", "slide", "then", "hide", "step")
#: The inside file's budget: triangles, bytes.
INSIDE_BUDGET = (120_000, 4 * 1024 * 1024)
#: A part further than this (m) outside the closed model is likely a typo.
FAR_OUT_M = 1.0
#: Blender numbers a second empty of the same name (``axis.001``).
AXIS = re.compile(r"^axis(\.\d+)?$")
PART = "part:"
VIEW = "view:"


# ── the YAML ────────────────────────────────────────────────────────────────

def _number(v) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return float(v)


def _shown(v) -> str:
    return repr(v)[:60]


def _read_move(row) -> tuple[dict | None, list[str]]:
    if not isinstance(row, dict):
        return None, ["a move is not a mapping."]
    bad: list[str] = []
    unknown = [str(k) for k in row if k not in MOVE_KEYS]
    if unknown:
        bad.append(f"unknown key in move: {', '.join(unknown[:5])}.")
    part = row.get("part")
    if not isinstance(part, str) or not part.strip():
        return None, [*bad, "a move has no part."]
    part = part.strip().removeprefix(PART)
    out: dict = {"part": part}
    turn, slide = row.get("turn"), row.get("slide")
    for key, raw, limit in (("turn", turn, MAX_TURN_DEG), ("slide", slide, MAX_SLIDE_MM)):
        if raw is None:
            continue
        v = _number(raw)
        if v is None or v == 0 or abs(v) > limit:
            bad.append(f"{part}: {key} {_shown(raw)} is not a number up to {limit}, or is 0.")
        else:
            out[key] = v
    if turn is not None and slide is not None:
        bad.append(f"{part}: turn and slide together. Put a part in a part instead.")
    hide = row.get("hide")
    if hide is not None and not isinstance(hide, bool):
        bad.append(f"{part}: hide {_shown(hide)} is not true or false.")
    then = row.get("then")
    if then is not None and then != "hide":
        bad.append(f"{part}: then {_shown(then)} is not hide.")
    if hide is True or then == "hide":
        out["hide"] = True
    if turn is None and slide is None and hide is not True:
        bad.append(f"{part}: needs turn, slide or hide.")
    step = row.get("step", 1)
    if isinstance(step, bool) or not isinstance(step, int) or not 1 <= step <= MAX_STEP:
        bad.append(f"{part}: step {_shown(step)} is not 1 to {MAX_STEP}.")
    elif step != 1:
        out["step"] = step
    return out, bad


def _read_view(row: dict) -> tuple[dict, list[str]]:
    """One view as stored, and what is wrong with it."""
    bad: list[str] = []
    unknown = [str(k) for k in row if k not in VIEW_KEYS]
    if unknown:
        bad.append(f"unknown key: {', '.join(unknown[:5])}.")
    out: dict = {"id": row.get("id")}
    name = row.get("name")
    if isinstance(name, str) and 0 < len(name.strip()) <= 40:
        out["name"] = name.strip()
    else:
        bad.append("needs a name of at most 40 characters.")
    camera = row.get("camera")
    if camera is not None:
        if camera in CAMERAS:
            out["camera"] = camera
        else:
            bad.append(f"camera {_shown(camera)} is not one of {', '.join(CAMERAS)}.")
    look = row.get("look_at")
    if look is not None:
        if isinstance(look, str) and look.startswith(PART) and look[len(PART):].strip():
            out["look_at"] = look[len(PART):].strip()
        else:
            bad.append(f"look_at {_shown(look)} is not part:<name>.")
    pull = row.get("pull_out_mm")
    if pull is not None:
        v = _number(pull)
        if v is None or not 0 < v <= MAX_PULL_OUT_MM:
            bad.append(f"pull_out_mm {_shown(pull)} is not 1 to {MAX_PULL_OUT_MM}.")
        else:
            out["pull_out_mm"] = v
    needs = row.get("needs")
    if needs is not None:
        if needs == "inside":
            out["needs"] = "inside"
        else:
            bad.append(f"needs {_shown(needs)} is not inside.")
    move, play = row.get("move"), row.get("play")
    if (move is None) == (play is None):
        bad.append("needs move or play, and not both.")
    if play is not None:
        if isinstance(play, str) and play.strip():
            out["play"] = play.strip()
        else:
            bad.append("play is not the name of an animation.")
    if move is not None:
        if not isinstance(move, list) or not move:
            bad.append("move is not a list.")
        else:
            out["move"] = []
            for m in move[:MAX_PARTS + 1]:
                got, notes = _read_move(m)
                bad += notes
                if got is None:
                    continue
                if any(o["part"] == got["part"] for o in out["move"]):
                    bad.append(f"{got['part']} is in move twice.")
                out["move"].append(got)
    return out, bad


def read_views(raw) -> tuple[list[dict], list[str]]:
    """``model3d.views`` as stored, and what is wrong. A view with a problem
    is left out: half a view would show the wrong thing."""
    if raw in (None, []):
        return [], []
    if not isinstance(raw, list):
        return [], ["views is not a list."]
    out: list[dict] = []
    bad: list[str] = []
    if len(raw) > MAX_VIEWS:
        bad.append(f"{len(raw)} views; a type may have {MAX_VIEWS}.")
    seen: set[str] = set()
    for row in raw[:MAX_VIEWS]:
        if not isinstance(row, dict):
            bad.append("a view is not a mapping.")
            continue
        vid = row.get("id")
        if not isinstance(vid, str) or not VIEW_ID.match(vid):
            bad.append(f"view {_shown(vid)}: the id may have a-z, 0-9 and -, "
                       "at most 40 characters.")
            continue
        if vid in seen:
            bad.append(f"view {vid}: this id is there twice.")
            continue
        seen.add(vid)
        view, notes = _read_view(row)
        if notes:
            bad += [f"view {vid}: {n}" for n in notes]
            continue
        out.append(view)
    return out, bad


# ── the glTF ────────────────────────────────────────────────────────────────

def named(nodes, i, prefix) -> str | None:
    name = nodes[i].get("name") if 0 <= i < len(nodes) and isinstance(nodes[i], dict) else None
    if isinstance(name, str) and name.startswith(prefix) and len(name) > len(prefix):
        return name[len(prefix):]
    return None


def _children(node: dict) -> list[int]:
    return [c for c in node.get("children") or [] if isinstance(c, int)]


def part_nodes(doc: dict, world: dict) -> dict[int, str]:
    """Each node in the scene that is in a ``part:``, the part's own node
    included, with the innermost part's name."""
    nodes = doc.get("nodes") or []
    parent = {c: i for i in world for c in _children(nodes[i])}
    known: dict[int, str | None] = {}
    for i in world:
        # Up to a part, or to a node already looked at: each node once.
        way: list[int] = []
        j: int | None = i
        name = None
        while j is not None and j not in known:
            known[j] = None
            way.append(j)
            name = named(nodes, j, PART)
            if name is not None:
                break
            j = parent.get(j)
        if name is None and j is not None:
            name = known[j]
        known.update(dict.fromkeys(way, name))
    return {i: name for i in world if (name := known[i]) is not None}


def _line(m) -> dict:
    """An empty's place and the way its arrow points (local +Y)."""
    from .model_anchors import apply_dir, apply_point, unit

    return {"p": [round(x, 6) for x in apply_point(m, [0, 0, 0])],
            "d": [round(x, 6) for x in unit(apply_dir(m, [0, 1, 0]))]}


def scan_parts(doc: dict, world: dict, inside: dict[int, str]) -> tuple[dict, list[str]]:
    """The model's parts by name, and what is wrong with their names."""
    nodes = doc.get("nodes") or []
    parent = {c: i for i in world for c in _children(nodes[i])}
    out: dict[str, dict] = {}
    notes: list[str] = []
    for i in sorted(world):
        name = named(nodes, i, PART)
        if name is None:
            continue
        if name in out:
            notes.append(f"“{PART}{name}” is in the model twice; the first one counts.")
            continue
        row: dict = {"node": i}
        for c in _children(nodes[i]):
            if c in world and AXIS.match(str(nodes[c].get("name") or "")):
                row["axis"] = _line(world[c])
                break
        outer = inside.get(parent.get(i, -1))
        if outer is not None:
            row["part"] = outer
        out[name] = row
    if len(out) > MAX_PARTS:
        notes.append(f"{len(out)} parts; a model may have {MAX_PARTS}.")
    return out, notes


def scan_view_points(doc: dict, world: dict) -> dict:
    """The ``view:<id>`` empties: where a view's camera stands, and the way
    it looks."""
    nodes = doc.get("nodes") or []
    out: dict[str, dict] = {}
    for i in sorted(world):
        name = named(nodes, i, VIEW)
        if name is not None:
            out.setdefault(name, _line(world[i]))
    return out


def add_to(anchors: dict, doc: dict, world: dict) -> list[str]:
    """The parts, view points and animations of a scanned model, and the part
    each bay, port and light is in, put in its anchors. A model without parts
    gets nothing."""
    inside = part_nodes(doc, world)
    if not inside:
        return []
    parts, notes = scan_parts(doc, world, inside)
    anchors["parts"] = parts
    points = scan_view_points(doc, world)
    if points:
        anchors["view_points"] = points
    clips = model_clips.scan_clips(doc)
    if clips:
        anchors["clips"] = clips
    for key in ("bays", "ports", "leds"):
        for row in anchors[key].values():
            if row["node"] in inside:
                row["part"] = inside[row["node"]]
    return notes


# ── the views against the model ─────────────────────────────────────────────

def _view_parts(view: dict) -> list[str]:
    return [m["part"] for m in view.get("move") or []] + (
        [view["look_at"]] if view.get("look_at") else [])


def view_problems(view: dict, anchors: dict, *, clips: dict[str, list[str]] | None = None,
                  inside_parts: dict | None = None, has_inside: bool = True) -> list[str]:
    """Why the model can't show ``view``; empty when it can. ``clips`` is
    ``model_clips.clip_problems``; ``inside_parts`` the parts of the inside file, for a
    view that needs it."""
    parts = dict(anchors.get("parts") or {})
    out: list[str] = []
    if view.get("needs") == "inside":
        if not has_inside:
            return ["needs the inside file, and model3d.inside is not in the pack."]
        if inside_parts is None:
            return []
        parts = {**inside_parts, **parts}
    for p in dict.fromkeys(_view_parts(view)):
        if p not in parts:
            out.append(f"the model has no {PART}{p}.")
    for m in view.get("move") or []:
        if ("turn" in m or "slide" in m) and m["part"] in parts and \
                not parts[m["part"]].get("axis"):
            out.append(f"{PART}{m['part']} has no axis to move along.")
    play = view.get("play")
    if play:
        if not anchors.get("parts"):
            out.append(f"the model has no {PART} nodes.")
        elif play not in (anchors.get("clips") or {}):
            out.append(f"the model has no animation “{play}”.")
        else:
            out += [f"animation “{play}”: {p}" for p in (clips or {}).get(play, [])]
    if not view.get("camera") and view["id"] not in (anchors.get("view_points") or {}):
        out.append(f"needs a camera, or an empty {VIEW}{view['id']} in the model.")
    return out


def moved(m, axis: dict) -> list | None:
    """The movement of one part as a 4x4 in the closed model's frame."""
    from .model_anchors import _mul

    d, p = axis["d"], axis["p"]
    if "slide" in m:
        s = m["slide"] / 1000
        return [[1, 0, 0, d[0] * s], [0, 1, 0, d[1] * s], [0, 0, 1, d[2] * s], [0, 0, 0, 1]]
    if "turn" not in m:
        return None
    a = math.radians(m["turn"])
    c, s, t = math.cos(a), math.sin(a), 1 - math.cos(a)
    x, y, z = d
    r = [[t * x * x + c, t * x * y - s * z, t * x * z + s * y, 0],
         [t * x * y + s * z, t * y * y + c, t * y * z - s * x, 0],
         [t * x * z - s * y, t * y * z + s * x, t * z * z + c, 0],
         [0, 0, 0, 1]]
    to = [[1, 0, 0, p[0]], [0, 1, 0, p[1]], [0, 0, 1, p[2]], [0, 0, 0, 1]]
    back = [[1, 0, 0, -p[0]], [0, 1, 0, -p[1]], [0, 0, 1, -p[2]], [0, 0, 0, 1]]
    return _mul(_mul(to, r), back)


def far_out(view: dict, anchors: dict, doc: dict) -> list[str]:
    """The parts a view's ``move`` takes more than ``FAR_OUT_M`` out of the
    closed model's box."""
    from .model_anchors import _corners, _mul, _world, apply_point, subtree_box

    parts, box = anchors.get("parts") or {}, anchors.get("box")
    moves = {m["part"]: m for m in view.get("move") or []}
    if not box:
        return []
    world = _world(doc)
    out = []
    for name in moves:
        own = subtree_box(doc, parts[name]["node"], world) if name in parts else None
        if own is None:
            continue
        total, at = None, name
        while at in parts:
            m = moves.get(at)
            t = moved(m, parts[at]["axis"]) if m and parts[at].get("axis") else None
            if t is not None:
                total = t if total is None else _mul(t, total)
            at = parts[at].get("part")
        if total is None:
            continue
        gone = max(max(lo - q, q - hi)
                   for c in _corners(*own)
                   for q, lo, hi in zip(apply_point(total, c), box[0], box[1], strict=True))
        if gone > FAR_OUT_M:
            out.append(name)
    return out


# ── what the viewer gets ────────────────────────────────────────────────────

def _chain(parts: dict, name: str | None) -> list[str]:
    out: list[str] = []
    while name in parts and name not in out:
        out.append(name)
        name = parts[name].get("part")
    return out


def offered(anchors: dict | None) -> list[dict]:
    """The stored views the drawn model can show, as the viewer reads them."""
    a = anchors or {}
    return [{k: v for k, v in view.items() if k != "pull_out_mm"}
            for view in a.get("views") or []
            if isinstance(view, dict) and not view.get("needs")
            and not view_problems(view, a)]


def bay_views(anchors: dict | None) -> dict[str, str]:
    """For each bay in a part, the id of the first view that opens it."""
    a = anchors or {}
    parts = a.get("parts") or {}
    views = offered(a) if parts else []
    out: dict[str, str] = {}
    for bay, row in (a.get("bays") or {}).items():
        chain = _chain(parts, row.get("part"))
        for view in views if chain else ():
            moves = {m["part"]: m for m in view.get("move") or []}
            clip = (a.get("clips") or {}).get(view.get("play")) or {}
            if any(moves.get(p, {}).get("hide") for p in chain):
                continue
            if any(p in moves for p in chain) or set(chain) & set(clip.get("parts") or ()):
                out[bay] = view["id"]
                break
    return out
