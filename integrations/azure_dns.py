"""The DNS zones of an Azure source: read, kept, and compared with the DNS names
of addresses. Danbyte never writes to them.

The comparing is that of Windows DNS (:mod:`integrations.dns_compare`). What is
Azure's own is which address a record means, since the same private address can
be in several VRFs. A private zone answers in the virtual networks it is linked
to, so a record in it means an address there; one in a public zone means a
public address. When that leaves more than one VRF, nothing is matched.

A zone that couldn't be read stays as it is. So does one that has record sets by
Azure's own count while none came along.
"""
from __future__ import annotations

import ipaddress
import logging
from collections import defaultdict
from typing import NamedTuple

from django.db import transaction
from rq.timeouts import BaseTimeoutException

from api.status_registry import resolve_status
from auth_api import rbac

from . import sync_changes
from .azure_client import AzureClient, key_of
from .azure_sync import Space, _address_rows, _public_prefix
from .datalix_sync import chosen_ids
from .dns_compare import Places, Record, compare, drop_unsynced, named_in, preferred_name
from .virt_client import VirtAPIError

logger = logging.getLogger("danbyte.virt_sync")

#: Zones in a row that can't be read before the rest is left for the next run.
GIVE_UP = 3
#: Seconds for reading them all. The networks and machines wait for it.
BUDGET = 10 * 60
COMPARED = ("A", "AAAA", "PTR")
REVERSE = (".in-addr.arpa", ".ip6.arpa")


# ─── Reading ─────────────────────────────────────────────────────────────────


def read(client: AzureClient, source, chosen: dict[str, str]) -> dict | None:
    """The zones, and the records of those that are compared; None when the
    source doesn't read DNS. ``zones`` is None when they couldn't be read, and
    ``records`` only has the zones that were. An error stays here, so that the
    networks and machines go on."""
    if not source.sync_dns:
        return None
    out: dict = {"zones": None, "records": {}, "warnings": []}
    client.hurry(BUDGET)
    try:
        return _read(client, source, chosen, out)
    except BaseTimeoutException:
        raise
    except Exception:  # noqa: BLE001 - said in the log and on the source
        logger.exception("the DNS zones of %s could not be read", source.name)
        out["warnings"].append("The DNS zones couldn't be read. The sync log says why.")
        return out


def _read(client: AzureClient, source, chosen: dict[str, str], out: dict) -> dict:
    from .models import DnsZone

    try:
        zones = client.dns_zones(chosen)
    except VirtAPIError as exc:
        out["warnings"].append(f"The DNS zones couldn't be read: {exc}")
        return out
    out["zones"] = zones
    synced = set(DnsZone.objects.filter(source=source, sync=True).values_list("ext_id", flat=True))
    zones = sorted((z for z in zones if z["id"] in synced), key=lambda z: (z["name"], z["id"]))

    def keep(zone: dict, records: list[dict]) -> None:
        # Every zone has an SOA record, so nothing at all is only right for a
        # zone with one set, in case the private table leaves that record out.
        if records or zone["sets"] <= 1 and not zone["public"]:
            out["records"][zone["id"]] = records
        else:
            out["warnings"].append(f"{zone['name']}: Azure gave no records, so nothing was changed")

    private = [z for z in zones if not z["public"]]
    if private:
        try:
            found = client.private_records({z["subscription"] for z in private})
        except VirtAPIError as exc:
            out["warnings"].append(f"The records of private DNS zones couldn't be read: {exc}")
        else:
            for zone in private:
                keep(zone, found.get(zone["id"], []))
    public, failed = [z for z in zones if z["public"]], 0
    for n, zone in enumerate(public):
        if failed == GIVE_UP:
            out["warnings"].append(f"The records of {len(public) - n} more DNS zones weren't read")
            break
        try:
            keep(zone, client.public_records(zone["id"], zone["name"]))
            failed = 0
        except (VirtAPIError, ValueError) as exc:
            failed += 1
            out["warnings"].append(f"{zone['name']}: its records couldn't be read: {exc}")
    return out


# ─── Which address a record means ────────────────────────────────────────────


class At(NamedTuple):
    """The VRF of an address, or why there is none: :attr:`DnsRecord.unlinked`,
    or "" when no prefix holds it. ``held``: it is in a linked virtual network."""

    known: bool
    vrf_id: object = None
    why: str = ""
    held: bool = False


