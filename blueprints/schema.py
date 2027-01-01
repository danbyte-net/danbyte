"""A blueprint's YAML body: parse, check and render it (docs/features/blueprints.md).

Nothing here touches the database. The body is read with a safe loader that
refuses anchors and aliases, so a small document cannot expand into a huge
one, and only plain mappings, lists and scalars come out. Placeholders are
the one template form: ``{{ name }}``, ``{{ name.attr }}`` and
``{{ index:02 }}``. There are no expressions, filters or code: a value is
looked up in a dict and put in place, so nothing a blueprint says can run.

The body::

    parameters:
      code:     {type: text, required: true, pattern: "^[A-Z]{3}$"}
      switches: {type: integer, default: 2, min: 1, max: 8}
    objects:
      - rack:   {ref: r1, name: "{{ code }}-R1"}
      - device: {ref: "sw{{ index }}", count: "{{ switches }}", ...}

:func:`render` turns a body and values into :class:`Step` rows, in order,
with references between them checked. :mod:`blueprints.engine` makes them.
"""
from __future__ import annotations

import ipaddress
import math
import re
import uuid
from dataclasses import dataclass, field

import yaml

from core import safe_yaml
from core.safe_yaml import first_unusable, unusable  # noqa: F401 - blueprints.api
from danbyte_checks import patterns

#: The longest body accepted, in characters.
MAX_BODY = 64 * 1024
#: The most objects one deployment makes.
MAX_OBJECTS = 500
#: The highest ``count`` of one entry.
MAX_COUNT = 128
#: The most parameters a blueprint declares.
MAX_PARAMETERS = 50
#: How deep includes nest: a blueprint, what it includes, what those
#: include, and what those include.
MAX_DEPTH = 3
#: How much one render may visit: every entry read and every include copy,
#: at every level, also those that make nothing.
MAX_EXPANSION = 2000
#: The most different blueprints (slug and version) one render includes,
#: and the most text their bodies hold together.
MAX_CHILDREN = 50
MAX_INCLUDED_BYTES = 1024 * 1024
#: The keys of an ``include`` entry.
INCLUDE_KEYS = ("blueprint", "as", "version", "values", "when", "count")

PARAM_TYPES = ("text", "integer", "boolean", "choice", "prefix", "ip", "object")
#: What an ``object`` parameter may pick: RBAC slug → label.
OBJECT_TYPES = {
    "devicetype": "Device type",
    "devicerole": "Device role",
    "platform": "Platform",
    "rackrole": "Rack role",
    "racktype": "Rack type",
    "vlangroup": "VLAN group",
    "vrf": "VRF",
    "traytype": "Tray type",
    # Objects at the target site, not catalog rows (blueprints.lookup).
    "device": "Device",
    "vlan": "VLAN",
    "prefix": "Prefix",
    "floorplan": "Floor plan",
}
#: Object parameter types that pick an object at the target site.
SITE_OBJECT_TYPES = ("device", "vlan", "prefix", "floorplan")
#: Names the engine fills in; a parameter may not take them.
BUILT_INS = ("site", "location", "index")

_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_PLACEHOLDER_RE = re.compile(r"\{\{(.*?)\}\}")
_INNER_RE = re.compile(r"^([a-z][a-z0-9_]*)(?:\.([a-z_]+))?(?::0([1-9]))?$")
_WHEN_RE = re.compile(r"^\s*\{\{\s*(not\s+)?([a-z][a-z0-9_]*)\s*\}\}\s*$")
_AS_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,39}$")
_BARE_RE = re.compile(r"^\s*\{\{\s*([a-z][a-z0-9_]*)\s*\}\}\s*$")
_ATTRS = ("name", "slug", "code", "short_name")
#: Attributes only the site and the location carry.
_PLACE_ATTRS = ("code", "short_name")
_PLACES = ("site", "location")


class BlueprintError(Exception):
    """A body that can't be read at all."""


# ── Kinds ────────────────────────────────────────────────────────────────

# Field kinds: str, int, bool, num, catalog:<slug>, ref:<kind>, end, iface,
# one:<a>,<b> (one of these words), points ("2,4; 10,4"), from:<kind> (next
# free, blueprints.allocate). A ref field also takes ``{existing: <name>}`` or
# an object parameter, an end or iface ``{existing: {...}}``
# (blueprints.lookup).
KINDS: dict[str, dict[str, str]] = {
    "rack": {
        "name": "str", "role": "catalog:rackrole", "rack_type": "catalog:racktype",
        "status": "catalog:status", "u_height": "int", "facility_id": "str",
        "description": "str",
    },
    "device": {
        "name": "str", "device_type": "catalog:devicetype", "role": "catalog:devicerole",
        "platform": "catalog:platform", "status": "catalog:status", "rack": "ref:rack",
        "position": "int", "face": "str", "description": "str",
    },
    "interface": {
        "device": "ref:device", "name": "str", "type": "str", "description": "str",
        "enabled": "bool", "mtu": "int", "mgmt_only": "bool",
    },
    "cable": {
        "a": "end", "b": "end", "cable_type": "catalog:cabletype", "type": "str",
        "status": "catalog:status", "color": "str", "length": "num", "length_unit": "str", "label": "str",
        "description": "str", "floor_plan": "ref:floor_plan",
    },
    "vlan": {
        "vid": "int", "name": "str", "group": "catalog:vlangroup",
        "status": "catalog:status", "description": "str", "from": "from:vlan",
    },
    "prefix": {
        "prefix": "str", "vrf": "catalog:vrf", "vlan": "ref:vlan",
        "status": "catalog:status", "role": "catalog:prefixrole", "description": "str",
        "from": "from:prefix", "length": "int",
    },
    "ip": {
        "address": "str", "prefix": "ref:prefix", "interface": "iface",
        "status": "catalog:status",
        "role": "catalog:iprole", "dns_name": "str", "description": "str",
        "from": "from:ip",
    },
    # Drawn on a floor plan (blueprints.floor).
    "floor_plan": {
        "name": "str", "grid_width": "int", "grid_height": "int", "cell_mm": "int",
        "ceiling_mm": "int", "description": "str",
    },
    "tile": {
        "floor_plan": "ref:floor_plan", "rack": "ref:rack", "x": "num", "y": "num",
        "faces": "one:up,right,down,left", "step_x": "num", "step_y": "num",
    },
    "tray": {
        "floor_plan": "ref:floor_plan", "name": "str", "points": "points",
        "tray_type": "catalog:traytype", "kind": "str", "color": "str",
        "level": "one:overhead,underfloor,floor", "elevation_mm": "int", "width_mm": "int",
        "side_height_mm": "int", "capacity": "int", "description": "str",
    },
}
REQUIRED: dict[str, tuple[str, ...]] = {
    "rack": ("name",),
    "device": ("name", "device_type", "role"),
    "interface": ("device", "name", "type"),
    "cable": ("a", "b"),
    "vlan": ("name",),
    "prefix": (),
    "ip": (),
    "floor_plan": ("name",),
    "tile": ("floor_plan", "rack", "x", "y"),
    "tray": ("floor_plan", "name", "points"),
}
#: Exactly one of these: a value given, or one picked (``from``).
ONE_OF: dict[str, tuple[str, str]] = {
    "vlan": ("vid", "from"),
    "prefix": ("prefix", "from"),
    "ip": ("address", "from"),
}
#: Kinds an entry may adopt when the object already exists (blueprints.adopt).
ADOPTABLE = ("rack", "device", "interface", "vlan", "prefix", "ip", "floor_plan", "tile",
             "tray")
