"""Windows DNS sync engine.

Zones are always *enumerated* (name, type, record count); record
reconciliation is opt-in per zone. For synced zones, A/AAAA (forward) and PTR
(reverse) records are reconciled against ``IPAddress.dns_name`` by
:mod:`integrations.dns_compare`, which Azure's zones use too. For what differs
the operator accepts the server's name, or pushes Danbyte's.

Push helpers rewrite records with ``Remove-DnsServerResourceRecord`` +
``Add-DnsServerResourceRecordA/AAAA/Ptr`` - Windows' Set- cmdlet needs full
record objects, so remove+add is the reliable shell-exec path.
"""
from __future__ import annotations

import ipaddress
import logging

from django.db import transaction
from django.utils import timezone

from api import vrf_placement

from .dns_compare import Places, Record, compare, drop_unsynced, named_in
from .winrm_client import NOT_POWERSHELL, WinRMError, ps_str, rows_of, run_json, run_ps

logger = logging.getLogger("danbyte.dns_sync")

#: AD/system zones nobody wants reconciled or even listed.
SKIP_ZONES = {"trustanchors"}


class DnsImportError(RuntimeError):
    """Raised when a record can't be imported into IPAM: no prefix contains it
    (``no_prefix``), or for Azure, its VRF isn't known."""

    def __init__(self, message: str, *, reason: str = "no_prefix", vrf_id=None):
        super().__init__(message)
        self.reason, self.vrf_id = reason, vrf_id


def containing_prefix(tenant, ip: str, *, placement=None):
    """The smallest prefix that contains ``ip``, or None.

    Which VRF's prefixes are eligible is the connection's placement policy;
    ``placement=None`` means the default - the Global VRF alone, which is what
    this did before placement existed.
    """
    placement = placement or vrf_placement.Placement()
    return vrf_placement.place(tenant, ip, placement).prefix


def suggested_prefix_cidr(ip: str) -> str:
    """A sensible containing CIDR to offer when no prefix exists yet - a /64 for
    IPv6, a /24 for IPv4 (the address's network at that length)."""
    addr = ipaddress.ip_address(ip)
    plen = 64 if addr.version == 6 else 24
    return str(ipaddress.ip_network(f"{ip}/{plen}", strict=False))


def import_record(record):
    """Create an IPAddress for a DNS record's address and link it back.

    Fills the IP's ``dns_name`` from the record. Raises :class:`DnsImportError`
    when no prefix contains the address (an IP needs a prefix). Idempotent: if
    the address already exists it's adopted and linked, not duplicated.
    """
    from api.models import IPAddress
    from api.status_registry import resolve_status

    if record.zone.source_id:
        from . import azure_dns

        return azure_dns.import_record(record)
    conn = record.zone.connection
    tenant = conn.tenant
    placement = vrf_placement.Placement.from_policy(conn)
    row, _note = vrf_placement.existing_row(tenant, record.ip, placement)
    if row is None:
        placed = vrf_placement.place(tenant, record.ip, placement)
        if not placed.ok:
            where = vrf_placement.vrf_label(placement.preferred)
            raise DnsImportError(
                f"No prefix contains {record.ip} in {where} - create the "
                "prefix first, then import."
            )
        prefix = placed.prefix
        dns_name = record.name if record.record_type in ("A", "AAAA") else ""
        row = IPAddress.objects.create(
            tenant=tenant, ip_address=record.ip, prefix=prefix,
            dns_name=dns_name,
            status=resolve_status(tenant, "active", "ipaddress"),
            description=f"Imported from Windows DNS «{record.zone.connection.name}»",
        )
    else:
        if record.record_type in ("A", "AAAA") and not row.dns_name:
            row.dns_name = record.name
            row.save(update_fields=["dns_name"])
    record.ip_address = row
    record.save(update_fields=["ip_address"])
    return row


def _fetch_zones_script() -> str:
    return """
@(Get-DnsServerZone | Where-Object { -not $_.IsAutoCreated } |
  Select-Object ZoneName, @{n='zone_type';e={[string]$_.ZoneType}},
    IsReverseLookupZone) | ConvertTo-Json -Depth 4
"""


