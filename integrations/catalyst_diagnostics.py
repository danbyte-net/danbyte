"""What a tester can send along with a report: how the controller answered,
without anything it said about the network.

:class:`CallLog` sits in the client. It keeps the calls made with their status
and time, and per call the *names and types* of the fields in the answers -
never their values. Only fields with a fixed vocabulary (a role, a state) are
counted by value. :func:`report` puts it together with counts and reasons, and
then takes out whatever equals or holds a name, address or serial number the
connection knows about.
"""
from __future__ import annotations

import ipaddress
import json
import re
import time
from collections import Counter, deque

#: Objects of one answer whose fields are looked at.
SAMPLE = 200
RECENT = 60
MAX_FIELDS = 300

#: Field names in Cisco's published definitions, for the calls we make.
DOCUMENTED = {
    "dnac-release": """version response corePackages packages name installedVersion
        systemVersion supportedDirectUpdates tenantId""",
    "network-device": """response version reachabilityFailureReason reachabilityStatus series
        snmpContact snmpLocation tagCount tunnelUdpPort uptimeSeconds waasDeviceMode serialNumber
        lastUpdateTime macAddress upTime deviceSupportLevel hostname type memorySize family
        errorCode softwareType softwareVersion description roleSource location role
        collectionInterval inventoryStatusDetail apEthernetMacAddress apManagerInterfaceIp
        associatedWlcIp bootDateTime collectionStatus errorDescription interfaceCount lastUpdated
        lineCardCount lineCardId locationName managedAtleastOnce managementIpAddress platformId
        managementState pendingSyncRequestsCount reasonsForDeviceResync
        reasonsForPendingSyncRequests syncRequestedByApp lastManagedResyncReasons
        dnsResolvedManagementAddress lastDeviceResyncStartTime instanceTenantId instanceUuid id""",
    "network-device/count": "response version count",
    "network-device/{id}/stack": """response version deviceId stackPortInfo stackSwitchInfo
        svlSwitchInfo entPhysicalIndex hwPriority macAddress numNextReload platformId role
        serialNumber softwareImage stackMemberNumber state switchPriority isSynchOk linkActive
        linkOk name neighborPort nrLinkOkChanges stackCableLengthInfo stackPortOperStatusInfo
        switchPort dadProtocol dadRecoveryReloadEnabled domainNumber inDadRecoveryMode
        swVirtualStatus switchMembers bandwidth svlMemberEndPoints svlMemberNumber
        svlMemberPepSettings""",
    "network-device/{id}/equipment": """response version operationalStateCode productId
        serialNumber vendorEquipmentType description instanceUuid name manufacturer type""",
    "network-device/module": """response version assemblyNumber assemblyRevision attributeInfo
        containmentEntity description entityPhysicalIndex id isFieldReplaceable
        isReportingAlarmsAllowed manufacturer moduleIndex name operationalStateCode partNumber
        serialNumber vendorEquipmentType""",
    "interface": """response version addresses address ipAddress ipMask isInverseMask type
        adminStatus className description name deviceId duplex id ifIndex instanceTenantId
        instanceUuid interfaceType ipv4Address ipv4Mask isisSupport lastOutgoingPacketTime
        lastIncomingPacketTime lastUpdated macAddress mappedPhysicalInterfaceId
        mappedPhysicalInterfaceName mediaType mtu nativeVlanId ospfSupport pid portMode portName
        portType serialNo series speed status vlanId voiceVlan""",
    "interface/count": "response version count",
    "sites": """response version nameHierarchy name latitude longitude address country
        floorNumber rfModel width length height unitsOfMeasure type id parentId
        siteHierarchyId""",
    "networkDevices/assignedToSite": """response version deviceId siteId siteNameHierarchy
        siteType""",
    "site": """response version parentId name additionalInfo nameSpace attributes type address
        country latitude longitude addressInheritedFrom siteHierarchy siteNameHierarchy
        instanceTenantId id groupTypeList groupHierarchy groupNameHierarchy""",
    "membership/{id}": "response version site device siteId",
}
DOCUMENTED = {k: frozenset(v.split()) for k, v in DOCUMENTED.items()}
#: A member of a site is a device.
DOCUMENTED["membership/{id}"] |= DOCUMENTED["network-device"] | DOCUMENTED["site"]