#: How the review names a kind, one and many.
KIND_LABELS = {
    "rack": ("rack", "racks"),
    "device": ("device", "devices"),
    "interface": ("interface", "interfaces"),
    "cable": ("cable", "cables"),
    "vlan": ("VLAN", "VLANs"),
    "prefix": ("prefix", "prefixes"),
    "ip": ("IP address", "IP addresses"),
    "floor_plan": ("floor plan", "floor plans"),
    "tile": ("rack on a floor plan", "racks on a floor plan"),
    "tray": ("cable tray", "cable trays"),
}
#: Port kinds a cable end may name.
PORT_KINDS = (
    "interface", "front_port", "rear_port", "console_port", "console_server_port",
    "power_port", "power_outlet",
)


@dataclass
class Step:
    """One object to make. ``fields`` hold rendered values: catalog fields
    as the text or id to look up, reference fields as the ref they name."""

    kind: str
    where: str
    ref: str = ""
    fields: dict = field(default_factory=dict)
    #: ``adopt: true``: take an object that already exists instead of failing.
    adopt: bool = False
    #: The includes it came from, outermost first: ``{as, slug, name,
    #: version}`` each. Empty for the blueprint's own entries.
    origin: tuple = ()


@dataclass
class Child:
    """An included blueprint as the resolver found it."""

    slug: str
    name: str
    version: int
    body: str


# ── Reading YAML safely ──────────────────────────────────────────────────

def _plain(value, where="body"):
    """Only mappings with text keys, lists, text, numbers, booleans and null."""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            if not isinstance(k, str):
                raise BlueprintError(f"{where}: keys must be text, not {k!r}.")
            if problem := unusable(k):
                raise BlueprintError(f"{where}: {problem}")
            out[k] = _plain(v, f"{where}.{k}")
        return out
    if isinstance(value, list):
        return [_plain(v, f"{where}[{i}]") for i, v in enumerate(value)]
    if value is None or isinstance(value, (str, bool, int, float)):
        if problem := unusable(value):
            raise BlueprintError(f"{where}: {problem}")
        return value
    # Dates and the like: write them as text.
    raise BlueprintError(f"{where}: put {value!r} in quotes.")


def load(text: str) -> dict:
    """The body as a dict with ``parameters`` and ``objects``. Raises
    :class:`BlueprintError` with a plain message."""
    text = text or ""
    if len(text) > MAX_BODY:
        raise BlueprintError(f"The body is longer than {MAX_BODY // 1024} KB.")
    if not text.strip():
        return {"parameters": {}, "objects": []}
    try:
        data = safe_yaml.load(text, max_bytes=4 * MAX_BODY, anchors=False)
    except yaml.YAMLError as exc:
        raise BlueprintError(str(exc)) from None
    data = _plain(data)
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise BlueprintError("The body is a mapping with parameters and objects.")
    extra = sorted(set(data) - {"parameters", "objects"})
    if extra:
        raise BlueprintError(f"Unknown top-level key: {', '.join(extra)}.")
    params = data.get("parameters")
    objects = data.get("objects")
    params = {} if params is None else params
    objects = [] if objects is None else objects
    if not isinstance(params, dict):
        raise BlueprintError("parameters is a mapping of name to settings.")
    if not isinstance(objects, list):
        raise BlueprintError("objects is a list.")
    return {"parameters": params, "objects": objects}


# ── Parameters ───────────────────────────────────────────────────────────

