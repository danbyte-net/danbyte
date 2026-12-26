"""Port parts: ports as small 3D parts a generated model places at every
port (#544, docs/dcim/model-packs.md → Port parts).

A model pack may carry them in ``port-parts/``: one ``.glb`` per part and
an index::

    port-parts/index.yaml
    port-parts/rj45.glb
    port-parts/sfp.glb

    version: 1
    parts:
      - name: rj45
        file: port-parts/rj45.glb
        opening_mm: [14.1, 13.7]     # the cut-out in the face, w x h
        depth_mm: 15.3               # how far it runs behind the face
        pitch_mm: [14.1, 13.7]       # centre to centre when ganged, x, y
        leds: []                     # its led: nodes
        port_types: [1000base-t, 10gbase-t, 8p8c]
        seat_mm: [-1.8, 0.09]        # optional: where a plug seats, z / y
        comments: "..."
        sha256: <sha256 of the .glb>

A part's frame: the origin is the centre of the opening on the face plane,
+Z out of the face, +Y up, real size in metres. What stands proud of the
face (an adapter's collar, a dust cap) is in front of it; the rest runs
behind. A ``cover:<name>`` node (a fibre adapter's ``cover:cap``) is a
dust cap, hidden while a plug is seated.

``read_index`` checks an index (api.model_pack_check runs it with the
parts' models through the same checks as any pack model);
``apply_port_parts`` imports them into the tenant's ``PortPart`` rows,
matched by name (api.model_pack.import_pack). A pack without
``port-parts/`` leaves a tenant's parts as they are.

``catalog`` is what the generator (api.model_generated) lays ports out
with: per tenant, memoised under a revision that a save or delete of any
of its parts replaces, so every generated model's version moves with its
parts.
"""
from __future__ import annotations

import hashlib
import math
import posixpath
import re
import threading
import time
import uuid

import yaml
from django.core.exceptions import ValidationError

from core import safe_yaml

#: Where a pack keeps its port parts, and their index.
PART_DIR = "port-parts/"
INDEX = "port-parts/index.yaml"
INDEX_VERSION = 1
MAX_PARTS = 64
NAME_MAX = 64
MAX_TYPES = 64
#: A port part is drawn once per port: a 48-port panel draws 48 copies.
PORT_PART_TRIANGLES = 3_000
#: Sane sizes (mm): an opening, its depth behind the face, the pitch.
OPENING_RANGE = (1.0, 100.0)
DEPTH_RANGE = (0.1, 200.0)
PITCH_MAX = 200.0
SEAT_RANGE = 50.0
_NAME = re.compile(r"^[a-z0-9][a-z0-9._-]*$")
_SLUG = re.compile(r"^[a-z0-9][a-z0-9._+-]*$")
_SHA = re.compile(r"^[0-9a-f]{64}$")

#: Where a plug or transceiver seats in a part, [z, y] mm from the
#: opening's centre, by part name, when the index gives no ``seat_mm``:
#: the seating depths the published jacks, cages and adapters use (an RJ45
#: plug 1.8 mm behind the face and 0.09 mm up; a transceiver 0.7 mm
#: behind; a fibre plug at the adapter collar's end, 4.5 mm proud).
SEAT_DEFAULTS_MM = {
    "rj45": (-1.8, 0.09),
    "console-rj45": (-1.8, 0.09),
    "sfp": (-0.7, 0.0),
    "qsfp": (-0.7, 0.0),
    "osfp": (-0.7, 0.0),
    "qsfp-dd": (-0.7, 0.0),
    "lc-duplex": (4.5, 0.0),
    "sc-duplex": (4.5, 0.0),
    "lc": (4.5, 0.0),
    "sc": (4.5, 0.0),
    "mpo": (4.5, 0.0),
}


def known_port_types() -> frozenset:
    """Every interface, console, power, aux and patch port type slug."""
    from . import dcim_choices as d

    out: set[str] = set()
    for choices in (d.INTERFACE_TYPE_CHOICES, d.CONSOLE_PORT_TYPE_CHOICES,
                    d.POWER_PORT_TYPE_CHOICES, d.POWER_OUTLET_TYPE_CHOICES,
                    d.AUX_PORT_TYPE_CHOICES, d.FRONT_PORT_TYPE_CHOICES):
        out.update(v for v, _ in d.flatten_choices(choices))
    return frozenset(out)


def _num(v) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    f = float(v)
    return f if math.isfinite(f) else None


