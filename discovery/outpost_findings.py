"""Findings of kind ``software`` for the device or VM an Outpost runs on.

An Outpost has no open port, it calls Danbyte. Each heartbeat says its version,
and Danbyte sees the address it comes from (``MonitoringEngine.agent_ip``, set
from the connection and never from what the agent says). When exactly one
device or VM of the tenant has that address, the Outpost is proposed as
installed there. The name the agent gives is only used for how sure it is: with
NAT in between, the address is the router's.

It is the kind ``software`` with ids of its own (:data:`PREFIX`): the rights,
the place on the page and Undo are the same. There is no observed port behind
it, so an Ignore is kept by id (``InventoryFindingDecision``).

An Outpost Danbyte reaches over SSH does not say its version, so there is no
finding for it.
"""
from __future__ import annotations

import ipaddress
import logging
from collections import defaultdict

from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.text import slugify

from .findings import Already, Refused, _check_created, application_for, row_host

log = logging.getLogger("danbyte.discovery")

NAME = "Danbyte Outpost"
PREFIX = "software:outpost:"
#: ``InstalledSoftware.version_source``: the version is what the Outpost says.
#: Blank once somebody sets another one, and then it is left alone.
SOURCE = "outpost"
#: An install is looked at again when the version or address changes, else once
#: in this time.
AGAIN = 24 * 3600


def is_id(fid: str) -> bool:
    return fid.startswith(PREFIX)


def _address(raw: str) -> str:
    """``raw`` as IPAM writes it, "" when it can be no host's own address."""
    try:
        ip = ipaddress.ip_address(raw)
    except ValueError:
        return ""
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return "" if ip.is_loopback or ip.is_unspecified or ip.is_link_local else str(ip)


def hosts(tenant_id) -> dict:
    """``{(kind, host id): (engine, address, host)}`` for the Outposts whose
    host is clear: nothing else calls from the address, and one device or VM
    has it. The engine seen last, when a host has several."""
    from api.models import IPAddress
    from monitoring.models import MonitoringEngine

    from .services import host_of

    by_address = defaultdict(list)
    for e in MonitoringEngine.objects.filter(
            tenant_id=tenant_id, kind=MonitoringEngine.REMOTE,
            transport=MonitoringEngine.PULL, enabled=True, last_seen_at__isnull=False,
    ).exclude(agent_ip="").only("agent_ip", "agent_version", "agent_hostname", "last_seen_at"):
        if address := _address(e.agent_ip):
            by_address[address].append(e)
    clear = {a: es[0] for a, es in by_address.items() if len(es) == 1 and es[0].agent_version}
    if not clear:
        return {}
    owners = defaultdict(dict)
    for ip in IPAddress.objects.filter(
            tenant_id=tenant_id, ip_address__in=list(clear)).select_related(
            "assigned_device", "assigned_interface__device", "assigned_vm",
            "assigned_vm_interface__vm"):
        kind, host = host_of(ip)
        if host is not None:
            owners[ip.ip_address][kind, str(host.pk)] = host
    out: dict = {}
    for address, found in owners.items():
        if len(found) != 1:
            continue
        (key, host), = found.items()
        engine = clear[address]
        if key not in out or out[key][0].last_seen_at < engine.last_seen_at:
            out[key] = (engine, address, host)
    return out


def _short(name: str) -> str:
    # "Core Switch 1" is the machine that calls itself core-switch-1.
    return slugify(name.partition(".")[0].replace("_", "-"))