#: Fields with a fixed vocabulary, counted by value.
VOCABULARY = frozenset({
    "role", "roleSource", "family", "type", "siteType", "state", "softwareType", "adminStatus",
    "interfaceType", "portType", "portMode", "collectionStatus", "reachabilityStatus",
    "deviceSupportLevel", "managementState", "status",
})
#: Cisco's own words, kept even where a floor is named "Floor 1".
WORDS = frozenset("""
    global area building floor access core distribution unknown auto manual up down managed
    unmanaged reachable unreachable supported unsupported limited physical virtual trunk routed
    master member standby ready notmember provisioned border router routers switches hubs
""".split())
_WORDS = re.compile(r"[A-Za-z][A-Za-z +/_-]{0,39}")
#: An undocumented name is shown only when it reads like a field name.
_CAMEL = re.compile(r"[a-z]+(?:[A-Z][a-z]+)+")
#: Fields that may hold several values in one string.
_LISTS = frozenset({"serialNumber", "platformId"})


def _short(template: str) -> str:
    return re.sub(r"^/dna/(intent|system)/api/v\d+/", "", template)


def _type(value, name: str = "") -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, list):
        return "list" if value else "empty list"
    if isinstance(value, dict):
        return "object"
    if not str(value).strip():
        return "empty string"
    if name in _LISTS and "," in str(value):
        return "string, comma list"
    return "string"


class CallLog:
    """What one pass asked and how it was answered. No values. Another
    integration sets its own field names and vocabulary."""

    documented = DOCUMENTED
    vocabulary = VOCABULARY
    #: An undocumented name of this form is shown.
    name_form = _CAMEL
    type_of = staticmethod(_type)

    def __init__(self, stored: dict | None = None):
        stored = stored or {}
        self.began = time.monotonic()
        self.calls: dict[str, dict] = {k: dict(v) for k, v in (stored.get("calls") or {}).items()}
        self.recent: deque = deque(stored.get("recent") or [], maxlen=RECENT)
        self.fields: dict[str, dict] = {
            k: {f: Counter(t) for f, t in v.items()}
            for k, v in (stored.get("fields") or {}).items()}
        self.words: dict[str, Counter] = {
            k: Counter(v) for k, v in (stored.get("values") or {}).items()}
        self.notes: Counter = Counter(stored.get("notes") or {})

    def call(self, method: str, template: str, status, seconds: float) -> None:
        row = self.calls.setdefault(
            f"{method} {template}", {"calls": 0, "statuses": {}, "ms": 0, "slowest_ms": 0,
                                     "rows": 0, "odd_rows": 0})
        ms = int(seconds * 1000)
        row["calls"] += 1
        row["ms"] += ms
        row["slowest_ms"] = max(row["slowest_ms"], ms)
        row["statuses"][str(status)] = row["statuses"].get(str(status), 0) + 1
        self.recent.append({"at_s": round(time.monotonic() - self.began, 1),
                            "call": f"{method} {template}", "status": status, "ms": ms})

    def rows(self, template: str, n: int, odd: int = 0) -> None:
        row = self.calls.get(f"GET {template}")
        if row is not None:
            row["rows"] += n
            row["odd_rows"] += odd

    def note(self, what: str) -> None:
        self.notes[what] += 1

    def answer(self, template: str, data) -> None:
        """Record the shape of one answer."""
        call = _short(template)
        seen = self.fields.setdefault(call, {})
        self._shape(seen, self.documented.get(call, frozenset()), "", data, call)

    def _shape(self, seen, known, where, value, call) -> None:
        if isinstance(value, list):
            for item in value[:SAMPLE]:
                if isinstance(item, (dict, list)):
                    self._shape(seen, known, f"{where}[]", item, call)
                else:
                    self._count(seen, f"{where}[]", self.type_of(item))
            return
        if not isinstance(value, dict):
            self._count(seen, where or "(answer)", self.type_of(value))
            return
        for name, inner in value.items():
            if name not in known and not self.name_form.fullmatch(str(name)[:60]):
                # It may be a value used as a key, a host name for one.
                self._count(seen, f"{where}.(other name)", self.type_of(inner))
                continue
            path = f"{where}.{name}" if where else str(name)
            self._count(seen, path, self.type_of(inner, name))
            if name in self.vocabulary and isinstance(inner, str):
                word = inner if _WORDS.fullmatch(inner) else "(other)"
                words = self.words.setdefault(f"{call}: {name}", Counter())
                if word in words or len(words) < 40:
                    words[word] += 1
            if name in known and isinstance(inner, (dict, list)):
                self._shape(seen, known, path, inner, call)

    @staticmethod
    def _count(seen, path, kind) -> None:
        if path in seen or len(seen) < MAX_FIELDS:
            seen.setdefault(path, Counter())[kind] += 1

    def dump(self) -> dict:
        return {
            "calls": self.calls, "recent": list(self.recent),
            "fields": {k: {f: dict(t) for f, t in v.items()} for k, v in self.fields.items()},
            "values": {k: dict(v) for k, v in self.words.items()},
            "notes": dict(self.notes),
        }