def _pair(raw, lo: float, hi: float) -> list[float] | None:
    if not isinstance(raw, list) or len(raw) != 2:
        return None
    vals = [_num(x) for x in raw]
    if any(v is None or not lo <= v <= hi for v in vals):
        return None
    return [round(v, 3) for v in vals]


def read_entry(raw, names: set[str] | None = None) -> tuple[dict | None, list[tuple[str, str]]]:
    """One index entry's fields - ``{name, file, opening_mm, depth_mm,
    pitch_mm, seat_mm, leds, port_types, comments, sha256}`` - or None, and
    ``[(level, message)]``. ``names`` (the pack's files) checks the file is
    there. Port types this release doesn't know are kept with a warning: a
    pack may name types a newer release lists."""
    out: list[tuple[str, str]] = []
    if not isinstance(raw, dict):
        return None, [("error", "A part is not a mapping.")]
    name = str(raw.get("name") or "").strip()
    if not name or len(name) > NAME_MAX or not _NAME.match(name):
        return None, [("error", f"name: {raw.get('name')!r} is not a part name "
                                "(lower case, digits, . _ -).")]
    from .model_pack import _clean_path

    rel = _clean_path(raw.get("file"))
    if rel is None or not rel.startswith(PART_DIR) or not rel.lower().endswith(".glb"):
        return None, [("error", f"{name}: file must be a .glb under {PART_DIR}.")]
    if names is not None and rel not in names:
        return None, [("error", f"{name}: {rel} is not in the pack.")]
    opening = _pair(raw.get("opening_mm"), *OPENING_RANGE)
    if opening is None:
        return None, [("error", f"{name}: opening_mm must be [w, h], each "
                                f"{OPENING_RANGE[0]:g} to {OPENING_RANGE[1]:g} mm.")]
    depth = _num(raw.get("depth_mm"))
    if depth is None or not DEPTH_RANGE[0] <= depth <= DEPTH_RANGE[1]:
        return None, [("error", f"{name}: depth_mm must be {DEPTH_RANGE[0]:g} to "
                                f"{DEPTH_RANGE[1]:g} mm.")]
    pitch = _pair(raw.get("pitch_mm"), 0.0, PITCH_MAX)
    if pitch is None:
        return None, [("error", f"{name}: pitch_mm must be [x, y], each up to "
                                f"{PITCH_MAX:g} mm.")]
    for axis, p, o in (("x", pitch[0], opening[0]), ("y", pitch[1], opening[1])):
        if p < o - 0.05:
            out.append(("warning", f"{name}: pitch_mm {axis} {p:g} is smaller than the "
                                   f"opening ({o:g}); ganged parts would overlap - the "
                                   "opening is used."))
    seat = None
    if raw.get("seat_mm") is not None:
        seat = _pair(raw.get("seat_mm"), -SEAT_RANGE, SEAT_RANGE)
        if seat is None:
            out.append(("warning", f"{name}: seat_mm must be [z, y] mm, each within "
                                   f"{SEAT_RANGE:g} - ignored."))
    sha = str(raw.get("sha256") or "").strip().lower()
    if not _SHA.match(sha):
        return None, [*out, ("error", f"{name}: sha256 is missing or not a SHA-256.")]
    leds_raw = raw.get("leds") or []
    leds = ([str(x).strip() for x in leds_raw if str(x).strip()][:32]
            if isinstance(leds_raw, list) else [])
    if not isinstance(leds_raw, list):
        out.append(("warning", f"{name}: leds is not a list - ignored."))
    types_raw = raw.get("port_types")
    if types_raw is None:
        types_raw = []
    if not isinstance(types_raw, list):
        return None, [*out, ("error", f"{name}: port_types must be a list.")]
    known = known_port_types()
    types: list[str] = []
    unknown: list[str] = []
    for x in types_raw[:MAX_TYPES]:
        s = str(x).strip().lower()
        if not _SLUG.match(s):
            out.append(("warning", f"{name}: port_types {x!r} is not a type slug - ignored."))
            continue
        if s in types:
            continue
        types.append(s)
        if s not in known:
            unknown.append(s)
    if unknown:
        out.append(("warning", f"{name}: port_types {', '.join(unknown)} "
                               f"{'is' if len(unknown) == 1 else 'are'} not a port type "
                               "Danbyte knows; no port takes it for now."))
    comments = str(raw.get("comments") or "")[:2000]
    return {"name": name, "file": rel, "opening_mm": opening, "depth_mm": round(depth, 3),
            "pitch_mm": pitch, "seat_mm": seat, "leds": leds, "port_types": types,
            "comments": comments, "sha256": sha}, out