_PARAM_KEYS = {
    "common": {"type", "label", "help", "required", "default"},
    "text": {"min_length", "max_length", "pattern"},
    "integer": {"min", "max"},
    "boolean": set(),
    "choice": {"choices"},
    "prefix": set(),
    "ip": set(),
    "object": {"object"},
}


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def normalise_parameters(raw: dict) -> tuple[list[dict], list[dict]]:
    """``(parameters, errors)``. Each parameter is a dict with every key
    present; errors are ``{"where", "message"}``."""
    out: list[dict] = []
    errors: list[dict] = []
    if len(raw) > MAX_PARAMETERS:
        errors.append({"where": "parameters",
                       "message": f"At most {MAX_PARAMETERS} parameters."})
        return out, errors
    for name, spec in raw.items():
        where = f"parameters.{name}"

        def err(msg, _where=where):
            errors.append({"where": _where, "message": msg})

        if not _NAME_RE.match(name):
            err("A name is lower case letters, digits and _, starting with a letter.")
            continue
        if name in BUILT_INS:
            err(f"{name} is filled in by Danbyte; choose another name.")
            continue
        if not isinstance(spec, dict):
            err("Give the settings as a mapping, e.g. {type: text}.")
            continue
        ptype = spec.get("type")
        if ptype not in PARAM_TYPES:
            err(f"type is one of {', '.join(PARAM_TYPES)}.")
            continue
        unknown = sorted(set(spec) - _PARAM_KEYS["common"] - _PARAM_KEYS[ptype])
        if unknown:
            err(f"Unknown setting for a {ptype} parameter: {', '.join(unknown)}.")
            continue
        p = {
            "name": name,
            "type": ptype,
            "label": str(spec.get("label") or name.replace("_", " ").capitalize())[:80],
            "help": str(spec.get("help") or "")[:300],
            "required": bool(spec.get("required", False)),
            "default": None,
        }
        bad = False
        if ptype == "text":
            for k in ("min_length", "max_length"):
                v = spec.get(k)
                if v is not None and (not _is_int(v) or v < 0):
                    err(f"{k} is a whole number.")
                    bad = True
                p[k] = v
            pattern = spec.get("pattern")
            if pattern is not None:
                if not isinstance(pattern, str) or len(pattern) > 200:
                    err("pattern is text of at most 200 characters.")
                    bad = True
                else:
                    try:
                        patterns.compile(pattern)
                    except patterns.PatternError as exc:
                        err(f"pattern is not a valid regular expression: {exc}.")
                        bad = True
            p["pattern"] = pattern
        elif ptype == "integer":
            for k in ("min", "max"):
                v = spec.get(k)
                if v is not None and not _is_int(v):
                    err(f"{k} is a whole number.")
                    bad = True
                p[k] = v
            if _is_int(p["min"]) and _is_int(p["max"]) and p["min"] > p["max"]:
                err("min is more than max.")
                bad = True
        elif ptype == "choice":
            choices = spec.get("choices")
            if (not isinstance(choices, list) or not choices
                    or not all(isinstance(c, (str, int)) and not isinstance(c, bool)
                               for c in choices)):
                err("choices is a list of text values.")
                bad = True
                choices = []
            choices = [str(c) for c in choices]
            if len(set(choices)) != len(choices):
                err("A choice is listed twice.")
                bad = True
            p["choices"] = choices
        elif ptype == "object":
            obj = spec.get("object")
            if obj not in OBJECT_TYPES:
                err(f"object is one of {', '.join(OBJECT_TYPES)}.")
                bad = True
            p["object"] = obj
            if spec.get("default") is not None:
                err("An object parameter has no default; it is picked when deploying.")
                bad = True
        if bad:
            continue
        default = spec.get("default")
        if default is not None and ptype != "object":
            value, msg = coerce_value(p, default)
            if msg:
                err(f"default: {msg}")
                continue
            p["default"] = value
        out.append(p)
    return out, errors


def coerce_value(p: dict, raw):
    """``(value, error)`` for one parameter value, typed. An object value is
    an id; the engine checks it against what the caller may view."""
    t = p["type"]
    if t == "text":
        if not isinstance(raw, (str, int, float)) or isinstance(raw, bool):
            return None, "Enter text."
        v = str(raw).strip()
        if problem := unusable(raw) or unusable(v):
            return None, problem[:1].upper() + problem[1:]
        if p.get("min_length") is not None and len(v) < p["min_length"]:
            return None, f"At least {p['min_length']} characters."
        if p.get("max_length") is not None and len(v) > p["max_length"]:
            return None, f"At most {p['max_length']} characters."
        if len(v) > 255:
            return None, "At most 255 characters."
        if p.get("pattern"):
            try:
                fits = patterns.compile(p["pattern"]).fullmatch(v)
            except patterns.PatternError as exc:
                return None, str(exc)
            if not fits:
                return None, f"Doesn't match {p['pattern']}."
        return v, None
    if t == "integer":
        if isinstance(raw, bool):
            return None, "Enter a whole number."
        if isinstance(raw, str) and re.fullmatch(r"\s*-?\d{1,12}\s*", raw):
            raw = int(raw)
        if not _is_int(raw):
            return None, "Enter a whole number."
        if p.get("min") is not None and raw < p["min"]:
            return None, f"At least {p['min']}."
        if p.get("max") is not None and raw > p["max"]:
            return None, f"At most {p['max']}."
        return raw, None
    if t == "boolean":
        if isinstance(raw, bool):
            return raw, None
        if isinstance(raw, str) and raw.lower() in ("true", "false"):
            return raw.lower() == "true", None
        return None, "Yes or no."
    if t == "choice":
        v = str(raw) if isinstance(raw, (str, int)) and not isinstance(raw, bool) else None
        if v not in p["choices"]:
            return None, f"One of {', '.join(p['choices'])}."
        return v, None
    if t == "prefix":
        try:
            net = ipaddress.ip_network(str(raw).strip(), strict=True)
        except ValueError:
            return None, "A network like 10.0.0.0/24."
        return str(net), None
    if t == "ip":
        text = str(raw).strip()
        if "/" not in text:
            return None, "An address with its mask, like 10.0.0.1/24."
        try:
            iface = ipaddress.ip_interface(text)
        except ValueError:
            return None, "An address with its mask, like 10.0.0.1/24."
        return str(iface), None
    if t == "object":
        try:
            return str(uuid.UUID(str(raw))), None
        except ValueError:
            return None, f"Pick a {OBJECT_TYPES.get(p.get('object'), 'object').lower()}."
    return None, "Unknown type."  # pragma: no cover - normalise refuses it


def check_values(params: list[dict], raw: dict) -> tuple[dict, dict]:
    """``(values, errors)``: every parameter typed, defaults filled in.
    Errors are keyed by parameter name. Unknown names are refused."""
    raw = raw if isinstance(raw, dict) else {}
    values: dict = {}
    errors: dict = {}
    names = {p["name"] for p in params}
    for k in raw:
        if k not in names:
            errors[k] = "This blueprint has no such parameter."
    for p in params:
        given = raw.get(p["name"])
        if given is None or (isinstance(given, str) and not given.strip()):
            if p["default"] is not None:
                values[p["name"]] = p["default"]
            elif p["type"] == "boolean":
                values[p["name"]] = False
            elif p["required"] or p["type"] == "object":
                errors[p["name"]] = "Required."
            else:
                values[p["name"]] = "" if p["type"] in ("text", "choice") else None
            continue
        value, msg = coerce_value(p, given)
        if msg:
            errors[p["name"]] = msg
        else:
            values[p["name"]] = value
    return values, errors