def surprises(log: dict) -> dict:
    """Per call: field names Cisco does not document, and the main ones it
    does that never came."""
    expected = {
        "network-device": ("id", "hostname", "managementIpAddress", "serialNumber", "platformId",
                           "softwareVersion", "family", "role"),
        "interface": ("deviceId", "portName", "adminStatus", "macAddress", "interfaceType"),
        "sites": ("id", "parentId", "name", "type"),
        "site": ("id", "parentId", "name", "additionalInfo"),
        "networkDevices/assignedToSite": ("deviceId", "siteId"),
        "network-device/{id}/stack": ("stackSwitchInfo",),
        "network-device/{id}/equipment": ("productId", "serialNumber", "name"),
        "network-device/module": ("partNumber", "serialNumber", "name"),
    }
    out = {}
    for call, fields in (log.get("fields") or {}).items():
        names = {p.rsplit(".", 1)[-1].removesuffix("[]") for p in fields}
        extra = sorted(n for n in names if n and n not in DOCUMENTED.get(call, ())
                       and not n.startswith("("))
        rows = any(".id" in p or "[]" in p for p in fields)
        lost = [n for n in expected.get(call, ()) if n not in names] if rows else []
        if extra or lost:
            out[call] = {"undocumented": extra, "missing": lost}
    return out


# ─── The file ────────────────────────────────────────────────────────────────

#: Reasons are sentences of ours that may quote a name or an address.
_QUOTED = re.compile(
    r"\b(?:\d{1,3}\.){3}\d{1,3}\b|\b[0-9a-fA-F]{0,4}(?::[0-9a-fA-F]{0,4}){2,7}\b")
_TIME = re.compile(r"\d{4}-\d\d-\d\dT[\d:.]+(?:\+\d\d:\d\d|Z)?")
REMOVED = "[removed]"


def _known_values(conn) -> set[str]:
    """Everything about the network the connection's rows hold."""
    from .models import CatalystChange

    out: set[str] = {conn.name, conn.address, conn.address.rsplit(":", 1)[0],
                     (conn.credentials or {}).get("username", ""),
                     (conn.credentials or {}).get("password", "")}
    for key, name, device, serial in conn.links.values_list(
        "key", "name", "device__name", "device__serial_number"
    ).iterator():
        out |= {key.partition(":")[2], name, device or "", serial or ""}
    for key, name, detail in CatalystChange.objects.filter(connection=conn).values_list(
        "key", "name", "detail"
    ).iterator():
        out |= {key.partition(":")[2], name}
        info = (detail or {}).get("info") or {}
        out |= {info.get("location", ""), info.get("hostname", "")}
        values = (detail or {}).get("values") or {}
        for field in ("name", "serial_number", "primary_ip", "site"):
            side = values.get(field) or {}
            out |= {side.get("value", ""), side.get("label", "")}
    for name, site in conn.site_maps.values_list("name", "site__name"):
        out |= {name, site or ""}
    names = set(out)
    for name in names:
        out |= {part for part in re.split(r"[/ ]", name or "") if len(part) > 3}
        if "." in (name or ""):
            out.add(name.partition(".")[0])
    return {v.casefold() for v in out if v and len(v) > 2} - WORDS


def _is_address(text: str) -> bool:
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return False
    return True