def _fetch_records_script(zone_names_synced: list[str]) -> str:
    zone_list = ",".join(ps_str(z) for z in zone_names_synced) or "@()"
    return f"""
$out = @()
foreach ($z in @({zone_list})) {{
  foreach ($t in @('A','AAAA','PTR')) {{
    $out += @(Get-DnsServerResourceRecord -ZoneName $z -RRType $t -ErrorAction SilentlyContinue |
      Select-Object @{{n='zone';e={{$z}}}}, HostName,
        @{{n='rtype';e={{$t}}}},
        @{{n='data';e={{
          if ($t -eq 'A') {{ $_.RecordData.IPv4Address.IPAddressToString }}
          elseif ($t -eq 'AAAA') {{ $_.RecordData.IPv6Address.IPAddressToString }}
          else {{ $_.RecordData.PtrDomainName }}
        }}}})
  }}
}}
$counts = @(); foreach ($z in @({zone_list})) {{
  $counts += [pscustomobject]@{{ zone = $z;
    n = @(Get-DnsServerResourceRecord -ZoneName $z -ErrorAction SilentlyContinue).Count }}
}}
[pscustomobject]@{{records=$out; counts=$counts}} | ConvertTo-Json -Depth 5
"""


def _fqdn(hostname: str, zone: str) -> str:
    host = (hostname or "").strip().rstrip(".")
    if host in ("@", ""):
        return zone
    return f"{host}.{zone}"


def _ptr_ip(hostname: str, zone: str) -> str | None:
    """Rebuild the address a PTR record names: record host + reverse zone."""
    try:
        full = f"{hostname}.{zone}".lower()
        if full.endswith(".in-addr.arpa"):
            parts = full[: -len(".in-addr.arpa")].split(".")
            return ".".join(reversed(parts))
        if full.endswith(".ip6.arpa"):
            nibbles = "".join(reversed(full[: -len(".ip6.arpa")].split(".")))
            words = [nibbles[i : i + 4] for i in range(0, 32, 4)]
            return str(ipaddress.ip_address(":".join(words)))
    except ValueError:
        return None
    return None


# ─── Read sync ────────────────────────────────────────────────────────────────


def sync_dns(conn) -> dict:
    from .models import DnsZone

    # No output means no zones: PowerShell prints nothing for an empty list.
    zones_raw = rows_of(run_json(conn, _fetch_zones_script()), "ZoneName")
    now = timezone.now()
    counts = {"zones": 0, "records": 0, "filled": 0, "drift": 0}

    with transaction.atomic():
        seen = set()
        for z in zones_raw:
            name = (z.get("ZoneName") or "").rstrip(".")
            if not name or name.lower() in SKIP_ZONES:
                continue
            seen.add(name)
            counts["zones"] += 1
            DnsZone.objects.update_or_create(
                connection=conn, name=name,
                defaults={
                    "zone_type": z.get("zone_type") or "",
                    "is_reverse": z.get("IsReverseLookupZone") == "True",
                    "last_seen_at": now,
                },
            )
        # Prune zones that vanished from the server - but never Danbyte-authored
        # (managed) zones, which Danbyte owns and the server may not carry.
        DnsZone.objects.filter(connection=conn, managed=False).exclude(
            name__in=seen
        ).delete()

    drop_unsynced(DnsZone.objects.filter(connection=conn))
    synced = list(DnsZone.objects.filter(connection=conn, sync=True))
    if synced:
        data = run_json(conn, _fetch_records_script([z.name for z in synced]))
        if not isinstance(data, dict) or "records" not in data:
            raise WinRMError(NOT_POWERSHELL)
        with transaction.atomic():
            _reconcile(conn, synced, data, now, counts)

    conn.last_sync_at = now
    conn.last_sync_status = "ok"
    conn.last_sync_error = ""
    conn.save(update_fields=["last_sync_at", "last_sync_status", "last_sync_error"])
    logger.info("dns sync %s: %s", conn.name, counts)
    return counts


class _Places(Places):
    """The VRF is the connection's placement policy."""

    def __init__(self, conn):
        self.tenant = conn.tenant
        self.placement = vrf_placement.Placement.from_policy(conn)

    def row(self, record):
        row, _note = vrf_placement.existing_row(self.tenant, record.ip, self.placement)
        return row

    def prefix(self, record):
        return containing_prefix(self.tenant, record.ip, placement=self.placement)

    def named_in(self, zone):
        from api.models import IPAddress

        scoped = IPAddress.objects.filter(tenant=self.tenant)
        # Only addresses this connection is responsible for can be "missing" a
        # record here - one in another VRF is another routing domain's business.
        if not self.placement.allow_other_vrfs:
            scoped = scoped.filter(vrf=self.placement.preferred)
        return named_in(scoped, zone)


