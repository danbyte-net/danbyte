"""What a Catalyst Center record says about a device, and how it compares.

Everything the controller sends is untrusted text, and any field may be
missing, null or of another type: it is read through :func:`text`, never
trusted to be there. One controller record is one or more :class:`Unit`, the
piece of hardware that is one device here: each member of a stack is its own.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from types import SimpleNamespace

from api import software_versions
from api.module_fit import port_key

from .models import CatalystFieldMap
from .servicenow_fields import _address, digest, identity, side

KEEP, TAKE, ASK = CatalystFieldMap.KEEP, CatalystFieldMap.TAKE, CatalystFieldMap.ASK

#: Compared field → (label, who is right unless the setup says otherwise).
FIELDS = {
    "name": ("Name", KEEP),
    "serial_number": ("Serial number", TAKE),
    "device_type": ("Model", TAKE),
    "software_version": ("Software version", TAKE),
    "site": ("Site", KEEP),
    "role": ("Role", KEEP),
    "primary_ip": ("Management address", KEEP),
    "stack": ("Stack", KEEP),
    "interfaces": ("Interfaces", KEEP),
    "modules": ("Modules", KEEP),
}

#: The kinds of device the setup offers. A record is in exactly one.
GROUPS = (
    ("access", "Access"),
    ("distribution", "Distribution"),
    ("core", "Core"),
    ("border", "Border routers"),
    ("wlc", "Wireless controllers"),
    ("ap", "Access points"),
    ("other", "Other"),
)
_ROLES = {"access": "access", "distribution": "distribution", "core": "core",
          "borderrouter": "border"}

NAME_LIMIT = 255
PORT_NAME_LIMIT = 64


def clean(value, limit: int = 255) -> str:
    """One bounded line without control characters. Markup stays: an interface
    described as ``<< uplink >>`` is common, and pages escape it."""
    line = "".join(
        c for c in str(value or "")[: limit * 4]
        if c in "\n\t" or unicodedata.category(c) not in ("Cc", "Cf", "Cs", "Co"))
    return " ".join(line.split())[:limit]


def text(row: dict, *names: str, limit: int = 255) -> str:
    """The first of ``names`` with a usable value, as clean text."""
    for name in names:
        value = row.get(name)
        if isinstance(value, bool) or value is None or isinstance(value, (dict, list)):
            continue
        found = clean(value, limit)
        if found and found.casefold() not in ("null", "none", "n/a"):
            return found
    return ""


def several(row: dict, *names: str) -> list[str]:
    """The values of a field that holds one value, a comma list or a list."""
    for name in names:
        value = row.get(name)
        if isinstance(value, str):
            value = re.split(r"[,;]", value)
        if isinstance(value, list):
            found = [clean(v) for v in value if isinstance(v, (str, int))]
            if any(found):
                return found
    return []


# ─── Sites ───────────────────────────────────────────────────────────────────


def site_row(row: dict) -> dict:
    """One area, building or floor, from the newer or the older call."""
    kind, address = text(row, "type"), text(row, "address")
    info = row.get("additionalInfo")
    for entry in info if isinstance(info, list) else []:
        attrs = entry.get("attributes") if isinstance(entry, dict) else None
        if isinstance(attrs, dict):
            kind = kind or text(attrs, "type")
            address = address or text(attrs, "address")
    path = text(row, "nameHierarchy", "siteNameHierarchy", "groupNameHierarchy", limit=1000)
    name = text(row, "name") or path.rsplit("/", 1)[-1]
    return {"id": text(row, "id", limit=64), "parent": text(row, "parentId", limit=64),
            "name": name, "path": path or name, "type": kind.casefold(), "address": address}


class SiteTree:
    """The controller's hierarchy: Global, areas, buildings, floors."""

    def __init__(self, rows: list[dict]):
        self.nodes = {r["id"]: r for r in rows if r.get("id") and r.get("name")}
        by_path = {r["path"]: r["id"] for r in self.nodes.values()}
        for r in self.nodes.values():
            # Older answers may leave the parent out; the path still has it.
            if r["parent"] not in self.nodes:
                above = r["path"].rpartition("/")[0]
                r["parent"] = by_path.get(above, "") if above else ""

    def is_root(self, node: dict) -> bool:
        return node["type"] == "global" or (
            not node["parent"] and node["path"].casefold() == "global")

    def chain(self, ext_id: str) -> list[str]:
        """The place and everything above it, nearest first."""
        out: list[str] = []
        while ext_id in self.nodes and ext_id not in out and len(out) < 30:
            out.append(ext_id)
            ext_id = self.nodes[ext_id]["parent"]
        return out

    def path(self, ext_id: str) -> str:
        """``Denmark / Aarhus / Building 2``, without Global."""
        node = self.nodes.get(ext_id)
        if node is None:
            return ""
        parts = [p for p in node["path"].split("/") if p.strip()]
        if len(parts) > 1 and parts[0].casefold() == "global":
            parts = parts[1:]
        return " / ".join(parts)

    def tops(self) -> list[str]:
        """The places right under Global: together they hold every device."""
        roots = {i for i, n in self.nodes.items() if self.is_root(n)}
        return [i for i, n in self.nodes.items()
                if i not in roots and (n["parent"] in roots or n["parent"] not in self.nodes)]

    def buildings(self) -> list[str]:
        return [i for i, n in self.nodes.items() if n["type"] == "building"]

    def places(self) -> list[dict]:
        """What can be a site: areas and buildings, by path."""
        return sorted((n for n in self.nodes.values()
                       if n["type"] != "floor" and not self.is_root(n)),
                      key=lambda n: n["path"].casefold())

    def below(self, ext_ids) -> list[str]:
        """Buildings and floors at or under any of ``ext_ids``, buildings first."""
        want = set(ext_ids)
        found = [i for i, n in self.nodes.items() if n["type"] in ("building", "floor")
                 and want.intersection(self.chain(i))]
        return sorted(found, key=lambda i: (self.nodes[i]["type"] != "building",
                                            self.nodes[i]["path"]))


