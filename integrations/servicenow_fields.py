"""What a ServiceNow record says about a device, and how it compares.

Everything a record holds is untrusted text: it is stripped of markup and
control characters and bounded in length before it is stored or shown.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import re
import unicodedata

from django.utils.html import strip_tags

from .models import ServiceNowFieldMap
from .servicenow_client import cell, valid_sys_id

KEEP, TAKE, MERGE = (
    ServiceNowFieldMap.KEEP, ServiceNowFieldMap.TAKE, ServiceNowFieldMap.MERGE,
)

#: Device field → (label, ServiceNow column it comes from).
FIELDS = {
    "name": ("Name", "name"),
    "serial_number": ("Serial number", "serial_number"),
    "asset_tag": ("Asset tag", "asset_tag"),
    "device_type": ("Device type", "model_id"),
    "site": ("Site", "location"),
    "primary_ip": ("Primary IP", "ip_address"),
    "description": ("Description", "short_description"),
}

#: Read from every CI table; one a table does not have is simply not returned.
CI_COLUMNS = (
    "sys_id", "sys_class_name", "name", "serial_number", "asset_tag", "model_id",
    "manufacturer", "location", "ip_address", "short_description",
    "install_status", "virtual",
)

#: ``cmdb_ci.install_status``: Retired and Absent.
GONE_STATUSES = frozenset({"7", "100"})

_LIMITS = {"name": 255, "serial_number": 255, "asset_tag": 128, "description": 4000}

#: What vendors, hypervisors and tired people type where a serial belongs.
_PLACEHOLDERS = frozenset({
    "na", "none", "null", "nil", "unknown", "notavailable", "notapplicable",
    "notspecified", "notset", "undefined", "default", "defaultstring", "tbd", "tba",
    "tobefilledbyoem", "oem", "empty", "blank", "missing", "noserial", "noserialnumber",
    "serialnumber", "serial", "systemserialnumber", "chassisserialnumber", "assettag",
    "noassettag", "noassetinformation", "test", "virtual", "invalid", "123456789",
    "1234567890", "0123456789", "12345678",
})


def clean(text, limit: int = 255, *, lines: bool = False) -> str:
    """Remote text made plain: no markup, no control characters, bounded."""
    text = strip_tags(str(text or "")[: limit * 4])
    text = "".join(
        c for c in text
        if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Co")
    )
    if lines:
        text = "\n".join(" ".join(line.split()) for line in text.splitlines()).strip()
    else:
        text = " ".join(text.split())
    return text[:limit]


def identity(text: str) -> str:
    """A serial or asset tag as it is compared; "" for a placeholder."""
    text = " ".join((text or "").split()).casefold()
    squashed = re.sub(r"[^0-9a-z]", "", text)
    if not squashed or squashed in _PLACEHOLDERS:
        return ""
    if len(set(squashed)) == 1 and (squashed[0] in "0x" or len(squashed) > 4):
        return ""  # "0", "0000", "xxx", "11111"; "111" may be a real tag
    return text


class Record:
    """One CI row, cleaned."""

    __slots__ = ("sys_id", "table", "kind", "name", "serial_number", "asset_tag",
                 "description", "ip", "location", "location_name", "model",
                 "model_name", "manufacturer", "status", "status_name", "virtual",
                 "too_long", "extra")

    def __init__(self, row: dict, table: str, extra=()):
        self.table = table
        #: ``(value, shown)`` of the columns that go into custom fields.
        self.extra = {name: cell(row, name) for name in extra}
        self.sys_id = cell(row, "sys_id")[0]
        self.kind = clean(cell(row, "sys_class_name")[1], 100)
        self.too_long = ""
        for field in ("name", "serial_number", "asset_tag", "description"):
            limit, column = _LIMITS[field], FIELDS[field][1]
            text = clean(cell(row, column)[1], limit + 1, lines=field == "description")
            if len(text) > limit:
                if field != "description":
                    # A cut name or serial would be another name or serial.
                    self.too_long = self.too_long or FIELDS[field][0]
                    text = ""
                text = text[:limit]
            setattr(self, field, text)
        if not identity(self.serial_number):
            self.serial_number = ""
        if not identity(self.asset_tag):
            self.asset_tag = ""
        self.ip = _address(cell(row, "ip_address")[0])
        self.location, self.location_name = _reference(row, "location")
        self.model, self.model_name = _reference(row, "model_id")
        self.manufacturer = _reference(row, "manufacturer")[1]
        self.status, shown = cell(row, "install_status")
        self.status_name = clean(shown, 60)
        self.virtual = cell(row, "virtual")[0].lower() in ("true", "1")


def _reference(row, name) -> tuple[str, str]:
    """``(sys_id or "", shown name)``. A record the account may not read still
    arrives with its shown name."""
    value, shown = cell(row, name)
    shown = clean(shown)
    if not valid_sys_id(value):
        value = ""
    return value, "" if shown == value else shown


def _address(text: str) -> str:
    try:
        addr = ipaddress.ip_address((text or "").strip())
    except ValueError:
        return ""
    if addr.is_loopback or addr.is_link_local or addr.is_unspecified or addr.is_multicast:
        return ""
    return str(addr)


# ─── Danbyte's side ──────────────────────────────────────────────────────────

#: The columns :func:`device_sides` needs, as ``Device.values()`` names.
DEVICE_COLUMNS = (
    "id", "name", "serial_number", "asset_tag", "description", "site_id", "site__name",
    "device_type_id", "device_type__name", "primary_ip_id", "primary_ip__ip_address",
    "custom_fields",
)

#: Key prefix of a custom field among the compared fields.
CF_PREFIX = "cf:"
#: Key prefix of a tag column (``tag:<column>``) among the compared fields.
TAG_PREFIX = "tag:"


def side(value, label=None, raw=None, field=None) -> dict:
    """One side of a comparison. ``raw`` is what ServiceNow itself sent, so a
    remembered choice holds until that changes - not until a mapping does.
    ``field`` names a custom field on ServiceNow's side."""
    out = {"value": str(value or ""), "label": str(label if label is not None else value or "")}
    if raw is not None:
        out["raw"] = str(raw)
    if field is not None:
        out["field"] = str(field)
    return out


