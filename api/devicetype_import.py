"""Import device types from NetBox's community devicetype-library.

https://github.com/netbox-community/devicetype-library - public-domain YAML
definitions (one file per hardware model) that NetBox and its ecosystem share.
Danbyte's component templates use the same taxonomy slugs, so the mapping is
nearly 1:1:

    manufacturer            → Manufacturer (get_or_create by name)
    model / part_number     → DeviceType.name / .model + .part_number
    u_height                → DeviceType.u_height (ceil - we don't do 0.5U)
    interfaces              → InterfaceTemplate (type, mgmt_only, enabled)
    console-ports           → ConsolePortTemplate
    console-server-ports    → ConsoleServerPortTemplate
    aux-ports               → AuxPortTemplate (Danbyte's key: USB, video,
                              alarm contacts - type ``other`` for the rest)
    power-ports             → PowerPortTemplate (maximum/allocated draw)
    power-outlets           → PowerOutletTemplate (feeds via power_port name)
    rear-ports              → RearPortTemplate (positions)
    front-ports             → FrontPortTemplate (rear_port name + position,
                              inline or from ``port-mappings``)

Module-type files (``module-types/<Manufacturer>/*.yaml`` - line cards whose
port names carry ``{module}``) are auto-detected (no ``u_height``/``slug``)
and import as :class:`ModuleType` + interface, power port, rear and front
port templates (a patch-panel insert's, both front port forms). Rack-type files
(``rack-types/<Manufacturer>/*.yaml``) carry ``form_factor``/``width``, which
no device type has, and import as :class:`RackType`. Everything Danbyte
doesn't model (device-bays, inventory-items) is *skipped and reported*, never
silently dropped.

Newer library files write the stack member as NetBox's ``{vc_position:1}``,
read as Danbyte's ``{position}`` (:func:`with_member_tokens`). Other names are
concrete (``GigabitEthernet1/0/1``): the optional ``stack_positions`` flag
rewrites their leading slot digit to Danbyte's ``{position}`` token (``1/…`` → ``{position}/…``,
Juniper-style ``0/…`` → ``{position:0}/…``) so one imported type serves every
member of a virtual chassis.
"""
from __future__ import annotations

import re

import yaml
from django.utils.text import slugify

from core import safe_yaml

from .bay_cover import apply_yaml as apply_bay_width
from .dcim_choices import (
    AIRFLOW_CHOICES,
    AUX_PORT_TYPE_CHOICES,
    COOLING_CAPABILITY_CHOICES,
    flatten_choices,
)
from .models import (
    AuxPortTemplate,
    ConsolePortTemplate,
    ConsoleServerPortTemplate,
    DeviceBayTemplate,
    DeviceType,
    FrontPortTemplate,
    InterfaceTemplate,
    InventoryItemTemplate,
    Manufacturer,
    ModuleBayTemplate,
    ModuleFrontPortTemplate,
    ModuleInterfaceTemplate,
    ModulePowerPortTemplate,
    ModuleRearPortTemplate,
    ModuleType,
    PowerOutletTemplate,
    PowerPortTemplate,
    RearPortTemplate,
)

# Fields in the YAML we deliberately don't map - reported per import.
# Device-type YAML keys we deliberately don't map - reported per import.
# ("modules" isn't part of the schema; kept defensively.)
UNSUPPORTED_KEYS = ["modules"]

VALID_AIRFLOW = {value for value, _label in AIRFLOW_CHOICES}
VALID_COOLING_CAPABILITY = {value for value, _label in COOLING_CAPABILITY_CHOICES}
VALID_WEIGHT_UNITS = {"kg", "g", "lb", "oz"}
#: Aux port types a YAML ``aux-ports`` row may name.
AUX_PORT_TYPES = {value for value, _label in flatten_choices(AUX_PORT_TYPE_CHOICES)}

# The library keeps elevation images beside the YAML:
#   elevation-images/<Manufacturer>/<slug>.front.png|jpg
_IMAGE_BASE = (
    "https://raw.githubusercontent.com/netbox-community/devicetype-library/"
    "master/elevation-images"
)

# Default repository for *re*-importing images (Danbyte's fork of the library -
# same layout, images under elevation-images/). The YAML importer above keeps
# pulling from netbox-community at the pinned ref, unchanged.
DEFAULT_REIMPORT_REPO = "https://github.com/danbyte-net/device-library"

# GitHub shorthand: a bare "owner/name".
_OWNER_NAME_RE = re.compile(r"^[\w.-]+/[\w.-]+$")
# A repository page URL with no /tree|/blob path: https://github.com/o/r[.git]
_GITHUB_REPO_RE = re.compile(r"^https://github\.com/([^/]+)/([^/]+?)(?:\.git)?/?$")

# github.com blob URLs → raw file URLs, so users can paste straight from the
# browser address bar.
_GITHUB_BLOB_RE = re.compile(
    r"^https://github\.com/([^/]+)/([^/]+)/blob/(.+)$"
)

# github.com *directory* URLs - a whole folder of YAML to expand.
#   https://github.com/<owner>/<repo>/(tree|blob)/<ref>/<path…>
# GitHub uses /tree/ for folders and /blob/ for files, but people paste either
# from the address bar, so accept both and decide by the path: a trailing
# segment with a file extension is a file, anything else is a folder.
_GITHUB_DIR_RE = re.compile(
    r"^https://github\.com/([^/]+)/([^/]+)/(?:tree|blob)/([^/]+)(?:/(.*))?$"
)


def is_github_dir(url: str) -> bool:
    m = _GITHUB_DIR_RE.match(url.strip())
    if not m:
        return False
    last = (m.group(4) or "").rstrip("/").rsplit("/", 1)[-1]
    return "." not in last  # no extension → a folder, not a file