def read_index(text: bytes | str | None, names: set[str] | None = None
               ) -> tuple[list[dict], list[tuple[str, str]]]:
    """The usable entries of ``port-parts/index.yaml`` and ``[(level,
    message)]``: names unique, files in the pack, sizes sane, port types
    known, a type claimed by one part only."""
    if text is None:
        return [], [("error", "No port-parts/index.yaml.")]
    try:
        doc = safe_yaml.load(text.decode("utf-8") if isinstance(text, bytes) else text)
    except (UnicodeDecodeError, yaml.YAMLError) as exc:
        return [], [("error", f"Not readable: {exc}")]
    if not isinstance(doc, dict):
        return [], [("error", "Not a mapping.")]
    out: list[tuple[str, str]] = []
    if doc.get("version") not in (None, INDEX_VERSION):
        out.append(("warning", f"version {doc.get('version')!r}: this release reads "
                               f"version {INDEX_VERSION}."))
    raw = doc.get("parts")
    if not isinstance(raw, list):
        return [], [*out, ("error", "parts: not a list.")]
    if len(raw) > MAX_PARTS:
        out.append(("error", f"{len(raw)} parts; an index may hold {MAX_PARTS}."))
        raw = raw[:MAX_PARTS]
    entries: list[dict] = []
    seen: set[str] = set()
    files: dict[str, str] = {}
    claimed: dict[str, str] = {}
    for item in raw:
        fields, notes = read_entry(item, names)
        out += notes
        if fields is None:
            continue
        if fields["name"] in seen:
            out.append(("error", f"{fields['name']}: named twice."))
            continue
        if fields["file"] in files:
            out.append(("warning", f"{fields['name']}: {fields['file']} is also "
                                   f"{files[fields['file']]}'s file."))
        seen.add(fields["name"])
        files.setdefault(fields["file"], fields["name"])
        for t in fields["port_types"]:
            if t in claimed:
                out.append(("warning", f"{fields['name']}: port type {t} is also "
                                       f"{claimed[t]}'s; ports of it take {claimed[t]}."))
            else:
                claimed[t] = fields["name"]
        entries.append(fields)
    return entries, out


def cover_names(doc: dict) -> list[str]:
    """The ``cover:<name>`` nodes a part's model draws (its dust caps)."""
    from .port_plugs import node_names

    return sorted({n[6:] for n in node_names(doc) if n.startswith("cover:") and n[6:]})


def check_glb(fields: dict, data: bytes) -> tuple[dict | None, list[tuple[str, str]], int]:
    """A part's model through the checks every pack model takes
    (api.model_3d.validate_glb), its SHA-256 against the index and its
    triangle budget: ``(glTF doc or None, [(level, message)], triangles)``."""
    from . import model_3d
    from .model_pack_check import triangles

    try:
        doc = model_3d.validate_glb(data)
    except ValidationError as exc:
        return None, [("error", " ".join(exc.messages))], 0
    out: list[tuple[str, str]] = []
    actual = hashlib.sha256(data).hexdigest()
    if actual != fields["sha256"]:
        return None, [("error", f"sha256 in the index is {fields['sha256'][:12]}…; the .glb "
                                f"is {actual[:12]}….")], 0
    tri = triangles(doc)
    if tri > PORT_PART_TRIANGLES:
        out.append(("warning", f"{tri} triangles; a port part's budget is "
                               f"{PORT_PART_TRIANGLES} (one copy per port)."))
    out += frame_warnings(fields, box_of(doc))
    return doc, out, tri


def box_of(doc: dict) -> list | None:
    """A part model's bounding box in its own frame (m), or None."""
    from .model_anchors import scene_box

    box = scene_box(doc)
    if not box or not all(math.isfinite(v) for corner in box for v in corner):
        return None
    return [[round(v, 6) for v in corner] for corner in box]


def frame_warnings(fields: dict, box) -> list[tuple[str, str]]:
    """Whether a part's model sits in the part frame at its real size: the
    origin at the opening's centre on the face plane, +Z out, metres. A
    model in millimetres, off centre or facing the wrong way warns."""
    if not box:
        return [("warning", "The model draws nothing.")]
    (x0, y0, z0), (x1, y1, z1) = box
    w, h = (v / 1000 for v in fields["opening_mm"])
    out = []
    span = max(x1 - x0, y1 - y0)
    if span > 4 * max(w, h) + 0.02 or span < 0.5 * min(w, h):
        out.append(("warning", f"The model is {span * 1000:.1f} mm across for a "
                               f"{fields['opening_mm'][0]:g} x {fields['opening_mm'][1]:g} mm "
                               "opening; parts are in metres, at their real size."))
    elif abs((x0 + x1) / 2) > w / 2 or abs((y0 + y1) / 2) > h / 2:
        out.append(("warning", "The model is off centre: its origin should be the centre "
                               "of the opening on the face plane."))
    if z0 > -0.0002:
        out.append(("warning", "Nothing runs behind the face (negative Z): +Z must point "
                               "out of the face."))
    if z1 > 0.03:
        out.append(("warning", f"The model stands {z1 * 1000:.1f} mm proud of the face."))
    return out


