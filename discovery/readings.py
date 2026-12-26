"""What each source read about a host, beside what is recorded (#451).

One :class:`~discovery.models.HostReading` for each host, field and source, and
whether it differed from the record when it was read. A list of findings asks
only for those that differ, and for those whose record changed since
(``recorded``). Nothing is compared for a whole fleet while a page opens.

======================  =====================================================
``platform``            the OS a package inventory read (``os_platform``)
``software_version``    the same, SNMP, Oxidized or a hypervisor, against a
                        version that somebody typed. Another one is written by
                        ``api.software_versions`` and never differs
``serial_number``       a monitoring system or a hypervisor
``dns_name``            the name in a certificate on the host's primary
                        address, while that address has no name. A certificate
                        often has other names than the host: it never
                        contradicts a recorded one
======================  =====================================================

Nothing here changes a host. ``discovery.inventory_findings`` proposes, and a
user accepts.
"""
from __future__ import annotations

import re

from django.db.models import CharField, F, Q, Value
from django.db.models.functions import Cast, Coalesce

FIELDS = ("platform", "software_version", "serial_number", "dns_name")
#: Findings of the text fields: field -> (kind, what it is called).
TEXT = {"software_version": ("version", "software version"),
        "serial_number": ("serial", "serial number"),
        "dns_name": ("dns_name", "DNS name")}
SOURCES = {"discovery": "Discovery", "snmp": "SNMP", "oxidized": "Oxidized",
           "virtualization": "Virtualization", "zabbix": "Zabbix",
           "certificate": "Certificate"}
#: What a maker leaves in the serial field when it has none to give.
_NO_SERIAL = re.compile(
    r"^(to be filled.*|default string|(system |chassis )?serial ?number|not (specified|available"
    r"|applicable)|none|null|unknown|n/?a|o\.?e\.?m\.?|empty|invalid|0+|1234567(89?0?)?|[x.\-*]+)$",
    re.I)


def kind_of(host) -> str:
    return "device" if host._meta.model_name == "device" else "virtual_machine"


def clean(field: str, value) -> str:
    """The value worth comparing, or blank."""
    value = " ".join(str(value or "").split())[:255]
    if field == "serial_number" and _NO_SERIAL.match(value):
        return ""
    return value


# ─── what is recorded ────────────────────────────────────────────────────────


def platform_of(host):
    """The platform a host has: its own, else its device type's."""
    if host.platform is not None or kind_of(host) != "device" or not host.device_type_id:
        return host.platform
    return host.device_type.platform


def recorded(field: str, host) -> str:
    if field == "platform":
        p = platform_of(host)
        return str(p.pk) if p is not None else ""
    if field == "dns_name":
        return (host.primary_ip.dns_name or "") if host.primary_ip_id else ""
    return getattr(host, field, "") or ""


def _recorded_sql(field: str, kind: str):
    if field == "platform":
        parts = [Cast(f"{kind}__platform_id", CharField())]
        if kind == "device":
            parts.append(Cast("device__device_type__platform_id", CharField()))
    elif field == "dns_name":
        parts = [F(f"{kind}__primary_ip__dns_name")]
    else:
        parts = [F(f"{kind}__{field}")]
    return Coalesce(*parts, Value(""), output_field=CharField())


def differs(field: str, value: str, host) -> bool:
    """Whether ``value`` is worth showing beside the record of ``host``. The
    platform is judged by :func:`from_inventory`, which knows the release."""
    from api.software_versions import less_specific, owned_by_person

    was = recorded(field, host)
    if not value or value.lower() == was.lower():
        return False
    if field == "software_version":
        # An automatic one follows its source by itself, and "17.9" says the
        # same as "17.9.4a", only less.
        return owned_by_person(host) and not less_specific(was, value)
    if field == "dns_name":
        return bool(host.primary_ip_id) and not was
    return True


# ─── writing ─────────────────────────────────────────────────────────────────


def note(host, source: str, values: dict, at) -> None:
    """Keep what ``source`` read about one host. Called at every poll of the
    host, so an unchanged reading writes nothing for an hour."""
    from datetime import timedelta

    from .models import HostReading

    on = {kind_of(host): host}
    have = {r.field: r for r in HostReading.objects.filter(
        **on, source=source, field__in=list(values))}
    for field, raw in values.items():
        value = clean(field, raw)
        row = have.get(field)
        if not value:
            continue
        state = {"value": value, "differs": differs(field, value, host),
                 "recorded": recorded(field, host)[:255], "seen_at": at}
        if row is None:
            if state["differs"]:
                HostReading.objects.update_or_create(
                    **on, source=source, field=field,
                    defaults={"tenant_id": host.tenant_id, **state})
        elif any(getattr(row, k) != state[k] for k in ("value", "differs", "recorded")) \
                or at - row.seen_at > timedelta(hours=1):
            HostReading.objects.filter(pk=row.pk).update(**state)


