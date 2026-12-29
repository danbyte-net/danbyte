"""What somebody can send along with a report about the Azure sync: how Azure
answered, by field names and types. No values, so no names, addresses, ids or
secrets. As for Datalix and Catalyst Center.
"""
from __future__ import annotations

import json
import re
from collections import Counter

from . import catalyst_diagnostics as base
from .datalix_diagnostics import _type, keep_log

__all__ = ["CallLog", "keep_log", "report"]

_GRAPH = """totalRecords count data facets resultTruncated skipToken $skipToken id name location
    subscriptionId resourceGroup"""
_REF = "id properties primary"
_VALUES = """ipv4Address ipv6Address ptrdname cname preference exchange nsdname priority weight
    port target flags tag value host email serialNumber refreshTime retryTime expireTime
    minimumTTL minimumTtl"""

#: Field names in Microsoft's documentation, for the calls we make.
DOCUMENTED = {k: frozenset(v.split()) for k, v in {
    "subscriptions list": """value nextLink id subscriptionId tenantId displayName state
        subscriptionPolicies authorizationSource count""",
    "sizes": """value nextLink resourceType name tier size family locations locationInfo
        capabilities value restrictions""",
    "subscriptions": _GRAPH,
    "networks": f"""{_GRAPH} {_REF} guid spaces subnets peerings addressPrefix addressPrefixes
        peeringState peeringSyncLevel remoteVirtualNetwork remoteAddressSpace ipConfigurations
        provisioningState type etag""",
    "machines": f"""{_GRAPH} {_REF} vmId size power osName osVersion osType image osDisk
        dataDisks cards scaleSet publisher offer sku version exactVersion lun diskSizeGB
        managedDisk storageAccountType createOption caching deleteOption""",
    "cards": f"""{_GRAPH} {_REF} mac configs subnet publicIPAddress privateIPAddress
        privateIPAddressVersion privateIPAllocationMethod privateIPAddressPrefixLength
        provisioningState type etag""",
    "addresses": f"{_GRAPH} address fqdn",
    "disks": f"{_GRAPH} size sku",
    "scale sets": _GRAPH,
    "private DNS zones": f"{_GRAPH} sets",
    "DNS zone links": f"{_GRAPH} network registration",
    "private DNS records": f"""{_GRAPH} type records ttl ttlToo network {_VALUES}""",
    "public DNS zones": f"""value nextLink {_REF} name type location etag tags numberOfRecordSets
        maxNumberOfRecordSets maxNumberOfRecordsPerRecordSet nameServers zoneType
        registrationVirtualNetworks resolutionVirtualNetworks""",
    "public DNS records": f"""value nextLink {_REF} name type etag metadata TTL fqdn
        provisioningState targetResource ARecords AAAARecords PTRRecords CNAMERecord MXRecords
        NSRecords SRVRecords TXTRecords SOARecord caaRecords {_VALUES}""",
}.items()}

#: What the sync can't do without, wherever a row came back.
NEEDED = {
    "subscriptions list": ("subscriptionId", "displayName"),
    "networks": ("id", "name", "location", "spaces", "subnets"),
    "machines": ("id", "name", "location", "vmId", "size", "power", "cards"),
    "cards": ("id", "name", "mac", "configs", "privateIPAddress", "subnet"),
    "addresses": ("id", "name", "address"),
    "disks": ("id", "size"),
    "private DNS zones": ("id", "name", "sets"),
    "DNS zone links": ("id", "network", "registration"),
    "private DNS records": ("id", "type", "records", "ttl"),
    "public DNS zones": ("id", "name", "numberOfRecordSets"),
    "public DNS records": ("name", "type", "TTL"),
}


class CallLog(base.CallLog):
    documented = DOCUMENTED
    #: The words our reading depends on.
    vocabulary = frozenset({"power", "peeringState", "privateIPAddressVersion", "state", "osType"})
    #: Tags are names somebody chose, so only documented names are shown.
    name_form = re.compile(r"(?!)")
    type_of = staticmethod(_type)


def surprises(log: dict) -> dict:
    """Per call, the needed fields that never came."""
    out = {}
    for call, fields in (log.get("fields") or {}).items():
        names = {p.rsplit(".", 1)[-1].removesuffix("[]") for p in fields}
        lost = [n for n in NEEDED.get(call, ()) if n not in names]
        if lost and any("[]." in p for p in fields):
            out[call] = {"missing": lost}
    return out


def report(source) -> dict:
    """The diagnostics file of one source."""
    from danbyte import __version__ as danbyte_version

    credentials = source.credentials or {}
    counts = {k: v for k, v in (source.last_sync_counts or {}).items() if isinstance(v, int)}
    body = {
        "file": "Danbyte Azure diagnostics", "format": 1, "danbyte_version": danbyte_version,
        "settings": {"mode": source.sync_mode, "minutes": source.poll_interval_minutes,
                     "site_set": bool(source.site_id), "vrf_set": bool(source.vrf_id),
                     "vrf_per_network": source.vrf_per_network, "nat": source.sync_nat,
                     "dns": source.sync_dns,
                     "placement_rules": source.placement_rules.count()},
        "subscriptions": {
            "listed": sum(1 for s in source.services if not s["gone"]),
            "chosen": sum(1 for s in source.services if s["chosen"])},
        "in_danbyte": {
            "virtual_machines": source.guests.filter(vm__isnull=False).count(),
            "networks": source.networks.filter(prefix_links__isnull=False).distinct().count(),
            "dns_zones": source.dns_zones.count(),
            "dns_zones_compared": source.dns_zones.filter(sync=True).count(),
            "in_review": dict(Counter(source.changes.values_list("kind", flat=True)))},
        # The text of an error can hold names, so only that there was one.
        "last_sync": {
            "at": source.last_sync_at.isoformat() if source.last_sync_at else None,
            "status": source.last_sync_status or "never", "counts": counts},
    }
    for part in ("test", "run"):
        if stored := (source.diagnostics or {}).get(part):
            body[part] = {**stored, "surprises": surprises(stored["log"])}
    text = json.dumps(body)
    for value in credentials.values():
        text = text.replace(str(value), base.REMOVED) if value else text
    return json.loads(text)