def cf_text(value) -> str:
    """A stored custom-field value as it is compared."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return ", ".join(map(str, value))
    return str(value)


def device_sides(row: dict) -> dict:
    """Danbyte's current value per field, from a ``DEVICE_COLUMNS`` row."""
    return {
        "name": side(row["name"]),
        "serial_number": side(row["serial_number"]),
        "asset_tag": side(row["asset_tag"]),
        "description": side(row["description"]),
        "site": side(row["site_id"], row["site__name"] or ""),
        "device_type": side(row["device_type_id"], row["device_type__name"] or ""),
        "primary_ip": side(str(row["primary_ip__ip_address"] or "").split("/")[0]),
        **{f"{CF_PREFIX}{k}": side(cf_text(v))
           for k, v in (row.get("custom_fields") or {}).items()},
    }


def _same(field: str, a: str, b: str) -> bool:
    if field in ("serial_number", "asset_tag") or field.startswith(TAG_PREFIX):
        return a.strip().casefold() == b.strip().casefold()
    if field == "description":
        return " ".join(a.split()) == " ".join(b.split())
    return a == b


def compare(theirs: dict, ours: dict, rules: dict, *, linking=False) -> list[dict]:
    """The fields that differ, in order: ``{field, label, mode, danbyte,
    servicenow}``.

    ``mode``: ``fill`` (Danbyte has nothing), ``set`` (ServiceNow's value is
    used) or ``choose``. A field that keeps Danbyte's value is left out - but
    offered while ``linking``, where the operator decides per field;
    ``required`` tells the ones that must be decided.
    """
    labels = {f: label for f, (label, _column) in FIELDS.items()}
    labels.update({f: s.get("field") or f.partition(":")[2]
                   for f, s in theirs.items() if f.startswith((CF_PREFIX, TAG_PREFIX))})
    out = []
    for field, label in labels.items():
        their, our = theirs.get(field), ours.get(field) or side("")
        if not their or not their["value"] or _same(field, their["value"], our["value"]):
            continue
        entry = {"field": field, "label": label, "danbyte": our, "servicenow": their}
        rule = rules.get(field, KEEP)
        if not our["value"]:
            entry["mode"] = "fill"
        elif rule == TAKE:
            entry["mode"] = "set"
        elif rule == MERGE or linking:
            entry["mode"] = "choose"
            entry["required"] = rule == MERGE
        else:
            continue
        out.append(entry)
    return out


