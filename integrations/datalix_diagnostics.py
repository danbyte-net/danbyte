"""What somebody can send along with a report about the Datalix sync: how the
API answered, by field names and types. No values, so no names, addresses or
keys. Built on what the Catalyst Center import does.
"""
from __future__ import annotations

import ipaddress
import json
import re
from collections import Counter

from django.utils import timezone

from . import catalyst_diagnostics as base

_SERVICE = """id created_on delete_at deletedone expire_at name preorder price productdisplay
    sortorder maintenance groupid lockticket phase starts_on ends_on ip fav renew addons locked
    daysleft autorenew productid lockreason attacknotify autorenewtry autorenewpayment"""

#: Field names in the published description and on a real account, for the
#: calls we make.
DOCUMENTED = {k: frozenset(v.split()) for k, v in {
    "/service/list": _SERVICE,
    "/service/{id}": f"""display product service {_SERVICE} backup backupfiles cron firewall
        hardware ip livedata novnc traffic additionaltraffic cores disk hostname customhostname
        trafficlimitreached installstuck installticket mac memory nodeid os packet proxmoxid
        password serviceid status migration maintenanceid uplink user window markmaintenance
        subject text percent bytes rate iso node port user files renew rescue ostype cluster
        upgrade cputype ddoslog keylist sshkeys settings isomount location nodelock logindata
        extradisk maxuplink portblock bucketlist loginplesk mitigation backupslots clusterinfo
        statusreason actionbuttons passwordreset configchanged trafficnotify customisomount
        canunlockports cputypeoverride portunlockreason portunlockticket portunlockpending
        plannedmaintenance""",
    "/service/{id}/ip": """ipv4 ipv6 gw ip netmask rdns subnetid protstatus nullroute active
        since locked firstip subnet note tenantos""",
    "/kvmserver/packet/{id}": """id line cores memory disk uplink ipv4 ipv6 active price
        displayname ghzbase ghzturbo traffic discount firstpayment discountedprice location
        locationname country countrycode city backupslots cluster cputype sale default mindays
        upgrade nodetype waitlist extradisk memorytype mitigation protection dynamicstock
        resellerdiscount""",
    "/dedicated/packet/{id}": """data optionsram optionsdiskmaxdisk optionsdiskdefault
        optionsdiskextra optionsusbmax optionsusblist optionsuplink optionscommit location
        country countrycode city locationstring locationname mitigation""",
}.items()}

#: What the sync can't do without.
NEEDED = {
    "/service/list": ("id", "name", "productdisplay", "expire_at"),
    "/service/{id}": ("product", "cores", "memory", "disk", "hostname", "status", "packet"),
    "/service/{id}/ip": ("ipv4", "ipv6"),
}

_FORMS = (
    ("number as text", re.compile(r"-?\d+(\.\d+)?")),
    ("uuid", re.compile(r"(?i)[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")),
    ("hardware address", re.compile(r"(?i)[0-9a-f]{2}([:-][0-9a-f]{2}){5}")),
    ("time as text", re.compile(r"\d{4}-\d\d-\d\d[T ].*")),
    ('the word "null"', re.compile("null")),
)


def _type(value, name: str = "") -> str:
    """The type, and for text also what it looks like: the description shows
    many numbers as text, and an address where a mask is meant."""
    from .datalix_client import HIDDEN

    if value is HIDDEN:
        return "not read"
    if not isinstance(value, str) or not value.strip():
        return base._type(value)
    for label, form in _FORMS:
        if form.fullmatch(value):
            return label
    try:
        ipaddress.ip_address(value)
        return "address"
    except ValueError:
        pass
    try:
        ipaddress.ip_network(value, strict=False)
        return "network"
    except ValueError:
        return "string"


class CallLog(base.CallLog):
    documented = DOCUMENTED
    #: The words our reading depends on.
    vocabulary = frozenset({"productdisplay", "status", "protstatus", "phase"})
    name_form = re.compile(r"[A-Za-z]{2,}(?:_?[A-Za-z0-9]+){0,4}")
    type_of = staticmethod(_type)


def keep_log(source, part: str, log: CallLog) -> None:
    """Store the shape of one test or run on the source."""
    from .models import VirtualizationSource

    row = VirtualizationSource.objects.filter(pk=source.pk)
    stored = row.values_list("diagnostics", flat=True).first()
    if stored is not None:
        row.update(diagnostics={**stored, part: {
            "at": timezone.now().isoformat(), "log": log.dump()}})


def surprises(log: dict) -> dict:
    """Per call: undocumented field names, and needed ones that never came."""
    out = {}
    for call, fields in (log.get("fields") or {}).items():
        names = {p.rsplit(".", 1)[-1].removesuffix("[]") for p in fields}
        extra = sorted(n for n in names if n and not n.startswith("(")
                       and n not in DOCUMENTED.get(call, ()))
        lost = [n for n in NEEDED.get(call, ()) if n not in names]
        if extra or lost:
            out[call] = {"undocumented": extra, "missing": lost}
    return out


def _known_values(source) -> set[str]:
    out = {source.name, str((source.credentials or {}).get("secret") or "")}
    for s in source.services:
        out |= {s.get("name"), s.get("id")}
    for vm, device in source.guests.values_list("vm__name", "device__name"):
        out |= {vm, device}
    for detail in source.changes.values_list("detail", flat=True):
        out |= {str((detail or {}).get("name") or "")}
    out |= {part for name in out if name for part in re.split(r"[\s.]", name) if len(part) > 3}
    return {v.casefold() for v in out if v and len(v) > 2}


def report(source) -> dict:
    """The diagnostics file of one source."""
    from danbyte import __version__ as danbyte_version

    fixed = {
        "file": "Danbyte Datalix diagnostics", "format": 1, "danbyte_version": danbyte_version,
    }
    fields = frozenset().union(*DOCUMENTED.values())
    stored = source.diagnostics or {}
    body = {
        "settings": {"mode": source.sync_mode, "minutes": source.poll_interval_minutes,
                     "site_set": bool(source.site_id), "vrf_set": bool(source.vrf_id),
                     "placement_rules": source.placement_rules.count()},
        "services": {
            "listed": sum(1 for s in source.services if not s["gone"]),
            "chosen": sum(1 for s in source.services if s["chosen"]),
            "kinds": dict(Counter(s["kind"] or "other" for s in source.services))},
        "in_danbyte": {
            "virtual_machines": source.guests.filter(vm__isnull=False).count(),
            "devices": source.guests.filter(device__isnull=False).count(),
            "in_review": dict(Counter(source.changes.values_list("kind", flat=True)))},
        "last_sync": {
            "at": source.last_sync_at.isoformat() if source.last_sync_at else None,
            "status": source.last_sync_status or "never",
            # Without what Datalix said: that text is not ours.
            "error": source.last_sync_error.partition(" Datalix says:")[0]},
    }
    known = _known_values(source)
    body["last_sync"] = base.scrub(body["last_sync"], known, frozenset(body["last_sync"]))
    for part in ("test", "run"):
        if stored.get(part):
            log = stored[part]["log"]
            # Only the parts that came from outside can hold a name.
            log = {**log, "fields": base.scrub(log["fields"], known, fields),
                   "values": base.scrub(log["values"], known, fields)}
            body[part] = {"at": stored[part]["at"], "log": log, "surprises": surprises(log)}
    text = json.dumps({**fixed, **body})
    secret = (source.credentials or {}).get("secret")
    return json.loads(text.replace(secret, base.REMOVED) if secret else text)