# ─── Devices ─────────────────────────────────────────────────────────────────


def group_of(family: str, kind: str, role: str) -> str:
    about = f"{family} {kind}".casefold()
    if "unified ap" in about or "access point" in about or "accesspoint" in about:
        return "ap"
    if "wireless controller" in about or "wireless lan controller" in about:
        return "wlc"
    return _ROLES.get(re.sub(r"[\W_]+", "", role.casefold()), "other")


def reachable(said: str) -> str:
    """``yes`` or ``no`` as the controller last saw it, "" when it says
    neither."""
    said = said.casefold()
    if said.startswith(("unreach", "not reach")):
        return "no"
    return "yes" if said.startswith(("reach", "ping reach")) else ""


def device_row(row: dict) -> dict:
    """What is kept of a device record between reading and comparing."""
    ip = ""
    for name in ("managementIpAddress", "managementAddress", "dnsResolvedManagementAddress"):
        ip = ip or _address(text(row, name))
    family, kind, role = text(row, "family"), text(row, "type"), text(row, "role")
    name = text(row, "hostname", limit=NAME_LIMIT + 1)
    return {
        "id": text(row, "id", "instanceUuid", limit=64), "name": name,
        "serials": several(row, "serialNumber", "serialNumbers"),
        "models": several(row, "platformId", "platformIds"), "type": kind,
        "version": text(row, "softwareVersion", limit=64), "os": text(row, "softwareType"),
        "ip": ip, "family": family, "role": role, "group": group_of(family, kind, role),
        "status": text(row, "collectionStatus", "managementState"),
        "reach": reachable(text(row, "reachabilityStatus")),
        "mac": mac(text(row, "macAddress")),
        "cards": digest([text(row, "lineCardId", limit=4000), text(row, "lineCardCount")]),
    }


def member_rows(answer) -> list[dict]:
    """The members in a stack answer, those that are really there."""
    data = answer.get("response") if isinstance(answer, dict) else None
    found = data.get("stackSwitchInfo") if isinstance(data, dict) else None
    out = []
    for m in found if isinstance(found, list) else []:
        if not isinstance(m, dict) or not identity(text(m, "serialNumber")):
            continue
        if text(m, "role").upper() == "NOTMEMBER" or text(m, "state").upper() in (
            "PROVISIONED", "INVALID"
        ):
            continue
        out.append({"serial": text(m, "serialNumber"), "model": text(m, "platformId"),
                    "number": _int(m.get("stackMemberNumber"), 0, 255),
                    "priority": _int(m.get("switchPriority"), 0, 255),
                    "master": text(m, "role").upper() == "MASTER",
                    "mac": mac(text(m, "macAddress"))})
    return out


