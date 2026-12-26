"""Observed services and the review queue (#451 B3). Every endpoint answers
404 while Discovery is off for the active tenant. Service-scan rows need
``ipaddress`` view and are limited to addresses the caller may view; the
proposals about hosts (``platform``, ``version``, ``serial``, ``dns_name``,
``application``, ``link``;
``discovery.inventory_findings``) need ``installedsoftware`` view and are
limited to hosts the caller may view. The queue needs one of the two;
observed services need ``ipaddress`` view.

``discovery/services/``          GET: observed services
``discovery/findings/``          GET: proposals to review
``discovery/findings/accept/``   POST: create what the findings propose
                                 (*add* or *change* on it)
``discovery/findings/take-back/`` POST: remove what accepted findings made
``discovery/findings/ignore/``   POST: hide findings until the evidence
                                 changes, or show them again
"""
from __future__ import annotations

import uuid

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.models import IPAddress
from auth_api import rbac
from auth_api.people_scope import current as people_now

from . import (
    accepting,
    address_host,
    eol_findings,
    findings,
    findings_runs,
    gate,
    inventory_findings,
    outpost_findings,
)
from .api import _paginate, _ref, _visible_hosts_q, _visible_profiles
from .models import (
    AcceptedFinding,
    FindingDecision,
    HostOsFact,
    InventoryFindingDecision,
    InventoryHostResult,
    InventoryRun,
)

MAX_IDS = 500
ALL_KINDS = accepting.ALL_KINDS


def _need_ip_view(request, tenant):
    if not request.user.is_superuser and not rbac.has_action(
            request.user, tenant, "ipaddress", "view"):
        raise PermissionDenied("ipaddress.view required.")


def _may(request, tenant) -> tuple[bool, bool]:
    """``(service-scan rows, inventory rows)`` the caller may read; neither
    is a 403."""
    user = request.user
    if user.is_superuser:
        return True, True
    services = rbac.has_action(user, tenant, "ipaddress", "view")
    inventory = rbac.has_action(user, tenant, "installedsoftware", "view")
    if not (services or inventory):
        raise PermissionDenied("ipaddress.view or installedsoftware.view required.")
    return services, inventory


def _inventory_hosts_q(request, tenant):
    """Hosts the caller may view, narrowed like the observations: ``run``
    (the hosts it read), ``profile`` (hosts it read last), ``device``,
    ``virtual_machine``."""
    q = _visible_hosts_q(request, tenant)
    address = _uuid_param(request, "ip_address")
    if address is not None:
        # The inventory reads hosts, not addresses: only a DNS name is about one.
        return q & (Q(device__primary_ip=address) | Q(virtual_machine__primary_ip=address))
    run_id = _uuid_param(request, "run")
    if run_id is not None:
        run = InventoryRun.objects.filter(
            tenant=tenant, pk=run_id,
            profile__in=_visible_profiles(request, tenant).values("pk")).first()
        if run is None:
            raise NotFound("Not found.")
        hosts = InventoryHostResult.objects.filter(run=run)
        q &= (Q(device__in=hosts.filter(device__isnull=False).values("device_id"))
              | Q(virtual_machine__in=hosts.filter(virtual_machine__isnull=False)
                  .values("virtual_machine_id")))
    profile_id = _uuid_param(request, "profile")
    if profile_id is not None:
        if not _visible_profiles(request, tenant).filter(pk=profile_id).exists():
            raise NotFound("Not found.")
        facts = HostOsFact.objects.filter(tenant=tenant, run__profile_id=profile_id)
        q &= (Q(device__in=facts.filter(device__isnull=False).values("device_id"))
              | Q(virtual_machine__in=facts.filter(virtual_machine__isnull=False)
                  .values("virtual_machine_id")))
    for field in ("device", "virtual_machine"):
        value = _uuid_param(request, field)
        if value is not None:
            q &= Q(**{f"{field}_id": value})
    return q


