"""The model pack checker: the review a pack gets before Danbyte ships or
installs it (docs/dcim/model-packs.md#checking-a-pack, the export spec's
sections 4, 5, 8 and 12).

``check_pack`` runs on a pack folder or zip (api.model_pack.PackFiles) and
needs no database unless a ``tenant`` is given, which only widens where a
render's module part numbers may be found. ``manage.py check_model_pack``
prints it; the in-app installer's check (api.model_pack_install) stores it
and refuses to install a pack with errors.

What it checks:

* the archive: paths, links, file types and sizes (api.model_pack);
* ``pack.yaml``: present, with ``name``, ``id``, ``version`` and
  ``license``, and its ``types`` lists the pack's YAML;
* every ``.glb``: ``api.model_3d.validate_glb``, the triangle and file size
  budgets for a chassis or a module and its far LOD;
* every image: a WebP or PNG Pillow can verify, within the size caps;
* each type's names: ``bay:``, ``empty:``, ``port:`` and ``led:port:``
  against the YAML's ``module-bays`` and ``interfaces`` (``{module}`` as
  written), LEDs on the ``LED`` material, the far LOD's names, ``leds:``
  keys against the model's ``led:`` nodes (equal on a module type), port
  opening sizes (a warning when missing, or when an interface's openings are
  clearly another connector's, OPENING_RANGES_MM); a ``label:bay`` printable
  field an empty with its size extras, on a module type
  (api.model_anchors.label_findings);
* a device type's ``views:`` against the model's ``part:`` nodes, axes and
  animations, and the inside file's budget (api.model_views);
* accessory types (``accessory-types/``, api.port_plugs): name, kind,
  ``fits``, ``parts`` / ``standard`` / ``wavelength_nm``, a cord's
  ``cable:`` block and ``model3d.file``, the model valid and within its
  budget (a transceiver 1,500 triangles, a cord or plug 2,000), the
  ``port:<connector>`` / ``cable`` empties stacking needs, listed under
  ``types: accessory:``, and no part number claimed twice;
* port parts (``port-parts/index.yaml``, api.port_parts): names unique,
  files in the pack, sizes sane, port types known, each model valid with
  the SHA-256 the index gives and within its 3,000 triangles; a part no
  entry names warns;
* rack kits (``rack-kits/<Vendor>/<NAME>/kit.yaml``, api.rack_kits): name,
  frame, ``model3d.file`` and ``far``, the parts the room reads
  (``post:segment`` at least), stretched parts' ``danbyte_ref_mm``, doors'
  ``hinge`` empties, the kit's 20,000 and the far box's 2,000 triangles,
  listed under ``types: rack-kit:``;
* rack types (``rack-types/``): manufacturer and model, the ``look:``
  values, a ``look.kit`` naming a kit in the pack (or the tenant), listed
  under ``types: rack-type:``;
* renders: the files, WebP or PNG, front and rear exactly the type's face
  frame at 2000 px, a transparent background, ``model_sha256`` equal to the
  ``.glb``, and ``modules`` naming real bays and module types in the pack
  (or the tenant).
"""
from __future__ import annotations

import fnmatch
import hashlib
import io
import math
import re
from dataclasses import asdict, dataclass, field

import yaml
from django.core.exceptions import ValidationError

from core import safe_yaml

from .anchor_names import lane_base
from .model_pack import (
    MAX_YAML_BYTES,
    RENDER_FACES,
    PackFiles,
    _clean_path,
    face_px,
)

#: Triangle and file budgets (the export spec, section 5): (full, far).
BUDGETS = {
    "device-type": {"triangles": (150_000, 15_000)},
    "module-type": {"triangles": (30_000, 3_000)},
}
FILE_BUDGET = (8 * 1024 * 1024, 1024 * 1024)
#: A module under this many triangles needs no far LOD.
FAR_OPTIONAL_BELOW = 5_000
#: The largest image a pack may carry, in pixels per side.
MAX_IMAGE_SIDE = 4096
RACK_FACE_MM = 482.6
RACK_UNIT_MM = 44.45
PACK_KEYS = ("name", "id", "version", "license")


@dataclass
class Finding:
    level: str          # "error" | "warning"
    path: str
    message: str


@dataclass
class Part:
    """One type's row in the report table."""
    # "device-type" | "module-type" | "accessory-type" | "rack-kit" | "rack-type" | "port-part"
    kind: str
    path: str
    part: str = ""
    triangles: int | None = None
    far_triangles: int | None = None
    bytes: int | None = None
    far_bytes: int | None = None
    bays: int = 0
    ports: int = 0
    leds: int = 0
    errors: int = 0
    warnings: int = 0


@dataclass
class CheckReport:
    pack: dict = field(default_factory=dict)
    parts: list[Part] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    @property
    def errors(self) -> int:
        return sum(1 for f in self.findings if f.level == "error")

    @property
    def warnings(self) -> int:
        return sum(1 for f in self.findings if f.level == "warning")

    @property
    def ok(self) -> bool:
        return self.errors == 0

    def to_dict(self) -> dict:
        return {"ok": self.ok, "errors": self.errors, "warnings": self.warnings,
                "pack": self.pack, "parts": [asdict(p) for p in self.parts],
                "findings": [asdict(f) for f in self.findings]}


# ── glTF numbers ────────────────────────────────────────────────────────────