# ── Placeholders ─────────────────────────────────────────────────────────

class RenderError(Exception):
    pass


def _lookup(ctx: dict, inner: str):
    m = _INNER_RE.match(inner.strip())
    if not m:
        raise RenderError(f"{{{{{inner}}}}} is not a placeholder; write {{{{ name }}}}.")
    name, attr, pad = m.group(1), m.group(2), m.group(3)
    if name not in ctx:
        raise RenderError(f"Unknown name {name}.")
    value = ctx[name]
    if attr is not None:
        if attr not in _ATTRS:
            raise RenderError(f"{name}.{attr}: only .name, .slug, .code and .short_name.")
        if attr in _PLACE_ATTRS and name not in _PLACES:
            raise RenderError(f"{name}.{attr}: only site and location have .{attr}.")
        if not isinstance(value, dict):
            raise RenderError(f"{name} has no .{attr}.")
        value = value.get(attr) or ""
    elif isinstance(value, dict):
        # An object on its own stands for its id (a catalog field).
        value = value.get("id") or ""
    if pad is not None:
        if not _is_int(value):
            raise RenderError(f"{name} is not a number to pad.")
        value = str(value).zfill(int(pad))
    return value


def substitute(text, ctx: dict):
    """Fill the placeholders in ``text``. A value that is one placeholder and
    nothing else keeps its type; otherwise the result is text."""
    if not isinstance(text, str):
        return text
    matches = list(_PLACEHOLDER_RE.finditer(text))
    if not matches:
        if "{{" in text or "}}" in text:
            raise RenderError("A placeholder is not closed: write {{ name }}.")
        return text
    if len(matches) == 1 and matches[0].span() == (0, len(text)):
        return _lookup(ctx, matches[0].group(1))
    out, pos = [], 0
    for m in matches:
        out.append(text[pos:m.start()])
        v = _lookup(ctx, m.group(1))
        out.append("" if v is None else ("true" if v is True else "false" if v is False
                                         else str(v)))
        pos = m.end()
    out.append(text[pos:])
    rest = _PLACEHOLDER_RE.sub("", text)
    if "{{" in rest or "}}" in rest:
        raise RenderError("A placeholder is not closed: write {{ name }}.")
    return "".join(out)


def _when(raw, ctx) -> bool:
    if isinstance(raw, bool):
        return raw
    m = _WHEN_RE.match(raw) if isinstance(raw, str) else None
    if not m:
        raise RenderError('when is "{{ flag }}" or "{{ not flag }}".')
    neg, name = m.group(1), m.group(2)
    if name not in ctx:
        raise RenderError(f"Unknown name {name}.")
    value = bool(ctx[name])
    return not value if neg else value


# ── Rendering ────────────────────────────────────────────────────────────

def _coerce_field(ftype: str, value, label: str):
    if value is None:
        return None
    if ftype == "str":
        if isinstance(value, (dict, list)):
            raise RenderError(f"{label} is text.")
        v = "true" if value is True else "false" if value is False else str(value)
        if len(v) > 255:
            raise RenderError(f"{label} is at most 255 characters.")
        return v
    if ftype == "int":
        if isinstance(value, str) and re.fullmatch(r"-?\d{1,9}", value.strip()):
            value = int(value)
        if not _is_int(value):
            raise RenderError(f"{label} is a whole number.")
        return value
    if ftype == "num":
        if isinstance(value, str):
            try:
                value = float(value)
            except ValueError:
                raise RenderError(f"{label} is a number.") from None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise RenderError(f"{label} is a number.")
        return value
    if ftype == "bool":
        if isinstance(value, str) and value.lower() in ("true", "false"):
            return value.lower() == "true"
        if not isinstance(value, bool):
            raise RenderError(f"{label} is true or false.")
        return value
    if ftype == "points":
        return _points("" if isinstance(value, (dict, list, bool)) else str(value), label)
    if ftype.startswith("one:"):
        words = ftype[4:].split(",")
        if value == "":
            return None
        if value not in words:
            raise RenderError(f"{label} is one of {', '.join(words)}.")
        return value
    if ftype.startswith("catalog:") or ftype.startswith("ref:"):
        if isinstance(value, (dict, list, bool)):
            raise RenderError(f"{label} is a name.")
        v = str(value).strip()
        return v or None
    raise RenderError(f"{label}: unknown field.")  # pragma: no cover


def _points(text: str, label: str) -> list[list[float]]:
    """``"2,4; 10,4"`` as ``[[2, 4], [10, 4]]``."""
    wrong = RenderError(f'{label} is two or more points in cells, like "2,4; 10,4".')
    out = []
    for part in text.split(";"):
        if not part.strip():
            continue
        try:
            point = [float(v) for v in part.split(",")]
        except ValueError:
            raise wrong from None
        if len(point) != 2 or not all(math.isfinite(v) for v in point):
            raise wrong
        out.append(point)
    if not 2 <= len(out) <= 256:
        raise wrong
    return out


def _render_mapping(value, ctx, label, keys, required):
    if not isinstance(value, dict):
        raise RenderError(f"{label} is a mapping with {', '.join(keys)}.")
    unknown = sorted(set(value) - set(keys))
    if unknown:
        raise RenderError(f"{label}: unknown key {', '.join(unknown)}.")
    out = {}
    for k in keys:
        v = substitute(value.get(k), ctx)
        out[k] = None if v is None else str(v).strip()
    for k in required:
        if not out.get(k):
            raise RenderError(f"{label}.{k} is required.")
    return out


def place_context(obj=None, *, id="", name="", slug="", code="") -> dict:
    """The ``site`` / ``location`` a body sees: ``{id, name, slug, code,
    short_name}``, from a model instance or from the keywords.
    ``short_name`` is the short name (``code``) when set, else the name."""
    if obj is not None:
        id, name = str(obj.pk), obj.name
        slug, code = getattr(obj, "slug", "") or "", getattr(obj, "code", "") or ""
    return {"id": id, "name": name, "slug": slug, "code": code,
            "short_name": code or name}