def _uuid_param(request, name):
    raw = (request.query_params.get(name) or "").strip()
    if not raw:
        return None
    try:
        return uuid.UUID(raw)
    except ValueError:
        raise ValidationError({name: "Not a valid id."}) from None


def observations(request, tenant):
    """Observations the caller may see - current ones unless
    ``?current=false`` - narrowed by ``run``, ``profile``, ``ip_address``,
    ``device``, ``virtual_machine``, ``confidence`` and ``search``."""
    p = request.query_params
    current = (p.get("current") or "").strip().lower() not in ("false", "0")
    qs = findings.visible_observations(request, tenant, current=current)
    run_id = _uuid_param(request, "run")
    if run_id is not None:
        run = InventoryRun.objects.filter(
            tenant=tenant, pk=run_id,
            profile__in=_visible_profiles(request, tenant).values("pk")).first()
        if run is None:
            raise NotFound("Not found.")
        qs = qs.filter(ip_address__in=InventoryHostResult.objects.filter(
            run=run, ip_address__isnull=False).values("ip_address_id"))
    profile_id = _uuid_param(request, "profile")
    if profile_id is not None:
        if not _visible_profiles(request, tenant).filter(pk=profile_id).exists():
            raise NotFound("Not found.")
        qs = qs.filter(run__profile_id=profile_id)
    for field in ("ip_address", "device", "virtual_machine"):
        value = _uuid_param(request, field)
        if value is not None:
            qs = qs.filter(**{f"{field}_id": value})
    conf = (p.get("confidence") or "").strip()
    if conf:
        qs = qs.filter(confidence__in=[c for c in conf.split(",") if c])
    q = (p.get("search") or "").strip()
    if q:
        qs = qs.filter(Q(address__icontains=q) | Q(product__icontains=q)
                       | Q(service_name__icontains=q) | Q(banner__icontains=q))
    return qs


def observed_dict(o) -> dict:
    return {
        "id": str(o.pk), "address": o.address, "port": o.port, "protocol": o.protocol,
        "ip_address": str(o.ip_address_id), "device": _ref(o.device),
        "virtual_machine": _ref(o.virtual_machine), "service_name": o.service_name,
        "banner": o.banner, "product": o.product, "vendor": o.vendor, "version": o.version,
        "cpe": o.cpe, "os_guess": o.os_guess, "source": o.source, "rule": o.rule,
        "confidence": o.confidence, "http": o.http or {}, "tls": o.tls or {},
        "certificate": str(o.certificate_id) if o.certificate_id else None,
        "first_seen": o.first_seen, "last_seen": o.last_seen, "gone_at": o.gone_at,
        "run": str(o.run_id) if o.run_id else None,
    }