def triangles(doc: dict) -> int:
    """Triangles the default scene draws: each mesh node's primitives, a
    mesh used twice counted twice, a GPU-instanced node once per instance.
    Points and lines count none."""
    from .model_anchors import _world

    nodes = doc.get("nodes") if isinstance(doc.get("nodes"), list) else []
    meshes = doc.get("meshes") if isinstance(doc.get("meshes"), list) else []
    accessors = doc.get("accessors") if isinstance(doc.get("accessors"), list) else []

    def count(i) -> int:
        if isinstance(i, int) and 0 <= i < len(accessors) and isinstance(accessors[i], dict):
            n = accessors[i].get("count")
            return n if isinstance(n, int) and n > 0 else 0
        return 0

    def instances(node: dict) -> int:
        ext = (node.get("extensions") or {}).get("EXT_mesh_gpu_instancing")
        attrs = ext.get("attributes") if isinstance(ext, dict) else None
        if not isinstance(attrs, dict):
            return 1
        return max([count(a) for a in attrs.values()] + [1])

    total = 0
    for i in _world(doc):
        mi = nodes[i].get("mesh") if isinstance(nodes[i], dict) else None
        if not isinstance(mi, int) or not (0 <= mi < len(meshes)):
            continue
        times = instances(nodes[i])
        for prim in (meshes[mi] or {}).get("primitives") or []:
            if not isinstance(prim, dict):
                continue
            mode = prim.get("mode", 4)
            n = count(prim.get("indices")) if "indices" in prim else count(
                (prim.get("attributes") or {}).get("POSITION"))
            if mode == 4:
                total += times * (n // 3)
            elif mode in (5, 6):
                total += times * max(n - 2, 0)
    return total


def _stem(path: str) -> str:
    """A pack file's name without folder or extension; a rack kit's folder
    name (``rack-kits/Generic/CABINET/kit.yaml``)."""
    parts = path.split("/")
    name = parts[-1].rsplit(".", 1)[0]
    return parts[-2] if name == "kit" and len(parts) > 1 else name


def _frame_mm(data: dict) -> tuple[float, float | None]:
    """A YAML type's face frame (mm), as Danbyte computes it for a type
    imported from it (api.model_studio.frame_mm)."""
    try:
        w = float(data.get("width_mm") or 0) or None
    except (TypeError, ValueError):
        w = None
    if w is None:
        w = RACK_FACE_MM / 2 if str(data.get("rack_width") or "") == "half" else RACK_FACE_MM
    try:
        raw_u = float(data.get("u_height", 1) or 0)
    except (TypeError, ValueError):
        raw_u = 0
    u = max(0, math.ceil(raw_u))
    h = u * RACK_UNIT_MM if u else None
    if h is None:
        try:
            h = float(data.get("height_mm") or 0) or None
        except (TypeError, ValueError):
            h = None
    return round(w, 2), (round(h, 2) if h is not None else None)


#: The YAML lists besides ``interfaces`` whose names a ``port:`` may use.
PORT_KEYS = ("power-ports", "console-ports", "console-server-ports", "aux-ports",
             "power-outlets", "front-ports", "rear-ports")


def _names(data: dict, key: str) -> list[str]:
    rows = data.get(key)
    if not isinstance(rows, list):
        return []
    return [str(r["name"]) for r in rows if isinstance(r, dict) and r.get("name") not in (None, "")]


#: The openings a port's size can be told apart by: (long side, short side)
#: ranges in mm, wide around the real mouths and the standard boxes
#: (PORT_BOX_MM, frontend/src/lib/studio-projection.json) and with gaps
#: between them, so a size in a gap is never called either.
#:
#: * RJ45: the jack mouth is 11.7 x 8.1 (IEC 60603-7 plug, 11.68 wide);
#:   measured round the housing it comes to the standard box, 14 x 12.
#: * SFP / SFP+ / SFP28: the cage mouth is 13.7 x 8.6 (SFF-8432); box 14 x 9.5.
#: * QSFP+ / QSFP28 / QSFP-DD: 18.75 x 8.6 (SFF-8661 / SFF-8663); box 19 x 9.5.
#: * OSFP: 22.6 x 13 (OSFP MSA); box 23 x 13.
OPENING_RANGES_MM = {
    "rj45": (((10.5, 12.8), (7.0, 11.0)), ((13.0, 15.5), (11.0, 14.0))),
    "sfp": (((13.2, 15.0), (7.8, 10.2)),),
    "qsfp": (((17.5, 22.0), (7.8, 10.5)),),
    "osfp": (((22.0, 25.0), (11.5, 14.5)),),
}
OPENING_LABELS = {"rj45": "RJ45", "sfp": "SFP", "qsfp": "QSFP", "osfp": "OSFP"}
#: Cages in port_box_kind's sfp family that are no SFP: XFP is QSFP-wide,
#: X2, XENPAK and GBIC far larger.
_ODD_CAGES = re.compile(r"xfp|x2|xenpak|gbic")


def opening_kind(w_mm: float, h_mm: float) -> str | None:
    """The connector an opening's size clearly is, or None."""
    long_, short = max(w_mm, h_mm), min(w_mm, h_mm)
    for kind, boxes in OPENING_RANGES_MM.items():
        for (l0, l1), (s0, s1) in boxes:
            if l0 <= long_ <= l1 and s0 <= short <= s1:
                return kind
    return None


def port_type_kind(type_: str | None) -> str | None:
    """The connector an interface type has, as port markers draw it
    (api.model_projection.port_box_kind), where an opening tells it."""
    from .model_projection import ProjectionUnavailable, port_box_kind

    t = (type_ or "").lower()
    if not t or _ODD_CAGES.search(t):
        return None
    try:
        kind = port_box_kind("interface", t)
    except ProjectionUnavailable:
        return None
    return kind if kind in OPENING_RANGES_MM else None


def port_type_mismatches(data: dict, ports: dict) -> list[str]:
    """One line per interface type whose sized ``port:`` openings are
    clearly another connector's - an RJ45 type on SFP cages and the like."""
    types = {
        str(r["name"]): r.get("type") for r in data.get("interfaces") or []
        if isinstance(r, dict) and r.get("name") not in (None, "")
    }
    hits: dict[tuple, list] = {}
    for name, a in ports.items():
        s = a.get("s") if isinstance(a, dict) else None
        if name not in types or not (isinstance(s, list) and len(s) == 2):
            continue
        want = port_type_kind(types[name])
        if want is None:
            continue
        try:
            w, h = float(s[0]) * 1000, float(s[1]) * 1000
        except (TypeError, ValueError):
            continue
        got = opening_kind(w, h)
        if got is not None and got != want:
            hits.setdefault((str(types[name]), want, got), []).append((name, w, h))
    out = []
    for (type_, want, got), rows in sorted(hits.items()):
        name, w, h = rows[0]
        n = len(rows)
        label = OPENING_LABELS[got]
        sized = (f"have {label}-sized openings" if n != 1 else
                 f"has {'a' if label == 'QSFP' else 'an'} {label}-sized opening")
        out.append(
            f"{n} port{'s' if n != 1 else ''} typed {type_} ({OPENING_LABELS[want]}) "
            f"{sized} (first: {name}, {max(w, h):.1f} x {min(w, h):.1f} mm)."
        )
    return out


def field_findings(kind: str, data: dict) -> list[tuple[str, str]]:
    """``(level, message)`` for the YAML fields the import reads besides the
    templates and the model: a device type's DIN rail (``din_profiles``,
    ``din_rail_mm``) and its ``aux-ports``, as api.model_pack.apply_din and
    the importers take them."""
    from .devicetype_import import AUX_PORT_TYPES
    from .model_pack import DIN_PROFILES, read_mm

    out: list[tuple[str, str]] = []
    aux = data.get("aux-ports")
    if data.get("camera") is not None:
        from .cameras import normalise

        if kind == "module-type":
            out.append(("warning", "camera: only a device type has lenses - the import "
                                   "skips them."))
        else:
            try:
                normalise(data["camera"])
            except ValidationError as exc:
                out += [("error", f"camera: {m}") for m in exc.messages]
    if data.get("ups") is not None:
        from .ups import normalise as read_ups

        try:
            read_ups(data["ups"], "module" if kind == "module-type" else "device")
        except ValidationError as exc:
            out += [("error", f"ups: {m}") for m in exc.messages]
    if kind == "module-type":
        if aux:
            out.append(("warning", "aux-ports: module types have no aux ports - "
                                   "the import skips them."))
        if data.get("din_profiles") or data.get("din_rail_mm") not in (None, ""):
            out.append(("warning", "din_profiles / din_rail_mm: a module type is not "
                                   "DIN-rail mounted - the import skips them."))
        return out
    if aux is not None:
        if not isinstance(aux, list):
            out.append(("error", "aux-ports is not a list."))
        else:
            seen: set[str] = set()
            for r in aux:
                if not isinstance(r, dict) or r.get("name") in (None, ""):
                    out.append(("error", "aux-ports: an entry without a name."))
                    continue
                name = str(r["name"])
                if name in seen:
                    out.append(("error", f"aux-ports: {name} is listed twice."))
                seen.add(name)
                t = str(r.get("type") or "")
                if t and t not in AUX_PORT_TYPES:
                    out.append(("error", f"aux-ports: {name} has type {t!r}, which is no "
                                         "aux port type (other fits any)."))
    profiles = data.get("din_profiles")
    rail = data.get("din_rail_mm")
    if profiles is not None:
        if not isinstance(profiles, list):
            out.append(("error", "din_profiles is not a list."))
            profiles = []
        for p in profiles:
            if p not in DIN_PROFILES:
                out.append(("error", f"din_profiles: {p!r} is no DIN rail profile "
                                     f"({', '.join(DIN_PROFILES)})."))
        if any(p in DIN_PROFILES for p in profiles):
            for key in ("width_mm", "height_mm"):
                if read_mm(data, key) is None:
                    out.append(("error", f"din_profiles: a DIN-rail type needs {key}."))
    if rail not in (None, ""):
        at = read_mm(data, "din_rail_mm", low=0)
        height = read_mm(data, "height_mm")
        if at is None:
            out.append(("error", f"din_rail_mm: {rail!r} is not a length in mm (0-5000)."))
        elif height is not None and at > height:
            out.append(("error", f"din_rail_mm: {at} mm is below the body "
                                 f"({height} mm tall)."))
        if not profiles:
            out.append(("warning", "din_rail_mm without din_profiles does nothing."))
    return out


# ── the checker ─────────────────────────────────────────────────────────────

class _Checker:
    def __init__(self, files: PackFiles, tenant=None, known_parts=()):
        self.files = files
        self.tenant = tenant
        self.known_parts = set(known_parts)
        #: The pack's module types named by their model → their makers.
        self.module_names: dict[str, set[str]] = {}
        self.report = CheckReport()
        self.names = files.names()
        self.sizes = files.sizes()
        self.glbs: dict[str, tuple[bytes, dict] | None] = {}
        self.referenced: set[str] = set()
        self.accessories: dict[str, dict] = {}
        self.kits: dict[str, dict] = {}
        self.rack_types: dict[str, dict] = {}

    def add(self, level, path, message, part: Part | None = None):
        self.report.findings.append(Finding(level, path, message))
        if part is not None:
            if level == "error":
                part.errors += 1
            else:
                part.warnings += 1

    # files ------------------------------------------------------------

    def glb(self, rel: str):
        """``(bytes, doc)`` of a pack glb that validates, else None (with
        the error added once)."""
        from . import model_3d

        if rel in self.glbs:
            return self.glbs[rel]
        got = None
        try:
            data = self.files.read(rel, model_3d.max_bytes())
        except ValidationError as exc:
            self.add("error", rel, " ".join(exc.messages))
            data = None
        if data is not None:
            try:
                got = (data, model_3d.validate_glb(data))
            except ValidationError as exc:
                self.add("error", rel, " ".join(exc.messages))
        self.glbs[rel] = got
        return got

    def image(self, rel: str):
        """``(format, (w, h), image bytes)`` of a pack image that verifies,
        else None (with the error added)."""
        from PIL import Image

        from .model_studio import IMAGE_FORMATS, MAX_IMAGE_BYTES

        try:
            data = self.files.read(rel, MAX_IMAGE_BYTES)
        except ValidationError as exc:
            self.add("error", rel, " ".join(exc.messages))
            return None
        if data is None:
            return None
        try:
            img = Image.open(io.BytesIO(data))
            fmt, size = (img.format or "").upper(), tuple(img.size)
            if max(size) > MAX_IMAGE_SIDE:
                self.add("error", rel, f"{size[0]} × {size[1]} px; an image may be "
                                       f"{MAX_IMAGE_SIDE} px a side.")
                return None
            img.verify()
        except Exception:  # noqa: BLE001 - Pillow raises many kinds
            self.add("error", rel, "Not an image Pillow can read.")
            return None
        if fmt not in IMAGE_FORMATS:
            self.add("error", rel, "Not a WebP or PNG.")
            return None
        return fmt, size, data

    # pack.yaml --------------------------------------------------------

    def manifest(self, yamls: dict[str, dict]):
        if "pack.yaml" not in self.names:
            self.add("error", "pack.yaml", "The pack has no pack.yaml.")
            return
        try:
            meta = safe_yaml.load(self.files.read("pack.yaml", MAX_YAML_BYTES) or b"")
        except (ValidationError, yaml.YAMLError) as exc:
            self.add("error", "pack.yaml", f"Not readable: {exc}")
            return
        if not isinstance(meta, dict):
            self.add("error", "pack.yaml", "Not a mapping.")
            return
        self.report.pack = {k: str(meta[k]) for k in (*PACK_KEYS, "author", "spec")
                            if meta.get(k) not in (None, "")}
        for k in PACK_KEYS:
            if meta.get(k) in (None, ""):
                self.add("error", "pack.yaml", f"No {k}.")
        requires, bad = read_requires(meta)
        if requires:
            self.report.pack["requires"] = requires
        if bad:
            self.add("warning", "pack.yaml", bad)
        least, bad = read_min_danbyte(meta)
        if least:
            self.report.pack["min_danbyte"] = least
        if bad:
            self.add("error", "pack.yaml", bad)
        types = meta.get("types")
        if not isinstance(types, dict):
            self.add("warning", "pack.yaml", "No types: list.")
            return
        for kind, key in (("device-type", "device"), ("module-type", "module")):
            listed = types.get(key) or []
            listed = {str(x) for x in listed} if isinstance(listed, list) else set()
            # A type is listed by its part number, its model or its file's
            # name (GS728TPv2 has the part number GS728TP-200).
            names = {p: {str(d.get("part_number") or ""), str(d.get("model") or ""),
                         _stem(p)} - {""}
                     for p, d in yamls.items() if p.startswith(kind + "s/")}
            known = set().union(*names.values()) if names else set()
            for pn in sorted(listed - known):
                self.add("error", "pack.yaml", f"types.{key} lists {pn}, which has no YAML.")
            for p, own in sorted(names.items()):
                if not own & listed:
                    d = yamls[p]
                    self.add("warning", "pack.yaml", f"types.{key} doesn't list "
                             f"{d.get('part_number') or d.get('model') or _stem(p)}.")
        listed = types.get("accessory") or []
        listed = {str(x) for x in listed} if isinstance(listed, list) else set()
        # Listed by its name, its file's name or one of its part numbers, as a
        # type is: a vendor's plug is filed under its part number.
        own = {}
        for p, d in self.accessories.items():
            parts = d.get("parts")
            own[p] = ({str(d.get("name") or ""), _stem(p)}
                      | {str(x) for x in (parts if isinstance(parts, list) else [])}) - {""}
        known = set().union(*own.values()) if own else set()
        for name in sorted(listed - known):
            self.add("error", "pack.yaml", f"types.accessory lists {name}, which has no YAML.")
        for p, names in sorted(own.items()):
            if not names & listed:
                name = str(self.accessories[p].get("name") or "") or _stem(p)
                self.add("warning", "pack.yaml", f"types.accessory doesn't list {name}.")
        for key, docs, attr in (("rack-kit", self.kits, "name"),
                                ("rack-type", self.rack_types, "model")):
            listed = types.get(key) or []
            listed = {str(x) for x in listed} if isinstance(listed, list) else set()
            # Listed by its name, or by its file's (a rack type's model is a
            # sentence: "Generic 42U 600x1000 cabinet").
            names = {path: {str(d.get(attr) or ""), _stem(path)} - {""} for path, d in docs.items()}
            known = set().union(*names.values()) if names else set()
            for name in sorted(listed - known):
                self.add("error", "pack.yaml", f"types.{key} lists {name}, which has no YAML.")
            for path, own in sorted(names.items()):
                if not own & listed:
                    self.add("warning", "pack.yaml",
                             f"types.{key} doesn't list {str(docs[path].get(attr) or _stem(path))}.")

    # an accessory -----------------------------------------------------

    def accessory_parts(self):
        """A part number two accessories claim draws whichever sorts first."""
        from .port_plugs import part_key

        claimed: dict[str, str] = {}
        for path, doc in sorted(self.accessories.items()):
            raw = doc.get("parts")
            for p in raw if isinstance(raw, list) else []:
                key = part_key(str(p))
                if key in claimed and claimed[key] != path:
                    self.add("warning", path, f"parts: {p} is also listed by {claimed[key]}.")
                claimed.setdefault(key, path)

    def accessory(self, path: str, data):
        from .port_plugs import empty_warnings, read_accessory, triangle_budget

        row = Part(kind="accessory-type", path=path,
                   part=str(data.get("name") or "") if isinstance(data, dict) else "")
        self.report.parts.append(row)
        fields, notes = read_accessory(path, data)
        for n in notes:
            self.add("warning" if fields is not None else "error", path, n, row)
        if fields is None:
            return
        self.catalog_photos(data.get("model3d") if isinstance(data, dict) else None)
        rel = fields["file"]
        self.referenced.add(rel)
        if rel not in self.names:
            self.add("error", path, f"model3d.file {rel} is not in the pack.", row)
            return
        got = self.glb(rel)
        if got is None:
            row.errors += 1
            return
        data_bytes, doc = got
        row.triangles, row.bytes = triangles(doc), len(data_bytes)
        budget = triangle_budget(fields["kind"])
        if row.triangles > budget:
            self.add("warning", rel, f"{row.triangles} triangles; a {fields['kind']}'s "
                                     f"budget is {budget}.", row)
        for w in empty_warnings(doc, fields):
            self.add("warning", rel, w, row)

    # port parts -------------------------------------------------------

    def port_parts(self):
        """``port-parts/index.yaml`` and the parts it names
        (api.port_parts): the index's entries, each model through the
        pack-model checks, its SHA-256 and triangle budget."""
        from .port_parts import INDEX, PART_DIR, check_glb, read_index

        in_dir = [n for n in self.names if n.startswith(PART_DIR)]
        if not in_dir:
            return
        if INDEX not in self.names:
            self.add("error", INDEX, "port-parts/ has no index.yaml.")
            return
        try:
            text = self.files.read(INDEX, MAX_YAML_BYTES)
        except ValidationError as exc:
            self.add("error", INDEX, " ".join(exc.messages))
            return
        entries, findings = read_index(text, set(self.names))
        for level, message in findings:
            self.add(level, INDEX, message)
        for fields in entries:
            rel = fields["file"]
            self.referenced.add(rel)
            row = Part(kind="port-part", path=rel, part=fields["name"])
            self.report.parts.append(row)
            got = self.glb(rel)
            if got is None:
                row.errors += 1
                continue
            data_bytes, _doc = got
            row.bytes = len(data_bytes)
            _d, notes, tri = check_glb(fields, data_bytes)
            row.triangles = tri or None
            for level, message in notes:
                self.add(level, rel, message, row)
        for n in in_dir:
            if n.lower().endswith(".glb") and n not in self.referenced:
                self.add("warning", n, "No port-parts/index.yaml entry names this part.")
                self.referenced.add(n)

    # a rack kit and a rack type -------------------------------------

    def kit(self, path: str, data):
        from .rack_kits import FAR_TRIANGLES, KIT_TRIANGLES, kit_errors, read_kit, scan_parts

        row = Part(kind="rack-kit", path=path,
                   part=str(data.get("name") or "") if isinstance(data, dict) else "")
        self.report.parts.append(row)
        fields, notes = read_kit(path, data)
        for n in notes:
            self.add("warning" if fields is not None else "error", path, n, row)
        if fields is None:
            return
        row.part = fields["name"]
        for key in ("file", "far"):
            rel = fields[key]
            if rel is None:
                if key == "far":
                    self.add("warning", path, "No model3d.far; far off the room draws "
                                              "the plain box.", row)
                continue
            self.referenced.add(rel)
            if rel not in self.names:
                self.add("error", path, f"model3d.{key} {rel} is not in the pack.", row)
                continue
            got = self.glb(rel)
            if got is None:
                row.errors += 1
                continue
            data_bytes, doc = got
            tri = triangles(doc)
            if key == "far":
                row.far_triangles, row.far_bytes = tri, len(data_bytes)
                if tri > FAR_TRIANGLES:
                    self.add("warning", rel, f"{tri} triangles; a kit's far box's budget "
                                             f"is {FAR_TRIANGLES}.", row)
                continue
            row.triangles, row.bytes = tri, len(data_bytes)
            if tri > KIT_TRIANGLES:
                self.add("warning", rel, f"{tri} triangles; a kit's budget is "
                                         f"{KIT_TRIANGLES}.", row)
            parts, scan_notes = scan_parts(doc)
            row.ports = len(parts)
            errs = set(kit_errors(scan_notes))
            for n in scan_notes:
                self.add("error" if n in errs else "warning", rel, n, row)
            from .rack_pathways import mark_installed, scan_pathways

            seg = parts.get("post:segment") or {}
            got, path_notes = scan_pathways(doc, seg.get("fit"), *_ref_size(fields))
            mark_installed(got, fields.get("installed"), path_notes)
            for n in path_notes:
                self.add("warning", rel, n, row)

    def rack_type(self, path: str, data):
        from .rack_kits import find_kit, read_look

        row = Part(kind="rack-type", path=path,
                   part=str(data.get("model") or "") if isinstance(data, dict) else "")
        self.report.parts.append(row)
        if not isinstance(data, dict) or not data.get("manufacturer") or not data.get("model"):
            self.add("error", path, "Needs manufacturer and model.", row)
            return
        notes: list[str] = []
        look = read_look(data, notes)
        for n in notes:
            self.add("warning", path, n, row)
        name = look.get("kit_name")
        if name:
            in_pack = {str(d.get("name") or "").lower() for d in self.kits.values()}
            if name.lower() not in in_pack and not (
                    self.tenant is not None and find_kit(self.tenant, name) is not None):
                self.add("error", path, f"look.kit {name} is not a kit in the pack.", row)

    # a type -----------------------------------------------------------

    def part(self, kind: str, path: str, data: dict, module_parts: set[str]):
        from .cameras import lens_findings
        from .led_state import validate_bindings
        from .model_anchors import far_mismatches, label_findings, scan

        row = Part(kind=kind, path=path,
                   part=str(data.get("part_number") or data.get("model") or ""))
        self.report.parts.append(row)
        if kind == "device-type":
            self.bay_modules(path, data, module_parts, row)
        for level, message in field_findings(kind, data):
            self.add(level, path, message, row)
        block = data.get("model3d")
        if block in (None, "", {}):
            self.add("warning", path, "No model3d block.", row)
            return
        if not isinstance(block, dict):
            self.add("error", path, "model3d is not a mapping.", row)
            return
        rel = _clean_path(block.get("file"))
        if rel is None:
            self.add("error", path, "model3d.file is missing or leaves the pack.", row)
            return
        self.referenced.add(rel)
        if rel not in self.names:
            self.add("error", path, f"model3d.file {rel} is not in the pack.", row)
            return
        got = self.glb(rel)
        if got is None:
            row.errors += 1
            return
        data_bytes, doc = got
        tri_full, tri_far = BUDGETS[kind]["triangles"]
        row.triangles, row.bytes = triangles(doc), len(data_bytes)
        if row.triangles > tri_full:
            self.add("error", rel, f"{row.triangles} triangles; the budget is {tri_full}.", row)
        if row.bytes > FILE_BUDGET[0]:
            self.add("error", rel, f"{row.bytes} bytes; the budget is {FILE_BUDGET[0]}.", row)

        anchors, scan_warnings = scan(doc)
        for w in scan_warnings:
            self.add("error", rel, w, row)
        for level, message in label_findings(doc, kind):
            self.add(level, rel, message, row)
        if kind == "device-type":
            for message in lens_findings(data, anchors):
                self.add("warning", rel, message, row)
            self.loose_ears(rel, data, doc, row)
        bays, ports, leds = anchors["bays"], anchors["ports"], anchors["leds"]
        row.bays, row.ports, row.leds = len(bays), len(ports), len(leds)
        bay_names = set(_names(data, "module-bays"))
        ifaces = _names(data, "interfaces")
        # A port: anchor names an interface or another port-like component:
        # a console port, a power inlet (spec 1.6), an aux port, …
        iface_set = set(ifaces)
        for key in PORT_KEYS:
            iface_set.update(_names(data, key))
        if kind == "module-type":
            for b in bays:
                self.add("error", rel, f"bay:{b} - a module's model holds no bays.", row)
        else:
            for b in bays:
                if b not in bay_names:
                    self.add("error", rel, f"bay:{b} matches no module bay in the YAML.", row)
            for b in sorted(bay_names - set(bays)):
                self.add("warning", rel, f"Module bay “{b}” has no bay:{b} anchor.", row)
        for e in anchors["empties"]:
            if e not in bays:
                self.add("error", rel, f"empty:{e} has no bay:{e} beside it.", row)
        for p in ports:
            if p not in iface_set:
                self.add("error", rel,
                         f"port:{p} matches no interface or other port in the YAML.", row)
        missing = [i for i in ifaces if i not in ports]
        if missing and (ports or kind == "device-type"):
            self.add("warning", rel, f"{len(missing)} interface{'s' if len(missing) != 1 else ''}"
                                     f" without a port: anchor (first: {missing[0]}).", row)
        unsized = [p for p, a in ports.items() if "s" not in a]
        if unsized:
            self.add("warning", rel, f"{len(unsized)} port{'s' if len(unsized) != 1 else ''} "
                                     "without danbyte_w / danbyte_h opening sizes "
                                     f"(first: {unsized[0]}).", row)
        for m in port_type_mismatches(data, ports):
            self.add("warning", path, m, row)
        for led in leds:
            # A breakout lane's light, port:<name>:<n> (n 1-8), is its port's.
            base = lane_base(led[5:], iface_set.__contains__)
            if led.startswith("port:") and base not in iface_set:
                self.add("error", rel, f"led:{led} matches no interface in the YAML.", row)

        # leds: bindings against the model's lights.
        bindings, notes = validate_bindings(block.get("leds"))
        for n in notes:
            self.add("error", path, f"model3d.{n}", row)
        for key in bindings:
            exact = not any(c in key for c in "*?[")
            if exact and key not in leds:
                self.add("error", path, f"model3d.leds.{key}: the model has no led:{key}.", row)
            elif not exact and not any(fnmatch.fnmatchcase(led, key) for led in leds):
                self.add("warning", path, f"model3d.leds.{key}: matches no led: in the model.",
                         row)
        for led in leds:
            if not any(led == k or fnmatch.fnmatchcase(led, k) for k in bindings):
                level = "error" if kind == "module-type" else "warning"
                self.add(level, path, f"led:{led} has no model3d.leds entry, so it stays off.",
                         row)

        self.views(kind, path, rel, block, anchors, doc, data_bytes, row)

        # The far LOD.
        far = block.get("far")
        if far not in (None, ""):
            frel = _clean_path(far)
            if frel is None or frel not in self.names:
                self.add("error", path, f"model3d.far {far} is not in the pack.", row)
            else:
                self.referenced.add(frel)
                fgot = self.glb(frel)
                if fgot is None:
                    row.errors += 1
                else:
                    fdata, fdoc = fgot
                    row.far_triangles, row.far_bytes = triangles(fdoc), len(fdata)
                    if row.far_triangles > tri_far:
                        self.add("error", frel, f"{row.far_triangles} triangles; the far "
                                                f"budget is {tri_far}.", row)
                    if row.far_bytes > FILE_BUDGET[1]:
                        self.add("error", frel, f"{row.far_bytes} bytes; the far budget is "
                                                f"{FILE_BUDGET[1]}.", row)
                    fanchors, fwarn = scan(fdoc)
                    for w in fwarn:
                        self.add("error", frel, w, row)
                    if fanchors.get("parts"):
                        self.add("warning", frel, f"{len(fanchors['parts'])} part: nodes in the "
                                                  "far model; it is only drawn closed.", row)
                    for m in far_mismatches(anchors, fanchors):
                        self.add("error", frel, m, row)
        elif kind == "device-type" or row.triangles >= FAR_OPTIONAL_BELOW:
            self.add("warning", path, "No far LOD (model3d.far).", row)

        if kind == "device-type":
            self.renders(path, data, block, data_bytes, bays, bay_names, module_parts, row)
        else:
            # A module type's photos are the library's (its website shows
            # them); Danbyte doesn't import them and they aren't strays.
            self.catalog_photos(block)

    def loose_ears(self, rel: str, data: dict, doc: dict, row: Part) -> None:
        """Loose rack brackets are one node of their own, in a type that
        says so, with nothing else in it."""
        from .model_anchors import LOOSE_EARS, PREFIXES, _subtree

        nodes = [n if isinstance(n, dict) else {} for n in doc.get("nodes") or []]
        found = [i for i, n in enumerate(nodes) if n.get("name") == LOOSE_EARS]
        mount = data.get("rack_mount")
        said = isinstance(mount, dict) and mount.get("ears_loose") is True
        if said and not found:
            self.add("error", rel, f"rack_mount.ears_loose needs a {LOOSE_EARS} node.", row)
        elif found and not said:
            self.add("error", rel, f"{LOOSE_EARS} needs ears_loose: true in rack_mount.", row)
        if len(found) > 1:
            self.add("error", rel, f"{LOOSE_EARS} is there {len(found)} times.", row)
        for i in found:
            for n in _subtree(doc, i):
                name = str(nodes[n].get("name") or "")
                if name.startswith(PREFIXES):
                    self.add("error", rel, f"{name} is inside {LOOSE_EARS}.", row)

    def views(self, kind, path, rel, block, anchors, doc, data, row) -> None:
        """``model3d.views`` and ``model3d.inside`` (api.model_views)."""
        from .model_anchors import scan
        from .model_clips import clip_problems
        from .model_views import INSIDE_BUDGET, far_out, read_views, view_problems

        parts = anchors.get("parts") or {}
        inside_parts: dict | None = None
        if block.get("inside") not in (None, ""):
            irel = _clean_path(block["inside"])
            if irel is None or irel not in self.names:
                self.add("error", path, f"model3d.inside {block['inside']} is not in the pack.",
                         row)
            else:
                self.referenced.add(irel)
                got = self.glb(irel)
                if got is None:
                    row.errors += 1
                else:
                    idata, idoc = got
                    tri = triangles(idoc)
                    if tri > INSIDE_BUDGET[0]:
                        self.add("error", irel, f"{tri} triangles; the inside budget is "
                                                f"{INSIDE_BUDGET[0]}.", row)
                    if len(idata) > INSIDE_BUDGET[1]:
                        self.add("error", irel, f"{len(idata)} bytes; the inside budget is "
                                                f"{INSIDE_BUDGET[1]}.", row)
                    inside_parts = scan(idoc)[0].get("parts") or {}
        views, bad = read_views(block.get("views"))
        if block.get("views") and kind == "module-type":
            self.add("error", path, "model3d.views: only a device type has views.", row)
            return
        for b in bad:
            self.add("error", path, f"model3d.views: {b}", row)
        clips = clip_problems(doc, data) if anchors.get("clips") else {}
        used: set[str] = set()
        for view in views:
            for why in view_problems(view, anchors, clips=clips, inside_parts=inside_parts,
                                     has_inside=block.get("inside") not in (None, "")):
                self.add("error", path, f"model3d.views: view {view['id']}: {why}", row)
            clip = (anchors.get("clips") or {}).get(view.get("play")) or {}
            used |= {m["part"] for m in view.get("move") or []} | set(clip.get("parts") or ())
            for p in far_out(view, anchors, doc):
                self.add("warning", path, f"model3d.views: view {view['id']}: part:{p} ends more "
                                          "than 1 m outside the model.", row)
        if kind == "module-type":
            return
        # A view that was left out for its form still uses its parts.
        if bad:
            return
        for p in sorted(set(parts) - used):
            self.add("warning", rel, f"part:{p}: no view moves it.", row)
        played = {v.get("play") for v in views}
        for name in sorted(set(clips) - played):
            self.add("warning", rel, f"animation “{name}”: no view plays it.", row)

    def catalog_photos(self, block) -> None:
        """Photos a module or accessory type names: for the library only."""
        renders = block.get("renders") if isinstance(block, dict) else None
        if not isinstance(renders, dict):
            return
        for face in RENDER_FACES:
            rel = _clean_path(renders.get(face)) if renders.get(face) else None
            if rel:
                self.referenced.add(rel)

    def renders(self, path, data, block, glb_bytes, bays, bay_names, module_parts, row):
        renders = block.get("renders")
        if renders in (None, "", {}):
            return
        if not isinstance(renders, dict):
            self.add("error", path, "model3d.renders is not a mapping.", row)
            return
        frame = _frame_mm(data)
        expect = face_px(frame)
        for face in RENDER_FACES:
            p = renders.get(face)
            if p in (None, ""):
                if face != "iso":
                    self.add("warning", path, f"renders.{face}: none.", row)
                continue
            rel = _clean_path(p)
            if rel is None or rel not in self.names:
                self.add("error", path, f"renders.{face}: {p} is not in the pack.", row)
                continue
            self.referenced.add(rel)
            got = self.image(rel)
            if got is None:
                row.errors += 1
                continue
            _fmt, size, img_bytes = got
            if face != "iso":
                if expect is None:
                    # The import skips such a face with a note; it is no
                    # reason to refuse the pack.
                    self.add("warning", rel, "The type has no rack units or height to frame "
                                             "the face against: not imported.", row)
                elif size != tuple(expect):
                    self.add("error", rel, f"{size[0]} × {size[1]} px; the type's face frame "
                                           f"({frame[0]} × {frame[1]} mm) needs "
                                           f"{expect[0]} × {expect[1]}.", row)
            if not _transparent(img_bytes):
                self.add("error", rel, "No transparent background.", row)
        raw = renders.get("model_sha256")
        claimed = (raw.strip().lower() if isinstance(raw, str) else
                   ("" if raw is None else str(raw)))
        actual = hashlib.sha256(glb_bytes).hexdigest()
        if not claimed:
            self.add("error", path, "renders.model_sha256: none.", row)
        elif claimed != actual:
            self.add("error", path, f"renders.model_sha256 is {claimed[:12]}…; the .glb is "
                                    f"{actual[:12]}…. Re-render from the shipped model.", row)
        modules = renders.get("modules")
        if modules in (None, "", {}):
            return
        if not isinstance(modules, dict):
            self.add("error", path, "renders.modules is not a mapping.", row)
            return
        for bay, pn in modules.items():
            bay, pn = str(bay), str(pn or "").strip()
            if bay not in bay_names:
                self.add("error", path, f"renders.modules.{bay}: no module bay of this name.",
                         row)
            elif bay not in bays:
                self.add("error", path, f"renders.modules.{bay}: the model has no bay:{bay}.",
                         row)
            if not pn:
                continue
            maker = str(data.get("manufacturer") or "").strip()
            if pn in module_parts:
                by = self.module_names.get(pn)
                if by and maker.casefold() not in by:
                    self.add("warning", path, f"renders.modules.{bay}: {pn} is not by {maker}: "
                                              "name it by a part number, or the bay is left "
                                              "empty.", row)
                continue
            hits = self._in_tenant(pn, maker)
            if hits > 1:
                # The import leaves such a bay empty with a note.
                self.add("warning", path, f"renders.modules.{bay}: the tenant has {hits} module "
                                          f"types {pn}, none by {maker or 'this maker'}: the bay "
                                          "is left empty.", row)
            elif not hits and (other := self._other_maker(pn)):
                # Names are unique in a tenant, so it can't be added either.
                self.add("warning", path, f"renders.modules.{bay}: the tenant's {pn} is by "
                                          f"{other}, not {maker or 'this maker'}: the bay is "
                                          "left empty.", row)
            elif not hits:
                where = "the pack or the tenant" if self.tenant is not None else "the pack"
                self.add("error", path, f"renders.modules.{bay}: module type {pn} is not in "
                                        f"{where}.", row)

    def bay_modules(self, path, data, module_parts, row):
        """``module-bays: - modules: [...]``: a list of part numbers; one
        the pack doesn't ship (nor the tenant hold) only warns - another
        pack, or the library, may bring it."""
        from .module_suggestions import clean

        bays = data.get("module-bays")
        for r in bays if isinstance(bays, list) else ():
            if not isinstance(r, dict) or "modules" not in r:
                continue
            try:
                parts = clean(r.get("modules"))
            except ValueError as exc:
                self.add("error", path, f"module-bays.{r.get('name')}.modules: {exc}", row)
                continue
            missing = [p for p in parts if p not in module_parts and not self._in_tenant(p)]
            if missing:
                where = "the pack or the tenant" if self.tenant is not None else "the pack"
                self.add("warning", path, f"module-bays.{r.get('name')}.modules: "
                                          f"{', '.join(missing[:3])}"
                                          f"{', …' if len(missing) > 3 else ''} not in {where}.",
                         row)

    def _in_tenant(self, named: str, maker: str = "") -> int:
        """How many of the tenant's module types ``named`` can mean (a part
        number, or the name of one by ``maker``), as the import looks them
        up."""
        if named in self.known_parts:
            return 1
        if self.tenant is None:
            return 0
        from .model_pack import modules_named

        return len(modules_named(self.tenant.pk, named, maker=maker))

    def _other_maker(self, named: str) -> str:
        if self.tenant is None:
            return ""
        from .model_pack import other_makers_name

        return other_makers_name(self.tenant.pk, named)

    # run --------------------------------------------------------------

    def run(self) -> CheckReport:
        from .devicetype_import import with_member_tokens
        from .port_plugs import ACCESSORY_DIR
        from .rack_kits import RACK_TYPE_DIR, is_kit_yaml

        for r in self.files.refusals():
            self.add("error", r.split(":", 1)[0], r)
        yamls: dict[str, dict] = {}
        for p in self.names:
            if p.startswith(ACCESSORY_DIR) and p.endswith((".yaml", ".yml")):
                try:
                    doc = safe_yaml.load(
                        (self.files.read(p, MAX_YAML_BYTES) or b"").decode("utf-8"))
                except (ValidationError, UnicodeDecodeError, yaml.YAMLError) as exc:
                    self.add("error", p, f"Not readable: {exc}")
                    continue
                self.accessories[p] = doc if isinstance(doc, dict) else {}
                self.accessory(p, doc)
                continue
            if (is_kit_yaml(p) or p.startswith(RACK_TYPE_DIR)) and p.endswith(
                    (".yaml", ".yml")):
                try:
                    doc = safe_yaml.load(
                        (self.files.read(p, MAX_YAML_BYTES) or b"").decode("utf-8"))
                except (ValidationError, UnicodeDecodeError, yaml.YAMLError) as exc:
                    self.add("error", p, f"Not readable: {exc}")
                    continue
                (self.kits if is_kit_yaml(p) else self.rack_types)[p] = (
                    doc if isinstance(doc, dict) else {})
                continue
            if not p.startswith(("device-types/", "module-types/")) or not p.endswith(
                    (".yaml", ".yml")):
                continue
            try:
                doc = safe_yaml.load((self.files.read(p, MAX_YAML_BYTES) or b"").decode("utf-8"))
            except (ValidationError, UnicodeDecodeError, yaml.YAMLError) as exc:
                self.add("error", p, f"Not readable: {exc}")
                continue
            if not isinstance(doc, dict) or not doc.get("manufacturer") or not doc.get("model"):
                self.add("error", p, "Needs manufacturer and model.")
                continue
            yamls[p] = with_member_tokens(doc)
        self.accessory_parts()
        self.port_parts()
        for p in sorted(self.kits):
            self.kit(p, self.kits[p])
        for p in sorted(self.rack_types):
            self.rack_type(p, self.rack_types[p])
        self.manifest(yamls)
        # A module is named by its part number, or by its model when it has none
        # (or a pack names it so): both are what the import looks it up by.
        module_parts = {str(v) for p, d in yamls.items() if p.startswith("module-types/")
                        for v in (d.get("part_number"), d.get("model")) if v}
        numbers = {str(d["part_number"]) for p, d in yamls.items()
                   if p.startswith("module-types/") and d.get("part_number")}
        for p, d in yamls.items():
            name = str(d.get("model") or "")
            if p.startswith("module-types/") and name and name not in numbers:
                self.module_names.setdefault(name, set()).add(
                    str(d.get("manufacturer") or "").strip().casefold())
        for p in sorted(yamls, key=lambda n: (not n.startswith("module-types/"), n)):
            kind = "module-type" if p.startswith("module-types/") else "device-type"
            self.part(kind, p, yamls[p], module_parts)
        for p in self.names:
            ext = p.lower().rsplit(".", 1)[-1]
            if ext == "glb" and p not in self.referenced:
                self.glb(p)
                self.add("warning", p, "No YAML names this model.")
            elif ext in ("webp", "png") and p not in self.referenced:
                self.image(p)
                self.add("warning", p, "No YAML names this image.")
        return self.report


def _transparent(data: bytes) -> bool:
    """Has the image an alpha channel with at least one see-through pixel."""
    from PIL import Image

    try:
        img = Image.open(io.BytesIO(data))
        if "A" not in img.getbands() and "transparency" not in img.info:
            return False
        alpha = img.convert("RGBA").getchannel("A")
        return alpha.getextrema()[0] < 255
    except Exception:  # noqa: BLE001
        return False


def check_pack(files: PackFiles, *, tenant=None, known_parts=()) -> CheckReport:
    """Check a whole pack. ``tenant`` lets a render's module part numbers be
    found among the tenant's module types too; ``known_parts``, among the
    module types of the other packs in its bundle."""
    return _Checker(files, tenant, known_parts).run()


#: A pack id (pack.yaml ``id``, a bundle's pack folder): lower case, digits,
#: ``.``, ``_`` and ``-``.
PACK_ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,99}$")