class _Budget:
    """What one top-level render may still visit, and the children it read."""

    def __init__(self):
        self.left = MAX_EXPANSION
        self.out = False
        self.children: set = set()
        self.bytes = 0

    def take(self) -> bool:
        if self.left <= 0:
            self.out = True
            return False
        self.left -= 1
        return True

    def child(self, key, size_of) -> None:
        """Note a different included blueprint; refuse past the caps."""
        if key in self.children:
            return
        if len(self.children) >= MAX_CHILDREN:
            raise RenderError(f"At most {MAX_CHILDREN} different blueprints are included "
                              "in one deployment.")
        self.children.add(key)
        self.bytes += size_of()
        if self.bytes > MAX_INCLUDED_BYTES:
            raise RenderError(f"The included blueprints hold more than "
                              f"{MAX_INCLUDED_BYTES // 1024} KB together.")


def render(body: dict, params: list[dict], values: dict, *, site=None, location=None,
           includes=None, chain: tuple = (), _origin: tuple = (), _budget=None):
    """``(steps, errors)`` for a parsed body and checked values. ``site`` and
    ``location`` are ``place_context`` dicts (location may be None). Errors are
    ``{"where", "message"}``; references are checked here, so every
    ``ref:`` field names an earlier step of its kind.

    ``includes`` resolves an ``include`` entry: called with ``(slug,
    version)``, it returns a :class:`Child` or raises :class:`RenderError`.
    Without it an include is an error. ``chain`` holds the slugs from the
    top blueprint down to this one, for the cycle check. Included entries
    come out as ordinary steps, their refs and ``where`` prefixed with the
    include's ``as`` (``closet1.sw1``) and ``origin`` saying where from."""
    def _place(d):
        d = d or {}
        return place_context(**{k: d.get(k) or "" for k in ("id", "name", "slug", "code")})

    ctx: dict = {"site": _place(site), "location": _place(location)}
    for p in params:
        ctx[p["name"]] = values.get(p["name"])
    steps: list[Step] = []
    errors: list[dict] = []
    refs: dict[str, str] = {}
    names: set[str] = set()
    top = _budget is None
    budget = _Budget() if top else _budget

    for i, entry in enumerate(body.get("objects") or []):
        if not budget.take():
            break
        where = f"objects[{i + 1}]"
        if not isinstance(entry, dict) or len(entry) != 1:
            errors.append({"where": where, "message":
                           f"Each entry is one kind: {', '.join(KINDS)} or include."})
            continue
        kind, spec = next(iter(entry.items()))
        if kind not in KINDS and kind != "include":
            errors.append({"where": where, "message":
                           f"Unknown kind {kind}; one of {', '.join(KINDS)} or include."})
            continue
        where = f"{where} {kind}"
        if not isinstance(spec, dict):
            errors.append({"where": where, "message": "Give the fields as a mapping."})
            continue
        if kind == "include":
            allowed = set(INCLUDE_KEYS)
            takes = ", ".join(INCLUDE_KEYS)
        else:
            allowed = set(KINDS[kind]) | {"ref", "count", "when"} | (
                {"adopt"} if kind in ADOPTABLE else set())
            takes = ", ".join(sorted(KINDS[kind]))
        unknown = sorted(set(spec) - allowed)
        if unknown:
            errors.append({"where": where, "message":
                           f"Unknown field {', '.join(unknown)}; a {kind} takes {takes}."})
            continue
        try:
            if "when" in spec and not _when(spec["when"], ctx):
                continue
            count = 1
            if "count" in spec:
                count = substitute(spec["count"], ctx)
                if isinstance(count, str) and count.strip().isdecimal():
                    count = int(count)
                if not _is_int(count) or count < 0 or count > MAX_COUNT:
                    raise RenderError(f"count is a whole number from 0 to {MAX_COUNT}.")
        except RenderError as exc:
            errors.append({"where": where, "message": str(exc)})
            continue
        for n in range(1, count + 1):
            label = f"{where} #{n}" if count > 1 or "count" in spec else where
            local = {**ctx, "index": n}
            if kind == "include":
                if not budget.take():
                    break
                made, problems = _include(spec, local, label, includes, chain, _origin,
                                          refs, names, site=ctx["site"],
                                          location=ctx["location"], budget=budget)
                errors += problems
                steps += made
                if len(steps) > MAX_OBJECTS:
                    errors.append({"where": "objects", "message":
                                   f"More than {MAX_OBJECTS} objects; split the blueprint."})
                    return steps[:MAX_OBJECTS], errors
                continue
            try:
                ref = substitute(spec.get("ref"), local)
                ref = str(ref).strip() if ref not in (None, "") else ""
                fields = {}
                for fname, ftype in KINDS[kind].items():
                    raw = spec.get(fname)
                    if ftype.startswith("from:"):
                        fields[fname] = None if raw is None else _render_from(
                            ftype[5:], raw, local, refs)
                    elif ftype.startswith("ref:") and isinstance(raw, dict):
                        fields[fname] = _render_existing(raw, local, fname)
                    elif ftype in ("end", "iface") and isinstance(raw, dict) \
                            and "existing" in raw:
                        fields[fname] = _render_existing_port(ftype, raw, local, fname)
                    elif ftype == "end":
                        fields[fname] = None if raw is None else _render_mapping(
                            raw, local, fname, ("device", "port", "kind"), ("device", "port"))
                        end = fields[fname]
                        if end:
                            end["kind"] = end.get("kind") or "interface"
                            if end["kind"] not in PORT_KINDS:
                                raise RenderError(
                                    f"{fname}.kind is one of {', '.join(PORT_KINDS)}.")
                    elif ftype == "iface":
                        fields[fname] = None if raw is None else _render_mapping(
                            raw, local, fname, ("device", "name"), ("device", "name"))
                    else:
                        v = _coerce_field(ftype, substitute(raw, local), fname)
                        if ftype.startswith("ref:") and v and v not in refs and _is_uuid(v):
                            v = {"existing": v}  # an object parameter
                        fields[fname] = v
                if kind == "tile":
                    # Copies stand in a row: each this much further.
                    for axis in ("x", "y"):
                        by = fields.pop(f"step_{axis}")
                        if by and fields[axis] is not None:
                            fields[axis] = round(fields[axis] + by * (n - 1), 3)
                for fname in REQUIRED[kind]:
                    if fields.get(fname) in (None, ""):
                        raise RenderError(f"{fname} is required.")
                _check_one_of(kind, fields)
                _check_refs(kind, fields, refs)
                adopt = _flag(spec.get("adopt"), local, "adopt") if "adopt" in spec else False
                if ref:
                    if ref in refs:
                        raise RenderError(f"ref {ref} is used twice.")
                    refs[ref] = kind
            except RenderError as exc:
                errors.append({"where": label, "message": str(exc)})
                continue
            steps.append(Step(kind=kind, where=label, ref=ref, fields=fields, adopt=adopt,
                              origin=_origin))
            if len(steps) > MAX_OBJECTS:
                errors.append({"where": "objects", "message":
                               f"More than {MAX_OBJECTS} objects; split the blueprint."})
                return steps[:MAX_OBJECTS], errors
        if budget.out:
            break
    if top and budget.out:
        errors.append({"where": "objects", "message": (
            f"The includes expand to more than {MAX_EXPANSION} entries; "
            "include fewer copies or split the blueprint.")})
    return steps, errors