def heard(sender, host, source, values, at, **kwargs) -> None:
    """Receiver of ``core.host_reads.host_read``."""
    from .gate import active

    values = {k: v for k, v in values.items() if k in TEXT}
    if not values or (all(clean(k, v).lower() == recorded(k, host).lower()
                          for k, v in values.items()) and not _any(host, source)):
        return
    if active(host.tenant):
        note(host, source, values, at)


def _any(host, source) -> bool:
    from .models import HostReading

    return HostReading.objects.filter(**{kind_of(host): host}, source=source).exists()


def from_inventory(tenant, facts) -> None:
    """Keep the platform and version of the hosts a package inventory read
    (``HostOsFact`` rows), in bulk."""
    from api.models import Device, VirtualMachine

    from . import os_platform
    from .models import HostReading

    facts = list(facts)
    catalog = os_platform.load_catalog()
    rows: dict = {"device": [], "virtual_machine": []}
    for kind, model, joined in (
            ("device", Device, ("platform__eol_mapping", "device_type__platform__eol_mapping")),
            ("virtual_machine", VirtualMachine, ("platform__eol_mapping",))):
        by_host = {getattr(f, f"{kind}_id"): f for f in facts if getattr(f, f"{kind}_id")}
        for host in model.objects.filter(tenant=tenant, pk__in=list(by_host)).select_related(
                *joined).iterator(chunk_size=1000):
            fact = by_host[host.pk]
            t = os_platform.target(fact, catalog)
            version = os_platform.version_of(fact)
            for field, value, differ in (
                    ("platform", t.name if t else "",
                     t is not None and not os_platform.fits(platform_of(host), t)),
                    ("software_version", version, differs("software_version", version, host))):
                rows[kind].append(HostReading(
                    tenant=tenant, **{kind: host}, field=field, source="discovery",
                    value=value[:255], differs=differ, recorded=recorded(field, host)[:255],
                    seen_at=fact.collected_at))
    for kind, made in rows.items():
        HostReading.objects.bulk_create(
            made, batch_size=1000, update_conflicts=True,
            unique_fields=[kind, "field", "source"],
            update_fields=["value", "differs", "recorded", "seen_at"])


def names_of(tls: dict) -> list[str]:
    return [n for n in (tls.get("subject_cn"), *(tls.get("san_dns") or [])) if n]


def from_certificates(tenant, host, address, found, at) -> None:
    """A DNS name for the primary address of ``host``, from the certificates its
    ports showed. A name without a dot, a wildcard and an address name nobody."""
    from .address_host import is_hostname

    if host is None or host.primary_ip_id != address.pk:
        return
    for f in sorted(found, key=lambda f: int(f.port)):
        for name in names_of(f.tls or {}):
            name = str(name).strip().rstrip(".").lower()
            if "." in name and is_hostname(name):
                note(host, "certificate", {"dns_name": name}, at)
                return


# ─── reading ─────────────────────────────────────────────────────────────────


_JOINS = {"platform": (), "software_version": (), "serial_number": (),
          "dns_name": ("primary_ip",)}


def open_rows(tenant, hosts_q: Q, field: str, limit: int) -> list:
    """The readings of ``field`` that differ from the record now, on hosts of
    ``hosts_q``. The query finds those that did when they were read and those
    whose record was changed since; only these are compared again here (a
    platform by the caller, who knows the release)."""
    from .models import HostReading

    out = []
    for kind in ("device", "virtual_machine"):
        if (kind, field) == ("virtual_machine", "serial_number"):
            continue  # a VM has no serial number
        joins = [kind, *(f"{kind}__{j}" for j in _JOINS[field])]
        out += HostReading.objects.filter(
            tenant=tenant, field=field, **{f"{kind}__tenant": tenant}).filter(
            hosts_q).annotate(now=_recorded_sql(field, kind)).filter(
            Q(differs=True) | ~Q(recorded=F("now"))).select_related(*joins).order_by(
            f"{kind}__name", "source")[:limit]
    if field == "platform":
        return out
    return [r for r in out if differs(field, r.value, r.device or r.virtual_machine)]