def expand_github_dir(url: str, get, *, exts=(".yaml", ".yml")) -> list[str]:
    """Expand a github.com ``/tree/`` directory URL into raw URLs for every
    YAML file under it (recursively).

    Uses the Git *trees* API (one request lists the whole repo tree), then
    keeps blobs whose path sits under the requested sub-path. ``get`` is an
    SSRF-guarded fetcher (``core.ssrf.safe_get``) so the API host is validated
    like any other outbound call. Raises ``ValueError`` with a readable message
    on an unusable response."""
    from urllib.parse import quote, unquote

    m = _GITHUB_DIR_RE.match(url.strip())
    if not m:
        raise ValueError("Not a GitHub directory URL.")
    owner, repo, ref, path = m.group(1), m.group(2), m.group(3), (m.group(4) or "")
    # Address-bar URLs arrive percent-encoded ("Palo%20Alto%20Networks"), but
    # the trees API returns REAL names with spaces - compare like with like,
    # or a pasted manufacturer folder matches zero files and imports nothing.
    prefix = unquote(path).rstrip("/")
    api = (
        f"https://api.github.com/repos/{owner}/{repo}/git/trees/"
        f"{ref}?recursive=1"
    )
    resp = get(api, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    if data.get("truncated"):
        # The tree API caps at ~100k entries; the library is well under, but be
        # explicit rather than silently import a partial set.
        raise ValueError(
            "GitHub returned a truncated tree - narrow to a sub-folder."
        )
    raw_base = f"https://raw.githubusercontent.com/{owner}/{repo}/{ref}/"
    out = []
    for node in data.get("tree", []):
        p = node.get("path", "")
        if node.get("type") != "blob" or not p.lower().endswith(exts):
            continue
        if prefix and not (p == prefix or p.startswith(prefix + "/")):
            continue
        # Real names → valid URL (spaces and friends percent-encoded).
        out.append(raw_base + quote(p))
    if not out:
        raise ValueError(
            f"No YAML files found under {prefix or 'the repository root'!r} - "
            "check the folder URL (the folder may be empty or renamed)."
        )
    return out

# Leading slot digit of a slash-numbered component name. Only 0 or 1 qualify -
# they're what standalone hardware ships as (Cisco counts from 1, Juniper 0).
# Allied Telesis spells it with dots, member.module.port (``port1.0.1``);
# a dot counts only before two more numbers, so ``vlan1.10`` stays as it is.
_SLOT_RE = re.compile(r"^([A-Za-z\-]*)([01])(/|\.(?=\d+\.\d+$))")


def to_raw_url(url: str) -> str:
    m = _GITHUB_BLOB_RE.match(url.strip())
    if m:
        return (
            f"https://raw.githubusercontent.com/{m.group(1)}/{m.group(2)}/"
            f"{m.group(3)}"
        )
    return url.strip()


def elevation_image_base(repo: str) -> str:
    """Normalise a repository reference to the https base URL under which
    elevation images live (``<base>/<Manufacturer>/<slug>.<face>.<png|jpg>``).

    Accepts what people actually paste:

    - plain ``owner/name`` GitHub shorthand,
    - a ``https://github.com/owner/name`` page URL, optionally with
      ``/tree/<ref>`` or ``/tree/<ref>/<path>`` (``/blob/`` too - address-bar
      paste), or
    - a full ``https://`` base (a raw.githubusercontent.com URL, or an
      internal mirror that serves the same layout).

    GitHub forms without an explicit ref use ``HEAD`` - the repository's
    default branch, whatever it's called - rather than guessing ``master`` vs
    ``main``. ``elevation-images`` is appended unless the given path already
    ends with it (the library keeps images there and forks keep the layout).
    Raises :class:`ValueError` for anything that isn't https; the fetch itself
    still goes through ``core.ssrf.safe_request`` like every outbound call.
    """
    from urllib.parse import urlparse

    ref = (repo or "").strip().rstrip("/")
    if not ref:
        raise ValueError("Provide a repository - owner/name or an https:// URL.")
    if _OWNER_NAME_RE.match(ref):
        return f"https://raw.githubusercontent.com/{ref}/HEAD/elevation-images"
    m = _GITHUB_REPO_RE.match(ref)
    if m:
        return (
            f"https://raw.githubusercontent.com/{m.group(1)}/{m.group(2)}/"
            "HEAD/elevation-images"
        )
    m = _GITHUB_DIR_RE.match(ref)
    if m:
        owner, name, gref = m.group(1), m.group(2), m.group(3)
        path = (m.group(4) or "").strip("/")
        base = f"https://raw.githubusercontent.com/{owner}/{name}/{gref}"
        if path and path != "elevation-images" and not path.endswith("/elevation-images"):
            path = f"{path}/elevation-images"
        return f"{base}/{path or 'elevation-images'}"
    parsed = urlparse(ref)
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValueError(
            "Repository must be owner/name, a github.com URL, or an https:// "
            "base URL."
        )
    return ref if ref.endswith("/elevation-images") else f"{ref}/elevation-images"


def positionize(name: str) -> str:
    """``GigabitEthernet1/0/1`` → ``GigabitEthernet{position}/0/1``;
    ``xe-0/0/0`` → ``xe-{position:0}/0/0``; ``port1.0.1`` →
    ``port{position}.0.1``. Names without a leading slot
    segment come back unchanged."""

    def _sub(m: re.Match) -> str:
        token = "{position}" if m.group(2) == "1" else "{position:0}"
        return f"{m.group(1)}{token}{m.group(3)}"

    return _SLOT_RE.sub(_sub, name, count=1)


_VC_POSITION_RE = re.compile(r"\{vc_position(?::(\d+))?\}")


def with_member_tokens(data):
    """``data`` (a parsed library file) with NetBox's stack-member token
    spelled as Danbyte's, in every string: ``{vc_position:1}`` is
    ``{position}``, ``{vc_position:N}`` is ``{position:N}``, and the bare
    ``{vc_position}`` is ``{position:0}`` - NetBox gives a device outside a
    virtual chassis 0 there, Danbyte's bare token gives 1."""

    def _sub(m: re.Match) -> str:
        n = int(m.group(1) or 0)
        return "{position}" if n == 1 else f"{{position:{n}}}"

    if isinstance(data, str):
        return _VC_POSITION_RE.sub(_sub, data) if "{vc_position" in data else data
    if isinstance(data, list):
        return [with_member_tokens(v) for v in data]
    if isinstance(data, dict):
        return {k: with_member_tokens(v) for k, v in data.items()}
    return data


def bay_modules(row: dict, notes: list[str] | None = None) -> list[str]:
    """A ``module-bays`` entry's ``modules`` - Danbyte's extension: the part
    numbers of the module types that fit the bay (api.module_suggestions).
    An unreadable list is left out, with a note."""
    from .module_suggestions import clean

    try:
        return clean(row.get("modules"))
    except ValueError as exc:
        if notes is not None:
            notes.append(f"module bay {row.get('name')}: modules - {exc} Skipped.")
        return []


def _position(value) -> int:
    try:
        n = int(value or 1)
    except (TypeError, ValueError):
        return 1
    return n if n > 0 else 1


def with_port_mappings(data):
    """The document with its ``port-mappings`` folded into its front ports.

    The library's newer schema keeps a front port's links to rear ports in a
    top-level ``port-mappings`` list (``front_port``, ``front_port_position``,
    ``rear_port``, ``rear_port_position``); the older one carries
    ``rear_port`` / ``rear_port_position`` on the front port itself, which is
    what Danbyte's importers read. Returns ``(data, notes)``: a shallow copy
    in the inline form (``port-mappings`` gone), or ``data`` unchanged when
    it has no mappings - so a second call is a no-op.

    Danbyte links a front port to one rear port (from a start position, over
    the port's ``positions``). A front port with several mappings keeps its
    first by front position, with a note naming the ones left out; a front
    port with no mapping keeps no rear port, so the importers note it and
    leave it out. A front port that also has its own ``rear_port`` takes the
    mapping's, with a note."""
    if not isinstance(data, dict) or "port-mappings" not in data:
        return data, []
    raw = data.get("port-mappings")
    out = {k: v for k, v in data.items() if k != "port-mappings"}
    notes: list[str] = []
    if not isinstance(raw, list):
        if raw not in (None, "", []):
            notes.append("port-mappings: not a list - ignored.")
        return out, notes
    by_front: dict[str, list[dict]] = {}
    for m in raw:
        if not isinstance(m, dict) or m.get("front_port") in (None, ""):
            notes.append("port-mappings: an entry without a front_port - ignored.")
            continue
        by_front.setdefault(str(m["front_port"]).strip(), []).append(m)
    fronts = data.get("front-ports")
    fronts = fronts if isinstance(fronts, list) else []
    rows, inline, seen = [], [], set()
    for r in fronts:
        if not isinstance(r, dict):
            rows.append(r)
            continue
        name = str(r.get("name") or "").strip()
        seen.add(name)
        row = {k: v for k, v in r.items() if k not in ("rear_port", "rear_port_position")}
        if "rear_port" in r:
            inline.append(name)
        maps = sorted(by_front.get(name, []),
                      key=lambda m: _position(m.get("front_port_position")))
        if maps:
            first = maps[0]
            row["rear_port"] = first.get("rear_port")
            row["rear_port_position"] = _position(first.get("rear_port_position"))
            if len(maps) > 1:
                left = "; ".join(
                    f"position {_position(m.get('front_port_position'))} → "
                    f"{m.get('rear_port')} position {_position(m.get('rear_port_position'))}"
                    for m in maps[1:])
                notes.append(
                    f"front port {name}: {len(maps)} port mappings - Danbyte links a front "
                    f"port to one rear port; imported with {first.get('rear_port')} "
                    f"position {row['rear_port_position']}, left out: {left}.")
        rows.append(row)
    if fronts:
        out["front-ports"] = rows
    if inline and by_front:
        notes.append("port-mappings: used instead of the front ports' own rear_port "
                     f"fields ({len(inline)} front port{'s' if len(inline) != 1 else ''}).")
    unknown = [n for n in by_front if n not in seen]
    if unknown:
        notes.append(f"port-mappings: front port{'s' if len(unknown) != 1 else ''} "
                     f"{', '.join(unknown)} not in front-ports - ignored.")
    return out, notes


def no_mapping_note(name, tail: str = "the type is imported without it") -> str:
    """The note for a front port that names no rear port."""
    return (f"front port {name}: no rear port mapped - left out (a front port needs its "
            f"rear port); {tail}.")


def _get_or_create_manufacturer(tenant, name: str, owning_site=None):
    m = Manufacturer.objects.filter(tenant=tenant, name__iexact=name).first()
    if m is not None:
        return m
    base = slugify(name) or "manufacturer"
    slug, i = base, 2
    while Manufacturer.objects.filter(tenant=tenant, slug=slug).exists():
        slug, i = f"{base}-{i}", i + 1
    return Manufacturer.objects.create(
        tenant=tenant, name=name, slug=slug, owning_site=owning_site
    )


def import_devicetype_yaml(
    tenant, text: str, *, stack_positions: bool = False, owning_site=None,
    image_inventory: set[str] | None = None, files=None, comment_links: bool = True,
    data: dict | None = None,
) -> dict:
    """Create a DeviceType (+ templates) from one devicetype-library YAML doc.

    ``comments`` becomes the description as plain text; its Markdown links
    become link Documents on the type (:func:`_comment_links` - the model
    pack import passes ``comment_links=False`` and tracks them itself).

    Returns ``{"ok", "name", "created", "skipped", "error"}`` - ``created`` is
    a per-kind count dict, ``skipped`` a list of human-readable notes. Never
    raises for content problems; the caller shows the report.

    A ``model3d:`` block (a model pack's, api.model_pack) sets the type's 3D
    model from ``files`` (a ``PackFiles``); without them it is skipped with
    a note.

    Front ports read both library forms (:func:`with_port_mappings`).
    ``data`` is ``text`` already parsed, when the caller has it.
    """
    if data is None:
        try:
            data = safe_yaml.load(text)
        except yaml.YAMLError as exc:
            return _err(f"Not valid YAML: {exc}")
    if not isinstance(data, dict):
        return _err("Expected a YAML mapping (one devicetype-library file).")
    data, mapping_notes = with_port_mappings(with_member_tokens(data))

    manufacturer_name = str(data.get("manufacturer") or "").strip()
    model = str(data.get("model") or "").strip()
    if not manufacturer_name or not model:
        return _err("The file needs at least `manufacturer` and `model`.")

    if DeviceType.objects.filter(tenant=tenant, name=model).exists():
        return _err(f"Device type “{model}” already exists.", name=model)

    manufacturer = _get_or_create_manufacturer(
        tenant, manufacturer_name, owning_site=owning_site
    )

    # NetBox allows 0 / 0.5 / 1.5 U; Danbyte stores whole units.
    skipped: list[str] = list(mapping_notes)
    try:
        raw_u = float(data.get("u_height", 1) or 0)
    except (TypeError, ValueError):
        raw_u = 1
    u_height = max(0, int(-(-raw_u // 1)))  # ceil
    if raw_u != u_height:
        skipped.append(f"u_height {raw_u} rounded up to {u_height}U")

    part_number = str(data.get("part_number") or "").strip()
    airflow = str(data.get("airflow") or "").strip()
    if airflow and airflow not in VALID_AIRFLOW:
        skipped.append(f"airflow {airflow!r} not recognised - dropped")
        airflow = ""
    weight = data.get("weight")
    weight_unit = str(data.get("weight_unit") or "").strip()
    if weight is not None and weight_unit not in VALID_WEIGHT_UNITS:
        skipped.append(f"weight_unit {weight_unit!r} not recognised - weight dropped")
        weight, weight_unit = None, ""
    subdevice_role = str(data.get("subdevice_role") or "").strip()
    if subdevice_role and subdevice_role not in ("parent", "child"):
        skipped.append(f"subdevice_role {subdevice_role!r} not recognised - dropped")
        subdevice_role = ""
    from .rack_mount import read_yaml as read_rack_mount

    rack_mount = (read_rack_mount(data.get("rack_mount"), skipped)
                  if "rack_mount" in data else None)
    from .cameras import read_yaml as read_camera

    camera = read_camera(data.get("camera"), skipped) if "camera" in data else None
    from .ups import read_yaml as read_ups

    dt = DeviceType.objects.create(
        tenant=tenant,
        owning_site=owning_site,
        ups=read_ups(data.get("ups"), "device", skipped) if "ups" in data else None,
        rack_mount=rack_mount,
        camera=camera,
        name=model,
        manufacturer=manufacturer,
        model=part_number or model,
        part_number=part_number,
        u_height=u_height,
        is_full_depth=bool(data.get("is_full_depth", True)),
        airflow=airflow,
        weight=weight,
        weight_unit=weight_unit if weight is not None else "",
        subdevice_role=subdevice_role,
        exclude_from_utilization=bool(data.get("exclude_from_utilization", False)),
        description=plain_comments(data),
    )
    if comment_links:
        skipped += _comment_links(dt, data)

    # Best-effort elevation images - the library stores them per manufacturer
    # + slug. Fetch failures degrade to a report note, never an error.
    slug = str(data.get("slug") or "").strip()
    for face in ("front", "rear"):
        if not data.get(f"{face}_image") or not slug:
            continue
        if _fetch_elevation_image(
            dt, manufacturer_name, slug, face, inventory=image_inventory
        ):
            skipped.append(f"{face}_image: downloaded from devicetype-library")
        else:
            skipped.append(f"{face}_image: not found in devicetype-library")

    maybe_pos = positionize if stack_positions else (lambda n: n)
    created: dict[str, int] = {}

    def rows(key: str) -> list[dict]:
        val = data.get(key)
        return [r for r in val if isinstance(r, dict)] if isinstance(val, list) else []

    def name_of(row: dict) -> str:
        return maybe_pos(str(row.get("name") or "").strip())

    made = [
        InterfaceTemplate(
            device_type=dt, name=name_of(r),
            type=str(r.get("type") or ""),
            poe_mode=str(r.get("poe_mode") or ""),
            poe_type=str(r.get("poe_type") or ""),
            enabled=bool(r.get("enabled", True)),
            mgmt_only=bool(r.get("mgmt_only", False)),
            # Danbyte's overlay key: a data port the switch stacks over.
            stack_port=r.get("stack") is True,
        )
        for r in rows("interfaces") if r.get("name")
    ]
    InterfaceTemplate.objects.bulk_create(made)
    created["interfaces"] = len(made)

    for key, model_cls in (
        ("console-ports", ConsolePortTemplate),
        ("console-server-ports", ConsoleServerPortTemplate),
    ):
        made = [
            model_cls(
                device_type=dt, name=name_of(r),
                type=str(r.get("type") or ""),
                description=str(r.get("description") or "").strip()[:255],
            )
            for r in rows(key) if r.get("name")
        ]
        model_cls.objects.bulk_create(made)
        created[key.replace("-", "_")] = len(made)

    made = []
    for r in rows("aux-ports"):
        if not r.get("name"):
            continue
        aux_type = str(r.get("type") or "").strip()
        if aux_type and aux_type not in AUX_PORT_TYPES:
            skipped.append(f"aux port {r.get('name')}: type {aux_type!r} not recognised "
                           "- left blank")
            aux_type = ""
        made.append(AuxPortTemplate(
            device_type=dt, name=name_of(r), type=aux_type,
            description=str(r.get("description") or "").strip()[:255],
        ))
    AuxPortTemplate.objects.bulk_create(made)
    created["aux_ports"] = len(made)

    made = [
        PowerPortTemplate(
            device_type=dt, name=name_of(r),
            type=str(r.get("type") or ""),
            description=str(r.get("description") or "").strip()[:255],
            maximum_draw=r.get("maximum_draw"),
            allocated_draw=r.get("allocated_draw"),
        )
        for r in rows("power-ports") if r.get("name")
    ]
    PowerPortTemplate.objects.bulk_create(made)
    created["power_ports"] = len(made)

    # Outlets reference their feeding inlet by (transformed) name.
    inlets = {p.name: p for p in dt.power_port_templates.all()}
    made = [
        PowerOutletTemplate(
            device_type=dt, name=name_of(r),
            type=str(r.get("type") or ""),
            description=str(r.get("description") or "").strip()[:255],
            power_port_template=inlets.get(maybe_pos(str(r.get("power_port") or ""))),
            feed_leg=str(r.get("feed_leg") or ""),
        )
        for r in rows("power-outlets") if r.get("name")
    ]
    PowerOutletTemplate.objects.bulk_create(made)
    created["power_outlets"] = len(made)

    made = [
        RearPortTemplate(
            device_type=dt, name=name_of(r),
            type=str(r.get("type") or ""),
            positions=int(r.get("positions") or 1),
            is_splitter=bool(r.get("is_splitter")),
        )
        for r in rows("rear-ports") if r.get("name")
    ]
    RearPortTemplate.objects.bulk_create(made)
    created["rear_ports"] = len(made)

    rears = {p.name: p for p in dt.rear_port_templates.all()}
    fronts = []
    for r in rows("front-ports"):
        if not r.get("name"):
            continue
        if r.get("rear_port") in (None, ""):
            skipped.append(no_mapping_note(r.get("name")))
            continue
        rear = rears.get(maybe_pos(str(r.get("rear_port") or "")))
        if rear is None:
            skipped.append(
                f"front port {r.get('name')}: unknown rear port "
                f"{r.get('rear_port')!r}"
            )
            continue
        fronts.append(FrontPortTemplate(
            device_type=dt, name=name_of(r),
            type=str(r.get("type") or ""),
            rear_port_template=rear,
            rear_port_position=int(r.get("rear_port_position") or 1),
        ))
    FrontPortTemplate.objects.bulk_create(fronts)
    created["front_ports"] = len(fronts)

    made = [
        ModuleBayTemplate(
            device_type=dt, name=name_of(r),
            label=str(r.get("label") or "").strip()[:64],
            position=str(r.get("position") or "").strip(),
            group=str(r.get("group") or "").strip()[:64],
            suggested_modules=bay_modules(r, skipped),
        )
        for r in rows("module-bays") if r.get("name")
    ]
    ModuleBayTemplate.objects.bulk_create(made)
    created["module_bays"] = len(made)

    made = [
        DeviceBayTemplate(device_type=dt, name=name_of(r))
        for r in rows("device-bays") if r.get("name")
    ]
    DeviceBayTemplate.objects.bulk_create(made)
    created["device_bays"] = len(made)

    made = [
        InventoryItemTemplate(
            device_type=dt, name=name_of(r),
            manufacturer=(
                _get_or_create_manufacturer(tenant, str(r["manufacturer"]).strip())
                if r.get("manufacturer") else None
            ),
            part_id=str(r.get("part_id") or "").strip(),
        )
        for r in rows("inventory-items") if r.get("name")
    ]
    InventoryItemTemplate.objects.bulk_create(made)
    created["inventory_items"] = len(made)

    for key in UNSUPPORTED_KEYS:
        val = data.get(key)
        if val in (None, "", [], {}, False):
            continue
        n = len(val) if isinstance(val, list) else None
        skipped.append(
            f"{key}: {'%d entries ' % n if n else ''}not modelled in Danbyte - skipped"
        )

    skipped += _model3d(dt, data, files)

    return {
        "ok": True,
        "name": dt.name,
        "id": str(dt.id),
        "created": created,
        "skipped": skipped,
        "error": None,
    }


#: What each kind of library file creates, as its RBAC slug - an import needs
#: ``add`` on the kind it would create.
KIND_RBAC = {"device-type": "devicetype", "module-type": "moduletype",
             "rack-type": "racktype"}
KIND_NOUN = {"device-type": "device types", "module-type": "module types",
             "rack-type": "rack types"}


def detect_kind(data) -> str:
    """Which library a parsed YAML doc comes from. Rack types carry
    ``form_factor``/``width``; device types ``u_height``/``slug``; module
    types neither."""
    if not isinstance(data, dict):
        return "device-type"
    if "form_factor" in data or "width" in data:
        return "rack-type"
    if "u_height" not in data and "slug" not in data:
        return "module-type"
    return "device-type"


def allowed_kinds(user, tenant) -> set[str]:
    """The kinds ``user`` may import into ``tenant``: add on what it creates."""
    from auth_api import rbac

    return {k for k, slug in KIND_RBAC.items() if rbac.has_action(user, tenant, slug, "add")}


def import_owning_site(user, tenant):
    """The site a library import's new types belong to, or None (the whole
    tenant). Under enhanced site separation a site-limited importer's types
    are local to their one editable site; with several there is no telling
    which, so it is refused."""
    from rest_framework.exceptions import PermissionDenied

    from auth_api import rbac
    from core.effective_settings import separation_enabled

    from .models import Site

    if user.is_superuser or not separation_enabled(tenant):
        return None
    editable = rbac.editable_sites(user, tenant)
    if not isinstance(editable, set):
        return None
    if not editable:
        # Changes nothing at any site, such as somebody who only looks after the
        # catalog (#619): then it is what they may add that counts.
        adds = [scope for slug in ("devicetype", "moduletype", "racktype")
                if (scope := rbac.site_scope(user, tenant, slug, "add")) is None or scope]
        if adds and all(scope is None for scope in adds):
            return None
        editable = set().union(*(scope or () for scope in adds))
    if len(editable) != 1:
        raise PermissionDenied(
            "Your rights cover several sites, so Danbyte can't tell which site the types "
            "belong to. Ask an administrator to import them."
            if editable else "You can't add types at any site."
        )
    return Site.objects.filter(tenant=tenant, pk=next(iter(editable))).first()


def import_yaml_auto(
    tenant, text: str, *, stack_positions: bool = False, owning_site=None,
    image_inventory: set[str] | None = None, allowed: set[str] | None = None,
) -> dict:
    """Import one library YAML doc, auto-detecting its kind (see
    :func:`detect_kind`). ``allowed`` limits the kinds the caller may create
    (None = any). The result gains ``"kind"`` so the UI can label the row."""
    try:
        data = safe_yaml.load(text)
    except yaml.YAMLError as exc:
        return {**_err(f"Not valid YAML: {exc}"), "kind": "device-type"}
    kind = detect_kind(data)
    if allowed is not None and kind not in allowed:
        name = str(data.get("model") or "") if isinstance(data, dict) else ""
        return {**_err(f"You can't add {KIND_NOUN[kind]}.", name=name), "kind": kind}
    if kind == "rack-type":
        return {**import_racktype_yaml(tenant, text), "kind": kind}
    if kind == "module-type":
        return {
            **import_moduletype_yaml(tenant, text, owning_site=owning_site),
            "kind": "module-type",
        }
    return {
        **import_devicetype_yaml(
            tenant, text, stack_positions=stack_positions,
            owning_site=owning_site, image_inventory=image_inventory,
        ),
        "kind": "device-type",
    }


def _comments(data: dict) -> str:
    raw = data.get("comments")
    return str(raw).strip() if isinstance(raw, (str, int, float)) else ""


def plain_comments(data: dict) -> str:
    """The YAML's ``comments`` as a description: its Markdown links taken
    out (api.description_links), the plain text left."""
    from .description_links import split

    return split(_comments(data))[0]


def _comment_links(obj, data: dict) -> list[str]:
    """The Markdown links in ``comments`` as link Documents on the new type,
    through the model pack's link machinery (one per URL, same categories,
    a URL already attached left alone). The type is new, so nothing to
    duplicate; an existing type is never re-imported here."""
    from .description_links import link_rows, split
    from .model_pack_update import Report, apply_links

    links = split(_comments(data))[1]
    if not links:
        return []
    notes: list[str] = []
    report = Report()
    apply_links(obj, {}, {}, overwrite=False, report=report, notes=notes,
                extra=link_rows(links))
    added = report.counts().get("added", 0)
    if added:
        notes.insert(0, f"comments: {added} link{'s' if added != 1 else ''} added "
                     "as documents")
    return notes


def _model3d(obj, data: dict, files) -> list[str]:
    """The notes of setting a type's 3D model from its ``model3d:`` block."""
    from .model_pack import apply_model3d

    return apply_model3d(obj, data.get("model3d"), files)


def _watts(value):
    try:
        n = int(value)
    except (TypeError, ValueError):
        return None
    return n if 0 <= n <= 2_147_483_647 else None


def add_device_power_ports(dt, data: dict) -> int:
    """Power port templates from a device-types YAML's ``power-ports:`` that
    ``dt`` lacks by name - a chassis' StackPower ports or inlets a pack
    names after the type was imported. A type whose interfaces carry
    ``{position}`` gets the names positionized as its import did. Returns
    the created count; existing templates and devices are left as they
    are (the type's Sync devices stamps the new ports)."""
    rows = data.get("power-ports")
    rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    if not rows:
        return 0
    stacked = dt.interface_templates.filter(name__contains="{position").exists()
    have = set(dt.power_port_templates.values_list("name", flat=True))
    made, seen = [], set()
    for r in rows:
        name = str(r.get("name") or "").strip()
        if stacked:
            name = positionize(name)
        name = name[:64]
        if not name or name in have or name in seen:
            continue
        seen.add(name)
        made.append(PowerPortTemplate(
            device_type=dt, name=name,
            type=str(r.get("type") or "")[:32],
            description=str(r.get("description") or "").strip()[:255],
            maximum_draw=_watts(r.get("maximum_draw")),
            allocated_draw=_watts(r.get("allocated_draw")),
        ))
    PowerPortTemplate.objects.bulk_create(made)
    return len(made)


def interface_type_notes(owner, data: dict, *, module: bool = False) -> list[str]:
    """Import notes for a matched type whose interface templates' types
    differ from its YAML's ``interfaces:`` - reported, never changed (a
    library type's ``cisco-stackwise`` port against a pack's
    ``cisco-stackwise-480``, which picks the stack-cable head). A device
    type whose interfaces carry ``{position}`` matches the names
    positionized as its import did."""
    rows = data.get("interfaces")
    rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    if not rows:
        return []
    have = dict(owner.interface_templates.values_list("name", "type"))
    stacked = not module and any("{position" in n for n in have)
    notes: list[str] = []
    for r in rows:
        name = str(r.get("name") or "").strip()
        want = str(r.get("type") or "").strip().lower()
        if not name or not want:
            continue
        if name not in have and stacked:
            name = positionize(name)
        if name in have and (have[name] or "") != want:
            notes.append(f"{name}: type {have[name] or 'none'} here, {want} in the pack "
                         f"- set the template's type and sync the type to update.")
    return notes


def add_module_power_ports(mt, data: dict) -> int:
    """Power port templates from a module-types YAML's ``power-ports:`` (a
    PSU's inlet; ``{module}`` kept) that ``mt`` lacks by name. Returns the
    created count - a re-import adds what a type is missing, never edits."""
    rows = data.get("power-ports")
    rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    have = set(mt.power_port_templates.values_list("name", flat=True))
    made, seen = [], set()
    for r in rows:
        name = str(r.get("name") or "").strip()[:64]
        if not name or name in have or name in seen:
            continue
        seen.add(name)
        made.append(ModulePowerPortTemplate(
            module_type=mt, name=name,
            type=str(r.get("type") or "")[:32],
            maximum_draw=_watts(r.get("maximum_draw")),
            allocated_draw=_watts(r.get("allocated_draw")),
            description=str(r.get("description") or "")[:255],
        ))
    ModulePowerPortTemplate.objects.bulk_create(made)
    return len(made)


def add_module_panel_ports(mt, data: dict) -> tuple[int, int, list[str]]:
    """Rear and front port templates from a module-types YAML's
    ``rear-ports:`` / ``front-ports:`` (a patch-panel insert, #544;
    ``{module}`` kept) that ``mt`` lacks by name. Front ports read both
    library forms - ``rear_port`` / ``rear_port_position`` on the port, or
    the top-level ``port-mappings`` (:func:`with_port_mappings`) - and must
    name one of the type's own rear ports. Returns ``(rear ports, front
    ports, notes)``; a re-import adds what a type is missing, never edits."""
    data, notes = with_port_mappings(data)

    def rows(key):
        val = data.get(key)
        return [r for r in val if isinstance(r, dict)] if isinstance(val, list) else []

    def count(value):
        try:
            n = int(value or 1)
        except (TypeError, ValueError):
            return 1
        return n if 0 < n <= 32767 else 1

    have = set(mt.rear_port_templates.values_list("name", flat=True))
    made, seen = [], set()
    for r in rows("rear-ports"):
        name = str(r.get("name") or "").strip()[:64]
        if not name or name in have or name in seen:
            continue
        seen.add(name)
        made.append(ModuleRearPortTemplate(
            module_type=mt, name=name, type=str(r.get("type") or "")[:64],
            positions=count(r.get("positions")),
            is_splitter=bool(r.get("is_splitter")),
            description=str(r.get("description") or "")[:255],
        ))
    ModuleRearPortTemplate.objects.bulk_create(made)
    rears = {t.name: t for t in mt.rear_port_templates.all()}
    have = set(mt.front_port_templates.values_list("name", flat=True))
    fronts, seen = [], set()
    for r in rows("front-ports"):
        name = str(r.get("name") or "").strip()[:64]
        if not name or name in have or name in seen:
            continue
        if r.get("rear_port") in (None, ""):
            notes.append(no_mapping_note(name))
            continue
        rear = rears.get(str(r.get("rear_port")).strip())
        if rear is None:
            notes.append(f"front port {name}: unknown rear port {r.get('rear_port')!r}")
            continue
        seen.add(name)
        fronts.append(ModuleFrontPortTemplate(
            module_type=mt, name=name, type=str(r.get("type") or "")[:64],
            rear_port_template=rear,
            rear_port_position=count(r.get("rear_port_position")),
            positions=count(r.get("positions")),
            description=str(r.get("description") or "")[:255],
        ))
    ModuleFrontPortTemplate.objects.bulk_create(fronts)
    return len(made), len(fronts), notes


def import_moduletype_yaml(tenant, text: str, *, owning_site=None, files=None,
                           comment_links: bool = True) -> dict:
    """Create a ModuleType (+ interface, power port, rear and front port
    templates) from a module-types YAML doc. Port names keep their ``{module}`` token - it
    resolves to the bay position at install time. Same report shape as the
    device-type importer; a ``model3d:`` block and ``comments`` links are
    handled as there."""
    try:
        data = safe_yaml.load(text)
    except yaml.YAMLError as exc:
        return _err(f"Not valid YAML: {exc}")
    if not isinstance(data, dict):
        return _err("Expected a YAML mapping (one module-types file).")
    data = with_member_tokens(data)

    manufacturer_name = str(data.get("manufacturer") or "").strip()
    model = str(data.get("model") or "").strip()
    if not manufacturer_name or not model:
        return _err("The file needs at least `manufacturer` and `model`.")
    if ModuleType.objects.filter(tenant=tenant, name=model).exists():
        return _err(f"Module type “{model}” already exists.", name=model)

    manufacturer = _get_or_create_manufacturer(
        tenant, manufacturer_name, owning_site=owning_site
    )

    from .ups import read_yaml as read_ups

    ups_notes: list[str] = []
    mt = ModuleType.objects.create(
        tenant=tenant,
        name=model,
        ups=read_ups(data.get("ups"), "module", ups_notes) if "ups" in data else None,
        manufacturer=manufacturer,
        part_number=str(data.get("part_number") or "").strip(),
        description=plain_comments(data),
        owning_site=owning_site,
    )
    comment_notes = [*ups_notes, *(_comment_links(mt, data) if comment_links else [])]

    ifaces = data.get("interfaces")
    ifaces = [r for r in ifaces if isinstance(r, dict)] if isinstance(ifaces, list) else []
    made = [
        ModuleInterfaceTemplate(
            module_type=mt,
            name=str(r.get("name") or "").strip(),
            type=str(r.get("type") or ""),
            enabled=bool(r.get("enabled", True)),
            mgmt_only=bool(r.get("mgmt_only", False)),
        )
        for r in ifaces if r.get("name")
    ]
    ModuleInterfaceTemplate.objects.bulk_create(made)

    power = add_module_power_ports(mt, data)
    rear, front, port_notes = add_module_panel_ports(mt, data)

    # Module types carry interfaces, power ports, rear and front ports -
    # report the rest.
    skipped = [
        f"{key}: not modelled on module types - skipped"
        for key in ("console-ports", "console-server-ports", "aux-ports",
                    "power-outlets", "module-bays")
        if data.get(key)
    ]
    skipped += port_notes
    skipped += comment_notes
    skipped += [n for n in apply_bay_width(mt, data) if not n.endswith(" set.")]
    skipped += _model3d(mt, data, files)
    return {
        "ok": True,
        "name": mt.name,
        "id": str(mt.id),
        "created": {"interfaces": len(made), "power_ports": power,
                    "rear_ports": rear, "front_ports": front},
        "skipped": skipped,
        "error": None,
    }


#: NetBox measures a rack's outside in mm or inches.
_TO_MM = {"mm": 1.0, "in": 25.4}


def import_racktype_yaml(tenant, text: str, *, kit_vendor: str = "") -> dict:
    """Create a RackType from a rack-types YAML doc: model, width, height,
    unit numbering, outer size and load budget, plus Danbyte's own
    ``max_power_w``, ``cooling_capability`` and ``cooling_capacity_w`` (the
    library carries no power or cooling figures). What Danbyte's rack types
    don't hold (form factor, outer height, own weight, mounting depth) is
    reported as skipped. The Look (api.rack_kits.read_look) comes from a
    ``look:`` block, ``form_factor`` and ``mounting_depth``; ``look.kit``
    names a rack kit of the tenant's (``kit_vendor``'s first)."""
    from .models import Rack, RackType
    from .rack_kits import read_look, set_look

    try:
        data = safe_yaml.load(text)
    except yaml.YAMLError as exc:
        return _err(f"Not valid YAML: {exc}")
    if not isinstance(data, dict):
        return _err("Expected a YAML mapping (one rack-types file).")
    manufacturer_name = str(data.get("manufacturer") or "").strip()
    model = str(data.get("model") or "").strip()
    if not manufacturer_name or not model:
        return _err("The file needs at least `manufacturer` and `model`.")
    if RackType.objects.filter(tenant=tenant, name=model).exists():
        return _err(f"Rack type “{model}” already exists.", name=model)

    skipped: list[str] = []
    widths = {w for w, _label in Rack.WIDTH_CHOICES}
    try:
        width = int(data.get("width") or 19)
    except (TypeError, ValueError):
        width = 0
    if width not in widths:
        return _err(f"width {data.get('width')!r} is not one of "
                    f"{', '.join(map(str, sorted(widths)))} inches.", name=model)
    try:
        raw_u = float(data.get("u_height") or 42)
    except (TypeError, ValueError):
        return _err("u_height is not a number.", name=model)
    u_height = max(1, int(-(-raw_u // 1)))
    if raw_u != u_height:
        skipped.append(f"u_height {raw_u} rounded up to {u_height}U")
    try:
        starting_unit = max(1, int(data.get("starting_unit") or 1))
    except (TypeError, ValueError):
        starting_unit = 1

    unit = str(data.get("outer_unit") or "mm").strip().lower()
    factor = _TO_MM.get(unit)

    def outer(key, lo, hi):
        value = data.get(key)
        if value in (None, ""):
            return None
        if factor is None:
            skipped.append(f"{key}: outer_unit {unit!r} not recognised - dropped")
            return None
        try:
            mm = round(float(value) * factor)
        except (TypeError, ValueError):
            skipped.append(f"{key} {value!r} is not a number - dropped")
            return None
        if not lo <= mm <= hi:
            skipped.append(f"{key} {mm} mm is outside {lo}-{hi} mm - dropped")
            return None
        return mm

    def watts(key):
        # Danbyte's own keys (the library has no power figures): whole watts.
        value = data.get(key)
        if value in (None, ""):
            return None
        try:
            w = float(value)
        except (TypeError, ValueError):
            w = None
        if isinstance(value, bool) or w is None or not w.is_integer() or w < 1:
            skipped.append(f"{key} {value!r} is not a whole number of watts - dropped")
            return None
        return int(w)

    for key in ("outer_width", "outer_depth"):
        # The export spec's rack types give millimetres outright (§14).
        if data.get(key) in (None, "") and data.get(f"{key}_mm") not in (None, ""):
            data[key] = data[f"{key}_mm"]
    outer_width = outer("outer_width", 100, 2000)
    outer_depth = outer("outer_depth", 100, 3000)
    max_weight = data.get("max_weight")
    weight_unit = str(data.get("weight_unit") or "").strip()
    if max_weight is not None and weight_unit not in VALID_WEIGHT_UNITS:
        skipped.append(f"weight_unit {weight_unit!r} not recognised - max_weight dropped")
        max_weight, weight_unit = None, ""
    max_power = watts("max_power_w")
    cooling_capacity = watts("cooling_capacity_w")
    capability = str(data.get("cooling_capability") or "").strip()
    if capability and capability not in VALID_COOLING_CAPABILITY:
        skipped.append(f"cooling_capability {capability!r} not recognised - dropped")
        capability = ""
    for key in ("outer_height", "weight"):
        if data.get(key) not in (None, ""):
            skipped.append(f"{key}: not modelled on rack types - skipped")
    look = read_look(data, skipped)

    description = str(data.get("description") or data.get("comments") or "").strip()
    rt = RackType(
        tenant=tenant,
        manufacturer=_get_or_create_manufacturer(tenant, manufacturer_name),
        name=model, width=width, u_height=u_height, starting_unit=starting_unit,
        desc_units=bool(data.get("desc_units")),
        outer_width_mm=outer_width, outer_depth_mm=outer_depth,
        max_weight=max_weight if max_weight is not None else None,
        max_weight_unit=weight_unit if max_weight is not None else "",
        max_power_w=max_power,
        cooling_capability=capability,
        cooling_capacity_w=cooling_capacity,
        description=description,
    )
    set_look(rt, look, skipped, kit_vendor)
    rt.save()
    return {"ok": True, "name": model, "id": None, "created": {"rack_type": 1},
            "skipped": skipped, "error": None}


def _fetch_elevation_image(
    dt, manufacturer: str, slug: str, face: str, image_base: str = _IMAGE_BASE,
    inventory: set[str] | None = None,
) -> bool:
    """Try to download <slug>.<face>.png|jpg from the devicetype-library and
    attach it to the DeviceType. Returns True on success."""
    return (
        _pull_elevation_image(dt, manufacturer, slug, face, image_base, inventory)
        == "saved"
    )


def _pull_elevation_image(
    dt, manufacturer: str, slug: str, face: str, image_base: str,
    inventory: set[str] | None = None,
) -> str:
    """Download one face's image and attach it. ``"saved"`` on success,
    ``"not_found"`` when the repo simply doesn't have it, ``"fetch_failed"``
    when the network/SSRF layer refused - callers report the difference.

    The attach goes through ``FieldFile.save(..., save=True)`` → a plain model
    ``.save()``, so the audit change-log signal fires for the image change."""
    from urllib.parse import quote

    from django.core.files.base import ContentFile

    from core.ssrf import safe_get

    exts: tuple[str, ...] = ("png", "jpg")
    if inventory is not None:
        # One-shot repo listing: fetch the KNOWN extension directly, and skip
        # absent images without a single request - extension guessing was up
        # to 4 sequential round-trips per type on the bulk import path.
        exts = tuple(
            ext for ext in exts
            if f"{manufacturer}/{slug}.{face}.{ext}" in inventory
        )
        if not exts:
            return "not_found"
    for ext in exts:
        # Manufacturer dirs can contain spaces ("Palo Alto") - quote segments.
        url = f"{image_base}/{quote(manufacturer)}/{quote(slug)}.{face}.{ext}"
        try:
            resp = safe_get(url, timeout=5)
        except Exception:  # noqa: BLE001 - network is best-effort here
            return "fetch_failed"
        if resp.status_code == 200 and resp.content:
            from .face_ports import drop_calibration
            from .images import downscale_image

            # A new photo's guides no longer stand where the old one's did.
            dt.image_ports = drop_calibration(dt.image_ports, face)
            field = dt.front_image if face == "front" else dt.rear_image
            field.save(
                f"{slug}.{face}.{ext}",
                downscale_image(ContentFile(resp.content, name=f"{slug}.{face}.{ext}")),
                save=True,
            )
            return "saved"
    return "not_found"


# ─── Re-importing images for EXISTING device types ──────────────────────────
# Recovery tool: the media folder was lost/corrupted (or types were created
# without images) while the DeviceType rows survived. Match each type against
# a devicetype-library-layout repo and re-download only the elevation images -
# no types are created or modified beyond the two image fields.

REIMPORT_FACES = ("front", "rear")

#: Types handled in one synchronous request; bigger catalogs go to the RQ run.
#: A type typically costs 2–4 probe requests (worst-case bounded by the
#: candidate cap below), so 50 types lands in the same outbound budget as the
#: YAML importer's 200-file sync cap.
REIMPORT_SYNC_CAP = 50

#: How many slug candidates to probe per type before declaring no_match.
_MAX_SLUG_CANDIDATES = 5

# The importer saves downloads as "<slug>.<face>.<ext>"; Django dedupes
# collisions to "<slug>.<face>_<rand>.<ext>". Either way the basename still
# carries the library slug - the strongest matching signal we have, since
# DeviceType doesn't persist the library slug itself.
_IMAGE_NAME_RE = re.compile(
    r"^(?P<slug>.+)\.(?:front|rear)(?:_\w+)?\.(?:png|jpe?g)$", re.IGNORECASE
)


#: Refusal shown when an airgapped deployment asks for a repo fetch. Kept in
#: one place so the endpoint and the background task word it identically.
AIRGAP_IMAGES_DETAIL = (
    "This deployment is airgapped (update checks are disabled), so images "
    "can't be re-downloaded from a repository. Recover offline instead: "
    "restore the media folder from a backup, or re-upload images on each "
    "device type - offline device-type bundles carry definitions but "
    "reference images rather than embed them."
)


def airgap_refusal() -> str | None:
    """The refusal message when this deployment is airgapped
    (``DeploymentSettings.disable_update_check`` - the same switch that stops
    release-repo checks), else ``None``. Checked BEFORE any outbound attempt
    so an airgapped install gets a clean error, not a hanging timeout."""
    from core.models import DeploymentSettings

    if DeploymentSettings.load().disable_update_check:
        return AIRGAP_IMAGES_DETAIL
    return None


def summarize_reimport(rows: list[dict]) -> dict:
    """Totals for a batch of :func:`reimport_images_for_type` rows."""
    totals = {
        "types": len(rows), "matched": 0, "no_match": 0,
        "skipped_has_images": 0, "fetch_failed": 0, "images_downloaded": 0,
    }
    for r in rows:
        totals[r["status"]] = totals.get(r["status"], 0) + 1
        totals["images_downloaded"] += r.get("downloaded", 0)
    return totals


def candidate_slugs(dt) -> list[str]:
    """Library slugs this type could be filed under, most-confident first.

    Order: slugs recovered from the stored image *filenames* (exactly what the
    original import wrote - they survive in the DB even when the files are
    gone), then derivations using the same ``django.utils.text.slugify`` the
    importer uses, following the library convention of vendor-prefixed slugs
    (``cisco-c9300-48p``) with unprefixed fallbacks."""
    out: list[str] = []

    def add(s: str) -> None:
        if s and s not in out:
            out.append(s)

    for field in (dt.front_image, dt.rear_image):
        name = (getattr(field, "name", "") or "").rsplit("/", 1)[-1]
        m = _IMAGE_NAME_RE.match(name)
        if m:
            add(m.group("slug"))
    mfr = dt.manufacturer.name if dt.manufacturer_id else ""
    for label in (dt.name, dt.part_number, dt.model):
        label = (label or "").strip()
        if not label:
            continue
        if mfr:
            add(slugify(f"{mfr} {label}"))
        add(slugify(label))
    return out[:_MAX_SLUG_CANDIDATES]


def _face_missing(dt, face: str) -> bool:
    """True when this face needs an image: the field is empty, OR the field
    holds a path whose file no longer exists in storage. The latter is the
    corrupt/lost-media case - the DB survived, the media folder didn't - and
    counts as a gap for fill-gaps-only reimports."""
    field = dt.front_image if face == "front" else dt.rear_image
    if not field or not field.name:
        return True
    try:
        return not field.storage.exists(field.name)
    except Exception:  # noqa: BLE001 - unreadable storage counts as missing
        return True


def repo_image_inventory(image_base: str) -> set[str] | None:
    """Every image path under the repo's elevation-images dir, fetched in TWO
    requests via GitHub's git-trees API - so matching a 1000-type catalog is
    in-memory set lookups instead of ~20 sequential HEAD probes per type
    (which is the difference between sub-second and the better part of an
    hour).

    Returns ``{"<Manufacturer>/<slug>.<face>.<ext>", ...}`` with REAL (un-URL-
    quoted) names, or ``None`` when the base isn't a GitHub raw URL or the
    listing fails (rate limit, private repo, network) - callers fall back to
    per-image probing, which stays correct for arbitrary https mirrors."""
    import json as _json

    from core.ssrf import safe_get

    m = re.match(
        r"^https://raw\.githubusercontent\.com/([^/]+)/([^/]+)/([^/]+)/(.+)$",
        image_base.rstrip("/"),
    )
    if not m:
        return None
    owner, repo, ref, subpath = m.groups()
    try:
        # Top-level tree (non-recursive) → the subtree's sha. Walk one level
        # per path segment so bases like danbyte/elevation-images work too.
        # Segments are unquoted first: a pasted URL carries %20 where the
        # tree API answers with real spaces.
        from urllib.parse import unquote as _unquote

        sha = ref
        for segment in _unquote(subpath).split("/"):
            top = safe_get(
                f"https://api.github.com/repos/{owner}/{repo}/git/trees/{sha}",
                timeout=15,
            )
            if top.status_code != 200:
                return None
            entry = next(
                (
                    e
                    for e in _json.loads(top.content).get("tree", [])
                    if e.get("path") == segment and e.get("type") == "tree"
                ),
                None,
            )
            if entry is None:
                return set()  # repo simply has no such dir - honest empty
            sha = entry["sha"]
        # The subtree, recursive: every image path in one response. The
        # elevation-images subtree is far below GitHub's truncation limits
        # even for the full community library.
        sub = safe_get(
            f"https://api.github.com/repos/{owner}/{repo}/git/trees/{sha}"
            "?recursive=1",
            timeout=30,
        )
        if sub.status_code != 200:
            return None
        body = _json.loads(sub.content)
        if body.get("truncated"):
            return None  # incomplete listing would fabricate no_match rows
        return {
            e["path"] for e in body.get("tree", []) if e.get("type") == "blob"
        }
    except Exception:  # noqa: BLE001 - any trouble → probe fallback
        return None


def _face_in_repo(
    manufacturer: str,
    slug: str,
    face: str,
    image_base: str,
    inventory: set[str] | None = None,
) -> str:
    """Does the repo have this face's image? ``"available"`` / ``"not_found"``
    / ``"fetch_failed"``. With an ``inventory`` (one-shot repo listing) this
    is a set lookup; without one it degrades to HEAD probes - existence only,
    no body."""
    from urllib.parse import quote

    from core.ssrf import safe_request

    if inventory is not None:
        for ext in ("png", "jpg"):
            if f"{manufacturer}/{slug}.{face}.{ext}" in inventory:
                return "available"
        return "not_found"
    for ext in ("png", "jpg"):
        url = f"{image_base}/{quote(manufacturer)}/{quote(slug)}.{face}.{ext}"
        try:
            resp = safe_request("HEAD", url, timeout=5)
        except Exception:  # noqa: BLE001 - SSRF refusal / network trouble
            return "fetch_failed"
        if resp.status_code == 200:
            return "available"
    return "not_found"


def reimport_images_for_type(dt, image_base: str, *, overwrite: bool = False,
                             apply: bool = False,
                             inventory: set[str] | None = None) -> dict:
    """Match one EXISTING DeviceType against a library-layout repo and, when
    ``apply``, re-download its elevation images.

    Returns ``{"id", "name", "manufacturer", "slug", "status", "faces",
    "downloaded"}``. ``status`` is ``matched`` (repo has images for it - on
    apply, see per-face detail), ``no_match``, ``skipped_has_images`` (both
    faces present *and their files exist on disk* - with ``overwrite`` off
    there is nothing to do, so the repo isn't even probed), or
    ``fetch_failed``. ``faces`` maps front/rear to ``kept`` / ``available`` /
    ``downloaded`` / ``not_found`` / ``fetch_failed``.

    Fill-gaps is the default: a face is written only when the field is empty
    or its file is missing from storage (``_face_missing``). ``overwrite``
    replaces intact images too. Network trouble on one face degrades to that
    face's ``fetch_failed`` - never an exception out of here."""
    faces: dict[str, str] = {}
    row = {
        "id": str(dt.id),
        "name": dt.name,
        "manufacturer": dt.manufacturer.name if dt.manufacturer_id else "",
        "slug": "",
        "status": "",
        "faces": faces,
        "downloaded": 0,
    }
    todo = [f for f in REIMPORT_FACES if overwrite or _face_missing(dt, f)]
    if not todo:
        row["status"] = "skipped_has_images"
        faces.update(dict.fromkeys(REIMPORT_FACES, "kept"))
        return row

    mfr = row["manufacturer"]
    candidates = candidate_slugs(dt)
    if not mfr or not candidates:
        # Library images live under a <Manufacturer>/ dir - nothing to probe.
        row["status"] = "no_match"
        return row

    # Resolve THE slug once: the library names both faces with the same slug,
    # so the first candidate with any face present wins. Memoised so the
    # per-face report below doesn't re-probe.
    probed: dict[tuple[str, str], str] = {}

    def probe(slug: str, face: str) -> str:
        key = (slug, face)
        if key not in probed:
            probed[key] = _face_in_repo(
                mfr, slug, face, image_base, inventory=inventory
            )
        return probed[key]

    slug = None
    for cand in candidates:
        statuses = []
        for face in REIMPORT_FACES:
            statuses.append(probe(cand, face))
            if statuses[-1] != "not_found":
                break
        if "fetch_failed" in statuses:
            # Can't tell match from no-match while the repo is unreachable.
            row["status"] = "fetch_failed"
            return row
        if "available" in statuses:
            slug = cand
            break
    if slug is None:
        row["status"] = "no_match"
        return row

    row["slug"] = slug
    row["status"] = "matched"
    for face in REIMPORT_FACES:
        if face not in todo:
            faces[face] = "kept"
        elif not apply:
            faces[face] = probe(slug, face)
        else:
            pulled = _pull_elevation_image(dt, mfr, slug, face, image_base)
            faces[face] = "downloaded" if pulled == "saved" else pulled
            if pulled == "saved":
                row["downloaded"] += 1
    return row


def _err(message: str, name: str = "") -> dict:
    return {
        "ok": False, "name": name, "id": None,
        "created": {}, "skipped": [], "error": message,
    }