def _int(value, low: int, high: int) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if low <= number <= high else None


@dataclass
class Unit:
    """One piece of hardware."""

    ext_id: str
    name: str
    #: The controller's name of the whole; the same for every stack member.
    hostname: str
    serial: str
    model: str
    group: str
    ip: str = ""
    mac: str = ""
    version: str = ""
    os: str = ""
    family: str = ""
    role: str = ""
    status: str = ""
    #: ``yes``, ``no`` or "".
    reach: str = ""
    #: The controller's place it is assigned to, "" for none.
    place: str = ""
    #: Stack member number, 0 on its own.
    member: int = 0
    #: ``{"size", "priority", "master"}`` for a stack member.
    stack: dict | None = None
    ports: list[dict] = field(default_factory=list)
    #: Modules, power supplies and fans of the whole record.
    parts: list[dict] = field(default_factory=list)
    key: str = ""
    problem: str = ""


def units_of(d: dict, members: list[dict] | None) -> list[Unit]:
    """The hardware behind one controller record."""
    base = {"ext_id": d["id"], "hostname": d["name"], "group": d["group"],
            "version": d["version"], "os": d["os"], "family": d["family"], "role": d["role"],
            "status": d["status"], "reach": d.get("reach", "")}
    serials = [s for s in d["serials"] if identity(s)]
    models = [m for m in d["models"] if m]
    listed = members or []
    if len(listed) < 2 and len(serials) > 1:
        # No member details: the numbers follow the order of the list.
        listed = [{"serial": s, "model": models[i] if i < len(models) else models[-1]
                   if models else "", "number": None, "priority": None, "master": i == 0}
                  for i, s in enumerate(dict.fromkeys(serials))]
    if len(listed) < 2:
        return [Unit(name=d["name"], serial=serials[0] if serials else "",
                     model=models[0] if models else d["type"], ip=d["ip"],
                     mac=d.get("mac", ""), **base)]
    numbers = [m["number"] for m in listed]
    if None in numbers or 0 in numbers or len(set(numbers)) != len(numbers):
        numbers = list(range(1, len(listed) + 1))
    if not any(m["master"] for m in listed):
        listed = [{**m, "master": i == 0} for i, m in enumerate(listed)]
    out = []
    for m, number in zip(listed, numbers, strict=True):
        out.append(Unit(
            name=f"{d['name']}-{number}" if d["name"] else "", serial=m["serial"],
            model=m["model"] or (models[0] if models else d["type"]),
            ip=d["ip"] if m["master"] else "", mac=m.get("mac", ""), member=number,
            stack={"size": len(listed), "priority": m["priority"], "master": m["master"]},
            **base))
    return out


def give_keys(units: list[Unit]) -> None:
    """The serial number tells a device apart; the controller's own id when
    there is none, or when two records carry the same one."""
    doubled = Counter(identity(u.serial) for u in units if u.serial)
    for u in units:
        serial = identity(u.serial)
        if serial and doubled[serial] == 1:
            u.key = f"sn:{serial}"[:300]
            continue
        u.key = f"id:{u.ext_id}:{u.member}"
        if serial:
            u.problem = "Another device on the controller has the same serial number."


# ─── Interfaces ──────────────────────────────────────────────────────────────

#: Not ports of the device: placeholders and the insides of a stack.
_NOT_PORTS = re.compile(
    r"^(null|bluetooth|stacksub|stackport|stack|unrouted|control|async|voice|embedded|nvi|"
    r"cpp|capwap|service-?engine)", re.I)
_VIRTUAL = re.compile(r"^(vlan|loopback|tunnel|port-channel|bdi|nve|virtual)", re.I)
_MEMBER_PORT = re.compile(r"^[A-Za-z][A-Za-z-]*\s?(\d+)/\d+/\d+")
_MAC = re.compile(r"[0-9a-f]{12}")


def mac(value: str) -> str:
    raw = re.sub(r"[^0-9a-f]", "", (value or "").casefold())
    if not _MAC.fullmatch(raw) or raw in ("0" * 12, "f" * 12):
        return ""
    return ":".join(raw[i:i + 2] for i in range(0, 12, 2))