class AzurePlaces(Places):
    def __init__(self, space: Space, zones, ips, *, aliases=None):
        from .models import DnsZone, VirtNetwork

        self.space, self.tenant = space, space.tenant
        #: Names per zone that point to an Azure resource without an address.
        self.aliases = aliases or {}
        self.names = set(DnsZone.objects.filter(source=space.source).values_list(
            "name", flat=True))
        keys = {link["key"] for z in zones for link in z.links}
        #: ``{key: (address space, [(range, VRF)])}``. A zone can be linked to
        #: a network that another source of the tenant reads.
        self.networks = {
            n.ext_key: (
                [ipaddress.ip_network(s) for s in (n.facts or {}).get("spaces", [])],
                [(ipaddress.ip_network(row.prefix.cidr), row.prefix.vrf_id)
                 for row in n.prefix_links.all()])
            for n in VirtNetwork.objects.filter(
                source__tenant=self.tenant, source__kind="azure", ext_key__in=keys,
            ).prefetch_related("prefix_links__prefix")}
        #: A record names the network that registered it by another id than the
        #: one the links have.
        self.registered = {
            f["dns_key"]: key for key, f in VirtNetwork.objects.filter(
                source__tenant=self.tenant, source__kind="azure", ext_key__in=keys,
            ).values_list("ext_key", "facts") if (f or {}).get("dns_key")}
        self.rows = _address_rows(self.tenant, ips)
        self._at: dict = {}

    def at(self, zone, ip: str, network: str = "") -> At:
        key = (zone.pk, ip, network)
        if key not in self._at:
            self._at[key] = (self._public if zone.zone_type == zone.PUBLIC else self._private)(
                zone, ip, network)
        return self._at[key]

    def _public(self, zone, ip: str, network: str) -> At:
        # A range of a virtual network can be a public one, and means something else.
        if not ipaddress.ip_address(ip).is_global or _public_prefix(self.space, ip) is False:
            return At(False, why="no_vrf")
        return At(True, self.space.source.vrf_id)

    def _private(self, zone, ip: str, network: str) -> At:
        address, holders, vrfs = ipaddress.ip_address(ip), set(), set()
        linked = [link["key"] for link in zone.links]
        if network:  # registered by itself: Azure says in which network it is
            linked = [k for k in linked if k == self.registered.get(network, network)]
        for spaces, ranges in (self.networks[k] for k in linked if k in self.networks):
            vrfs |= {vrf for _net, vrf in ranges}
            inside = [(net.prefixlen, vrf) for net, vrf in ranges if address in net]
            if inside:
                longest = max(length for length, _vrf in inside)
                holders |= {vrf for length, vrf in inside if length == longest}
            elif any(address in s for s in spaces):
                return At(False, why="waiting")
        if holders:
            return At(True, holders.pop(), held=True) if len(holders) == 1 else At(
                False, why="several")
        if not vrfs or network:
            return At(False, why="waiting" if zone.links else "no_vrf")
        if any(k not in self.networks for k in linked):
            return At(False, why="waiting")  # it may well be in that one
        # In none of the networks, such as an address at the other end of a VPN.
        here = {v for v in vrfs if self.space.above(v, ipaddress.ip_network(ip))}
        if len(here) > 1:
            return At(False, why="several")
        return At(True, here.pop()) if here else At(False)

    def row(self, record):
        at = self.at(record.zone, record.ip, record.network)
        return self.rows.get((at.vrf_id, record.ip)) if at.known else None

    def unlinked(self, record) -> str:
        return self.at(record.zone, record.ip, record.network).why

    def prefix(self, record):
        at = self.at(record.zone, record.ip, record.network)
        holders = self.space.above(
            at.vrf_id, ipaddress.ip_network(record.ip)) if at.known else []
        return holders[0] if holders else None

    def added(self, record, row) -> None:
        self.rows[row.vrf_id, record.ip] = row

    def fill(self, row, name: str) -> bool:
        from api.models import IPAddress

        # As it is this moment: somebody may have written a name since.
        fresh = IPAddress.objects.select_for_update().filter(pk=row.pk).first()
        if fresh is None or fresh.dns_name:
            return False
        fresh.dns_name = row.dns_name = name
        fresh.save(update_fields=["dns_name"])
        return True

    def named_in(self, zone):
        """Those the zone is about: in a network it is linked to, or public. A
        zone of the same name elsewhere is not this one's business."""
        from api.models import IPAddress

        aliases = self.aliases.get(zone.pk, ())
        inner = [f".{n}" for n in self.names if n.endswith(f".{zone.name}")]
        for row in named_in(IPAddress.objects.filter(tenant=self.tenant), zone):
            name = row.dns_name.casefold()
            if name in aliases or any(f".{name}".endswith(n) for n in inner):
                continue
            at = self.at(zone, row.ip_address)
            if at.known and at.vrf_id == row.vrf_id and (at.held or zone.zone_type == zone.PUBLIC):
                yield row