# ── Includes ─────────────────────────────────────────────────────────────

def _include(spec, ctx, label, includes, chain, origin, refs, names, *, site, location,
             budget):
    """``(steps, errors)`` of one ``include`` entry (one copy of a ``count``).
    Errors in the included blueprint are reported on this entry."""
    try:
        name = substitute(spec.get("as"), ctx)
        if not isinstance(name, str) or not _AS_RE.match(name.strip()):
            raise RenderError("as is a name of letters, digits, - and _, like closet1.")
        name = name.strip()
        if name in names:
            raise RenderError(f"as {name} is used twice.")
        if spec.get("blueprint") in (None, ""):
            raise RenderError("blueprint is required: the slug of the blueprint to include.")
        slug = _text(spec["blueprint"], ctx, "blueprint")
        version = None
        if spec.get("version") not in (None, ""):
            version = substitute(spec["version"], ctx)
            if isinstance(version, str) and version.strip().isdecimal():
                version = int(version)
            if not _is_int(version) or version < 1:
                raise RenderError("version is a whole number from 1.")
        if slug in chain:
            raise RenderError(f"Includes go round: {' → '.join((*chain, slug))}.")
        if len(origin) >= MAX_DEPTH:
            raise RenderError(f"Includes nest at most {MAX_DEPTH} deep: "
                              f"{' → '.join((*chain, slug))}.")
        if includes is None:
            raise RenderError("An include is read when the blueprint is saved or deployed.")
        child = includes(slug, version)
        budget.child((child.slug, child.version), lambda: len(child.body or ""))
        try:
            body = load(child.body)
        except BlueprintError as exc:
            raise RenderError(f"{child.slug} v{child.version}: {exc}") from None
        params, problems = normalise_parameters(body["parameters"])
        if problems:
            raise RenderError(f"{child.slug} v{child.version}: {problems[0]['where']}: "
                              f"{problems[0]['message']}")
        values = _child_values(spec.get("values"), params, ctx, child)
    except RenderError as exc:
        return [], [{"where": label, "message": str(exc)}]
    names.add(name)
    here = (*origin, {"as": name, "slug": child.slug, "name": child.name,
                      "version": child.version})
    steps, problems = render(body, params, values, site=site, location=location,
                             includes=includes, chain=(*chain, slug), _origin=here,
                             _budget=budget)
    errors = [{"where": label,
               "message": f"{child.slug} v{child.version}: {e['where']}: {e['message']}"}
              for e in problems]
    for step in steps:
        step.where = f"{name}: {step.where}"
        _prefix_refs(step, name)
        if step.ref:
            if step.ref in refs:
                errors.append({"where": label, "message": f"ref {step.ref} is used twice."})
                continue
            refs[step.ref] = step.kind
    return steps, errors


def _prefix_refs(step: Step, name: str) -> None:
    """An included step's refs, as the including blueprint names them."""
    def p(ref):
        return f"{name}.{ref}"

    if step.ref:
        step.ref = p(step.ref)
    for fname, ftype in KINDS[step.kind].items():
        v = step.fields.get(fname)
        if v is None:
            continue
        if ftype.startswith("ref:") and isinstance(v, str):
            step.fields[fname] = p(v)
        elif ftype in ("end", "iface") and not v.get("existing"):
            v["device"] = p(v["device"])
        elif ftype.startswith("from:") and "ref" in v:
            v["ref"] = p(v["ref"])


