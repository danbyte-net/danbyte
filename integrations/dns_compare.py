"""The comparing of DNS records with the DNS names of addresses, for Windows and
Azure alike. The records are read by :mod:`integrations.dns_sync` and
:mod:`integrations.azure_dns`; which address a record means, each says in its
own :class:`Places`.

* The address has no name: the name is **filled in**, and nothing else is ever
  changed by itself.
* The names agree: in sync.
* The names differ: a ``mismatch`` :class:`~integrations.models.DnsDrift` row
  for a person to settle.
* An address has a name in the zone, but the zone has no record for it: a
  ``missing_record`` row.
* No address in Danbyte: the record is kept and shown as such.
"""
from __future__ import annotations

from dataclasses import dataclass

from . import sync_changes

#: AD helper host labels that alias a DC's IP - real records, but never the
#: name a human means by that address, so they're chosen last when filling.
_AD_HELPER_HOSTS = {"forestdnszones", "domaindnszones", "gc"}
CHUNK = 1000


@dataclass(frozen=True)
class Record:
    """One A, AAAA or PTR record. ``name`` and ``data`` are as in the zone;
    ``ip`` is the address it is about, or "" when that can't be told, and
    ``host_name`` the name it gives that address, if it gives one."""

    zone: object
    name: str
    rtype: str
    data: str
    ip: str
    host_name: str | None
    ttl: str | None = None  # not read
    #: Azure: the virtual network that registered it by itself, by its key.
    network: str = ""


class Places:
    """Which address a record means."""

    def row(self, record: Record):
        """The address in Danbyte, or None."""
        raise NotImplementedError

    def unlinked(self, record: Record) -> str:
        """Why there is none, as :attr:`DnsRecord.unlinked`."""
        return ""

    def prefix(self, record: Record):
        """The prefix a new address goes into, or None."""
        raise NotImplementedError

    def fill(self, row, name: str) -> bool:
        """Give an address without a name this one."""
        row.dns_name = name
        row.save(update_fields=["dns_name"])
        return True

    def added(self, record: Record, row) -> None:
        """``row`` was made for ``record``."""

    def named_in(self, zone):
        """The addresses with a name in ``zone`` that the zone should have."""
        raise NotImplementedError


def preferred_name(server_names: set, zone_name: str) -> str:
    """Pick the name to fill a blank ``dns_name`` from an IP's server records.

    Prefer an ordinary host name over the zone apex, AD helper records
    (ForestDnsZones/DomainDnsZones), and underscore service labels - those
    alias the address but aren't what an operator means by it.
    """
    zn = zone_name.lower()

    def rank(name: str) -> tuple:
        low = name.lower()
        label = low[: -(len(zn) + 1)] if low.endswith("." + zn) else ""
        system = (
            low == zn  # apex
            or label in _AD_HELPER_HOSTS
            or label.startswith("_")
            or "._" in low
        )
        return (system, name)  # non-system first, then stable by name

    return sorted(server_names, key=rank)[0]