def apply_port_parts(tenant, files, *, dry_run: bool = False, pack: dict | None = None):
    """Import a pack's ``port-parts/``: one ``TypeResult`` per index entry
    (kind ``port-part``), created or updated by name. A part whose model
    fails its checks is an error row and is not stored; a model that is
    byte for byte the stored one is not stored again. Returns ``[]`` for a
    pack without an index, leaving the tenant's parts as they are."""
    from . import model_3d
    from .model_pack import MAX_YAML_BYTES, TypeResult
    from .models import PortPart

    names = set(files.names())
    if INDEX not in names:
        return []
    try:
        text = files.read(INDEX, MAX_YAML_BYTES)
    except ValidationError as exc:
        return [TypeResult(kind="port-part", path=INDEX, action="error",
                           notes=[" ".join(exc.messages)])]
    entries, findings = read_index(text, names)
    rows: list[TypeResult] = []
    index_notes = [f"{lvl}: {msg}" for lvl, msg in findings if lvl == "error"]
    if index_notes and not entries:
        return [TypeResult(kind="port-part", path=INDEX, action="error", notes=index_notes)]
    by_name = {e["name"]: [m[len(e["name"]) + 2:] for _l, m in findings
                           if m.startswith(f"{e['name']}: ")]
               for e in entries}
    for fields in entries:
        tr = TypeResult(kind="port-part", path=fields["file"], name=fields["name"])
        rows.append(tr)
        tr.notes = list(by_name.get(fields["name"]) or [])
        try:
            data = files.read(fields["file"], model_3d.max_bytes())
        except ValidationError as exc:
            tr.action, tr.notes = "error", [*tr.notes, " ".join(exc.messages)]
            continue
        if data is None:
            tr.action, tr.notes = "error", [*tr.notes, f"{fields['file']} is not in the pack."]
            continue
        doc, notes, tri = check_glb(fields, data)
        tr.notes += [m for _l, m in notes]
        if doc is None:
            tr.action = "error"
            continue
        obj = PortPart.objects.filter(tenant=tenant, name=fields["name"]).first()
        tr.action = "matched" if obj is not None else "created"
        if obj is None:
            obj = PortPart(tenant=tenant, name=fields["name"])
        same_model = bool(obj.model_3d) and obj.sha256 == fields["sha256"]
        for f in ("opening_mm", "depth_mm", "pitch_mm", "seat_mm", "leds", "port_types",
                  "comments", "sha256"):
            setattr(obj, f, fields[f])
        obj.covers = cover_names(doc)
        obj.box = box_of(doc)
        obj.triangles = tri
        obj.pack_import = {"pack": dict(pack or {}), "file": fields["file"]}
        w, h = fields["opening_mm"]
        tr.notes.append(f"{w:g} x {h:g} mm, {tri} triangles"
                        + (f", for {', '.join(fields['port_types'])}" if fields["port_types"]
                           else ", no port type") + ".")
        if obj.covers:
            tr.notes.append(f"covers: {', '.join(obj.covers)}.")
        if dry_run:
            continue
        if same_model:
            obj.save()
        else:
            model_3d.store(obj, data)
        tr.id = str(obj.pk)
    return rows


# ── what the generator reads ────────────────────────────────────────────────

#: A tenant's catalogue is memoised per process under its **parts
#: revision**: a token in the shared cache that a save or delete of any of
#: its parts replaces once the transaction commits (``forget``), as the
#: generated models' own revisions (api.model_generated) work. Without the
#: shared cache nothing is memoised.
REV_PREFIX = "port-parts:rev"
MEMO_SECONDS = 30.0
_MEMO: dict = {}
_MEMO_LOCK = threading.Lock()


def _rev_key(tenant_id) -> str:
    return f"{REV_PREFIX}:{tenant_id}"


def revision(tenant_id) -> str | None:
    """The tenant's parts revision, or None when the shared cache can't be
    read. Read once per ``revision_scope.scope()`` (#571)."""
    from . import revision_scope

    name = _rev_key(tenant_id)
    return revision_scope.revision(name, lambda: _read_revision(name))