def read_requires(meta: dict) -> tuple[list[str], str]:
    """``requires:`` of a pack.yaml: the pack ids it needs, and what was
    wrong with the list (empty when nothing)."""
    raw = meta.get("requires")
    if raw in (None, "", []):
        return [], ""
    if not isinstance(raw, list):
        return [], "requires: not a list of pack ids - ignored."
    out, bad = [], []
    for x in raw:
        v = str(x).strip() if isinstance(x, str | int) else ""
        if PACK_ID_RE.match(v) and v != str(meta.get("id") or ""):
            if v not in out:
                out.append(v)
        else:
            bad.append(str(x)[:40])
    return out, (f"requires: {', '.join(bad[:3])} not a pack id - ignored." if bad else "")


#: ``min_danbyte:`` of a pack.yaml and of a library row: a final release.
MIN_DANBYTE_RE = re.compile(r"^\d{1,4}\.\d{1,4}\.\d{1,4}$")


def read_min_danbyte(meta: dict) -> tuple[str, str]:
    """``min_danbyte:`` of a pack.yaml or a library row: the oldest Danbyte
    that can use the pack ("" for any), and why this one can't (empty when it
    can). A value that isn't a version is refused: what it asks is unknown."""
    from core.version import meets_version

    raw = meta.get("min_danbyte")
    if raw in (None, ""):
        return "", ""
    least = str(raw).strip()
    if not MIN_DANBYTE_RE.match(least):
        return "", f"min_danbyte: {least[:40]} is not a version like 0.24.0."
    return least, "" if meets_version(least) else f"Needs Danbyte {least} or newer."


def check_source(source, *, tenant=None) -> CheckReport:
    """Check a pack folder or zip by path; a refused archive comes back as
    a report of its refusals."""
    import zipfile

    from .model_pack import PackRefused

    try:
        files = PackFiles(source)
    except PackRefused as exc:
        rep = CheckReport()
        rep.findings = [Finding("error", m.split(":", 1)[0], m) for m in exc.messages]
        return rep
    except zipfile.BadZipFile:
        return CheckReport(findings=[Finding("error", str(source), "Not a zip file.")])
    try:
        return check_pack(files, tenant=tenant)
    finally:
        files.close()


def _ref_size(fields: dict) -> tuple[int, int]:
    """A kit's reference width and depth (its first listed sizes, mm)."""
    return ((fields.get("widths_mm") or [600])[0], (fields.get("depths_mm") or [1000])[0])