def _records(zones: dict, rows):
    """The rows of the server as :class:`~integrations.dns_compare.Record`."""
    for r in rows:
        zone = zones.get((r.get("zone") or "").rstrip("."))
        rtype = r.get("rtype") or ""
        host = (r.get("HostName") or "").strip()
        raw = (r.get("data") or "").strip()
        if zone is None or not raw or (host == "@" and rtype == "PTR"):
            continue
        name = _fqdn(host, zone.name)
        if rtype in ("A", "AAAA"):
            yield Record(zone, name, rtype, raw, raw, name)
        else:  # PTR
            yield Record(zone, name, rtype, raw, _ptr_ip(host, zone.name) or "", raw.rstrip("."))


def _reconcile(conn, synced_zones, data, now, counts) -> None:
    zones = {z.name: z for z in synced_zones}
    for c in rows_of(data.get("counts"), "zone"):
        zone = zones.get((c.get("zone") or "").rstrip("."))
        if zone is not None:
            count = str(c.get("n") or "")
            zone.record_count = int(count) if count.isdecimal() else 0
            zone.save(update_fields=["record_count"])
    compare(conn.tenant, synced_zones,
            _records(zones, rows_of(data.get("records"), "zone", "data")), now, counts,
            _Places(conn), imported_from=f"Windows DNS «{conn.name}»")


# ─── Push (Danbyte → DNS) ─────────────────────────────────────────────────────


def _split_in_zone(fqdn: str, zone_name: str) -> str:
    """The record host name for ``fqdn`` inside ``zone_name`` ('@' for apex)."""
    f, z = fqdn.lower().rstrip("."), zone_name.lower()
    if f == z:
        return "@"
    if not f.endswith("." + z):
        raise ValueError(
            f"'{fqdn}' is outside zone '{zone_name}' - rename the IP's DNS "
            "name into the zone, or sync the zone that owns it."
        )
    return fqdn.rstrip(".")[: -(len(z) + 1)]


def push_record(conn, zone, drift) -> None:
    """Make the zone match Danbyte for one drift row (raises WinRMError)."""
    name = drift.danbyte_name
    ip = drift.ip
    if drift.record_type == "PTR":
        # The record name is the IP's reverse pointer relative to this zone -
        # works for any zone cut (/24, /16, …), not just the conventional one.
        rec_host = _split_in_zone(ipaddress.ip_address(ip).reverse_pointer, zone.name)
        script = (
            f"Remove-DnsServerResourceRecord -ZoneName {ps_str(zone.name)} "
            f"-RRType PTR -Name {ps_str(rec_host)} -Force "
            f"-ErrorAction SilentlyContinue; "
            f"Add-DnsServerResourceRecordPtr -ZoneName {ps_str(zone.name)} "
            f"-Name {ps_str(rec_host)} -PtrDomainName {ps_str(name + '.')} "
            f"-ErrorAction Stop"
        )
    else:
        rec_host = _split_in_zone(name, zone.name)
        old_host = (
            _split_in_zone(drift.server_name, zone.name)
            if drift.server_name else None
        )
        add = (
            f"Add-DnsServerResourceRecordAAAA -ZoneName {ps_str(zone.name)} "
            f"-Name {ps_str(rec_host)} -IPv6Address {ps_str(ip)} -ErrorAction Stop"
            if drift.record_type == "AAAA"
            else f"Add-DnsServerResourceRecordA -ZoneName {ps_str(zone.name)} "
                 f"-Name {ps_str(rec_host)} -IPv4Address {ps_str(ip)} "
                 f"-ErrorAction Stop"
        )
        remove = ""
        if old_host is not None:
            remove = (
                f"Remove-DnsServerResourceRecord -ZoneName {ps_str(zone.name)} "
                f"-RRType {drift.record_type} -Name {ps_str(old_host)} -Force "
                f"-ErrorAction SilentlyContinue; "
            )
        script = remove + add
    run_ps(conn, script)