def port_row(row: dict) -> dict | None:
    """What is kept of an interface; None for one that is no port."""
    name = text(row, "portName", "name", limit=PORT_NAME_LIMIT + 1)
    device = text(row, "deviceId", limit=64)
    if not name or not device or len(name) > PORT_NAME_LIMIT or _NOT_PORTS.match(name):
        return None
    admin = text(row, "adminStatus").casefold()
    virtual = text(row, "interfaceType").casefold() == "virtual" or bool(_VIRTUAL.match(name))
    out = {"dev": device, "n": name}
    if value := text(row, "description"):
        out["d"] = value
    if value := mac(text(row, "macAddress")):
        out["m"] = value
    if value := _int(row.get("mtu"), 64, 65535):
        out["u"] = value
    if admin in ("up", "down"):
        out["e"] = admin == "up"
    if virtual:
        out["v"] = True
    return out


def share_ports(units: list[Unit], ports: list[dict]) -> None:
    """Give a record's ports to its hardware: ``Gi2/0/5`` is on member 2, and
    what belongs to the whole stack is on its active member."""
    seen: set[str] = set()
    main = next((u for u in units if u.stack is None or u.stack["master"]), units[0])
    by_number = {u.member: u for u in units if u.member}
    for p in ports:
        key = port_key(p["n"])
        if key in seen:  # one port under two spellings
            continue
        seen.add(key)
        m = _MEMBER_PORT.match(p["n"]) if by_number else None
        owner = by_number.get(int(m.group(1)), main) if m else main
        owner.ports.append({k: v for k, v in p.items() if k != "dev"})


_PORT_FIELDS = (("d", "description"), ("m", "mac_address"), ("u", "mtu"), ("e", "enabled"))


def port_changes(have: list[dict], ports: list[dict], rule: str) -> dict:
    """``{"add": [port], "set": [{"id", "name", "fields", "over"}]}``: ports
    the device lacks, and values to put on those it has. A blank here is
    filled; a value here is only written over (``over``) when the controller
    owns the interfaces, or somebody is asked."""
    index: dict[str, list[dict]] = {}
    for row in have:
        for name in {row["name"], row.get("snmp_name") or ""} - {""}:
            rows = index.setdefault(port_key(name), [])
            if row not in rows:
                rows.append(row)
    out = {"add": [], "set": []}
    for p in ports:
        rows = index.get(port_key(p["n"]), [])
        if not rows:
            out["add"].append(p)
            continue
        if len(rows) > 1:
            continue  # two of ours could be it: left alone
        fields, over = {}, False
        for short, name in _PORT_FIELDS:
            value = p.get(short)
            if value is None or value == "":
                continue
            ours = rows[0][name]
            if name == "mac_address":
                ours = mac(ours)
            if ours == value:
                continue
            blank = ours in ("", None)
            if not blank and rule == KEEP:
                continue
            fields[name] = value
            over = over or not blank
        if fields:
            out["set"].append({"id": str(rows[0]["id"]), "name": rows[0]["name"],
                               "fields": fields, "over": over})
    return out


def ports_label(changes: dict) -> str:
    parts = []
    for n, word in ((len(changes["add"]), "new"), (len(changes["set"]), "changed")):
        if n:
            parts.append(f"{n} {word}")
    return ", ".join(parts)


# ─── Both sides ──────────────────────────────────────────────────────────────

#: The columns :func:`device_sides` needs, as ``Device.values()`` names.
DEVICE_COLUMNS = (
    "id", "name", "serial_number", "site_id", "site__name", "device_type_id",
    "device_type__name", "device_type__model", "device_type__part_number",
    "device_type__copied_from_id", "role_id", "role__name", "primary_ip_id", "primary_ip__ip_address",
    "software_version", "software_version_source", "software_version_seen_at",
    "virtual_chassis_id", "virtual_chassis__name", "vc_position",
)
PORT_COLUMNS = ("id", "device_id", "name", "snmp_name", "description", "mac_address", "mtu",
                "enabled")