def _child_values(raw, params, ctx, child) -> dict:
    """An include's ``values`` filled in from the including blueprint and
    checked against the included one's parameters; its defaults apply. An
    object parameter takes an object parameter of the including one."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise RenderError("values is a mapping of the included blueprint's settings.")
    by_name = {p["name"]: p for p in params}
    given, objects = {}, {}
    for k, v in raw.items():
        p = by_name.get(k)
        if p is None:
            raise RenderError(f"values.{k}: {child.slug} has no such setting.")
        if isinstance(v, (dict, list)):
            raise RenderError(f"values.{k} is one value.")
        if p["type"] == "object":
            m = _BARE_RE.match(v) if isinstance(v, str) else None
            obj = ctx.get(m.group(1)) if m else None
            if not isinstance(obj, dict) or not obj.get("id"):
                raise RenderError(f"values.{k}: pass an object setting, like {{{{ core }}}}.")
            if obj.get("type") != p["object"]:
                want = OBJECT_TYPES.get(p["object"], "object").lower()
                raise RenderError(f"values.{k}: {m.group(1)} is not a {want}.")
            objects[k] = obj
            given[k] = obj["id"]
        else:
            given[k] = substitute(v, ctx)
    values, errors = check_values(params, given)
    if errors:
        raise RenderError("; ".join(f"values.{k}: {msg}" for k, msg in errors.items()))
    values.update(objects)
    return values


def groups(steps: list[Step]) -> list[dict]:
    """The includes the steps came from, in order: ``{path, as, slug, name,
    version, depth, start, end}``, ``start``/``end`` the first and last step
    position of each (nested ones lie inside their parent's range)."""
    out: dict[str, dict] = {}
    for i, step in enumerate(steps):
        for d, o in enumerate(step.origin):
            path = ".".join(x["as"] for x in step.origin[:d + 1])
            g = out.get(path)
            if g is None:
                out[path] = {"path": path, "as": o["as"], "slug": o["slug"],
                             "name": o["name"], "version": o["version"], "depth": d + 1,
                             "start": i, "end": i}
            else:
                g["end"] = i
    return list(out.values())


def path_of(step: Step) -> str:
    """The include a step came from, as ``closet1.inner``; "" for the
    blueprint's own entries."""
    return ".".join(o["as"] for o in step.origin)


def _check_refs(kind, fields, refs):
    def need(ref, want, label):
        got = refs.get(ref)
        if got is None:
            raise RenderError(f"{label}: no earlier object has ref {ref}.")
        if got != want:
            raise RenderError(f"{label}: {ref} is a {got}, not a {want}.")

    for fname, ftype in KINDS[kind].items():
        v = fields.get(fname)
        if v is None:
            continue
        if ftype.startswith("ref:"):
            if not isinstance(v, dict):  # {existing: ...} is looked up later
                need(v, ftype[4:], fname)
        elif ftype in ("end", "iface"):
            if not v.get("existing"):
                need(v["device"], "device", f"{fname}.device")


_SAMPLE_ID = "00000000-0000-4000-8000-000000000000"
_RANGE_RE = re.compile(r"^\s*(\d{1,4})\s*-\s*(\d{1,4})\s*$")


def _flag(raw, ctx, label) -> bool:
    if isinstance(raw, bool):
        return raw
    v = substitute(raw, ctx)
    if isinstance(v, str) and v.lower() in ("true", "false"):
        return v.lower() == "true"
    if not isinstance(v, bool):
        raise RenderError(f"{label} is true or false.")
    return v


def _text(value, ctx, label) -> str:
    v = substitute(value, ctx)
    if v is None or isinstance(v, (dict, list, bool)) or not str(v).strip():
        raise RenderError(f"{label} is a name.")
    return str(v).strip()[:255]


def _render_existing(raw, ctx, label) -> dict:
    """``{existing: <name or object parameter>}`` in a ref field."""
    if set(raw) != {"existing"}:
        raise RenderError(f"{label} is a ref, or {{existing: <name>}}.")
    return {"existing": _text(raw["existing"], ctx, f"{label}.existing")}


def _render_existing_port(ftype, raw, ctx, label) -> dict:
    """``{existing: {device: <name>, port: <name>}}``: a port of a device
    already at the site."""
    if set(raw) != {"existing"}:
        raise RenderError(f"{label}: existing goes on its own.")
    keys = ("device", "port", "kind") if ftype == "end" else ("device", "name")
    out = _render_mapping(raw["existing"], ctx, f"{label}.existing", keys, keys[:2])
    if ftype == "end":
        out["kind"] = out.get("kind") or "interface"
        if out["kind"] not in PORT_KINDS:
            raise RenderError(f"{label}.kind is one of {', '.join(PORT_KINDS)}.")
    out["existing"] = True
    return out


def _is_uuid(text: str) -> bool:
    try:
        uuid.UUID(text)
    except ValueError:
        return False
    return True


def _is_network(text: str) -> bool:
    try:
        ipaddress.ip_network(text, strict=False)
    except ValueError:
        return False
    return "/" in text


def _render_from(kind, raw, ctx, refs) -> dict:
    """``from`` of a prefix, an address or a VLAN, as a plain dict:

    * prefix / ip: a ref of an earlier prefix, a CIDR or an object parameter
      (an existing prefix), or ``{existing: ...}``; a prefix also takes
      ``{status: <slug>}`` or ``{tag: <slug>}``, a parent at the site.
    * vlan: ``{group: <slug>}`` and/or ``{range: "100-199"}``.
    """
    if kind == "vlan":
        if not isinstance(raw, dict) or not raw or set(raw) - {"group", "range"}:
            raise RenderError('from is {group: <slug>} and/or {range: "100-199"}.')
        out = {}
        if "group" in raw:
            out["group"] = _text(raw["group"], ctx, "from.group")
        if "range" in raw:
            m = _RANGE_RE.match(str(substitute(raw["range"], ctx)))
            lo, hi = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
            if not m or not 1 <= lo <= hi <= 4094:
                raise RenderError('from.range is two VIDs from 1 to 4094, like "100-199".')
            out["range"] = [lo, hi]
        return out
    if isinstance(raw, dict):
        allowed = {"existing", "status", "tag"} if kind == "prefix" else {"existing"}
        if len(raw) != 1 or not set(raw) <= allowed:
            raise RenderError(f"from takes one of {', '.join(sorted(allowed))}.")
        (key, value), = raw.items()
        return {key: _text(value, ctx, f"from.{key}")}
    text = _text(raw, ctx, "from")
    if text in refs:
        if refs[text] != "prefix":
            raise RenderError(f"from: {text} is a {refs[text]}, not a prefix.")
        return {"ref": text}
    if _is_uuid(text) or _is_network(text):
        return {"existing": text}
    raise RenderError(f"from: no earlier prefix has ref {text}; give a ref, a CIDR "
                      "or {existing: ...}.")


def _check_one_of(kind, fields):
    pair = ONE_OF.get(kind)
    if pair:
        given, picked = (fields.get(k) not in (None, "") for k in pair)
        if given == picked:
            raise RenderError(f"Give {pair[0]} or from, not both." if given
                              else f"{pair[0]} is required, or from to pick one.")
    if kind == "prefix":
        if fields.get("from") and fields.get("length") is None:
            raise RenderError("length is required with from.")
        if fields.get("length") is not None and not fields.get("from"):
            raise RenderError("length goes with from.")
        n = fields.get("length")
        if n is not None and not 1 <= n <= 128:
            raise RenderError("length is from 1 to 128.")
    if kind == "ip" and fields.get("from") and fields.get("prefix"):
        raise RenderError("from already names the prefix; leave prefix out.")
    if kind == "vlan":
        group = (fields.get("from") or {}).get("group")
        if group and fields.get("group") and group != fields["group"]:
            raise RenderError("Give the group once: in from or in group.")


def summarise(steps: list[Step]) -> dict:
    out: dict = {}
    for s in steps:
        out[s.kind] = out.get(s.kind, 0) + 1
    return {k: out[k] for k in KINDS if k in out}


def summary_text(summary: dict) -> str:
    """``2 racks · 6 devices · 4 cables``."""
    parts = []
    for k in KINDS:
        n = summary.get(k)
        if n:
            one, many = KIND_LABELS[k]
            parts.append(f"{n} {one if n == 1 else many}")
    return " · ".join(parts)


def _sample(p: dict):
    """A value to count a blueprint's objects with when a parameter has no
    default."""
    t = p["type"]
    if t == "integer":
        return p.get("min") if p.get("min") is not None else 1
    if t == "boolean":
        return False
    if t == "choice":
        return p["choices"][0] if p.get("choices") else ""
    if t == "prefix":
        return "10.0.0.0/24"
    if t == "ip":
        return "10.0.0.1/24"
    if t == "object":
        # An id, so `from: "{{ parent }}"` reads as an existing object.
        return {"id": _SAMPLE_ID, "name": "sample", "slug": "sample", "type": p.get("object")}
    return "x"


def analyse(text: str, includes=None, chain: tuple = ()) -> dict:
    """What a body declares, for saving and for the editor's check:
    ``{parameters, summary, errors, warnings}``. ``summary`` counts the objects at the
    default values, included ones too. ``includes`` and ``chain`` are
    :func:`render`'s."""
    try:
        body = load(text)
    except BlueprintError as exc:
        return {"parameters": [], "summary": {}, "errors": [
            {"where": "body", "message": str(exc)}], "warnings": []}
    params, errors = normalise_parameters(body["parameters"])
    values = {p["name"]: (p["default"] if p["default"] is not None else _sample(p))
              for p in params}
    steps, render_errors = render(body, params, values,
                                  site={"id": "", "name": "SITE", "code": "SITE"},
                                  location={"id": "", "name": ""},
                                  includes=includes, chain=chain)
    errors += render_errors
    return {"parameters": params, "summary": summarise(steps), "errors": errors,
            "warnings": placement(body, params, steps)}


#: The grid of a floor plan that gives none (``FloorPlan``'s defaults).
DEFAULT_GRID = (24, 16)


def placement(body: dict, params: list[dict], steps: list[Step]) -> list[dict]:
    """What the body alone tells about places on a floor plan: a rack or a
    tray outside the plan, a rack where another one stands. Only for values
    that are written down or have a default; the review looks at the real
    sizes and at what is on the plan already (:mod:`blueprints.floor`)."""
    asked = {p["name"] for p in params if p["default"] is None}
    objects = body.get("objects") or []

    def written(step) -> dict | None:
        m = _WHERE_RE.match(step.where)
        return None if step.origin or not m else next(
            iter(objects[int(m.group(2)) - 1].values()))

    def known(step, *fields) -> bool:
        spec = written(step)
        if spec is None:
            return False
        named = {name for f in fields for m in _PLACEHOLDER_RE.finditer(str(spec.get(f)))
                 for name in re.findall(r"^\s*([a-z][a-z0-9_]*)", m.group(1))}
        return not named & asked

    grids = {s.ref: tuple(s.fields[f] or d for f, d in zip(
                 ("grid_width", "grid_height"), DEFAULT_GRID, strict=True))
             for s in steps if s.kind == "floor_plan" and s.ref
             and known(s, "grid_width", "grid_height")}
    out, taken = [], {}
    for s in steps:
        if s.kind not in ("tile", "tray") or not known(s, "x", "y", "step_x", "step_y", "points"):
            continue
        f = s.fields
        plan = f["floor_plan"]
        grid = grids.get(plan) if isinstance(plan, str) else None
        # A rack takes room from its corner on; a tray may run along the edge.
        past = [f["x"] < 0 or f["y"] < 0, *(
            [f["x"] >= grid[0], f["y"] >= grid[1]] if grid else [])] if s.kind == "tile" else [
            x < 0 or y < 0 or bool(grid and (x > grid[0] or y > grid[1]))
            for x, y in f["points"]]
        if any(past):
            size = f", which is {grid[0]} × {grid[1]} cells" if grid else ""
            out.append({"where": s.where, "message": f"Outside the floor plan{size}."})
        elif s.kind == "tile":
            # Two settings read alike here, and may pick two floor plans.
            key = (str(written(s).get("floor_plan")), str(plan), f["x"], f["y"])
            other = taken.setdefault(key, s)
            if other is not s:
                out.append({"where": s.where, "message":
                            f"On top of another rack, at {f['x']:g}, {f['y']:g}."})
    return out


_WHERE_RE = re.compile(r"^(objects)\[(\d+)\]|^parameters\.([a-z0-9_]+)", re.I)
_LINE_RE = re.compile(r"^Line (\d+):")


def line_of(text: str, error: dict) -> int | None:
    """The 1-based line an error from :func:`analyse` points at, for the
    editor: the line a YAML error names, else the line its entry starts on."""
    m = _LINE_RE.match(error.get("message") or "")
    if m:
        return int(m.group(1))
    m = _WHERE_RE.match(error.get("where") or "")
    if not m:
        return None
    try:
        root = safe_yaml.compose(text, max_bytes=4 * MAX_BODY, anchors=False)
    except yaml.YAMLError:
        return None
    if not isinstance(root, yaml.MappingNode):
        return None
    key = "objects" if m.group(1) else "parameters"
    for k, v in root.value:
        if getattr(k, "value", None) != key:
            continue
        if m.group(1) and isinstance(v, yaml.SequenceNode):
            i = int(m.group(2)) - 1
            if 0 <= i < len(v.value):
                return v.value[i].start_mark.line + 1
        if m.group(3) and isinstance(v, yaml.MappingNode):
            for pk, _pv in v.value:
                if getattr(pk, "value", None) == m.group(3):
                    return pk.start_mark.line + 1
        return k.start_mark.line + 1
    return None