def scrub(value, known: set[str], keep: frozenset[str]):
    """``value`` without any string that is, or as a word contains, a known
    value. ``keep`` are our own words and Cisco's field names."""
    if isinstance(value, dict):
        return {scrub(k, known, keep): scrub(v, known, keep) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub(v, known, keep) for v in value]
    if not isinstance(value, str) or value in keep or _TIME.fullmatch(value):
        return value
    folded = value.casefold()
    if folded in known or _is_address(value):
        return REMOVED
    value = _QUOTED.sub(REMOVED, value)
    parts = re.split(r"([^\w.-]+)", value)
    if any(p.casefold() in known and p not in keep for p in parts):
        value = "".join(REMOVED if p.casefold() in known and p not in keep else p for p in parts)
    return value


def report(conn) -> dict:
    """The diagnostics file of one connection."""
    from danbyte import __version__ as danbyte_version

    from .catalyst_fields import GROUPS

    stored = conn.diagnostics or {}
    body = {
        "file": "Danbyte Catalyst Center diagnostics", "format": 1,
        "danbyte_version": danbyte_version,
        "controller_version": conn.version or "unknown",
        "settings": {
            "verify_certificate": conn.verify_ssl, "mode": conn.sync_mode,
            "port": "other" if re.search(r":\d+$", conn.address) else "443",
            "address_is_ip": _is_address(conn.address.rsplit(":", 1)[0].strip("[]")),
            "kinds": [g["key"] for g in conn.groups or [] if g.get("key") in dict(GROUPS)],
            "read_interfaces": conn.read_interfaces, "read_modules": conn.read_modules,
            "sites_mapped": conn.site_maps.count(),
        },
        "last_test": {
            "at": conn.last_test_at.isoformat() if conn.last_test_at else None,
            "status": conn.last_test_status or "never",
            "checks": [{k: c.get(k) for k in ("key", "status", "rows")}
                       for c in conn.last_test_checks or []],
        },
        "runs": [
            {"started_at": r.started_at.isoformat(), "state": r.state,
             "seconds": round((r.finished_at - r.started_at).total_seconds())
             if r.finished_at else None, "counts": r.counts}
            for r in conn.runs.order_by("-started_at")[:10]
        ],
        "in_danbyte": {
            "linked": conn.links.filter(device__isnull=False).count(),
            "missing": conn.links.filter(missing_since__isnull=False).count(),
            "in_review": dict(Counter(conn.changes.values_list("kind", flat=True))),
            "could_not_apply": conn.changes.exclude(error="").count(),
        },
        "models_without_a_type": [
            {"model": m.get("model"), "count": m.get("count"), "kind": m.get("kind", "device")}
            for m in (conn.unmatched_models or [])[:100]],
    }
    for part in ("test", "preview", "run"):
        if stored.get(part):
            log = stored[part].get("log") or {}
            body[part] = {**stored[part], "log": log, "surprises": surprises(log)}
    # The release (2.3.7.9) reads like an address; its form was checked.
    keep = frozenset().union(*DOCUMENTED.values(), {conn.version}) | _own_words(body)
    out = scrub(body, _known_values(conn), keep)
    # Last look: whatever is left must not hold the login.
    text = json.dumps(out)
    for secret in (conn.credentials or {}).values():
        if isinstance(secret, str) and len(secret) > 2 and secret not in keep:
            text = text.replace(json.dumps(secret)[1:-1], REMOVED)
    return json.loads(text)


def _own_words(body) -> frozenset[str]:
    """The keys of the file itself, down to the parts that came from outside."""
    out: set[str] = set()

    def walk(node, depth=0):
        if isinstance(node, dict) and depth < 3:
            for key, inner in node.items():
                out.add(key)
                walk(inner, depth + 1)
        elif isinstance(node, list):
            for item in node:
                walk(item, depth)

    walk({k: v for k, v in body.items() if k not in ("test", "preview", "run")})
    out |= {"log", "calls", "recent", "fields", "values", "notes", "surprises", "statuses", "ms",
            "slowest_ms", "rows", "odd_rows", "status", "call", "at_s", "undocumented", "missing",
            "counts", "skipped", "notes_read", "test", "preview", "run", "ok", "partial", "failed"}
    return frozenset(out)