def device_sides(row: dict) -> dict:
    """Danbyte's current value per field, from a ``DEVICE_COLUMNS`` row."""
    stacked = row["virtual_chassis_id"] and row["vc_position"] is not None
    return {
        "name": side(row["name"]),
        "serial_number": side(row["serial_number"]),
        "device_type": side(row["device_type_id"], row["device_type__name"] or ""),
        "software_version": side(row["software_version"]),
        "site": side(row["site_id"], row["site__name"] or ""),
        "role": side(row["role_id"], row["role__name"] or ""),
        "primary_ip": side(str(row["primary_ip__ip_address"] or "").split("/")[0]),
        "stack": side(row["vc_position"],
                      f"{row['virtual_chassis__name']}, member {row['vc_position']}")
        if stacked else side(""),
    }


def version_fields(row: dict, version: str, now=None) -> dict:
    """What :func:`api.software_versions.record` writes for ``version``; empty
    when the shared rules leave the device's value alone - a person's own
    value is never replaced."""
    held = SimpleNamespace(**{f: row[f] for f in (
        "software_version", "software_version_source", "software_version_seen_at")})
    if software_versions._parts(held.software_version or "") == software_versions._parts(version):
        return {}  # 17.09.04a and 17.9.4a are one version
    changed = software_versions.record(held, version, "catalyst", now)
    return {f: getattr(held, f) for f in changed}


def compare(theirs: dict, row: dict, rules: dict, *, have=None, ports=None, modules=None,
            linking=False) -> list[dict]:
    """The fields that differ: ``{field, label, mode, danbyte, catalyst}``.

    ``mode``: ``fill`` (Danbyte has nothing), ``set`` (the controller's value
    is used) or ``choose``. A field Danbyte owns is left out, but offered
    while ``linking``; ``required`` tells the ones that must be decided."""
    ours_all, out = device_sides(row), []
    for name, (label, default) in FIELDS.items():
        rule = rules.get(name, default)
        if name == "interfaces":
            entry = _ports_entry(have or [], ports or [], rule, linking)
            if entry:
                out.append(entry)
            continue
        if name == "modules":
            out += modules or []  # catalyst_modules.Modules.entries
            continue
        their, our = theirs.get(name), ours_all[name]
        if not their or not their["value"] or _same(name, their["value"], our["value"]):
            continue
        if name == "device_type" and their["value"] == str(row["device_type__copied_from_id"]):
            continue  # a site's local copy of that type
        if name == "software_version" and not version_fields(row, their["value"]):
            continue
        entry = {"field": name, "label": label, "danbyte": our, "catalyst": their}
        if not our["value"]:
            entry["mode"] = "fill"
        elif rule == TAKE:
            entry["mode"] = "set"
        elif rule == ASK or linking:
            entry.update(mode="choose", required=rule == ASK)
        else:
            continue
        out.append(entry)
    return out


def _ports_entry(have, ports, rule, linking) -> dict | None:
    if not ports:
        return None
    changes = port_changes(have, ports, rule)
    if not changes["add"] and not changes["set"]:
        return None
    over = any(c["over"] for c in changes["set"])
    mark = digest([[p["n"] for p in changes["add"]],
                   [[c["name"], c["fields"]] for c in changes["set"]]])
    entry = {"field": "interfaces", "label": FIELDS["interfaces"][0],
             "danbyte": side(len(have) or "", f"{len(have)} interfaces"),
             "catalyst": side(mark, ports_label(changes), raw=mark), "mode": "fill"}
    if over and rule == TAKE:
        entry["mode"] = "set"
    elif over:
        entry.update(mode="choose", required=rule == ASK)
    return entry


def _same(name: str, a: str, b: str) -> bool:
    if name == "serial_number":
        return a.strip().casefold() == b.strip().casefold()
    return a == b


def without_kept(entries: list[dict], kept: dict) -> list[dict]:
    """Drop the differences settled for the controller's present value."""
    return [e for e in entries if kept.get(e["field"]) != e["catalyst"].get("raw")]


def needs_choice(entries: list[dict]) -> bool:
    return any(e.get("required") for e in entries)


def fingerprint(theirs: dict, ports: list[dict]) -> str:
    return digest([{f: s.get("raw", s["value"]) for f, s in theirs.items()}, ports])


def version_of(entries: list[dict]) -> str:
    """Changes when either side of any shown difference does."""
    return digest([[e["field"], e["mode"], e["danbyte"]["value"], e["catalyst"]["value"],
                    e["catalyst"].get("raw", "")] for e in entries])