def without_kept(entries: list[dict], kept: dict) -> list[dict]:
    """Drop the differences already settled for ServiceNow's present value."""
    return [e for e in entries if kept.get(e["field"]) != e["servicenow"].get("raw")]


def needs_choice(entries: list[dict]) -> bool:
    return any(e.get("required") for e in entries)


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def fingerprint(theirs: dict) -> str:
    return digest({f: s.get("raw", s["value"]) for f, s in theirs.items()})


def version(entries: list[dict]) -> str:
    """Changes when either side of any shown difference does."""
    return digest([
        [e["field"], e["mode"], e["danbyte"]["value"],
         e["servicenow"]["value"], e["servicenow"].get("raw", "")]
        for e in entries
    ])


# ─── Device types ────────────────────────────────────────────────────────────

_COMPANY_WORDS = frozenset({
    "inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "limited",
    "llc", "gmbh", "ag", "as", "ab", "sa", "bv", "plc", "systems", "technologies",
    "technology", "networks", "international", "group",
})


#: A Catalyst 9000 ordering code's end: the licence it was bought with, or
#: an access point's regulatory domain. The hardware is the part before it.
#: Older ranges are left alone: a C6509-E is not a C6509.
_CATALYST_ORDER = re.compile(r"^(C9\d{3}[0-9A-Z]*(?:-[0-9A-Z]+)*)-(?:10)?[AE]$", re.IGNORECASE)


def _hardware(text: str) -> str:
    """``C9300-48P-A`` → ``C9300-48P``; "" when there is no such ending."""
    m = _CATALYST_ORDER.match((text or "").strip().rstrip("="))
    return m[1] if m else ""


def _squash(text: str) -> str:
    return re.sub(r"[\W_]+", "", (text or "").casefold())


def _company(text: str) -> str:
    words = re.findall(r"\w+", (text or "").casefold())
    kept = [w for i, w in enumerate(words) if i == 0 or w not in _COMPANY_WORDS]
    return "".join(kept)


class TypeIndex:
    """The tenant's device types by manufacturer and part number or model."""

    def __init__(self, tenant):
        from api.models import DeviceType
        from core.effective_settings import separation_enabled

        self.labels: dict[str, str] = {}
        self._parts: dict[tuple, set] = {}
        self._models: dict[tuple, set] = {}
        # A site's local copy shares its origin's part number: the origin is
        # the match, or every copy would make the part number ambiguous.
        qs = DeviceType.objects.filter(tenant=tenant, copied_from__isnull=True)
        if separation_enabled(tenant):
            qs = qs.filter(owning_site=None)  # another site's type is not offered
        for pk, name, model, part, maker in qs.values_list(
            "id", "name", "model", "part_number", "manufacturer__name"
        ):
            pk = str(pk)
            self.labels[pk] = name
            company = _company(maker or "")
            for text in {model, name}:
                for key in self._names(text, maker or ""):
                    self._models.setdefault((company, key), set()).add(pk)
                    self._models.setdefault(("", key), set()).add(pk)
            if _squash(part):
                self._parts.setdefault((company, _squash(part)), set()).add(pk)

    @staticmethod
    def _names(text: str, maker: str) -> set[str]:
        """A model name with and without the maker in front."""
        words = (text or "").split()
        found = {_squash(text)}
        for n in range(1, len(words)):
            if maker and _company(" ".join(words[:n])) == _company(maker):
                found.add(_squash(" ".join(words[n:])))
        return found - {""}

    def match(self, manufacturer: str, texts) -> str | None:
        """The one type with this maker and part number, else with this maker
        and model name. Without a maker the model name must be unique. A
        Cisco ordering code whose own type isn't there is its hardware's."""
        texts = [t for t in texts if t]
        found = self._match(manufacturer, texts)
        if found is None and _company(manufacturer) in ("", "cisco"):
            short = [h for h in map(_hardware, texts) if h]
            found = self._match(manufacturer, short) if short else None
        return found

    def _match(self, manufacturer: str, texts) -> str | None:
        company = _company(manufacturer)
        keys = set().union(*(self._names(t, manufacturer) for t in texts if t))
        tables = (self._parts, self._models) if company else (self._models,)
        for table in tables:
            hits = set().union(*(table.get((company, k), ()) for k in keys))
            if hits:
                return hits.pop() if len(hits) == 1 else None
        return None
