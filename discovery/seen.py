"""When a scan last saw the port of a service, and which services a scan
brought. Read from the open ports, never written on the service: a scan that
does not find the port again changes nothing but what is shown."""
from __future__ import annotations

from django.db.models import Q


def of_services(tenant, services) -> dict:
    """``{service id: {source, last_seen, closed}}`` for ``services`` of
    ``tenant``. ``closed``: the last scan found none of its ports open."""
    from .models import AcceptedFinding, ObservedService

    services = list(services)
    out = {s.pk: {"source": "manual", "last_seen": None, "closed": False} for s in services}
    rows = list(ObservedService.objects.filter(tenant=tenant).filter(
        Q(device_id__in={s.device_id for s in services if s.device_id})
        | Q(virtual_machine_id__in={s.virtual_machine_id for s in services
                                    if s.virtual_machine_id})
        | Q(ip_address_id__in={s.ip_address_id for s in services if s.ip_address_id})
    ).values("pk", "device_id", "virtual_machine_id", "ip_address_id", "protocol", "port",
             "last_seen", "gone_at"))
    if not rows:
        return out
    by_port: dict = {}
    for r in rows:
        by_port.setdefault((r["protocol"], r["port"]), []).append(r)
    made = {}
    for rec in AcceptedFinding.objects.filter(
            tenant=tenant, kind="service", undone_at__isnull=True,
            finding__in=[f"service:{r['pk']}" for r in rows]).values_list("made", flat=True):
        made.update((m["id"], True) for m in rec)
    for s in services:
        ports = {k: v for k, v in (s.protocol_ports or {}).items() if v} \
            or {s.protocol: s.ports or []}
        mine = [r for proto, ps in ports.items() for p in ps
                for r in by_port.get((proto, int(p)), ()) if _is_at(s, r)]
        seen = out[s.pk]
        if str(s.pk) in made:
            seen["source"] = "discovery"
        if mine:
            seen["last_seen"] = max(r["last_seen"] for r in mine)
            seen["closed"] = all(r["gone_at"] is not None for r in mine)
    return out


def _is_at(s, row) -> bool:
    """A service on one address is on that address, else anywhere on its host."""
    if s.ip_address_id:
        return row["ip_address_id"] == s.ip_address_id
    return (s.device_id is not None and row["device_id"] == s.device_id) or (
        s.virtual_machine_id is not None and row["virtual_machine_id"] == s.virtual_machine_id)


def ports_of(tenant, installs) -> dict:
    """``{install id: number of open ports}`` for software without a service
    that a scan sees on more than one port of its host: nobody can tell which
    service it is, so somebody has to choose."""
    from .findings import product_ports

    installs = [i for i in installs if i.service_id is None]
    if not installs:
        return {}
    on = product_ports(tenant, {i.device_id for i in installs if i.device_id},
                       {i.virtual_machine_id for i in installs if i.virtual_machine_id})
    counts = {i.pk: len(on.get((i.device_id, i.virtual_machine_id,
                                i.application.name.lower()), ())) for i in installs}
    return {pk: n for pk, n in counts.items() if n > 1}


def touch_installs(tenant, run, now) -> None:
    """Software accepted from a banner was seen again: keep its *Last seen*, and
    its version while it is still the banner's own. Packages keep theirs in
    ``discovery.software``."""
    from api.models import InstalledSoftware
    from audit.context import by_the_system

    from .accepting import restamp
    from .banner_builds import package_url
    from .models import AcceptedFinding, ObservedService

    seen = {f"software:{o.pk}": o for o in ObservedService.objects.filter(
        run=run, gone_at__isnull=True).exclude(product="").only(
        "version", "banner", "product")}
    made = {m["id"]: seen[finding] for finding, rec in AcceptedFinding.objects.filter(
        tenant=tenant, undone_at__isnull=True, finding__in=list(seen)).values_list(
        "finding", "made") for m in rec if m["type"] == "api.installedsoftware"}
    with by_the_system("Another version seen by a service scan"):
        for i in InstalledSoftware.objects.filter(
                tenant=tenant, pk__in=list(made), source="discovery",
                version_source="banner").select_related("application"):
            o = made[str(i.pk)]
            url = package_url(o.banner)[:255]
            if o.version and (i.version != o.version[:64] or (url and i.purl != url)):
                i.version, i.purl = o.version[:64], url
                i.from_banner = True
                i.save()
                restamp(tenant, i)
    # By UPDATE: that a port is still open is no change to log.
    InstalledSoftware.objects.filter(tenant=tenant, pk__in=list(made), source="discovery").update(
        last_seen=now)