def ptr_ip(name: str) -> str:
    """The address that a PTR record with this full name is about, or ""."""
    try:
        if name.endswith(REVERSE[0]):
            parts = name.removesuffix(REVERSE[0]).split(".")
            if len(parts) == 5:  # 10.0/25.2.0.192: a zone for part of a /24
                del parts[1]
            return str(ipaddress.IPv4Address(".".join(reversed(parts))))
        if name.endswith(REVERSE[1]):
            digits = "".join(reversed(name.removesuffix(REVERSE[1]).split(".")))
            if len(digits) == 32:
                return str(ipaddress.IPv6Address(int(digits, 16)))
    except ValueError:
        pass
    return ""


def _records(zone, sets: list[dict]):
    for found in (r for r in sets if r["type"] in COMPARED):
        name = zone.name if found["host"] == "@" else f"{found['host']}.{zone.name}"
        # "*" answers for every name that isn't there, so it names no address.
        host_name = None if name.startswith("*.") else name
        for value in found["values"]:
            if found["type"] == "PTR":
                ip, host_name = ptr_ip(name), value
            else:
                ip = value
            yield Record(zone, name, found["type"], value, ip, host_name, found["ttl"],
                         key_of(found["network"]) if found["network"] else "")


# ─── Bringing it in ──────────────────────────────────────────────────────────


def bring_in(space: Space, found: dict | None, now, *, warnings, counts) -> None:
    """Bring the zones in line with what was read. What goes wrong here ends
    here, and the networks and machines stay."""
    if found is None or not space.source.sync_dns:
        return
    warnings += found["warnings"]
    if found["zones"] is None:
        return
    try:
        with transaction.atomic(), sync_changes.if_kept():
            done = _bring_in(space, found, now)
    except BaseTimeoutException:
        raise
    except Exception:  # noqa: BLE001 - said in the log and on the source
        logger.exception("the DNS zones of %s could not be stored", space.source.name)
        warnings.append("The DNS zones couldn't be stored. The sync log says why.")
        return
    counts.update(done)


def _bring_in(space: Space, found: dict, now) -> dict:
    from .models import DnsDrift, DnsZone

    source, chosen = space.source, chosen_ids(space.source)
    known = {z.ext_id: z for z in DnsZone.objects.select_for_update().filter(source=source)}
    zones, same = [], []
    for item in found["zones"]:
        if item["subscription"] not in chosen:
            continue
        values = {
            "name": item["name"], "zone_type": DnsZone.PUBLIC if item["public"] else DnsZone.PRIVATE,
            "is_reverse": item["name"].endswith(REVERSE), "links": item["links"],
            "record_count": item["sets"], "missing_since": None}
        zone = known.pop(item["id"], None)
        if zone is None:
            zone = DnsZone.objects.create(
                source=source, tenant=source.tenant, ext_id=item["id"], last_seen_at=now, **values)
        elif changed := [f for f, v in values.items() if getattr(zone, f) != v]:
            for field in changed:
                setattr(zone, field, values[field])
            zone.last_seen_at = now
            zone.save(update_fields=[*changed, "last_seen_at"])
        else:
            same.append(zone.pk)
        zones.append(zone)
    DnsZone.objects.filter(pk__in=same).update(last_seen_at=now)
    gone = [z for z in known.values() if z.ext_id.split("/")[2] in chosen]
    for zone in gone:
        if zone.missing_since is None:
            zone.missing_since = now
            zone.save(update_fields=["missing_since"])
    # Its records stay, but there is nothing left to differ from.
    DnsDrift.objects.filter(zone__in=gone).delete()
    drop_unsynced(DnsZone.objects.filter(source=source))

    read = sorted((z for z in zones if z.sync and z.ext_id in found["records"]),
                  key=lambda z: (z.is_reverse, z.name, z.ext_id))
    records, aliases = [], defaultdict(set)
    for zone in read:
        sets = found["records"][zone.ext_id]
        records += _records(zone, sets)
        aliases[zone.pk] = {zone.name if r["host"] == "@" else f"{r['host']}.{zone.name}"
                            for r in sets if r["alias"] and not r["values"]}
    done = {"records": 0, "filled": 0, "drift": 0}
    if read:
        places = AzurePlaces(space, read, {r.ip for r in records if r.ip}, aliases=aliases)
        compare(space.tenant, read, records, now, done, places,
                imported_from=f"Azure DNS «{source.name}»")
    logger.info("read %d DNS zones, %d of them compared", len(zones), len(read))
    return {"dns_zones": len(zones), "dns_zones_missing": len(gone),
            **{f"dns_{k}": v for k, v in done.items()}}