def compare(tenant, zones, records, now, counts, places: Places, *, imported_from: str) -> None:
    """Bring the kept records and the drift of ``zones`` in line with
    ``records``, which must be all of them for each of these zones."""
    from api.models import IPAddress
    from api.status_registry import resolve_status

    from .models import DnsDrift, DnsRecord

    fresh: set = set()  # (zone_id, ip, rtype, row) drift keys seen this pass
    fresh_records: set = set()  # (zone_id, name, rtype, data) stored this pass
    # (zone, ip) pairs that have a record - for missing_record detection.
    recorded: dict = {z.pk: set() for z in zones}
    kept = {(r.zone_id, r.name, r.record_type, r.data): r
            for r in DnsRecord.objects.filter(zone__in=zones)}

    # One IP legitimately carries many names (an AD zone's apex + ForestDnsZones
    # / DomainDnsZones helper records all point at the DC; round-robin, aliases).
    # So gather every server name per address first, then compare the IP's
    # dns_name against the whole set - a match to ANY of them is in sync.
    names_by: dict[tuple, tuple[Record, set]] = {}
    unchanged: list = []
    for rec in records:
        counts["records"] += 1
        if not rec.ip:
            continue
        zone = rec.zone
        recorded[zone.pk].add(rec.ip)
        if rec.host_name is not None:
            names_by.setdefault(
                (zone.pk, rec.ip, rec.rtype, rec.network), (rec, set()))[1].add(rec.host_name)

        # Persist the address record itself so it's queryable from IPAM and a
        # real table - name/data are direction-specific.
        linked = places.row(rec)
        # Opt-in auto-create: mint the IP for an untracked address when the zone
        # asks for it and a prefix contains it (else leave it unlinked).
        if linked is None and zone.auto_create:
            prefix = places.prefix(rec)
            if prefix is not None:
                linked = IPAddress.objects.create(
                    tenant=tenant, ip_address=rec.ip, prefix=prefix,
                    dns_name=(rec.host_name or "") if rec.rtype in ("A", "AAAA") else "",
                    status=resolve_status(tenant, "active", "ipaddress"),
                    description=f"Imported from {imported_from}",
                )
                places.added(rec, linked)
                counts["filled"] += 1
        key = (zone.pk, rec.name, rec.rtype, rec.data)
        fresh_records.add(key)
        values = {"ip": rec.ip, "ip_address_id": linked and linked.pk, "network": rec.network,
                  "unlinked": "" if linked else places.unlinked(rec)}
        if rec.ttl is not None:
            values["ttl"] = rec.ttl
        old = kept.get(key)
        if old is not None and all(getattr(old, f) == v for f, v in values.items()):
            unchanged.append(old.pk)
            continue
        if old is None:
            sync_changes.say(rec.name, f"{rec.rtype} record {sync_changes.clean(rec.data)} added")
        kept[key], _ = DnsRecord.objects.update_or_create(
            zone=zone, name=rec.name, record_type=rec.rtype, data=rec.data,
            defaults={**values, "last_seen_at": now},
        )
    for start in range(0, len(unchanged), CHUNK):
        DnsRecord.objects.filter(pk__in=unchanged[start:start + CHUNK]).update(last_seen_at=now)

    # A name an Azure network registered by itself and one added by hand are
    # both names of the address, when they mean the same one in Danbyte.
    rows: dict = {}
    names_of: dict[tuple, tuple[Record, set]] = {}
    for (zone_id, ip, rtype, _network), (rec, server_names) in names_by.items():
        row = places.row(rec)
        if row is None:
            continue  # record with no IPAM presence - live view only
        rows.setdefault(row.pk, row)
        names_of.setdefault((zone_id, ip, rtype, row.pk), (rec, set()))[1].update(server_names)

    for (_zone, ip, rtype, row_id), (rec, server_names) in names_of.items():
        zone, row = rec.zone, rows[row_id]
        ours = (row.dns_name or "").rstrip(".")
        lowered = {n.lower() for n in server_names}
        if not ours:
            if places.fill(row, preferred_name(server_names, zone.name)):
                counts["filled"] += 1
        elif ours.lower() not in lowered:
            DnsDrift.objects.update_or_create(
                zone=zone, ip=ip, record_type=rtype, ip_address=row,
                defaults={
                    "kind": "mismatch",
                    "danbyte_name": ours,
                    "server_name": ", ".join(sorted(server_names))[:255],
                    "last_seen_at": now,
                },
            )
            fresh.add((zone.pk, ip, rtype, row.pk))
            counts["drift"] += 1

    # missing_record: an IP names itself inside a synced forward zone, but the
    # zone has no record for it.
    for zone in zones:
        if zone.is_reverse:
            continue
        for row in places.named_in(zone):
            if row.ip_address in recorded[zone.pk]:
                continue
            rtype = "AAAA" if ":" in row.ip_address else "A"
            DnsDrift.objects.update_or_create(
                zone=zone, ip=row.ip_address, record_type=rtype, ip_address=row,
                defaults={
                    "kind": "missing_record",
                    "danbyte_name": (row.dns_name or "").rstrip("."),
                    "server_name": "",
                    "last_seen_at": now,
                },
            )
            fresh.add((zone.pk, row.ip_address, rtype, row.pk))
            counts["drift"] += 1

    # Drift that no longer reproduces is settled - drop stale rows.
    for stale in DnsDrift.objects.filter(zone__in=zones):
        if (stale.zone_id, stale.ip, stale.record_type, stale.ip_address_id) not in fresh:
            stale.delete()

    # Records removed from the zone since last sync go too - but never the
    # ones authored in Danbyte (managed).
    for stale in DnsRecord.objects.filter(zone__in=zones, managed=False):
        if (stale.zone_id, stale.name, stale.record_type, stale.data) not in fresh_records:
            sync_changes.say(stale.name,
                             f"{stale.record_type} record {sync_changes.clean(stale.data)} removed")
            stale.delete()


def named_in(queryset, zone):
    """The addresses of ``queryset`` with a DNS name in ``zone``."""
    return queryset.filter(dns_name__iendswith=f".{zone.name}") | queryset.filter(
        dns_name__iexact=zone.name)


def drop_unsynced(zones) -> None:
    """Records and drift only make sense for reconciled zones: drop what is
    left of those of ``zones`` whose reconcile was switched off."""
    from .models import DnsDrift, DnsRecord

    off = zones.filter(sync=False)
    DnsRecord.objects.filter(zone__in=off, managed=False).delete()
    DnsDrift.objects.filter(zone__in=off).delete()