def _read_revision(name: str) -> str | None:
    from django.core.cache import cache

    try:
        rev = cache.get(name)
        if rev is None:
            rev = uuid.uuid4().hex
            if not cache.add(name, rev, None):
                rev = cache.get(name) or rev
        return rev
    except Exception:  # noqa: BLE001 - no shared cache: no memo
        return None


def _bump(tenant_id) -> None:
    from django.core.cache import cache

    try:
        cache.set(_rev_key(tenant_id), uuid.uuid4().hex, None)
    except Exception:  # noqa: BLE001 - a cache outage must not fail a save
        pass
    _drop(tenant_id)


def _drop(tenant_id) -> None:
    with _MEMO_LOCK:
        for k in [k for k in _MEMO if k[0] == str(tenant_id)]:
            del _MEMO[k]


def forget(tenant_id) -> None:
    """A new parts revision for the tenant once the current transaction
    commits: every generated model of it is laid out afresh."""
    from django.db import transaction

    _drop(tenant_id)
    transaction.on_commit(lambda: _bump(tenant_id))


def seat_of(part) -> list[float]:
    """Where a plug seats in ``part``, [z, y] mm."""
    if part.seat_mm:
        return [float(v) for v in part.seat_mm]
    return [float(v) for v in SEAT_DEFAULTS_MM.get(part.name, (0.0, 0.0))]


def _load(tenant_id) -> dict:
    from .models import PortPart

    out: dict = {}
    qs = (PortPart.objects.filter(tenant_id=tenant_id).exclude(model_3d="")
          .exclude(model_3d__isnull=True).order_by("name"))
    for p in qs:
        opening = p.opening_mm if isinstance(p.opening_mm, list) else []
        pitch = p.pitch_mm if isinstance(p.pitch_mm, list) else []
        if len(opening) != 2 or len(pitch) != 2:
            continue
        out[p.name] = {
            "id": str(p.pk), "sha256": p.sha256,
            "opening": [float(opening[0]), float(opening[1])],
            "pitch": [max(float(pitch[0]), float(opening[0])),
                      max(float(pitch[1]), float(opening[1]))],
            "depth": float(p.depth_mm or 0.0), "seat": seat_of(p),
            "types": [str(t) for t in (p.port_types or [])],
            "covers": [str(c) for c in (p.covers or [])],
            "box": p.box if isinstance(p.box, list) and len(p.box) == 2 else None,
        }
    return out


def catalog(tenant_id) -> dict:
    """``{name: {id, sha256, opening, pitch, depth, seat, types, covers}}``
    (mm) - the tenant's parts with a model, by name."""
    if tenant_id is None:
        return {}
    from . import revision_scope

    rev = revision(tenant_id)
    key = (str(tenant_id), rev)
    scoped = ("port-parts", *key)
    hit = revision_scope.built(scoped)
    if hit is not None:
        return hit
    now = time.monotonic()
    if rev is not None:
        with _MEMO_LOCK:
            hit = _MEMO.get(key)
            if hit is not None and hit[0] > now:
                revision_scope.keep(scoped, hit[1])
                return hit[1]
    out = _load(tenant_id)
    revision_scope.keep(scoped, out)
    if rev is not None:
        with _MEMO_LOCK:
            if len(_MEMO) > 256:
                _MEMO.clear()
            _MEMO[key] = (now + MEMO_SECONDS, out)
    return out


def part_for(parts: dict, port_type: str) -> str | None:
    """The part a port of ``port_type`` takes: the first by name whose
    ``port_types`` lists it, or None."""
    t = (port_type or "").lower()
    if not t:
        return None
    for name in sorted(parts):
        if t in parts[name]["types"]:
            return name
    return None


def model_url(part_id, sha256: str) -> str:
    return f"/api/port-parts/{part_id}/model/?v={sha256[:12]}"


def device_url(device_id, part_id, sha256: str) -> str:
    return f"/api/devices/{device_id}/port-part/{part_id}/?v={sha256[:12]}"


def filename_of(part) -> str:
    return f"{posixpath.basename(part.name) or 'port-part'}.glb"


def connect_signals() -> None:
    """A part's save or delete moves its tenant's parts revision."""
    from django.db.models.signals import post_delete, post_save

    from .models import PortPart

    def on_part(sender, instance, **kwargs):
        forget(instance.tenant_id)

    post_save.connect(on_part, sender=PortPart, weak=False,
                      dispatch_uid="port_parts:save")
    post_delete.connect(on_part, sender=PortPart, weak=False,
                        dispatch_uid="port_parts:delete")