# ─── What the pages ask ──────────────────────────────────────────────────────

WHY_NOT = {
    "several": "{ip} can be in more than one VRF, so Danbyte can't tell which address it is.",
    "waiting": "The virtual network of {ip} isn't in Danbyte yet.",
    "no_vrf": "Danbyte can't tell in which VRF {ip} is.",
}


def import_record(record):
    """The address of ``record`` in Danbyte, made if it isn't there. Raises
    :class:`~integrations.dns_sync.DnsImportError`."""
    from api.models import IPAddress

    from .dns_sync import DnsImportError

    zone, forward = record.zone, record.record_type in ("A", "AAAA")
    name = record.name if forward and not record.name.startswith("*.") else ""
    places = AzurePlaces(Space(zone.source), [zone], [record.ip])
    asked = Record(zone, record.name, record.record_type, record.data, record.ip, name or None,
                   network=record.network)
    row = places.row(asked)
    if row is None:
        at, prefix = places.at(zone, record.ip, record.network), places.prefix(asked)
        if at.why:
            raise DnsImportError(WHY_NOT[at.why].format(ip=record.ip), reason=at.why)
        if prefix is None:
            raise DnsImportError(
                f"No prefix contains {record.ip}. Create the prefix first, then import.",
                reason="no_prefix", vrf_id=at.vrf_id)
        row = IPAddress.objects.create(
            tenant=zone.tenant, ip_address=record.ip, prefix=prefix, dns_name=name,
            status=resolve_status(zone.tenant, "active", "ipaddress"),
            description=f"Imported from Azure DNS «{zone.source.name}»")
    elif name and not row.dns_name:
        places.fill(row, name)
    record.ip_address, record.unlinked = row, ""
    record.save(update_fields=["ip_address", "unlinked"])
    return row


def accepted_name(drift) -> str:
    """The name that **Accept** gives the address: one, also when the zone has
    several for it."""
    if drift.kind != "mismatch":
        return ""
    names = drift.server_name.split(", ")
    if len(names) > 1 and len(drift.server_name) == 255:
        names.pop()  # cut off
    return preferred_name(set(names), drift.zone.name)


def live(zone) -> dict:
    """The records of the zone as they are now, in the form of the Windows ones."""
    from .toggles import integration_enabled

    if zone.azure_state == "gone":
        raise VirtAPIError("This zone is no longer in Azure.")
    if zone.azure_state != "read" or not integration_enabled(zone.tenant, "virt_azure"):
        raise VirtAPIError("The source no longer reads this zone.")
    with AzureClient(zone.source) as client:
        found, more = client.live_records(
            zone.ext_id, zone.name, public=zone.zone_type == zone.PUBLIC)
    rows = [{"HostName": r["host"], "rtype": r["type"], "ttl": f"{r['ttl']} s" if r["ttl"] else "",
             "data": value}
            for r in found
            for value in r["values"] or [f"Alias for {r['alias']}" if r["alias"] else ""]]
    return {"records": rows, "more": more}


def linked_networks(zone, user) -> list[dict]:
    """The virtual networks a private zone is linked to, as far as ``user`` may
    see networks: ``[{name, registration, vrfs, known}]``."""
    from api.models import VRF

    from .models import VirtNetwork, VirtPrefixLink

    tenant = zone.tenant
    if not zone.links or not rbac.has_action(user, tenant, "virtnetwork", "view"):
        return []
    keys = [link["key"] for link in zone.links]
    known = set(VirtNetwork.objects.filter(
        source__tenant=tenant, source__kind="azure", ext_key__in=keys).values_list(
        "ext_key", flat=True))
    names = {v.pk: v.name for v in rbac.restrict_queryset(
        VRF.objects.filter(tenant=tenant), user, tenant, "vrf", "view")}
    vrfs = defaultdict(set)
    for key, vrf in VirtPrefixLink.objects.filter(
            network__source__tenant=tenant, network__ext_key__in=keys).values_list(
            "network__ext_key", "prefix__vrf"):
        if vrf is None or vrf in names:
            vrfs[key].add(names.get(vrf, "Global"))
    return [{"name": link["name"], "registration": link["registration"],
             "known": link["key"] in known, "vrfs": sorted(vrfs[link["key"]])}
            for link in zone.links]