@extend_schema(summary="Observed services", tags=["discovery"],
               responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def discovery_services(request):
    """Open ports service scans found on addresses the caller may view.
    Filters: ``run``, ``profile``, ``ip_address``, ``device``,
    ``virtual_machine``, ``confidence``, ``search``, ``current`` (default
    true: ports open at the last scan)."""
    tenant = gate.require(request)
    _need_ip_view(request, tenant)
    qs = observations(request, tenant).order_by("address", "port", "pk")
    return _paginate(request, qs, lambda page: [observed_dict(o) for o in page])


def _rows(request, tenant, *, include_ignored=False):
    """The service-scan proposals (``discovery.findings``)."""
    from vulnerabilities.models import VulnerabilitySettings

    return findings.build(
        tenant, observations(request, tenant),
        vulnerabilities_on=VulnerabilitySettings.objects.filter(pk=1, enabled=True).exists(),
        include_ignored=include_ignored)


def _inventory_rows(request, tenant, *, include_ignored=False):
    """The proposals about hosts (``discovery.inventory_findings``)."""
    if _uuid_param(request, "ip_address") is not None:
        return inventory_findings.text_rows(
            tenant, _inventory_hosts_q(request, tenant), include_ignored=include_ignored,
            only=("dns_name",))
    return inventory_findings.build(request, tenant, _inventory_hosts_q(request, tenant),
                                    include_ignored=include_ignored)


def _all_rows(request, tenant, *, include_ignored=False):
    services, inventory = _may(request, tenant)
    rows = _rows(request, tenant, include_ignored=include_ignored) if services else []
    if inventory:
        rows += _inventory_rows(request, tenant, include_ignored=include_ignored)
        rows += _outpost_rows(request, tenant, include_ignored=include_ignored)
    return rows + _eol_rows(request, tenant, services, inventory,
                            include_ignored=include_ignored)


def _eol_rows(request, tenant, services, inventory, *, include_ignored=False):
    """The end-of-life products of applications (``discovery.eol_findings``)."""
    # The inventory reads hosts, not addresses.
    if _uuid_param(request, "ip_address") is not None:
        inventory = False
    return eol_findings.build(
        tenant, observations(request, tenant) if services else None,
        _inventory_hosts_q(request, tenant) if inventory else None,
        include_ignored=include_ignored)


def _outpost_rows(request, tenant, *, include_ignored=False):
    """The hosts that run an Outpost (``discovery.outpost_findings``). No run
    or profile found them, and they are about a host, not an address."""
    if any(_uuid_param(request, p) is not None for p in ("run", "profile", "ip_address")):
        return []
    only = None
    for kind in ("device", "virtual_machine"):
        if (pk := _uuid_param(request, kind)) is not None:
            only = (kind, str(pk))
    return outpost_findings.build(request, tenant, include_ignored=include_ignored, only=only)


def _platform_rows(request, tenant, platform, *, include_ignored=False):
    """Only the findings that propose ``platform``."""
    _services, inventory = _may(request, tenant)
    if not inventory:
        return []
    rows = inventory_findings.build(
        request, tenant, _inventory_hosts_q(request, tenant), include_ignored=include_ignored,
        only=("platform",))
    return [r for r in rows if (r["proposal"]["platform"] or {}).get("id") == str(platform)]


def _public(row: dict) -> dict:
    return {k: v for k, v in row.items() if k != "evidence_key"}


def _wants(request, name) -> bool:
    return (request.query_params.get(name) or "").strip().lower() in ("true", "1")


@extend_schema(summary="Discovery findings to review", tags=["discovery"],
               responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def discovery_findings(request):
    """Proposals from current observations: ``service``, ``software`` and
    ``cpe`` (``discovery.findings``, with ``ipaddress`` view), and from the
    hosts themselves: ``platform``, ``version``, ``serial``, ``dns_name``,
    ``application`` and ``link``
    (``discovery.inventory_findings``, with ``installedsoftware`` view).
    ``eol``, an application without an end-of-life product, comes from either
    (``discovery.eol_findings``). A host that runs an Outpost is a ``software``
    finding too (``discovery.outpost_findings``, with ``installedsoftware``
    view); it has ``outpost`` and no ``evidence``.
    Filters as observed services, plus ``kind``, ``ignored`` (``true``:
    ignored ones too) and ``acceptable`` (``true``: only those the caller may
    accept). Each row says whether they may (``can_accept``). ``totals`` counts
    the open ones by kind. ``platform`` answers only the ``platform`` findings
    that propose this one."""
    tenant = gate.require(request)
    p = request.query_params
    kinds = [k for k in (p.get("kind") or "").split(",") if k]
    if any(k not in ALL_KINDS for k in kinds):
        raise ValidationError({"kind": f"One of: {', '.join(ALL_KINDS)}."})
    ignored = _wants(request, "ignored")
    platform = _uuid_param(request, "platform")
    if platform is None:
        rows = _all_rows(request, tenant, include_ignored=ignored)
    else:
        rows = _platform_rows(request, tenant, platform, include_ignored=ignored)
    accepting.mark_acceptable(request.user, tenant, rows)
    if _wants(request, "acceptable"):
        rows = [r for r in rows if r["can_accept"]]
    totals = {k: sum(1 for r in rows if r["kind"] == k and not r["ignored"])
              for k in ALL_KINDS}
    if kinds:
        rows = [r for r in rows if r["kind"] in kinds]
    resp = _paginate(request, [_public(r) for r in rows], list)
    resp.data["totals"] = totals
    resp.data["without_host"] = _without_host(request, tenant)
    return resp


def _without_host(request, tenant) -> dict:
    """Open ports on addresses that no device or VM has."""
    services, _inventory = _may(request, tenant)
    if not services:
        return {"ports": 0, "addresses": 0}
    return observations(request, tenant).filter(
        device__isnull=True, virtual_machine__isnull=True).order_by().aggregate(
        ports=Count("pk"), addresses=Count("ip_address", distinct=True))


@extend_schema(summary="Add the device or VM of an address", tags=["discovery"],
               request=OpenApiTypes.OBJECT,
               responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def discovery_address_host(request, pk, kind):
    """For an address without a device or VM. GET: what the form starts from
    (``name`` from DNS or a certificate, ``name_from``, ``site_id``). POST: the
    create payload of a device (``kind`` ``device``) or VM
    (``virtual-machine``); it gets the address as its primary one, and the
    services on the address move to it. All or nothing. Needs *add* on the
    device or VM and *change* on the address."""
    tenant = gate.require(request)
    _need_ip_view(request, tenant)
    kind = "device" if kind == "device" else "virtual_machine"
    with transaction.atomic():
        qs = IPAddress.objects.filter(tenant=tenant, pk=pk)
        if not request.user.is_superuser:
            qs = rbac.restrict_queryset(qs, request.user, tenant, "ipaddress", "view")
        if request.method == "POST":
            # Locked by id: the visible set may join.
            qs = IPAddress.objects.select_for_update().filter(pk__in=list(
                qs.values_list("pk", flat=True)))
        ip = qs.first()
        if ip is None:
            raise NotFound("Not found.")
        if request.method == "POST":
            return Response(address_host.add(request, tenant, ip, kind), status=201)
        if address_host.has_host(ip):
            raise ValidationError({"detail": address_host.HAS_HOST})
        return Response(address_host.prefill(tenant, ip))


def _ids(request, most=MAX_IDS) -> list[str]:
    data = request.data if isinstance(request.data, dict) else {}
    ids = data.get("ids")
    if not isinstance(ids, list) or not ids or len(ids) > most \
            or not all(isinstance(i, str) and len(i) < 200 for i in ids):
        raise ValidationError({"ids": f"A list of 1 to {most} finding ids."})
    return ids


def accept_now(request, tenant, ids) -> dict:
    """Accept ``ids`` with what the caller may see of either kind."""
    services, inventory = _may(request, tenant)
    return accepting.accept(
        request, tenant, ids, services=services,
        inventory_q=_visible_hosts_q(request, tenant) if inventory else None)


@extend_schema(summary="Accept discovery findings", tags=["discovery"],
               request=OpenApiTypes.OBJECT,
               responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def discovery_findings_accept(request):
    """``{ids: [...]}`` of findings of any kind, accepted in the order they need
    each other (``discovery.accepting``): ``platform:`` puts the host on the
    platform (creating and mapping it as proposed); ``version:``, ``serial:``
    and ``dns_name:`` record what was read; ``application:`` creates
    the application with its package names; ``link:`` sets an application's
    package names; ``service:`` creates the Service; ``software:`` the install
    (and its application when the tenant has none of that name), linked to the
    service of the same port; ``join:`` links an install and a service that are
    both there; ``cpe:`` creates the product mapping; ``eol:`` sets the
    end-of-life product of an application. Each a normal change-logged object. Needs *add* on what is created and *change* on what
    is changed, site scope included; a row the caller may not create is refused
    and nothing of it stays.

    Answers ``created`` (``[{finding, kind, id, name, accepted}]``),
    ``already`` (ids whose object was there) and ``refused`` (``[{id, title,
    reason}]``). With ``background: true`` a list of more than 200 goes to a
    background run: ``202`` with ``run``."""
    tenant = gate.require(request)
    _may(request, tenant)
    background = isinstance(request.data, dict) and request.data.get("background") is True
    ids = _ids(request, findings_runs.MAX_IDS if background else MAX_IDS)
    if background and len(ids) > findings_runs.DIRECT_IDS:
        return findings_runs.hand_over(request, tenant, ids)
    return Response(accept_now(request, tenant, ids))


def accepted_rows(request, tenant):
    """Accepted findings on hosts the caller may view, and those that are
    about no single host."""
    services, inventory = _may(request, tenant)
    kinds = [*(findings.KINDS if services else ()),
             *(inventory_findings.KINDS if inventory else ()), eol_findings.KIND]
    mine = Q(kind__in=kinds)
    if inventory:
        mine |= Q(finding__startswith=outpost_findings.PREFIX)
    qs = AcceptedFinding.objects.filter(mine, tenant=tenant)
    hosts = _visible_hosts_q(request, tenant)
    if hosts:  # empty: every host
        qs = qs.filter(Q(device__isnull=True, virtual_machine__isnull=True) | hosts)
    if services and not request.user.is_superuser:
        ips = rbac.restrict_queryset(IPAddress.objects.filter(tenant=tenant), request.user,
                                     tenant, "ipaddress", "view")
        qs = qs.filter(Q(ip_address__isnull=True) | Q(ip_address__in=ips.values("pk")))
    return qs.select_related("device", "virtual_machine", "ip_address")


@extend_schema(summary="Accepted findings", tags=["discovery"],
               responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def discovery_findings_accepted(request):
    """What was accepted and not taken back, newest first, on hosts the caller
    may view. Filters: ``run``, ``profile`` (those that accepted by
    themselves), ``automatic`` (``true`` or ``false``), ``device``,
    ``virtual_machine``, ``ip_address``."""
    tenant = gate.require(request)
    qs = accepted_rows(request, tenant).filter(undone_at__isnull=True)
    for field in ("run", "profile", "device", "virtual_machine", "ip_address"):
        value = _uuid_param(request, field)
        if value is not None:
            qs = qs.filter(**{f"{field}_id": value})
    if request.query_params.get("automatic"):
        qs = qs.filter(automatic=_wants(request, "automatic"))
    return _paginate(request, qs.order_by("-accepted_at", "pk"),
                     lambda page: [accepted_dict(r) for r in page])


def accepted_dict(r) -> dict:
    host = r.device or r.virtual_machine
    return {
        "id": str(r.pk), "kind": r.kind, "title": r.title, "confidence": r.confidence,
        "host": {"kind": "device" if r.device_id else "virtual_machine", **_ref(host)}
        if host is not None else
        {"kind": "ip_address", **_ref(r.ip_address, "ip_address")}
        if r.ip_address_id else None,
        "automatic": r.automatic, "profile": r.profile_name,
        "accepted_by": people_now().stored(r.accepted_by_name, r.accepted_by_id),
        "accepted_at": r.accepted_at,
    }


@extend_schema(summary="Take accepted findings back", tags=["discovery"],
               request=OpenApiTypes.OBJECT,
               responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def discovery_findings_take_back(request):
    """``{ids: [...], ignore: true|false}`` with the ``accepted`` ids an accept
    answered: remove what each made. Something changed since, or used by
    something else, is left alone. ``ignore`` (default true) leaves the
    finding ignored. Needs *delete* on what goes and *change* on what was
    changed. Answers ``done`` and ``refused`` (``[{id, reason}]``)."""
    tenant = gate.require(request)
    ids = _ids(request)
    ignore = request.data.get("ignore", True)
    if not isinstance(ignore, bool):
        raise ValidationError({"ignore": "true or false."})
    records = accepted_rows(request, tenant).filter(
        pk__in=[i for i in ids if accepting.is_uuid(i)], undone_at__isnull=True)
    out = accepting.take_back(request.user, tenant, records, ignore=ignore)
    known = {*out["done"], *(r["id"] for r in out["refused"])}
    out["refused"] += [{"id": i, "reason": accepting.NOT_THERE} for i in ids if i not in known]
    return Response(out)


@extend_schema(summary="Ignore discovery findings", tags=["discovery"],
               request=OpenApiTypes.OBJECT,
               responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def discovery_findings_ignore(request):
    """``{ids: [...], ignore: true|false}``: hide findings until their
    evidence changes, or show them again. Needs what accepting would need:
    *add* on services or installed software, *change* on applications for
    ``cpe:``, ``eol:`` and ``link:``, *add* on applications for ``application:``,
    *change* on the host for ``platform:``, ``version:`` and ``serial:``, and
    on its address for ``dns_name:``."""
    tenant = gate.require(request)
    services, inventory = _may(request, tenant)
    ids = _ids(request)
    ignore = request.data.get("ignore", True)
    if not isinstance(ignore, bool):
        raise ValidationError({"ignore": "true or false."})
    user = request.user
    rows = {r["id"]: r for r in _rows(request, tenant, include_ignored=True)} if services else {}
    if inventory and any(i.partition(":")[0] in inventory_findings.KINDS for i in ids):
        rows.update({r["id"]: r for r in _inventory_rows(request, tenant,
                                                         include_ignored=True)})
    if inventory and any(outpost_findings.is_id(i) for i in ids):
        rows.update({r["id"]: r for r in _outpost_rows(request, tenant, include_ignored=True)})
    if any(eol_findings.app_of(i) for i in ids):
        rows.update({r["id"]: r for r in _eol_rows(request, tenant, services, inventory,
                                                   include_ignored=True)})
    wanted = {e["observed_id"] for fid in ids if fid in rows for e in rows[fid]["evidence"]}
    obs = {str(o.pk): o for o in findings.visible_observations(request, tenant).filter(
        pk__in=list(wanted))} if wanted else {}
    done, refused = [], []
    now = timezone.now()
    for fid in ids:
        row = rows.get(fid)
        if row is None:
            refused.append({"id": fid, "reason": "Not found."})
            continue
        if row["kind"] in accepting.ON_HOST or row["kind"] == "dns_name":
            slug = accepting.host_slug(row)
            host = findings.row_host(tenant, row)
            if host is not None and row["kind"] == "dns_name":
                slug, host = "ipaddress", host.primary_ip
            if host is None or not (user.is_superuser or rbac.can_act_on(
                    user, tenant, slug, "change", host)):
                refused.append({"id": fid, "reason": "You need permission to change "
                                                     f"{row['host']['name']}."})
                continue
        else:
            if not user.is_superuser and not rbac.has_action(
                    user, tenant, *accepting.NEEDS[row["kind"]]):
                refused.append({"id": fid, "reason": "You need permission to "
                                                     f"{accepting.WHAT[row['kind']]}."})
                continue
        if accepting.kept_by_id(fid):
            if ignore:
                InventoryFindingDecision.objects.update_or_create(
                    tenant=tenant, key=fid,
                    defaults={"kind": row["kind"], "evidence": row["evidence_key"],
                              "decided_by": user,
                              "decided_by_name": user.get_username()[:150],
                              "decided_at": now})
            else:
                InventoryFindingDecision.objects.filter(tenant=tenant, key=fid).delete()
            done.append(fid)
            continue
        for ev in row["evidence"]:
            o = obs.get(ev["observed_id"])
            if o is None:
                continue
            if ignore:
                FindingDecision.objects.update_or_create(
                    tenant=tenant, observed=o, kind=row["kind"],
                    defaults={"evidence": o.evidence_key(), "decided_by": user,
                              "decided_by_name": user.get_username()[:150],
                              "decided_at": now})
            else:
                FindingDecision.objects.filter(tenant=tenant, observed=o,
                                               kind=row["kind"]).delete()
        done.append(fid)
    return Response({"done": done, "refused": refused})