def build(request, tenant, *, include_ignored=False, only=None) -> list[dict]:
    """The findings on the hosts the caller may view. ``only``: a
    ``(kind, host id)``."""
    from api.models import Application, Device, InstalledSoftware, VirtualMachine
    from auth_api import rbac

    from .models import InventoryFindingDecision

    found = hosts(tenant.pk)
    if only is not None:
        found = {k: v for k, v in found.items() if k == only}
    if found and not request.user.is_superuser:
        seen = set()
        for kind, model, slug in (("device", Device, "device"),
                                  ("virtual_machine", VirtualMachine, "virtualmachine")):
            ids = [pk for k, pk in found if k == kind]
            if ids:
                seen |= {(kind, str(pk)) for pk in rbac.restrict_queryset(
                    model.objects.filter(tenant=tenant, pk__in=ids), request.user, tenant,
                    slug, "view").values_list("pk", flat=True)}
        found = {k: v for k, v in found.items() if k in seen}
    if not found:
        return []
    app = Application.objects.filter(tenant=tenant).filter(
        Q(name__iexact=NAME) | Q(slug=slugify(NAME))).values("id", "name").first()
    have = {("device", str(d)) if d else ("virtual_machine", str(v))
            for d, v in InstalledSoftware.objects.filter(tenant=tenant).filter(
                Q(version_source=SOURCE) | Q(application_id=app["id"] if app else None)).filter(
                Q(device__in=[pk for k, pk in found if k == "device"])
                | Q(virtual_machine__in=[pk for k, pk in found if k == "virtual_machine"])
            ).values_list("device_id", "virtual_machine_id")}
    ignored = set(InventoryFindingDecision.objects.filter(
        tenant=tenant, key__startswith=PREFIX).values_list("key", flat=True))
    out = []
    for (kind, pk), (engine, address, host) in sorted(
            found.items(), key=lambda i: (i[1][2].name or "", i[0])):
        fid = f"{PREFIX}{kind}:{pk}"
        if (kind, pk) in have or (fid in ignored and not include_ignored):
            continue
        same = bool(engine.agent_hostname) and _short(engine.agent_hostname) == _short(
            host.name or "")
        out.append({
            "id": fid, "kind": "software",
            "host": {"kind": kind, "id": pk, "name": host.name or ""},
            "title": f"Add {NAME} {engine.agent_version} to {host.name}",
            "proposal": {"application": {"id": str(app["id"]), "name": app["name"]}
                         if app else None,
                         "application_name": NAME, "version": engine.agent_version},
            "outpost": {"address": address, "hostname": engine.agent_hostname,
                        "last_seen": engine.last_seen_at},
            "confidence": "high" if same else "medium",
            "ignored": fid in ignored, "evidence": [], "evidence_key": ""})
    return out


def accept(request, tenant, row) -> dict:
    from api.models import InstalledSoftware

    host = row_host(tenant, row)
    if host is None:
        raise Refused("Not found.")
    app, created = application_for(request.user, tenant, NAME)
    at = {row["host"]["kind"]: host}
    if InstalledSoftware.objects.filter(tenant=tenant, application=app, **at).exists():
        raise Already("The host already has this application.")
    inst = InstalledSoftware(
        tenant=tenant, application=app, version=row["proposal"]["version"][:64],
        version_source=SOURCE, source="discovery", last_seen=row["outpost"]["last_seen"], **at)
    inst.save()
    _check_created(request.user, tenant, "installedsoftware", inst, "software")
    out = {"kind": "software", "id": str(inst.pk), "name": f"{app.name} {inst.version}",
           "made": [app, inst] if created else [inst]}
    if created:
        out["application"] = {"id": str(app.pk), "name": app.name}
    return out


def heartbeat(engine) -> None:
    """An Outpost called: keep the version of its install. Costs one look in
    the cache unless the version or address changed, or a day went by. Never
    fails the heartbeat."""
    key, now = f"outpost-install:{engine.pk}", f"{engine.agent_version}|{engine.agent_ip}"
    try:
        if cache.get(key) == now:
            return
        cache.set(key, now, AGAIN)
        with transaction.atomic():
            _follow(engine)
    except Exception:
        log.exception("The installed version of Outpost %s was not updated", engine.pk)


def _follow(engine) -> None:
    from api.models import InstalledSoftware
    from audit.context import by_the_system

    from .accepting import restamp

    ours = InstalledSoftware.objects.filter(
        tenant_id=engine.tenant_id, source="discovery", version_source=SOURCE)
    if not engine.agent_version or not ours.exists():
        return
    for (kind, pk), (e, _address, _host) in hosts(engine.tenant_id).items():
        if e.pk != engine.pk:
            continue
        for inst in ours.filter(**{f"{kind}_id": pk}).select_related("application"):
            version = engine.agent_version[:64]
            # Somebody may have added the new version by hand.
            if inst.version != version and not InstalledSoftware.objects.filter(
                    application=inst.application_id, version=version,
                    **{f"{kind}_id": pk}).exists():
                with by_the_system("The Outpost has another version"):
                    inst.version = version
                    inst.from_banner = True
                    inst.save()
                restamp(engine.tenant, inst)
            # By UPDATE: that it still runs is no change to log.
            InstalledSoftware.objects.filter(pk=inst.pk).update(last_seen=timezone.now())
