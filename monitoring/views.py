"""Monitoring JSON endpoints for the SPA, mounted under ``/api/monitoring/``.

Milestone 2 ships ``check-now``. CRUD for templates/assignments and the
history/state read endpoints land in later milestones.
"""
from __future__ import annotations

from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import serializers

from drf_spectacular.utils import (
    extend_schema,
    inline_serializer,
    OpenApiParameter,
    OpenApiResponse,
)
from drf_spectacular.types import OpenApiTypes

import ipaddress as _ip
import re

from api.models import (
    VirtualChassis,
    Device,
    DeviceRole,
    DeviceType,
    Interface,
    IPAddress,
    Location,
    Prefix,
    Site,
    VirtualMachine,
)
from api.views import _get_active_tenant
from auth_api import rbac, working_site
from core.secret_routes import decides_outpost
from core.stored_secret import require_again

from django.db.models import BooleanField, Count, F, Func, Q
from django.db.models.functions import Coalesce

from django.utils import timezone

from .models import (
    Alert,
    CheckResult,
    CheckState,
    DeviceSnmp,
    MonitoringEngine,
    MonitoringSettings,
    SnmpProfile,
    SnmpProfileBinding,
    StateTransition,
)
from .neighbors import find_port
from .resolver import resolve_effective_checks
from .rollup import status_counts, status_rank, worst_status
from .runner import check_now
from .serializers import (
    AlertSerializer,
    CheckResultSerializer,
    DeviceSnmpSerializer,
    MonitoringSettingsSerializer,
    StateTransitionSerializer,
)
from danbyte_checks.snmp_facts import (
    SnmpFactsError,
    fetch_interfaces_sync,
    fetch_system_facts_sync,
)
from .snmp_resolve import resolve_device_profile
from .snmp_poll import poll_target
from .snmp_util import compute_device_utilization
from .snmp_drift import (
    _skip_not_present,
    apply_drift_action,
    compute_device_drift,
    sync_device_from_snmp,
)
from .vc_stack import stack_members, stack_owner, stack_state

# Cap the per-IP grid on a prefix page so a huge prefix can't return 100k rows.
GRID_CAP = 1000
# Prefix ids one bulk-status call takes - the same bound as the SLA status
# endpoint's, so a list page batches both alike.
MAX_STATUS_PREFIXES = 5000
# ``detail`` lists the checks behind a roll-up: for a detail page's monitoring
# bar, so it is honoured only for a handful of devices or VMs, and each lists
# its worst checks first, at most this many.
MAX_DETAIL_OWNERS = 25
MAX_DETAIL_CHECKS = 50


class _HostInet(Func):
    """``host(<ip_address>)::inet <op> <params>``, a boolean test on an address.

    The address with any stored mask dropped (a legacy row may carry one; the
    model reads it back bare), so containment matches what Python would say.
    Django compiles the column with its own alias: a raw ``api_ipaddress``
    bound to the outer query's join once this ran as a subquery, which made
    Postgres re-run it per check state (#437)."""

    output_field = BooleanField()

    def __init__(self, test, *params):
        super().__init__(F("ip_address"))
        self.test, self.params = test, list(params)

    def as_sql(self, compiler, connection, **extra):
        col, col_params = compiler.compile(self.source_expressions[0])
        return f"host({col})::inet {self.test}", [*col_params, *self.params]


def _child_ip_ids(prefix, tenant) -> list:
    """IDs of existing IPs in the prefix's tenant + VRF contained by its CIDR.

    The containment test runs in Postgres: reading every IP of the tenant into
    Python to test it cost ~0.8 s per prefix on a 41,000-address tenant (#430).
    """
    net = prefix.network
    if net is None:
        return []
    return list(
        IPAddress.objects.filter(tenant=tenant, vrf_id=prefix.vrf_id)
        .annotate(_inside=_HostInet("<<= %s::inet", str(net)))
        .filter(_inside=True)
        .values_list("id", flat=True)
    )


def _prefix_rollups(request, tenant, prefixes) -> dict:
    """``{prefix id: roll-up}`` for many prefixes at once (#430).

    Three queries whatever the number of prefixes: the caller's viewable IPs
    in the prefixes' VRFs and address span, their monitored check states, and
    nothing per prefix. Each prefix's children are found by a sorted pass per
    (VRF, family), as :func:`api.serializers.prefix_descendant_counts` does
    for prefixes. ``monitored_ips`` counts the children with a check, as the
    device and VM roll-ups and the prefix page do; excluded addresses and the
    caller's IP view scope apply as they do there."""
    import bisect

    from .exclusion import monitored

    nets = {}
    for p in prefixes:
        net = p.network
        if net is not None:
            nets[p.id] = (p.vrf_id, net)
    if not nets:
        return {}
    vrf_ids = {v for v, _ in nets.values() if v is not None}
    vrf_q = Q(vrf_id__in=vrf_ids)
    if any(v is None for v, _ in nets.values()):
        vrf_q |= Q(vrf_id__isnull=True)
    # Only the addresses that can sit in a requested prefix: the span from the
    # lowest to the highest address the prefixes cover, per family.
    span, spans = Q(), {}
    for version in (4, 6):
        fam = [n for _, n in nets.values() if n.version == version]
        if fam:
            spans[f"_in_span{version}"] = _HostInet(
                "BETWEEN %s::inet AND %s::inet",
                str(min(n.network_address for n in fam)),
                str(max(n.broadcast_address for n in fam)),
            )
            span |= Q(**{f"_in_span{version}": True})
    candidates = _viewable_ips(
        request, tenant, IPAddress.objects.filter(vrf_q).annotate(**spans).filter(span),
    )
    # Every candidate, sorted per (VRF, family); a prefix's children are one
    # contiguous run of it.
    addrs: dict = {}
    for ip_id, raw, vrf_id in candidates.order_by().values_list("id", "ip_address", "vrf_id"):
        try:
            a = _ip.ip_address(raw)
        except (ValueError, TypeError):
            continue
        addrs.setdefault((vrf_id, a.version), []).append((int(a), ip_id))
    for run in addrs.values():
        run.sort()
    starts = {k: [a for a, _ in run] for k, run in addrs.items()}
    # Their monitored states, in the order one prefix's query returned them.
    states_by_ip: dict = {}
    for seq, row in enumerate(monitored(_scope_ip_keyed(
        request, tenant,
        CheckState.objects.filter(target_ip__in=candidates.values("id")),
    ), tenant.id).values("target_ip_id", "status", "last_detail", "flapping_since")):
        states_by_ip.setdefault(row["target_ip_id"], []).append((seq, row))
    out: dict = {}
    for prefix_id, (vrf_id, net) in nets.items():
        key = (vrf_id, net.version)
        if key not in addrs:
            continue
        lo = bisect.bisect_left(starts[key], int(net.network_address))
        hi = bisect.bisect_right(starts[key], int(net.broadcast_address))
        children = addrs[key][lo:hi]
        rows = sorted(
            (s for _, ip_id in children for s in states_by_ip.get(ip_id, ())),
            key=lambda s: s[0],
        )
        if not rows:
            continue
        rows = [r for _, r in rows]
        statuses = [r["status"] for r in rows]
        out[str(prefix_id)] = {
            "status": worst_status(statuses),
            "counts": status_counts(statuses),
            "monitored_ips": len({r["target_ip_id"] for r in rows}),
            **_external_detail([r["last_detail"] for r in rows]),
            **_flap_rollup(r["flapping_since"] for r in rows),
        }
    return out


def _viewable_ips(request, tenant, qs):
    """Apply the caller's IP-address VIEW grant to an already tenant-bound qs."""
    return rbac.restrict_queryset(
        qs.filter(tenant=tenant),
        request.user,
        tenant,
        "ipaddress",
        "view",
    )


def _viewable_child_ip_ids(request, prefix, tenant) -> list:
    child_ids = _child_ip_ids(prefix, tenant)
    return list(
        _viewable_ips(
            request,
            tenant,
            IPAddress.objects.filter(id__in=child_ids),
        ).values_list("id", flat=True)
    )


def _viewable_exclusion_ids(request, tenant, assignment) -> list[str]:
    return [
        str(pk)
        for pk in _viewable_ips(
            request,
            tenant,
            assignment.exclusions.filter(tenant=tenant),
        ).values_list("id", flat=True)
    ]


def _scoped_get(request, model, slug, action, obj_id):
    """Fetch a tenant object by id, restricted to the caller's RBAC **row/site**
    scope for ``(slug, action)`` - not just type-level. Returns
    ``(obj|None, tenant)``. This is what closes the cross-site bypass: a viewer
    scoped to Site A gets ``None`` for a Site B object, same as the list views."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        return None, None
    qs = rbac.restrict_queryset(
        model.objects.filter(tenant=tenant),
        request.user, tenant, slug, action,
    )
    return qs.filter(id=obj_id).first(), tenant


def _get_ip(request, ip_id):
    """Tenant + RBAC-row-scoped IP fetch (view)."""
    return _scoped_get(request, IPAddress, "ipaddress", "view", ip_id)


def _scope_ip_keyed(request, tenant, qs, field="target_ip"):
    """Restrict an IP-keyed monitoring queryset (CheckState, CheckResult, Alert,
    StateTransition) to the IPs the caller may **view** - site-aware, via
    ``rbac.row_filter`` on ``ipaddress``. None grant → ``.none()``; unscoped
    grant → unchanged; scoped grant → ``field__in`` the viewable IPs. This is
    what stops a Site-A viewer from seeing Site-B checks/alerts/stats."""
    q = rbac.row_filter(request.user, tenant, "ipaddress", "view")
    if q is None:
        return qs.none()
    if q is True:
        return qs
    return qs.filter(
        **{f"{field}__in": IPAddress.objects.filter(tenant=tenant).filter(q)}
    )


def _scope_device_keyed(request, tenant, qs, field="device"):
    """Restrict a device-keyed monitoring queryset (DeviceSnmp) to the devices
    the caller may **view** - site-aware, via ``rbac.row_filter`` on
    ``device``. Same None/True/scoped semantics as :func:`_scope_ip_keyed`."""
    q = rbac.row_filter(request.user, tenant, "device", "view")
    if q is None:
        return qs.none()
    if q is True:
        return qs
    return qs.filter(
        **{f"{field}__in": Device.objects.filter(tenant=tenant).filter(q)}
    )


def _at_working_site(request, qs, field="target_ip"):
    """``qs`` cut to the addresses at the working site (a display filter on
    top of ``_scope_ip_keyed``). For the lists and figures only - never the
    views about one object or one page's ids."""
    return working_site.narrow_linked(qs, request, field, IPAddress, "ipaddress")


def _alert_base(request, tenant):
    """Tenant alerts scoped to the IPs the caller may view (site-aware, via the
    alert's target_ip). None grant → no alerts; unscoped grant → all."""
    return _scope_ip_keyed(request, tenant, Alert.objects.filter(tenant=tenant))


def _can_discover_into_prefix(request, tenant, prefix) -> bool:
    """Whether one IP-add grant covers the rows discovery will actually create.

    A prefix only propagates its site when auto_assign_site is enabled.
    Constrained add grants fail closed because responder addresses are unknown
    until after the scan; the normal IP form can evaluate those exact rows.
    """
    if request.user.is_superuser:
        return True
    destination_site_id = (
        prefix.site_id if prefix.auto_assign_site and prefix.site_id else None
    )
    for perm in rbac.applicable_permissions(request.user, tenant):
        types = perm.object_types or []
        if "ipaddress" not in types and "*" not in types:
            continue
        if "add" not in (perm.actions or []) or perm.constraints:
            continue
        site_ids = {site.pk for site in perm.sites.all()}
        if not site_ids:
            return True
        if destination_site_id is not None and destination_site_id in site_ids:
            return True
    return False


def _require(request, slug, action):
    """403 unless the caller holds ``action`` on ``slug`` (type-level) in the
    active tenant. Use for endpoints that don't fetch one specific row (e.g.
    discovery, which adds rows). Row-scoped endpoints use ``_scoped_get``."""
    tenant = _get_active_tenant(request)
    if request.user.is_superuser:
        return None
    if not rbac.has_action(request.user, tenant, slug, action):
        return Response({"detail": "Not permitted."}, status=403)
    return None


@extend_schema(
    summary="Run every effective check for one IP immediately",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="IP identity plus the freshly-run check outcomes.",
    ),
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def check_now_view(request, ip_id):
    """Run every effective check for one IP immediately and return the outcomes.

    Tenant-safe: the IP must belong to the caller's active tenant.
    """
    ip, tenant = _get_ip(request, ip_id)  # tenant + RBAC row/site scoped
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    if ip is None:
        return Response({"detail": "Not found."}, status=404)
    if ip.monitoring_excluded:
        return Response({"detail": "Excluded from monitoring."}, status=409)

    results = check_now(ip)
    return Response(
        {
            "ip_id": str(ip.id),
            "ip_address": ip.ip_address,
            "count": len(results),
            "results": results,
        }
    )


@extend_schema(
    summary="Effective checks for an IP with current state",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Resolved checks for the IP, each joined with its CheckState.",
    ),
)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def ip_checks_view(request, ip_id):
    """Effective checks for an IP, each joined with its current CheckState.
    Resolves on the fly, so checks show up here immediately after assignment -
    before the materialiser has run. Status over time is the timeline's and
    latency over time the latency endpoint's - neither is fetched per check
    here, which was one query per row on every open of the tab."""
    ip, tenant = _get_ip(request, ip_id)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    if ip is None:
        return Response({"detail": "Not found."}, status=404)
    if (denied := _require(request, "ipaddress", "view")):
        return denied

    resolved = resolve_effective_checks(ip)
    states = {
        s.template_id: s
        for s in CheckState.objects.filter(target_ip=ip).select_related("template")
    }

    checks = []
    for rc in resolved:
        st = states.get(rc.template.id)
        # Policy-sourced checks have no CheckAssignment - they're configured on
        # the Monitoring → Configuration policy, not per-IP.
        a = rc.assignment
        checks.append(
            {
                "template_id": str(rc.template.id),
                "template_name": rc.template.name,
                "kind": rc.kind,
                "source": rc.source,
                "prefix_id": str(rc.prefix.id) if rc.prefix else None,
                "assignment_id": str(a.id) if a else None,
                "interval_seconds": rc.interval_seconds,
                "interval_ms": rc.interval_ms,
                "record_every_seconds": rc.record_every_seconds,
                "degraded_enabled": rc.degraded_enabled,
                "params": rc.params,
                # Per-assignment override editing (M18) - only meaningful to edit
                # from the IP when the check is direct (not inherited/policy).
                "enabled": a.enabled if a else True,
                "schedule_mode": a.schedule_mode if a else None,
                "overrides": (a.overrides or {}) if a else {},
                "template_defaults": {
                    "interval_seconds": rc.template.interval_seconds,
                    "rise": rc.template.rise,
                    "fall": rc.template.fall,
                },
                "state": (
                    {
                        "status": st.status,
                        "since": st.since,
                        "last_checked": st.last_checked,
                        "last_latency_ms": st.last_latency_ms,
                        # What the last run found. For an externally-answered
                        # check this carries the open problems and which
                        # protocols that system cannot reach the host on -
                        # which is the answer to "why is this degraded".
                        "last_detail": st.last_detail,
                        "consecutive_success": st.consecutive_success,
                        "consecutive_fail": st.consecutive_fail,
                        "next_run": st.next_run,
                        "flapping_since": st.flapping_since,
                        "flap_count": st.flap_count,
                        "flap_cleared_at": st.flap_cleared_at,
                    }
                    if st
                    else None
                ),
            }
        )
    # The same roll-up the lists show, from the same helper: the IP's own page
    # said nothing about open problems or an unreachable protocol while the
    # prefix's row for that very address showed both, which reads as the detail
    # page disagreeing with the list it was opened from.
    from .exclusion import describe

    return Response({
        "ip_id": str(ip.id),
        "ip_address": ip.ip_address,
        "checks": checks,
        # Excluded / reset, who and why - from the address's own columns.
        "monitoring": describe(ip),
        **_external_detail([s.last_detail for s in states.values()]),
        **_flap_rollup(s.flapping_since for s in states.values()),
    })


@extend_schema(
    summary="Recent CheckResult rows for an IP",
    tags=["monitoring"],
    request=None,
    parameters=[
        OpenApiParameter(
            name="template",
            type=OpenApiTypes.UUID,
            location=OpenApiParameter.QUERY,
            description="Filter to a single check template.",
        ),
        OpenApiParameter(
            name="status",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Filter to a single result status.",
        ),
        OpenApiParameter(
            name="limit",
            type=OpenApiTypes.INT,
            location=OpenApiParameter.QUERY,
            description="Max rows to return (default 100, capped at 1000).",
        ),
    ],
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="A count and a list of serialized CheckResult rows.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def ip_history_view(request, ip_id):
    """Recent CheckResult rows for an IP, optionally filtered to one template."""
    ip, tenant = _get_ip(request, ip_id)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    if ip is None:
        return Response({"detail": "Not found."}, status=404)
    if (denied := _require(request, "ipaddress", "view")):
        return denied

    qs = (
        CheckResult.objects.filter(target_ip=ip)
        .select_related("engine")
        .order_by("-timestamp")
    )
    template = request.query_params.get("template")
    if template:
        qs = qs.filter(template_id=template)
    status_f = request.query_params.get("status")
    if status_f:
        qs = qs.filter(status=status_f)
    # ``before`` pages backwards through a busy check's samples by id - stable
    # while new rows keep arriving, which an offset would not be.
    before = request.query_params.get("before")
    if before and before.isdigit():
        qs = qs.filter(id__lt=int(before))
    try:
        limit = min(int(request.query_params.get("limit", 100)), 1000)
    except ValueError:
        limit = 100
    rows = list(qs[:limit + 1])
    more = len(rows) > limit
    rows = rows[:limit]
    return Response({
        "count": len(rows),
        "results": CheckResultSerializer(rows, many=True).data,
        "next_before": rows[-1].id if more and rows else None,
    })


@extend_schema(
    summary="Time-weighted uptime / SLA for an IP over a window",
    tags=["monitoring"],
    request=None,
    parameters=[
        OpenApiParameter(
            name="days",
            type=OpenApiTypes.INT,
            location=OpenApiParameter.QUERY,
            description="Window length in days (default 30, clamped 1-365).",
        ),
    ],
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Uptime / SLA summary for the IP over the window.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def ip_uptime_view(request, ip_id):
    """Time-weighted uptime / SLA for an IP over a window (``?days=30``)."""
    from .uptime import ip_uptime

    ip, tenant = _get_ip(request, ip_id)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    if ip is None:
        return Response({"detail": "Not found."}, status=404)
    if (denied := _require(request, "ipaddress", "view")):
        return denied
    try:
        days = int(request.query_params.get("days", 30))
    except ValueError:
        days = 30
    days = max(1, min(days, 365))
    return Response(ip_uptime(ip, days=days))


@extend_schema(
    summary="Prefix monitoring: assignments, child roll-up, and per-IP grid",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Prefix-level assignments, engine, a status roll-up across "
        "child IPs, and a per-IP status grid.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def prefix_checks_view(request, prefix_id):
    """Monitoring for a prefix: its prefix-level assignments, a roll-up across
    child IPs, and a per-IP status grid."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    prefix, tenant = _scoped_get(request, Prefix, "prefix", "view", prefix_id)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    if prefix is None:
        return Response({"detail": "Not found."}, status=404)

    from .address_rows import inherited_checks, runs_every
    from .models import CheckAssignment, MonitoringSettings

    every_of = runs_every(tenant)
    assignments = (
        CheckAssignment.objects.filter(tenant=tenant, prefix=prefix)
        .select_related("template")
        .prefetch_related("exclusions")
    )
    assignment_rows = [
        {
            "id": str(a.id),
            "template": {
                "id": str(a.template_id),
                "name": a.template.name,
                "kind": a.template.kind,
                # Template defaults - the UI shows these as override placeholders.
                "interval_seconds": a.template.interval_seconds,
                "rise": a.template.rise,
                "fall": a.template.fall,
            },
            "enabled": a.enabled,
            "apply_to_children": a.apply_to_children,
            "schedule_mode": a.schedule_mode,
            "overrides": a.overrides or {},
            # Effective interval = override if set, else the template's.
            "interval_seconds": (a.overrides or {}).get(
                "interval_seconds", a.template.interval_seconds
            ),
            # What it comes to: a check that follows the tenant ignores that.
            "runs_every": every_of(a.template, a),
            "exclusions": _viewable_exclusion_ids(request, tenant, a),
        }
        for a in assignments
    ]

    child_ids = _viewable_child_ip_ids(request, prefix, tenant)
    # Scope the child roll-up to IPs the caller may view - the prefix being
    # viewable doesn't imply every child IP is (grants can differ per type).
    states = list(
        _scope_ip_keyed(
            request, tenant,
            CheckState.objects.filter(target_ip_id__in=child_ids),
        )
        .select_related("target_ip")
        .values("target_ip_id", "target_ip__ip_address", "status",
                "target_ip__monitoring_excluded")
    )
    by_ip: dict = {}
    for s in states:
        e = by_ip.setdefault(
            s["target_ip_id"],
            {"id": str(s["target_ip_id"]), "ip_address": s["target_ip__ip_address"],
             "statuses": [], "excluded": s["target_ip__monitoring_excluded"]},
        )
        e["statuses"].append(s["status"])

    grid = sorted(
        (
            {
                "id": e["id"],
                "ip_address": e["ip_address"],
                "status": worst_status(e["statuses"]),
                "checks": len(e["statuses"]),
                "counts": status_counts(e["statuses"]),
                **({"excluded": True} if e["excluded"] else {}),
            }
            for e in by_ip.values()
        ),
        key=lambda r: _ip.ip_address(r["ip_address"]),
    )
    # The roll-up is over monitored addresses: an excluded one is not.
    counted = [g for g in grid if not g.get("excluded")]
    rollup_status = worst_status([g["status"] for g in counted]) if counted else None

    # Which engine (Outpost, or the built-in local) monitors this prefix.
    from .engines import engine_for_prefix

    engine = engine_for_prefix(prefix)

    return Response(
        {
            "prefix_id": str(prefix.id),
            "cidr": prefix.cidr,
            "engine": {
                "id": str(engine.id),
                "name": engine.name,
                "is_local": engine.is_local,
            },
            "last_discovered_at": prefix.last_discovered_at,
            "tenant_interval": MonitoringSettings.for_tenant(tenant).default_interval_seconds,
            "assignments": assignment_rows,
            "inherited": inherited_checks(
                request, tenant, [a.id for a in assignments], child_ids),
            "rollup": {
                "status": rollup_status,
                "counts": status_counts([g["status"] for g in counted]),
                "monitored_ips": len(counted),
                "total_ips": len(child_ids),
            },
            "ips": grid[:GRID_CAP],
            "truncated": len(grid) > GRID_CAP,
        }
    )


@extend_schema(
    summary="Device monitoring: roll-up and per-IP grid across its IPs",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="A status roll-up and per-IP status grid aggregated across "
        "every IP assigned to the device.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def device_checks_view(request, device_id):
    """Monitoring for a device: a roll-up across every IP assigned to it, plus a
    per-IP status grid. Checks attach to IPs (and a service's check lives on its
    IP), so a device has no checks of its own - this aggregates its IPs'."""
    device, tenant = _scoped_get(request, Device, "device", "view", device_id)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    if device is None:
        return Response({"detail": "Not found."}, status=404)

    ip_ids = list(
        _viewable_ips(
            request,
            tenant,
            IPAddress.objects.filter(assigned_device=device),
        ).values_list(
            "id", flat=True
        )
    )
    # Scope the per-IP roll-up to IPs the caller may view - device.view doesn't
    # imply ipaddress.view on every assigned IP (grants can differ per type).
    states = list(
        _scope_ip_keyed(
            request, tenant,
            CheckState.objects.filter(target_ip_id__in=ip_ids),
        )
        .select_related("target_ip")
        .values(
            "target_ip_id", "target_ip__ip_address", "status", "last_detail",
            "flapping_since", "target_ip__monitoring_excluded",
        )
    )
    by_ip: dict = {}
    for s in states:
        e = by_ip.setdefault(
            s["target_ip_id"],
            {
                "id": str(s["target_ip_id"]),
                "ip_address": s["target_ip__ip_address"],
                "statuses": [],
                "details": [],
                "flapping": [],
                "excluded": s["target_ip__monitoring_excluded"],
            },
        )
        e["statuses"].append(s["status"])
        e["details"].append(s["last_detail"])
        e["flapping"].append(s["flapping_since"])

    # What an external system says rides along per address and for the
    # device as a whole - the same chips the lists show, so the device page
    # cannot read healthier than the row it was opened from.
    grid = sorted(
        (
            {
                "id": e["id"],
                "ip_address": e["ip_address"],
                "status": worst_status(e["statuses"]),
                "checks": len(e["statuses"]),
                "counts": status_counts(e["statuses"]),
                **_external_detail(e["details"]),
                **_flap_rollup(e["flapping"]),
                **({"excluded": True} if e["excluded"] else {}),
            }
            for e in by_ip.values()
        ),
        key=lambda r: r["ip_address"],
    )
    # The roll-up is over monitored addresses: an excluded one is not.
    counted = [g for g in grid if not g.get("excluded")]
    rollup_status = worst_status([g["status"] for g in counted]) if counted else None

    return Response(
        {
            "device_id": str(device.id),
            "name": device.name,
            "rollup": {
                "status": rollup_status,
                "counts": status_counts([g["status"] for g in counted]),
                "monitored_ips": len(counted),
                "total_ips": len(ip_ids),
                **_flap_rollup(s["flapping_since"] for s in states),
            },
            "ips": grid[:GRID_CAP],
            "truncated": len(grid) > GRID_CAP,
            **_external_detail([s["last_detail"] for s in states]),
            **_flap_rollup(s["flapping_since"] for s in states),
        }
    )


@extend_schema(
    summary="Discover responders on one prefix now",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="A synchronous sweep summary, a skip reason, or a queued/"
        "queued-on-outpost acknowledgement with a run id.",
    ),
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def prefix_discover_view(request, prefix_id):
    """Discover responders on one prefix **now**.

    Small subnets sweep synchronously and return a summary (scanned / responders
    / created) so the UI can show "created N IPs" instantly. Larger subnets are
    enqueued onto an RQ worker (like Check-now) and return immediately with
    ``{"queued": true, "scanned": <host_count>}`` - a synchronous sweep of a
    /16 takes minutes and would blow past the proxy timeout (502). Cheap guards
    (bad CIDR / IPv6 / too-large) still resolve synchronously."""
    from django.conf import settings as dj_settings

    from .discovery import discover_prefix, enqueue_prefix_discovery
    from .models import MonitoringSettings

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    # Discovery seeds IPAddress rows - a source-of-truth write, so it needs the
    # same grant the IP form does (not just tenant membership).
    if not rbac.has_action(request.user, tenant, "ipaddress", "add"):
        return Response(
            {"detail": "You do not have permission to add IP addresses."},
            status=403,
        )
    # Site-aware: the prefix must be in the caller's row/site scope, or a
    # Site-A grant could seed IPs into a Site-B prefix by id. 404 (non-leaking).
    prefix = (
        rbac.restrict_queryset(
            Prefix.objects.filter(tenant=tenant).select_related("vrf"),
            request.user, tenant, "prefix", "view",
        )
        .filter(id=prefix_id)
        .first()
    )
    if prefix is None:
        return Response({"detail": "Not found."}, status=404)
    if not _can_discover_into_prefix(request, tenant, prefix):
        return Response(
            {"detail": "Your IP-add grant does not cover rows created here."},
            status=403,
        )

    msettings = MonitoringSettings.for_tenant(tenant)

    from .engines import engine_for_prefix
    from .models import MonitoringEngine
    from .next_discovery import cannot_by_hand

    net = prefix.network
    if net is None:
        return Response({"skipped": "bad_cidr", "created": 0})
    engine = engine_for_prefix(prefix)
    # What can't be swept is said at once, with why.
    if why := cannot_by_hand(prefix, msettings, engine):
        return Response({"skipped": why["code"], "why": why, "created": 0,
                         "engine": {"id": str(engine.id), "name": engine.name}})

    # A prefix served by a remote Outpost is swept **there**, not on the core
    # (the core can't reach the remote subnet): the Outpost gets it at its next
    # contact, whether the prefix is on auto-discover or not.
    if engine.kind == MonitoringEngine.REMOTE:
        _ask_outpost([prefix], engine)
        return Response(
            {"queued_on_outpost": True,
             "engine": {"id": str(engine.id), "name": engine.name}},
            status=202,
        )

    host_count = max(net.num_addresses - 2, 1) if net.prefixlen <= 30 else net.num_addresses
    sync_limit = getattr(dj_settings, "MONITORING_DISCOVER_SYNC_LIMIT", 4096)
    if host_count > sync_limit:
        # Fan the sweep out as one job per shard so the worker pool runs them
        # in parallel instead of one job grinding the whole range. The run_id
        # lets the UI poll live progress.
        res = enqueue_prefix_discovery(prefix, owner_id=request.user.pk)
        return Response(
            {"queued": True, "scanned": res.get("scanned", host_count),
             "shards": res.get("shards", 0), "run_id": res.get("run_id")},
            status=202,
        )

    return Response(discover_prefix(prefix, msettings))


def _ask_outpost(prefixes, engine) -> None:
    from . import sweeps
    from .models import MonitoringEngine

    for prefix in prefixes:
        sweeps.ask(prefix)
    # Told at its next poll that there is something to sweep.
    MonitoringEngine.objects.filter(pk=engine.pk).update(sweep_requested_at=timezone.now())


@extend_schema(
    summary="When discovery sweeps a prefix next, or why it doesn't",
    tags=["monitoring"], request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="``state``: off, blocked (with ``why``), running, waiting or planned "
        "(with ``next_at``), and what the ``last`` sweep found."),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def prefix_discovery_view(request, prefix_id):
    """What the prefix's Auto-discover button says (monitoring.next_discovery)."""
    from . import next_discovery

    prefix, tenant = _scoped_get(request, Prefix, "prefix", "view", prefix_id)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    if prefix is None:
        return Response({"detail": "Not found."}, status=404)
    said = next_discovery.describe(prefix)
    around = said["through"]
    if around and around["by"] == "parent" and not rbac.restrict_queryset(
            Prefix.objects.filter(pk=around["id"]), request.user, tenant, "prefix",
            "view").exists():
        said["through"] = {"by": "parent"}
    said["why"] = next_discovery.for_reader(said["why"], request.user)
    return Response(said)


@extend_schema(
    summary="Discover responders across many selected prefixes at once",
    tags=["monitoring"],
    request=inline_serializer(
        name="BulkDiscoverRequest",
        fields={
            "prefix_ids": serializers.ListField(
                child=serializers.UUIDField(), required=False
            ),
        },
    ),
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Queued acknowledgement with scan/shard counts and a run id.",
    ),
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def bulk_discover_view(request):
    """Discover responders across many selected prefixes at once. Always fans
    out onto the worker pool under a single `run_id` the UI polls (no inline
    path - bulk is for big selections). Skips IPv6 / too-large prefixes."""
    from .discovery import enqueue_bulk_discovery
    from .models import MonitoringSettings

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    if not rbac.has_action(request.user, tenant, "ipaddress", "add"):
        return Response(
            {"detail": "You do not have permission to add IP addresses."},
            status=403,
        )
    prefix_ids = request.data.get("prefix_ids") or []
    # Site-aware: only prefixes in the caller's row/site scope are discovered,
    # so a Site-A grant can't seed IPs into Site-B prefixes by id.
    prefixes = [
        p for p in rbac.restrict_queryset(
            Prefix.objects.filter(tenant=tenant, id__in=prefix_ids).select_related("vrf"),
            request.user, tenant, "prefix", "view",
        )
        if _can_discover_into_prefix(request, tenant, p)
    ]
    if not prefixes:
        return Response({"queued": False, "scanned": 0, "shards": 0, "skipped": 0})
    from .engines import engines_for_prefixes
    from .models import MonitoringEngine
    from .next_discovery import cannot_by_hand

    # An Outpost's prefixes are swept there: from here the same addresses may be
    # somebody else's.
    conf = MonitoringSettings.for_tenant(tenant)
    engines = engines_for_prefixes(prefixes)
    here, away, refused = [], {}, 0
    for p in prefixes:
        engine = engines[p.id]
        if engine.kind != MonitoringEngine.REMOTE:
            here.append(p)
        elif cannot_by_hand(p, conf, engine):
            refused += 1
        else:
            away.setdefault(engine.pk, (engine, []))[1].append(p)
    for engine, theirs in away.values():
        _ask_outpost(theirs, engine)
    res = enqueue_bulk_discovery(here, conf, owner_id=request.user.pk)
    res["skipped"] += refused
    on_outposts = sum(len(theirs) for _engine, theirs in away.values())
    return Response(
        {"queued": bool(res["run_id"]), **res, "on_outposts": on_outposts},
        status=202 if res["run_id"] or on_outposts else 200,
    )


@extend_schema(
    summary="Live progress for a fanned-out discovery run",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Progress counters plus found/done/percent flags.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def discover_run_view(request, run_id):
    """Live progress for a fanned-out discovery run (polled by the UI). Returns
    counters + a `done` flag; reports `done` for an unknown/expired run so the
    poller stops cleanly."""
    from .discovery import run_progress

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    prog = run_progress(run_id)
    # Unknown/expired OR a run started by another tenant → report "done" so the
    # poller stops without revealing another tenant's run (its cidr/counters).
    wrong_owner = (
        not request.user.is_superuser
        and prog is not None
        and prog.get("owner") != str(request.user.pk)
    )
    if (
        prog is None
        or prog.get("tenant") != str(tenant.id)
        or wrong_owner
    ):
        return Response({"run_id": run_id, "found": False, "done": True, "percent": 100})
    prog["found"] = True
    prog.pop("tenant", None)
    prog.pop("owner", None)
    return Response(prog)


@extend_schema(
    methods=["GET"],
    summary="Get the active tenant's monitoring settings",
    tags=["monitoring"],
    request=None,
    responses=MonitoringSettingsSerializer,
)
@extend_schema(
    methods=["PUT", "PATCH"],
    summary="Update the active tenant's monitoring settings",
    tags=["monitoring"],
    request=MonitoringSettingsSerializer,
    responses=MonitoringSettingsSerializer,
)
@api_view(["GET", "PUT", "PATCH"])
@permission_classes([IsAuthenticated])
def settings_view(request):
    """Get or update the active tenant's monitoring settings (singleton row)."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    obj = MonitoringSettings.for_tenant(tenant)
    if request.method == "GET":
        return Response(MonitoringSettingsSerializer(obj).data)
    # Monitoring settings are a tenant-wide admin setting - only admins may
    # change them (matches the Settings → General UI placement).
    from auth_api.permissions import can_manage_admin

    if not can_manage_admin(request.user, tenant):
        return Response({"detail": "Admin access required."}, status=403)
    ser = MonitoringSettingsSerializer(
        obj, data=request.data, partial=request.method == "PATCH",
        context={"request": request},
    )
    ser.is_valid(raise_exception=True)
    vrf = ser.validated_data.get("snmp_default_vrf")
    if vrf is not None and vrf.tenant_id != tenant.id:
        return Response(
            {"snmp_default_vrf_id": "Not in the active tenant."}, status=400
        )
    # Guard: skip / flap-exclude statuses must belong to the active tenant.
    for field in ("skip_ip_statuses", "flap_exclude_ip_statuses"):
        for st in ser.validated_data.get(field, []):
            if st.tenant_id != tenant.id:
                return Response(
                    {field: "A status is not in the active tenant."},
                    status=400,
                )
    engine = ser.validated_data.get("default_engine")
    if engine is not None and engine.tenant_id != tenant.id:
        return Response(
            {"default_engine": "Not in the active tenant."}, status=400
        )
    if engine is not None and engine.kind == "remote" and engine.pk != obj.default_engine_id:
        decides_outpost(request, tenant, "make this Outpost the default")
    for arp_src in ser.validated_data.get("arp_source_devices") or []:
        if arp_src.tenant_id != tenant.id:
            return Response(
                {"arp_source_devices": "Not in the active tenant."}, status=400
            )
    ser.save()
    return Response(ser.data)


@extend_schema(
    summary="Stale monitoring engines for the active tenant",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="A list of stale remote engines with last-seen and stalled-"
        "check counts.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def engine_health_view(request):
    """Stale monitoring engines for the active tenant (issue #154).

    Drives the "engine unreachable" banner: any enabled remote engine with
    ``stale_since`` set (stamped by the dispatcher's health sweep). Readable
    by every authenticated user - operational status, not engine management.
    """
    from django.utils import timezone

    from .models import CheckState, MonitoringEngine

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    now = timezone.now()
    stale = [
        {
            "id": str(eng.id),
            "name": eng.name,
            "stale_since": eng.stale_since.isoformat(),
            "last_seen_at": (
                eng.last_seen_at.isoformat() if eng.last_seen_at else None
            ),
            "stalled_checks": CheckState.objects.filter(
                engine=eng, next_run__lte=now
            ).count(),
        }
        for eng in MonitoringEngine.objects.filter(
            tenant=tenant, enabled=True, stale_since__isnull=False
        )
    ]
    # The fast lane is a process, not an engine, but "down while fast checks
    # exist" is the same kind of news: those checks are on the minute beat
    # at their fallback interval until it is back.
    from .fastlane import fast_states, lane_alive, lane_stats

    fast_count = _scope_ip_keyed(request, tenant, fast_states()).filter(tenant=tenant).count()
    stats = lane_stats()
    return Response({
        "stale_engines": stale,
        "fast_lane": {
            "alive": lane_alive(now),
            "checks": stats.get("checks") if stats else 0,
            "probes_per_s": stats.get("probes_per_s") if stats else 0,
            "at": stats.get("at") if stats else None,
            "fast_checks_here": fast_count,
        },
    })


@extend_schema(
    methods=["GET"],
    summary="Read the monitoring engine bound to a site/location/prefix",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="The bound engine id (null means inherit).",
    ),
)
@extend_schema(
    methods=["PUT"],
    summary="Set the monitoring engine bound to a site/location/prefix",
    tags=["monitoring"],
    request=inline_serializer(
        name="EngineBindingRequest",
        fields={
            "engine_id": serializers.UUIDField(
                required=False, allow_null=True
            ),
        },
    ),
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="The engine id now bound (null if cleared).",
    ),
)
@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def engine_binding_view(request, scope, object_id):
    """Read/write the monitoring engine bound to a device/site/location/prefix.

    GET returns ``{engine_id}``; PUT ``{engine_id}`` sets it (null clears →
    inherit). Prefix bindings drive subnet discovery and prefix-policy checks.
    """
    from auth_api.object_types import model_for
    from auth_api.permissions import can_manage_admin

    from .engines import binding_engine_id, set_binding
    from .models import MonitoringEngine, MonitoringEngineBinding

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    if scope not in (
        MonitoringEngineBinding.SCOPE_DEVICE,
        MonitoringEngineBinding.SCOPE_SITE,
        MonitoringEngineBinding.SCOPE_LOCATION,
        MonitoringEngineBinding.SCOPE_PREFIX,
    ):
        return Response({"detail": "Unknown scope."}, status=400)

    # Row/site scope the bound object itself (the scope string is the RBAC slug):
    # a Site-A grant must not read or rebind a Site-B site/location/prefix by id.
    # Deployment/tenant admins bypass (they hold the wildcard grant anyway).
    is_admin = can_manage_admin(request.user, tenant)
    model = model_for(scope)

    def _in_scope(action: str) -> bool:
        if is_admin or model is None:
            return True
        return (
            rbac.restrict_queryset(
                model.objects.filter(tenant=tenant),
                request.user, tenant, scope, action,
            )
            .filter(id=object_id)
            .exists()
        )

    if request.method == "GET":
        if not _in_scope("view"):
            return Response({"detail": "Not found."}, status=404)
        return Response({"engine_id": binding_engine_id(tenant, scope, object_id)})

    # Assigning an engine is a change to the scoped object - gate on that (or admin).
    if not (is_admin or rbac.has_action(request.user, tenant, scope, "change")):
        return Response({"detail": "Not allowed."}, status=403)
    if not _in_scope("change"):
        return Response({"detail": "Not found."}, status=404)
    eid, bad = _binding_id(request, "engine_id")
    if bad is not None:
        return bad
    engine = None
    if eid:
        engine = MonitoringEngine.objects.filter(id=eid, tenant=tenant).first()
        if engine is None:
            return Response({"engine_id": "Not found."}, status=400)
    # An Outpost is handed the logins of what it is put in front of. Clearing
    # a binding counts: the next one up may be an Outpost.
    if str(engine.id if engine else "") != (binding_engine_id(tenant, scope, object_id) or "") \
            and (engine.kind == MonitoringEngine.REMOTE if engine else
                 MonitoringEngine.objects.filter(
                     tenant=tenant, kind=MonitoringEngine.REMOTE).exists()):
        decides_outpost(request, tenant, "put this behind another Outpost")
    set_binding(tenant, scope, object_id, engine)
    return Response({"engine_id": str(engine.id) if engine else None})


def _binding_id(request, field):
    """The id a binding PUT names in ``field``: a UUID string, or ``None`` to
    clear. ``(value, None)``, or ``(None, response)`` with the 400 to return.

    A body that leaves the field out, or sends ``""``, is refused rather than
    read as "clear": a partial or half-built payload must not reset a binding
    to inherit (#324). Only an explicit ``null`` clears.
    """
    import uuid

    data = request.data
    if not isinstance(data, dict) or field not in data:
        return None, Response(
            {field: "This field is required. Send null to clear the binding."},
            status=400,
        )
    value = data.get(field)
    if value is None:
        return None, None
    try:
        return str(uuid.UUID(str(value))), None
    except ValueError:
        return None, Response({field: "Expected an id, or null to clear."}, status=400)


@extend_schema(
    summary="Engine kinds a driver has registered",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="{'kinds': [{kind, label, description, fields, "
        "configure_path}]} - the engine kinds beyond local and remote.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def engine_kinds_view(request):
    """What an engine can be, beyond an Outpost.

    The engines list reads this to know that a `zabbix` engine is configured
    on the Zabbix page rather than enrolled with a token.
    """
    from .engine_drivers import engine_kinds

    return Response({"kinds": [k.payload() for k in engine_kinds()]})


@extend_schema(
    summary="Every selectable check kind, built-in and registered",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="{'kinds': [{value, label}]} - the built-in enum plus any "
        "kind a plugin or engine driver registered.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def check_kinds_view(request):
    """What a check can be.

    The checker registry is the source of truth for what can actually run, so
    the form asks it rather than restating the list in TypeScript - which is
    how a registered kind (a Zabbix check, a plugin's own) could exist on the
    server and be unreachable from the UI.
    """
    from .models import check_kinds

    return Response({
        "kinds": [{"value": value, "label": label} for value, label in check_kinds()]
    })


@extend_schema(
    summary="Check-state names and colours the tenant has overridden",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="{'labels': {state: {id, name, color, text_color}}} - only "
        "the states a Status row claims; the rest keep their shipped names.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def status_labels_view(request):
    """What this tenant calls each check state.

    Every monitoring surface reads this once and overlays it on the shipped
    palette, so a tenant that calls ``down`` "Critical" sees Critical in the
    table, the rollup badge, the filter rail and the charts alike.
    """
    from .status_labels import status_labels

    tenant = _get_active_tenant(request)
    return Response({"labels": status_labels(tenant)})


@extend_schema(
    summary="Overall monitoring stats for the active tenant",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Status/kind breakdowns, totals, a result series, and recent "
        "state transitions for the monitoring dashboard.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def stats_view(request):
    """Overall monitoring stats for the active tenant - drives the Monitoring
    dashboard: status + kind breakdowns, totals, and recent transitions."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)

    # Site-aware: the dashboard counts/series must reflect only the IPs the
    # caller may view, or a Site-A viewer would learn Site-B's totals.
    # Excluded addresses are not monitored, so they are not counted.
    from .exclusion import monitored

    states = monitored(_at_working_site(request, _scope_ip_keyed(
        request, tenant, CheckState.objects.filter(tenant=tenant))), tenant.id)
    by_status = {
        row["status"]: row["n"]
        for row in states.values("status").annotate(n=Count("id"))
    }
    by_kind = {
        row["kind"]: row["n"]
        for row in states.values("kind").annotate(n=Count("id"))
    }
    total_states = sum(by_status.values())
    monitored_ips = states.values("target_ip_id").distinct().count()

    recent = (
        _at_working_site(request, _scope_ip_keyed(
            request, tenant, StateTransition.objects.filter(tenant=tenant)))
        .select_related("template", "target_ip", "engine")
        .order_by("-at")[:20]
    )
    hours = request.query_params.get("hours")
    hours = int(hours) if hours in SERIES_HOURS else 24
    series, bucket = _result_series(request, tenant, hours)
    from .fastlane import lane_alive, lane_stats

    fast_checks = states.filter(interval_ms__isnull=False).count()
    lane = lane_stats() or {}
    # Availability over the window from the same buckets the chart draws:
    # up over up-plus-down, degraded counting as reachable.
    up_n = sum(p["up"] + p["degraded"] for p in series)
    down_n = sum(p["down"] for p in series)
    availability = round(100.0 * up_n / (up_n + down_n), 2) if (up_n + down_n) else None
    from datetime import timedelta

    from .charts import (
        alerts_per_day,
        bucket_seconds,
        latency_by_kind,
        latency_percentiles,
        viewer_tz,
    )

    since = timezone.now() - timedelta(hours=hours)
    from .counting import trim_results

    scoped_results = trim_results(_at_working_site(request, _scope_ip_keyed(
        request, tenant, CheckResult.objects.filter(tenant=tenant)
    )), since=since, tenant_id=tenant.id)
    tz = viewer_tz(request, tenant)
    q = rbac.row_filter(request.user, tenant, "ipaddress", "view")
    ip_filter = None if q is True else (
        IPAddress.objects.filter(tenant=tenant).filter(q) if q else IPAddress.objects.none()
    )
    site = working_site.active_site(request)
    if site is not None:
        ip_filter = working_site.narrow_to(
            IPAddress.objects.filter(tenant=tenant) if ip_filter is None else ip_filter,
            site, "ipaddress")

    return Response(
        {
            "by_status": by_status,
            "by_kind": by_kind,
            "total_checks": total_states,
            "monitored_ips": monitored_ips,
            "templates": tenant.check_templates.count(),
            "channels": tenant.notification_channels.filter(enabled=True).count(),
            "series": series,
            "series_hours": hours,
            "series_bucket": bucket,
            "recent_transitions": StateTransitionSerializer(recent, many=True).data,
            "availability_pct": availability,
            # The estate's latency per bucket - p50 says how it feels, p95
            # says who is suffering.
            "latency_series": latency_percentiles(
                scoped_results, since, timezone.now(), bucket_seconds(hours)
            ),
            # The same, one line per check kind: a ping and an HTTPS fetch
            # do not belong on one curve.
            "latency_by_kind": latency_by_kind(
                scoped_results, since, timezone.now(), bucket_seconds(hours)
            ),
            # Opened against resolved, per day over the window (a day at
            # least, so the 24 h view still has a bar to compare).
            "alerts_series": alerts_per_day(
                tenant, since - timedelta(hours=0 if hours > 24 else 24 * 6),
                timezone.now(), tz, ip_filter,
            ),
            # Sub-minute checks in the caller's view, and the lane's own pulse
            # (deployment-wide - one process runs every tenant's).
            "fast_lane": {
                "fast_checks": fast_checks,
                "alive": lane_alive(),
                "checks": lane.get("checks", 0),
                "probes_per_s": lane.get("probes_per_s", 0),
            },
        }
    )


#: The windows the results chart offers. 720 h is the result-retention
#: ceiling - anything longer would draw from rows the pruner already removed.
SERIES_HOURS = ("24", "168", "720")


def _result_series(request, tenant, hours: int = 24) -> tuple[list[dict], str]:
    """Counts of check results over the last ``hours``, grouped into
    reachable / degraded / down buckets - drives the dashboard area chart.
    Hour buckets up to three days, day buckets beyond, so a month is thirty
    bars rather than seven hundred. Site-aware: only the caller's viewable
    IPs contribute."""
    from datetime import timedelta

    from django.db.models.functions import TruncDay, TruncHour
    from django.utils import timezone

    from .counting import trim_results

    since = timezone.now() - timedelta(hours=hours)
    hourly = hours <= 72
    rows = (
        trim_results(_at_working_site(request, _scope_ip_keyed(
            request, tenant,
            CheckResult.objects.filter(tenant=tenant, timestamp__gte=since),
        )), since=since, tenant_id=tenant.id)
        .annotate(h=TruncHour("timestamp") if hourly else TruncDay("timestamp"))
        .values("h", "status")
        .annotate(n=Count("id"))
    )
    buckets: dict = {}
    for r in rows:
        key = r["h"].isoformat()
        b = buckets.setdefault(key, {"t": key, "up": 0, "degraded": 0, "down": 0})
        status = r["status"]
        if status in ("up",):
            b["up"] += r["n"]
        elif status == "degraded":
            b["degraded"] += r["n"]
        elif status in ("down", "stale"):
            b["down"] += r["n"]
    return sorted(buckets.values(), key=lambda x: x["t"]), ("hour" if hourly else "day")


@extend_schema(
    summary="Force an immediate check of many IPs and/or prefixes",
    tags=["monitoring"],
    request=inline_serializer(
        name="BulkCheckNowRequest",
        fields={
            "ip_ids": serializers.ListField(
                child=serializers.UUIDField(), required=False
            ),
            "prefix_ids": serializers.ListField(
                child=serializers.UUIDField(), required=False
            ),
        },
    ),
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Counts of targets/checks armed, jobs dispatched, and a run id.",
    ),
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def bulk_check_now_view(request):
    """Force an immediate check of many targets - selected IPs and/or every IP
    in selected prefixes. Materialises their checks, arms them (next_run=now),
    and dispatches through the worker so state + results update properly."""
    from django.utils import timezone

    from .scheduler import dispatch, materialise_ip

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    if (denied := _require(request, "ipaddress", "view")):
        return denied

    ip_ids = request.data.get("ip_ids") or []
    prefix_ids = request.data.get("prefix_ids") or []

    ip_qs = rbac.restrict_queryset(
        IPAddress.objects.filter(tenant=tenant, id__in=ip_ids),
        request.user, tenant, "ipaddress", "view",
    )
    prefix_qs = rbac.restrict_queryset(
        Prefix.objects.filter(tenant=tenant, id__in=prefix_ids).select_related("vrf"),
        request.user, tenant, "prefix", "view",
    )
    ips = set(ip_qs)
    for prefix in prefix_qs:
        child_ids = _viewable_child_ip_ids(request, prefix, tenant)
        ips.update(
            _viewable_ips(
                request,
                tenant,
                IPAddress.objects.filter(id__in=child_ids),
            )
        )
    # Excluded addresses are left alone - not materialised, not armed.
    excluded = sum(1 for ip in ips if ip.monitoring_excluded)
    ips = {ip for ip in ips if not ip.monitoring_excluded}

    if not ips:
        return Response({"targets": 0, "checks": 0, "excluded": excluded})

    now = timezone.now()
    from .resolver import PrefixIndex

    index = PrefixIndex(tenant.id)
    for ip in ips:
        materialise_ip(ip, now=now, prefix_index=index)
    # Re-read at each step: an address excluded since the read above stays
    # parked - never re-armed, where an Outpost's /work would claim it.
    states = CheckState.objects.filter(
        tenant=tenant, target_ip__in=ips, target_ip__monitoring_excluded=False
    )
    # Progress tracks every selected check, including one a worker is running
    # right now - it finishes on its own and counts as done like the rest.
    armed_ids = [str(i) for i in states.values_list("id", flat=True)]
    # Arm only what nobody holds. Clearing in_flight on a running check handed
    # it to a second worker, and whichever finished last overwrote the other's
    # verdict - a down host could read "up" with its alert still firing (#220).
    armed = states.filter(in_flight=False).update(next_run=now)
    running = len(armed_ids) - armed
    result = dispatch()  # enqueue onto the worker (claims them: in_flight=True)
    run_id = _seed_check_run(armed_ids, tenant, request.user)
    return Response(
        {"targets": len(ips), "checks": armed, "already_running": running,
         "jobs": result["jobs"], "run_id": run_id, "excluded": excluded}
    )


# ─── Check-now live progress (Redis-backed, ephemeral) ───────────────────────
# dispatch() claims the armed checks (in_flight=True) and the worker pool clears
# in_flight as each completes - so progress is just "how many are still in
# flight". We stash the batch's CheckState ids under an opaque run id the UI
# polls.
_CHECK_RUN_TTL = 3600


def _check_run_key(run_id) -> str:
    return f"check:run:{run_id}"


def _seed_check_run(ids: list[str], tenant, owner):
    import json
    import uuid

    import django_rq

    if not ids:
        return None
    run_id = uuid.uuid4().hex
    try:
        conn = django_rq.get_connection("default")
        conn.hset(
            _check_run_key(run_id),
            mapping={
                "total": len(ids), "ids": json.dumps(ids),
                "tenant": str(tenant.id),
                "owner": str(owner.pk),
            },
        )
        conn.expire(_check_run_key(run_id), _CHECK_RUN_TTL)
    except Exception:  # noqa: BLE001 - progress is best-effort
        return None
    return run_id


@extend_schema(
    summary="Live progress for a bulk Check-now run",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Pending/done counts and a percent for the polled run.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def check_run_view(request, run_id):
    """Live progress for a bulk Check-now run (polled by the UI). `pending` is
    the count still in flight; `done` when none remain. Unknown/expired → done."""
    import json

    import django_rq

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    try:
        raw = django_rq.get_connection("default").hgetall(_check_run_key(run_id))
    except Exception:  # noqa: BLE001
        raw = None
    if not raw:
        return Response({"run_id": run_id, "found": False, "done": True, "percent": 100})
    g = {
        (k.decode() if isinstance(k, bytes) else k): (
            v.decode() if isinstance(v, bytes) else v
        )
        for k, v in raw.items()
    }
    if (
        g.get("tenant") != str(tenant.id)
        or (
            not request.user.is_superuser
            and g.get("owner") != str(request.user.pk)
        )
    ):
        return Response({"run_id": run_id, "found": False, "done": True, "percent": 100})
    ids = json.loads(g.get("ids", "[]"))
    total = int(g.get("total", 0) or 0)
    pending = CheckState.objects.filter(
        tenant=tenant, id__in=ids, in_flight=True
    ).count()
    done = pending == 0
    done_count = total if done else max(total - pending, 0)
    percent = 100 if done else (round(done_count / total * 100) if total else 100)
    return Response(
        {"run_id": run_id, "found": True, "total": total, "done_count": done_count,
         "pending": pending, "done": done, "percent": percent}
    )


@extend_schema(
    summary="Alerts for the active tenant with severity/status counts",
    tags=["monitoring"],
    request=None,
    parameters=[
        OpenApiParameter(
            name="status",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="firing (default) or resolved.",
        ),
        OpenApiParameter(
            name="severity",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Filter by severity (critical/warning/info).",
        ),
        OpenApiParameter(
            name="ack",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="acknowledged or unacknowledged.",
        ),
        OpenApiParameter(
            name="q",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Free-text search over IP, description, or rule name.",
        ),
        OpenApiParameter(
            name="site",
            type=OpenApiTypes.UUID,
            location=OpenApiParameter.QUERY,
            description="Filter to alerts on IPs at this site.",
        ),
        OpenApiParameter(
            name="explained",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            enum=["include", "exclude", "only"],
            description="Alerts a down upstream explains (#450): include "
            "(default), exclude, or only them.",
        ),
        OpenApiParameter(name="kind", type=OpenApiTypes.STR, location=OpenApiParameter.QUERY,
                         description="Filter by check kind."),
        OpenApiParameter(name="ip", type=OpenApiTypes.UUID, location=OpenApiParameter.QUERY,
                         description="Alerts on this IP."),
        OpenApiParameter(name="device", type=OpenApiTypes.UUID,
                         location=OpenApiParameter.QUERY,
                         description="Alerts on IPs assigned to this device."),
        OpenApiParameter(name="template", type=OpenApiTypes.UUID,
                         location=OpenApiParameter.QUERY,
                         description="Alerts of this check template."),
        OpenApiParameter(name="root_cause", type=OpenApiTypes.UUID,
                         location=OpenApiParameter.QUERY,
                         description="Alerts a root-cause incident explains."),
    ],
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Severity/status counts plus the filtered, serialized alerts.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def alerts_view(request):
    """Alerts for the active tenant - firing by default. Returns severity/status
    counts (for the sidebar badge + filter chips) plus the filtered list."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"counts": {}, "results": []})

    base = _at_working_site(request, _alert_base(request, tenant))
    counts = {
        "firing": base.filter(status="firing").count(),
        "resolved": base.filter(status="resolved").count(),
        "acknowledged": base.filter(
            status="firing", acknowledged_at__isnull=False
        ).count(),
    }
    for sev in ("critical", "warning", "info"):
        counts[sev] = base.filter(status="firing", severity=sev).count()
    # Root cause (#450): firing alerts a down upstream explains, and those
    # waiting for their upstreams. ``firing`` still counts every one.
    counts["explained"] = base.filter(status="firing", notify_state="explained").count()
    counts["held"] = base.filter(status="firing", notify_state="held").count()

    qs = base.select_related(
        "target_ip", "template", "acknowledged_by", "root_cause__device"
    ).prefetch_related("target_ip__tags")
    explained = request.query_params.get("explained", "include")
    if explained == "exclude":
        qs = qs.exclude(notify_state="explained")
    elif explained == "only":
        qs = qs.filter(notify_state="explained")
    root_cause = request.query_params.get("root_cause")
    if root_cause:
        qs = qs.filter(root_cause_id=root_cause)
    status = request.query_params.get("status", "firing")
    if status in ("firing", "resolved"):
        qs = qs.filter(status=status)
    severity = request.query_params.get("severity")
    if severity:
        qs = qs.filter(severity=severity)
    ack = request.query_params.get("ack")
    if ack == "acknowledged":
        qs = qs.filter(acknowledged_at__isnull=False)
    elif ack == "unacknowledged":
        qs = qs.filter(acknowledged_at__isnull=True)
    # Free-text narrowing - target IP, its description, or the rule name - and
    # a site filter, so a long alert list is navigable.
    q = (request.query_params.get("q") or "").strip()
    if q:
        qs = qs.filter(
            Q(target_ip__ip_address__icontains=q)
            | Q(target_ip__description__icontains=q)
            | Q(template__name__icontains=q)
        )
    site = request.query_params.get("site")
    if site:
        qs = qs.filter(target_ip__site_id=site)
    # Alert kind (ssh, tls_cert, ping, …) - lets the cert/key-health "SSH key
    # drift" tile deep-link to just those alerts.
    kind = request.query_params.get("kind")
    if kind:
        qs = qs.filter(kind=kind)
    # One object, one check, one window - what a status-strip segment asks:
    # "which alerts were open while this was going on?". An alert overlaps
    # the window when it opened before its end and was not resolved before
    # its start.
    ip = request.query_params.get("ip")
    if ip:
        qs = qs.filter(target_ip_id=ip)
    device = request.query_params.get("device")
    if device:
        qs = qs.filter(target_ip__assigned_device_id=device)
    template = request.query_params.get("template")
    if template:
        qs = qs.filter(template_id=template)
    from .history import window as _window

    if request.query_params.get("since") or request.query_params.get("until"):
        since, until = _window(request.query_params)
        qs = qs.filter(opened_at__lt=until).filter(
            Q(resolved_at__isnull=True) | Q(resolved_at__gt=since)
        )
    rows = list(qs.order_by("-opened_at")[:200])

    # Annotate which firing alerts are currently muted by a silence - one
    # silence fetch, matched in python (no per-row query).
    _annotate_silenced(tenant, rows)

    return Response(
        {"counts": counts, "results": AlertSerializer(rows, many=True).data}
    )


def _annotate_silenced(tenant, alerts):
    """Set ``_silenced`` on each firing alert covered by an active silence."""
    from django.utils import timezone

    from .models import Silence
    from .notify import silence_covers

    firing = [a for a in alerts if a.status == "firing"]
    if not firing:
        return
    now = timezone.now()
    silences = list(
        Silence.objects.filter(
            tenant=tenant, starts_at__lte=now, ends_at__gt=now
        ).select_related("match_prefix").prefetch_related("match_devices")
    )
    for a in firing:
        if any(silence_covers(s, a) for s in silences):
            a._silenced = True


@extend_schema(
    summary="IPs flapping a lot for the active tenant",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="A list of the tenant's most-flapping IPs.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def flapping_view(request):
    """IPs flapping a lot for the active tenant (the 'go check on it' list)."""
    from .flapping import flapping_ips

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"results": []})
    # Site-aware: restrict to the IPs the caller may view (None grant → empty).
    q = rbac.row_filter(request.user, tenant, "ipaddress", "view")
    if q is None:
        return Response({"results": []})
    viewable = None if q is True else IPAddress.objects.filter(q)
    site = working_site.active_site(request)
    if site is not None:
        viewable = working_site.narrow_to(
            IPAddress.objects.filter(tenant=tenant) if viewable is None else viewable,
            site, "ipaddress")
    return Response({"results": flapping_ips(tenant, viewable_ips=viewable)})


def _without_key(params, key):
    out = {k: v for k, v in params.items() if k != key}
    return out


def _clear_flapping_states(request, tenant, states_qs):
    """Clear the flapping states the caller may *change* the address of.
    The change grant rather than view: confirming a host is fine is a
    statement about the record, and a viewer does not get to make it."""
    from .flapping import clear_flapping

    q = rbac.row_filter(request.user, tenant, "ipaddress", "change")
    if q is None:
        return Response({"detail": "Forbidden."}, status=403)
    if q is not True:
        states_qs = states_qs.filter(target_ip__in=IPAddress.objects.filter(tenant=tenant).filter(q))
    states = list(states_qs.select_related("target_ip", "template"))
    cleared = clear_flapping(states, request.user)
    return Response({"cleared": cleared})


@extend_schema(
    summary="Confirm checks are not flapping",
    tags=["monitoring"],
    request=inline_serializer(
        name="FlappingClearRequest",
        fields={
            "state_ids": serializers.ListField(child=serializers.UUIDField(), required=False),
            "ip_ids": serializers.ListField(child=serializers.UUIDField(), required=False),
            "device_ids": serializers.ListField(child=serializers.UUIDField(), required=False),
        },
    ),
    responses=OpenApiResponse(response=OpenApiTypes.OBJECT, description="How many cleared."),
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def flapping_clear_view(request):
    """Clear the flapping state on checks, addresses or devices - the operator
    has looked and the host is fine. Needs ``ipaddress.change`` on each
    address; the rest of the request is simply not cleared."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    body = request.data or {}
    state_ids = [str(x) for x in (body.get("state_ids") or [])]
    ip_ids = [str(x) for x in (body.get("ip_ids") or [])]
    device_ids = [str(x) for x in (body.get("device_ids") or [])]
    if not (state_ids or ip_ids or device_ids):
        return Response({"detail": "Nothing to clear."}, status=400)
    qs = CheckState.objects.filter(tenant=tenant, flapping_since__isnull=False).filter(
        Q(id__in=state_ids) | Q(target_ip_id__in=ip_ids)
        | Q(target_ip__assigned_device_id__in=device_ids)
    )
    return _clear_flapping_states(request, tenant, qs)


@extend_schema(summary="Confirm an address is not flapping", tags=["monitoring"], request=None)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def ip_flapping_clear_view(request, ip_id):
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    qs = CheckState.objects.filter(tenant=tenant, target_ip_id=ip_id, flapping_since__isnull=False)
    template = (request.data or {}).get("template_id")
    if template:
        qs = qs.filter(template_id=template)
    return _clear_flapping_states(request, tenant, qs)


# ─── exclusion and the availability reset ────────────────────────────────


class IpExcludeBody(serializers.Serializer):
    excluded = serializers.BooleanField()
    reason = serializers.CharField(
        required=False, allow_blank=True, max_length=200, default="",
    )


class IpResetBody(serializers.Serializer):
    #: A day, counted from midnight in the viewer's timezone. Omitted: now.
    since = serializers.DateField(required=False, allow_null=True)
    #: Count all history again (the reset removed).
    clear = serializers.BooleanField(required=False, default=False)
    #: Required: a reset changes what SLA figures say.
    reason = serializers.CharField(max_length=200)


def _changeable_ip(request, ip_id):
    """``(ip, tenant, None)``, or ``(None, None, response)``: 404 when the
    caller cannot see the address, 403 when they cannot change it - the
    grant "Confirm not flapping" needs, for the same reason."""
    ip, tenant = _get_ip(request, ip_id)
    if tenant is None:
        return None, None, Response({"detail": "No active tenant."}, status=403)
    if ip is None:
        return None, None, Response({"detail": "Not found."}, status=404)
    ip, _ = _scoped_get(request, IPAddress, "ipaddress", "change", ip_id)
    if ip is None:
        return None, None, Response({"detail": "Forbidden."}, status=403)
    return ip, tenant, None


@extend_schema(
    summary="Exclude an address from monitoring, or include it again",
    tags=["monitoring"],
    request=IpExcludeBody,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="``{monitoring: {...}}`` - the address's exclusion and reset.",
    ),
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def ip_exclude_view(request, ip_id):
    """Park every check on the address (exclude) or re-arm them (include).
    Open alerts close, with who and why; the time off is not counted as
    availability. Needs ``ipaddress.change`` on the address."""
    from .exclusion import describe, set_excluded

    ip, tenant, denied = _changeable_ip(request, ip_id)
    if denied:
        return denied
    body = IpExcludeBody(data=request.data or {})
    body.is_valid(raise_exception=True)
    set_excluded(
        ip, body.validated_data["excluded"], request.user,
        reason=body.validated_data.get("reason") or "",
    )
    ip.refresh_from_db()
    return Response({"monitoring": describe(ip)})


@extend_schema(
    summary="Count an address's availability from a date (or from now)",
    tags=["monitoring"],
    request=IpResetBody,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="``{monitoring: {...}, counts_from, agreements}``.",
    ),
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def ip_reset_availability_view(request, ip_id):
    """Uptime, SLA and availability for the address count from ``since``
    (a day, from midnight in the viewer's timezone) or from now; earlier
    history is kept but not counted. ``clear`` counts everything again. A
    reason is required. Needs ``ipaddress.change``, and ``slaagreement.change``
    on every active agreement whose figures count the address."""
    from datetime import datetime, time

    from .charts import viewer_tz
    from .counting import affected_agreements, reset, touched_from
    from .models import SlaAgreement

    ip, tenant, denied = _changeable_ip(request, ip_id)
    if denied:
        return denied
    body = IpResetBody(data=request.data or {})
    body.is_valid(raise_exception=True)
    data = body.validated_data
    tz = viewer_tz(request, tenant)
    now = timezone.now()
    if data.get("clear"):
        if ip.availability_since is None:
            return Response({"detail": "No reset to clear."}, status=409)
        counts_from = None
    elif data.get("since") is None:
        counts_from = now
    else:
        day = data["since"]
        if day > now.astimezone(tz).date():
            raise serializers.ValidationError({"since": ["Can't be in the future."]})
        if ip.created_at and day < ip.created_at.astimezone(tz).date():
            raise serializers.ValidationError({"since": ["Before the address existed."]})
        counts_from = min(datetime.combine(day, time(0), tz), now)

    # A reset rewrites the open (and not yet frozen) periods of every
    # agreement that counts the address - an SLA change, and needs the grant
    # for one. A closed period that ended before it is not touched.
    agreements = affected_agreements(ip, touched_from(ip.availability_since, counts_from))
    if agreements and not request.user.is_superuser:
        allowed = rbac.restrict_queryset(
            SlaAgreement.objects.filter(tenant=tenant, pk__in=[a.pk for a in agreements]),
            request.user, tenant, "slaagreement", "change",
        ).count()
        if allowed != len(agreements):
            return Response(
                {"detail": "Resetting this address changes SLA figures - needs change "
                           "permission on the agreements that count it."},
                status=403,
            )
    monitoring = reset(
        ip, counts_from=counts_from, user=request.user, reason=data["reason"],
        tz=tz, now=now, agreements=agreements,
    )
    return Response({
        "monitoring": monitoring,
        "counts_from": counts_from,
        "agreements": len(agreements),
    })


@extend_schema(summary="Confirm a device is not flapping", tags=["monitoring"], request=None)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def device_flapping_clear_view(request, device_id):
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    qs = CheckState.objects.filter(
        tenant=tenant, target_ip__assigned_device_id=device_id, flapping_since__isnull=False
    )
    return _clear_flapping_states(request, tenant, qs)


@extend_schema(
    summary="Acknowledge or unacknowledge a firing alert",
    tags=["monitoring"],
    request=inline_serializer(
        name="AlertAckRequest",
        fields={
            "note": serializers.CharField(required=False, allow_blank=True),
        },
    ),
    parameters=[
        OpenApiParameter(
            name="action",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Pass 'unack' to clear the acknowledgement.",
        ),
    ],
    responses=AlertSerializer,
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def alert_ack_view(request, alert_id):
    """Acknowledge / unacknowledge a firing alert. Body: ``{"note": "..."}``;
    ``?action=unack`` clears it."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    alert = (
        _alert_base(request, tenant)
        .select_related("target_ip", "template")
        .filter(id=alert_id)
        .first()
    )
    if alert is None:
        return Response({"detail": "Not found."}, status=404)

    from .alerts import set_acknowledged

    set_acknowledged(
        alert,
        request.query_params.get("action") != "unack",
        actor=request.user,
        note=(request.data or {}).get("note", ""),
    )
    return Response(AlertSerializer(alert).data)


@extend_schema(
    summary="Global paged list of every monitored check (CheckState)",
    tags=["monitoring"],
    request=None,
    parameters=[
        OpenApiParameter(
            name="status",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Filter by status ('all' or omit for no filter).",
        ),
        OpenApiParameter(
            name="kind",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Filter by check kind.",
        ),
        OpenApiParameter(
            name="search",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Search over IP address or template name.",
        ),
        OpenApiParameter(
            name="ordering",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Sort key (e.g. -last_checked, ip, status, latency).",
        ),
        OpenApiParameter(
            name="page",
            type=OpenApiTypes.INT,
            location=OpenApiParameter.QUERY,
            description="1-based page number.",
        ),
        OpenApiParameter(
            name="page_size",
            type=OpenApiTypes.INT,
            location=OpenApiParameter.QUERY,
            description="Rows per page (default 50, capped at 200).",
        ),
    ],
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Paged check rows plus per-status counts for filter tabs.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def checks_list_view(request):
    """Every monitored check (CheckState) for the tenant - the global "Checks"
    list. Supports status/kind/search filters + ordering + paging, and returns
    per-status counts so the UI can render quick-filter tabs with badges."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"count": 0, "results": [], "status_counts": {}})

    # Site-aware: only the caller's viewable IPs' checks appear in the list AND
    # the per-status counts.
    from .engines import SOURCE_EXPR
    from .history import apply_target_filters, facet_counts, paginate
    from .timeline import segments_for_pairs

    params = request.query_params
    base = (
        _at_working_site(request, _scope_ip_keyed(
            request, tenant, CheckState.objects.filter(tenant=tenant)))
        .annotate(source=SOURCE_EXPR)
    )

    # Counts across all statuses (before any filter) so the tabs are stable
    # regardless of which one is selected - the dashboard donut links here.
    status_counts = {
        row["status"]: row["n"]
        for row in base.values("status").annotate(n=Count("id")).order_by()
    }
    status_counts["all"] = sum(status_counts.values())

    def apply(qs, p):
        """Everything the rail sends: the shared target dimensions plus what a
        check itself carries. Status is a list here, unlike the old tab."""
        qs = apply_target_filters(qs, p)
        statuses = [v for v in (p.get("status") or "").split(",") if v and v != "all"]
        if statuses:
            qs = qs.filter(status__in=statuses)
        source = (p.get("source") or "").strip()
        if source:
            qs = qs.filter(source__in=[v for v in source.split(",") if v])
        engine = (p.get("engine") or "").strip()
        if engine:
            qs = qs.filter(engine_id__in=[v for v in engine.split(",") if v])
        flapping = (p.get("flapping") or "").strip()
        if flapping == "1":
            qs = qs.filter(flapping_since__isnull=False)
        elif flapping == "0":
            qs = qs.filter(flapping_since__isnull=True)
        excluded = (p.get("excluded") or "").strip()
        if excluded in ("1", "0"):
            qs = qs.filter(target_ip__monitoring_excluded=excluded == "1")
        if (p.get("sign_in") or "").strip() == "waiting":
            # SSH checks that keep their login to themselves.
            from .host_key_trust import waiting_checks

            qs = qs.filter(pk__in=waiting_checks(tenant_id=tenant.id))
        return qs

    qs = apply(base, params)

    ordering = params.get("ordering", "-last_checked")
    order_map = {
        "ip": ("target_ip__ip_address",),
        "-ip": ("-target_ip__ip_address",),
        "status": ("status", "target_ip__ip_address"),
        "-status": ("-status", "target_ip__ip_address"),
        "last_checked": ("last_checked", "target_ip__ip_address"),
        "-last_checked": ("-last_checked", "target_ip__ip_address"),
        "latency": ("last_latency_ms",),
        "-latency": ("-last_latency_ms",),
        "since": ("since", "target_ip__ip_address"),
        "-since": ("-since", "target_ip__ip_address"),
        "kind": ("kind", "target_ip__ip_address"),
        "-kind": ("-kind", "target_ip__ip_address"),
        "source": ("source", "target_ip__ip_address"),
        "-source": ("-source", "target_ip__ip_address"),
        "check": ("template__name", "target_ip__ip_address"),
        "-check": ("-template__name", "target_ip__ip_address"),
        "device": ("target_ip__assigned_device__name", "target_ip__ip_address"),
        "-device": ("-target_ip__assigned_device__name", "target_ip__ip_address"),
        "site": ("_site_name", "target_ip__ip_address"),
        "-site": ("-_site_name", "target_ip__ip_address"),
    }
    if ordering.lstrip("-") == "site":
        qs = qs.annotate(
            _site_name=Coalesce(
                F("target_ip__site__name"),
                F("target_ip__prefix__site__name"),
                F("target_ip__assigned_device__site__name"),
            )
        )
    qs = qs.order_by(*order_map.get(ordering, order_map["-last_checked"]))
    qs = qs.select_related(*CHECK_ROW_RELATED)
    rows, total, page, page_size = paginate(qs, params)

    # ``strip=<days>`` adds status-over-time segments per row - two queries
    # for the page, not two per row.
    strip_days = params.get("strip")
    segments: dict = {}
    since = until = None
    if strip_days and strip_days.isdigit():
        from datetime import timedelta

        from django.utils import timezone

        until = timezone.now()
        since = until - timedelta(days=max(1, min(int(strip_days), 365)))
        segments = segments_for_pairs(
            tenant.id, [(r.target_ip_id, r.template_id) for r in rows], since, until
        )

    results = []
    for st in rows:
        row = check_row(st)
        if segments:
            row["segments"] = segments.get((str(st.target_ip_id), str(st.template_id)), [])
        results.append(row)
    # ``with=figures`` adds the window's availability, coverage, incidents and
    # latency per row, from the rollups - one query per rollup slice.
    if "figures" in (params.get("with") or "").split(","):
        from .figures import window_from_params

        _add_figures(tenant, rows, results, window_from_params(params))
    source_counts = {
        r["source"]: r["n"]
        for r in base.values("source").annotate(n=Count("id")).order_by()
    }
    facets = facet_counts(
        base, params,
        ("status", "kind", "source", "site", "device_type", "role", "platform",
         "template", "engine"),
        apply, status_field="status",
    )
    # One bucket, counted like the others (every filter but its own).
    flapping_now = apply(base, _without_key(params, "flapping")).filter(
        flapping_since__isnull=False
    ).count()
    facets["flapping"] = (
        [{"value": "1", "label": "Flapping", "count": flapping_now}] if flapping_now else []
    )
    # Checks parked because their address is excluded from monitoring.
    excluded_now = apply(base, _without_key(params, "excluded")).filter(
        target_ip__monitoring_excluded=True
    ).count()
    facets["excluded"] = (
        [{"value": "1", "label": "Excluded", "count": excluded_now}] if excluded_now else []
    )
    body = {
        "count": total,
        "page": page,
        "page_size": page_size,
        "status_counts": status_counts,
        "source_counts": source_counts,
        "flapping_count": flapping_now,
        "facets": facets,
        "results": results,
    }
    if since is not None:
        body["since"] = since
        body["until"] = until
    return Response(body)


CHECK_ROW_RELATED = (
    "target_ip", "target_ip__site", "target_ip__prefix", "target_ip__prefix__site",
    "target_ip__assigned_device", "target_ip__assigned_device__site",
    "template", "engine",
)


def _site_of(ip):
    site = ip.site if ip.site_id else (
        ip.prefix.site if ip.prefix_id and ip.prefix.site_id else (
            ip.assigned_device.site
            if ip.assigned_device_id and ip.assigned_device.site_id else None
        )
    )
    return {"id": str(site.id), "name": site.name} if site is not None else None


def check_row(st) -> dict:
    """One check as the checks list, the check page and the latency page show
    it. ``st`` needs CHECK_ROW_RELATED selected and ``source`` annotated."""
    ip = st.target_ip
    device = ip.assigned_device if ip.assigned_device_id else None
    return {
        "id": str(st.id),
        "target_ip": {
            "id": str(ip.id), "ip_address": ip.ip_address, "dns_name": ip.dns_name,
        },
        "template": {"id": str(st.template_id), "name": st.template.name},
        "kind": st.kind,
        "status": st.status,
        "last_latency_ms": st.last_latency_ms,
        "last_checked": st.last_checked,
        "since": st.since,
        "consecutive_fail": st.consecutive_fail,
        "source": getattr(st, "source", None),
        "engine": (
            {"id": str(st.engine_id), "name": st.engine.name} if st.engine_id else None
        ),
        "flapping_since": st.flapping_since,
        "flap_count": st.flap_count,
        "interval_ms": st.interval_ms,
        # Parked because the address is excluded, not skip-listed: the row
        # says "Excluded", not "Skipped".
        "excluded": ip.monitoring_excluded,
        "device": {"id": str(device.id), "name": device.name} if device else None,
        "site": _site_of(ip),
        "prefix": (
            {"id": str(ip.prefix_id), "cidr": ip.prefix.cidr} if ip.prefix_id else None
        ),
    }


def _add_figures(tenant, states, rows, win) -> None:
    """Window figures and baseline onto each row, keyed by its check."""
    from .figures import figures, sums
    from .rollups import baselines

    ips = {st.target_ip_id for st in states}
    tmpls = {st.template_id for st in states}
    if not ips:
        return
    got = sums(
        win,
        lambda qs: qs.filter(tenant=tenant, target_ip_id__in=ips, template_id__in=tmpls),
        ("target_ip_id", "template_id"),
    )
    base = baselines(tenant.id, win.until, pairs=(ips, tmpls))
    for st, row in zip(states, rows, strict=True):
        key = (st.target_ip_id, st.template_id)
        row["figures"] = figures(got.get(key, {}))
        row["baseline_ms"] = base.get((str(key[0]), str(key[1])))


@extend_schema(
    methods=["GET"],
    summary="Roll-up status for many IPs/prefixes/devices (query-param form)",
    tags=["monitoring"],
    request=None,
    parameters=[
        OpenApiParameter(
            name="ips",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Comma-separated IP ids to roll up.",
        ),
        OpenApiParameter(
            name="prefixes",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Comma-separated prefix ids to roll up (max 5000).",
        ),
        OpenApiParameter(
            name="devices",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Comma-separated device ids to roll up.",
        ),
    ],
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Per-target roll-up status keyed by object id.",
    ),
)
def _flap_rollup(flapping_since_values) -> dict:
    """``{"flapping": n}`` for the checks currently flagged, or nothing - so
    the pill renders only where there is something to say."""
    n = sum(1 for v in flapping_since_values if v is not None)
    return {"flapping": n} if n else {}


def _check_items(states) -> list[dict]:
    """The checks behind a roll-up, worst first: name, kind, address, state,
    when it entered that state and, when not up, the last run's error. For
    the monitoring card's problem rows and hovers."""
    rows = sorted(
        states,
        key=lambda s: (-status_rank(s["status"]), s["template__name"] or "",
                       str(s["target_ip__ip_address"] or "")),
    )
    return [
        {
            "id": str(s["id"]),
            "name": s["template__name"] or "",
            "kind": s["kind"],
            "ip_id": str(s["target_ip_id"]),
            "address": str(s["target_ip__ip_address"] or ""),
            "status": s["status"],
            "since": s["since"],
            **({"error": err} if (err := _last_error(s)) else {}),
        }
        for s in rows[:MAX_DETAIL_CHECKS]
    ]


def _last_error(state: dict) -> str:
    """The last run's error for a check that is not up, one line, for the
    monitoring card's problem rows. Empty when there is none."""
    detail = state.get("last_detail")
    if state["status"] == "up" or not isinstance(detail, dict):
        return ""
    err = detail.get("error")
    return " ".join(err.split())[:200] if isinstance(err, str) else ""


def _rollup_by_owner(request, tenant, ips_by_owner: dict, detail: bool = False) -> dict:
    """``{owner_id: roll-up}`` across each owner's IPs (a device's, a VM's),
    from one CheckState query for every IP at once - a query per owner cost a
    5,000-device list ~5,000 queries (#416). Owners with no monitored check
    are left out. Excluded addresses and the caller's IP view scope apply as
    for a single target. ``detail`` adds ``items``, the checks themselves
    (``_check_items``), from the same query."""
    from .exclusion import monitored

    every_ip = [ip_id for ip_ids in ips_by_owner.values() for ip_id in ip_ids]
    if not every_ip:
        return {}
    fields = ["target_ip_id", "status", "last_detail", "flapping_since"]
    if detail:
        fields += ["id", "kind", "since", "template__name", "target_ip__ip_address"]
    states_by_ip: dict = {}
    for row in monitored(_scope_ip_keyed(
        request, tenant,
        CheckState.objects.filter(target_ip_id__in=every_ip),
    ), tenant.id).values(*fields):
        states_by_ip.setdefault(row["target_ip_id"], []).append(row)
    out: dict = {}
    for owner_id, ip_ids in ips_by_owner.items():
        states = [s for ip_id in ip_ids for s in states_by_ip.get(ip_id, ())]
        if not states:
            continue
        statuses = [s["status"] for s in states]
        out[owner_id] = {
            "status": worst_status(statuses),
            "counts": status_counts(statuses),
            "monitored_ips": len({s["target_ip_id"] for s in states}),
            **_external_detail([s["last_detail"] for s in states]),
            **_flap_rollup(s["flapping_since"] for s in states),
            **({"items": _check_items(states)} if detail else {}),
        }
    return out


def _external_detail(rows) -> dict:
    """What an external monitoring system said, rolled up for a list column.

    ``{"problems": 3, "unreachable": ["snmp"]}`` - the number of open problems
    across the target's checks, and the protocols the external system cannot
    reach it on. Both are things only that system knows, and both are already
    in ``last_detail``; the alternative was showing a green host whose SNMP has
    been polling nothing for a week.

    Empty when no check carries either, so nothing renders for the targets this
    does not apply to - which is most of them.
    """
    problems = 0
    names: list[dict] = []
    unreachable: dict[str, str] = {}
    external: dict = {}
    for detail in rows:
        if not isinstance(detail, dict):
            continue
        try:
            problems += int(detail.get("problem_count") or 0)
        except (TypeError, ValueError):
            pass
        for item in detail.get("problems") or []:
            if isinstance(item, dict) and len(names) < 5:
                names.append({"name": str(item.get("name") or "")[:120],
                              "severity": str(item.get("severity") or "")})
        # Where it came from, so a hover can link straight back to it.
        if detail.get("zabbix_host") and "host" not in external:
            external = {
                "system": "zabbix",
                "host": str(detail.get("zabbix_host"))[:120],
                "hostid": str(detail.get("hostid") or ""),
                "url": str(detail.get("zabbix_url") or ""),
            }
        elif detail.get("prtg_device") and "host" not in external:
            # A PRTG check: the device's page is the link back.
            external = {
                "system": "prtg",
                "host": str(detail.get("prtg_device"))[:120],
                "hostid": str(detail.get("prtg_objid") or ""),
                "url": str(detail.get("prtg_url") or ""),
            }
        # `last_detail` is whatever a checker or a plugin wrote, so nothing
        # about its shape can be assumed. A status column that 500s on an
        # unexpected payload takes the whole list page with it.
        reach = detail.get("availability")
        if not isinstance(reach, dict):
            continue
        for proto, entry in reach.items():
            if isinstance(entry, dict) and entry.get("state") == "down":
                unreachable.setdefault(str(proto), str(entry.get("error") or "")[:300])
    out: dict = {}
    if problems:
        out["problems"] = problems
        out["problem_names"] = names
    if unreachable:
        out["unreachable"] = sorted(unreachable)
        out["unreachable_errors"] = unreachable
    if external:
        out["external"] = external
    return out


@extend_schema(
    methods=["POST"],
    summary="Roll-up status for many IPs/prefixes/devices (body form)",
    tags=["monitoring"],
    request=inline_serializer(
        name="BulkStatusRequest",
        fields={
            "ips": serializers.ListField(
                child=serializers.UUIDField(), required=False
            ),
            "prefixes": serializers.ListField(
                child=serializers.UUIDField(), required=False
            ),
            "devices": serializers.ListField(
                child=serializers.UUIDField(), required=False
            ),
            "vms": serializers.ListField(
                child=serializers.UUIDField(), required=False
            ),
            "detail": serializers.BooleanField(required=False),
        },
    ),
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Per-target roll-up status keyed by object id.",
    ),
)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def bulk_status_view(request):
    """Roll-up status for many targets at once, for list-table status columns.

    ``?ips=id,id`` → ``{statuses: {ip_id: {status, checks}}}``
    ``?prefixes=id,id`` → ``{statuses: {prefix_id: {status, counts, monitored_ips}}}``
    ``?devices=id,id`` → ``{statuses: {device_id: {status, counts, monitored_ips}}}``
        - rolled up across every IP assigned to the device (a service's check
        lives on its IP, so service monitoring rolls up here too).
    ``?vms=id,id`` → the same, across every IP assigned to the virtual machine.
    ``detail`` (``true`` in the body, ``?detail=1``) adds ``items`` to each
    device or VM roll-up: its checks, worst first (at most 50), for up to 25
    devices or VMs per call - a detail page's monitoring bar, not a list.

    Also accepts POST with ``{"ips": [...]}`` / ``{"prefixes": [...]}`` /
    ``{"devices": [...]}``. A page of ~110 prefix UUIDs makes a ~4.2 KB URL,
    which is longer than gunicorn's default request-line limit (4094) - the
    proxy answered 400 before Django ever saw it, and every list page's
    monitoring column silently showed dashes. The SPA POSTs now; GET stays
    for scripts and backward compatibility.
    """
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"statuses": {}})
    # Prefix, VM and device roll-ups leave excluded addresses out: they are
    # not monitored (_prefix_rollups, _rollup_by_owner). The IP branch says
    # "excluded" instead.

    def _ids(name: str):
        if request.method == "POST":
            v = (request.data or {}).get(name)
            if isinstance(v, list):
                return ",".join(str(x) for x in v)
            return v or None
        return request.query_params.get(name)

    def _detail() -> bool:
        if request.method == "POST":
            return (request.data or {}).get("detail") is True
        return request.query_params.get("detail") in ("1", "true")

    ip_param = _ids("ips")
    if ip_param:
        ids = [x for x in ip_param.split(",") if x]
        out: dict = {}
        # Site-aware: drop any submitted IP id the caller can't view, so a
        # Site-A member can't probe Site-B IP status by id.
        states = (
            _scope_ip_keyed(
                request, tenant,
                CheckState.objects.filter(tenant=tenant, target_ip_id__in=ids),
            )
            .values("target_ip_id", "status", "last_detail", "flapping_since",
                    "target_ip__monitoring_excluded")
        )
        grouped: dict = {}
        details: dict = {}
        flaps: dict = {}
        excluded: set = set()
        for row in states:
            key = str(row["target_ip_id"])
            grouped.setdefault(key, []).append(row["status"])
            details.setdefault(key, []).append(row["last_detail"])
            flaps.setdefault(key, []).append(row["flapping_since"])
            if row["target_ip__monitoring_excluded"]:
                excluded.add(key)
        for ip_id, statuses in grouped.items():
            out[ip_id] = {
                "status": worst_status(statuses),
                "checks": len(statuses),
                "counts": status_counts(statuses),
                **_external_detail(details.get(ip_id) or []),
                **_flap_rollup(flaps.get(ip_id) or []),
                **({"excluded": True} if ip_id in excluded else {}),
            }
        # An excluded address with no checks still says so.
        for ip_id in _viewable_ips(
            request, tenant,
            IPAddress.objects.filter(id__in=ids, monitoring_excluded=True),
        ).values_list("id", flat=True):
            out.setdefault(str(ip_id), {
                "status": "skipped", "checks": 0, "counts": {}, "excluded": True,
            })
        return Response({"statuses": out})

    prefix_param = _ids("prefixes")
    if prefix_param:
        ids = [x for x in prefix_param.split(",") if x]
        # A bound on the request body, not on the work: the roll-up is
        # set-based (#430). The list page sends its ids in batches of this.
        if len(ids) > MAX_STATUS_PREFIXES:
            return Response(
                {"detail": "Too many prefixes - request at most "
                           f"{MAX_STATUS_PREFIXES} per call."},
                status=400,
            )
        # Site-aware: only prefixes the caller may view roll up.
        prefixes = rbac.restrict_queryset(
            Prefix.objects.filter(tenant=tenant, id__in=ids),
            request.user, tenant, "prefix", "view",
        ).only("id", "cidr", "vrf")
        out = _prefix_rollups(request, tenant, prefixes)
        return Response({"statuses": out})

    vm_param = _ids("vms")
    if vm_param:
        from api.models import VirtualMachine

        ids = [x for x in vm_param.split(",") if x]
        out = {}
        viewable = list(
            rbac.restrict_queryset(
                VirtualMachine.objects.filter(tenant=tenant, id__in=ids),
                request.user, tenant, "virtualmachine", "view",
            ).values_list("id", flat=True)
        )
        ip_rows = _viewable_ips(
            request, tenant,
            IPAddress.objects.filter(assigned_vm_id__in=viewable),
        ).values_list("assigned_vm_id", "id")
        ips_by_vm: dict = {}
        for vm_id, ip_id in ip_rows:
            ips_by_vm.setdefault(str(vm_id), []).append(ip_id)
        out.update(_rollup_by_owner(
            request, tenant, ips_by_vm,
            detail=_detail() and len(ids) <= MAX_DETAIL_OWNERS,
        ))
        return Response({"statuses": out})

    device_param = _ids("devices")
    if device_param:
        ids = [x for x in device_param.split(",") if x]
        out = {}
        # Site-aware: only devices the caller may view roll up.
        viewable_dev_ids = list(
            rbac.restrict_queryset(
                Device.objects.filter(tenant=tenant, id__in=ids),
                request.user, tenant, "device", "view",
            ).values_list("id", flat=True)
        )
        # All IPs assigned to each viewable device, in one query, grouped by device.
        ip_rows = _viewable_ips(
            request,
            tenant,
            IPAddress.objects.filter(assigned_device_id__in=viewable_dev_ids),
        ).values_list("assigned_device_id", "id")
        ips_by_device: dict = {}
        for dev_id, ip_id in ip_rows:
            ips_by_device.setdefault(str(dev_id), []).append(ip_id)
        out.update(_rollup_by_owner(
            request, tenant, ips_by_device,
            detail=_detail() and len(ids) <= MAX_DETAIL_OWNERS,
        ))
        return Response({"statuses": out})

    return Response({"statuses": {}})


# ─── SNMP observed facts (Phase 1, issue #84) ──────────────────────────────


def _resolve_device(request, device_id, action="view"):
    """(device, tenant) for a device in the caller's RBAC row/site scope, or
    (None, response) on error. Row-scoped (not just tenant) so a Site-A viewer
    can't read/poll a Site-B device."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        return None, Response({"detail": "No active tenant."}, status=403)
    device, _ = _scoped_get(request, Device, "device", action, device_id)
    if device is None:
        return None, Response({"detail": "Device not found."}, status=404)
    return (device, tenant), None


def _snmp_data(request, state) -> dict:
    """An SNMP state as this caller may read it: each neighbour says which
    device it is, and no more than that it is one they can't view when so."""
    from .neighbors import describe

    data = dict(DeviceSnmpSerializer(state).data)
    data["neighbors"] = describe(state, request.user)
    return data


def _empty_snmp(device):
    return {
        "device": str(device.id), "profile": None, "profile_name": None,
        "data": {}, "interfaces": [], "neighbors": [], "arp": [],
        "reachable": None, "error": "", "polled_at": None,
        "fdb_polled_at": None, "fdb_meta": {},
    }


@extend_schema(
    summary="The device's last observed SNMP facts (read-only)",
    tags=["monitoring"],
    request=None,
    responses=DeviceSnmpSerializer,
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def device_snmp_view(request, device_id):
    """The device's last observed SNMP facts (read-only). Empty shape if never
    polled."""
    resolved, err = _resolve_device(request, device_id)
    if err is not None:
        return err
    device, tenant = resolved
    state = stack_state(device, tenant)
    data = _empty_snmp(device) if state is None else _snmp_data(request, state)
    # A stack member reads the stack owner's observation (#148).
    if state is not None and state.device_id and state.device_id != device.id:
        data["polled_via"] = {"id": str(state.device_id), "name": state.device.name}
    # Where Poll now runs: the Outpost's name, or null for the core (#325).
    data["poll_outpost"] = _poll_outpost_name(device)
    return Response(data)


@extend_schema(
    summary="On-demand SNMP poll of a device's system facts",
    tags=["monitoring"],
    request=inline_serializer(
        name="DeviceSnmpPollRequest",
        fields={
            "profile_id": serializers.UUIDField(required=False, allow_null=True),
        },
    ),
    responses=DeviceSnmpSerializer,
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def device_snmp_poll_view(request, device_id):
    """On-demand SNMP poll of a device's system facts. Body: ``{profile_id?}``
    (falls back to the tenant's default profile). Stores the observed facts -
    it never touches the device's source-of-truth fields."""
    resolved, err = _resolve_device(request, device_id, "change")
    if err is not None:
        return err
    device, tenant = resolved
    return _snmp_poll(request, device, tenant)


def _snmp_outpost(target):
    """The Outpost that runs ``target``'s SNMP poll - a device or a VM - or
    ``None`` for the core.

    Only an Outpost runs an SNMP poll on the core's behalf. A driver engine
    (Zabbix) answers its own check kind and nothing else, so a target bound to
    one polls from the core like a local one (#325)."""
    from .engines import engine_for_target

    engine = engine_for_target(target)
    if engine.kind != MonitoringEngine.REMOTE or not engine.enabled:
        return None
    return engine


def _queue_on_outpost(target, tenant, profile=None):
    """``None`` when ``target`` (a device or a VM) polls from the core;
    otherwise the 202 (or a 400 setup error) for one an Outpost polls.

    The agent pulls work, so "now" means its next poll: stamp the request and
    answer 202. The same profile/target validation applies, so the caller
    gets an actionable error instead of a queue that never delivers. Shared
    by Poll now and Refresh MACs."""
    from .snmp_target import SnmpTarget

    target = SnmpTarget.of(target)
    engine = _snmp_outpost(target)
    if engine is None:
        return None
    if profile is None:
        profile, _src = target.resolve_profile(tenant)
    if profile is None:
        return Response({"detail": target.no_profile_detail()}, status=400)
    if not target.address():
        return Response({"detail": target.no_target_detail()}, status=400)
    if target.is_vm:
        # A VM is on an Outpost's work list once it has an observed row
        # (``snmp_target.candidates``): the first Poll now opts it in.
        DeviceSnmp.objects.get_or_create(
            **target.store(), defaults={"tenant": tenant, "profile": profile}
        )
    engine.snmp_requested_at = timezone.now()
    engine.save(update_fields=["snmp_requested_at"])
    detail = f"Queued on Outpost '{engine.name}' - results land on its next pass."
    if engine.stale_since is not None:
        detail = (
            f"Queued, but Outpost '{engine.name}' is currently unreachable "
            "- it will poll when it reconnects."
        )
    return Response(
        {"queued": True, "queued_on_outpost": True, "engine": engine.name,
         "engine_stale": engine.stale_since is not None, "detail": detail},
        status=202,
    )


def _poll_outpost_name(target):
    """Where Poll now runs, for the SNMP card: the Outpost's name, or null for
    the core (#325)."""
    outpost = _snmp_outpost(target)
    return outpost.name if outpost else None


def _snmp_poll(request, target, tenant):
    """Poll now for a device or a VM, on an already-authenticated request. The
    stack view calls this too: re-dispatching the device view with the raw
    request made the CSRF check read a body the first pass had consumed
    (#175)."""
    from .snmp_target import SnmpTarget

    target = SnmpTarget.of(target)
    profile = None
    profile_id = request.data.get("profile_id")
    if profile_id:
        profile = SnmpProfile.objects.filter(pk=profile_id, tenant=tenant).first()
        if profile is None:
            return Response({"detail": "SNMP profile not found."}, status=400)

    # A target whose engine is an Outpost polls from THERE - central polling
    # would report outpost-only networks unreachable (#128, #325).
    queued = _queue_on_outpost(target, tenant, profile)
    if queued is not None:
        return queued

    # profile=None → the poll resolves it along the kind's hierarchy.
    # Poll now is synchronous, so its MAC-table read is the quick one (#284):
    # a short budget and no per-VLAN contexts. Refresh MACs reads it all.
    state, reason = poll_target(target, tenant, profile, mac_mode="quick")
    if reason == "no_profile":
        return Response({"detail": target.no_profile_detail()}, status=400)
    if reason == "no_target":
        return Response({"detail": target.no_target_detail()}, status=400)
    return Response({**_snmp_data(request, state), "poll_outpost": None})


@extend_schema(
    summary="Per-interface utilisation series from stored counter samples",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Per-interface utilisation series for the device.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def device_snmp_utilization_view(request, device_id):
    """Per-interface utilisation series derived from stored counter samples."""
    resolved, err = _resolve_device(request, device_id)
    if err is not None:
        return err
    device, _tenant = resolved
    return Response({"interfaces": compute_device_utilization(device)})


# ─── VM (virtual router / appliance) SNMP - #13 ──────────────────────────────

def _resolve_vm(request, vm_id, action="view"):
    """(vm, tenant) for a VM in the caller's RBAC scope, or (None, response)."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        return None, Response({"detail": "No active tenant."}, status=403)
    vm, _ = _scoped_get(request, VirtualMachine, "virtualmachine", action, vm_id)
    if vm is None:
        return None, Response({"detail": "Virtual machine not found."}, status=404)
    return (vm, tenant), None


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def vm_snmp_view(request, vm_id):
    """A VM's last observed SNMP facts (read-only). Empty shape if never polled."""
    resolved, err = _resolve_vm(request, vm_id)
    if err is not None:
        return err
    vm, tenant = resolved
    state = (
        DeviceSnmp.objects.filter(vm=vm, tenant=tenant)
        .select_related("profile")
        .first()
    )
    if state is None:
        data = {
            "vm": str(vm.id), "device": None, "profile": None,
            "profile_name": None, "data": {}, "interfaces": [], "neighbors": [],
            "arp": [], "sensors": [], "reachable": None, "error": "",
            "polled_at": None, "fdb_polled_at": None, "fdb_meta": {},
        }
    else:
        data = _snmp_data(request, state)
    data["poll_outpost"] = _poll_outpost_name(vm)
    return Response(data)


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def vm_snmp_poll_view(request, vm_id):
    """On-demand SNMP poll of a VM. Body: ``{profile_id?}`` (falls back to the
    VM → platform → cluster → site → tenant-default resolution). Routed like a
    device's: a VM whose engine is an Outpost queues there (#325)."""
    resolved, err = _resolve_vm(request, vm_id, "change")
    if err is not None:
        return err
    vm, tenant = resolved
    return _snmp_poll(request, vm, tenant)


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def vm_snmp_utilization_view(request, vm_id):
    """Per-interface utilisation series for a VM, from stored counter samples."""
    resolved, err = _resolve_vm(request, vm_id)
    if err is not None:
        return err
    vm, _tenant = resolved
    return Response({"interfaces": compute_device_utilization(vm=vm)})


@extend_schema(
    summary="Read-only drift: observed SNMP state vs source of truth",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="A list of drift items for the device.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def device_snmp_drift_view(request, device_id):
    """Read-only drift: observed SNMP state vs the device's source of truth."""
    resolved, err = _resolve_device(request, device_id)
    if err is not None:
        return err
    device, tenant = resolved
    return Response({"drift": compute_device_drift(device, tenant)})


# Drift kinds we summarise per device on the fleet list (in compute order).
_DRIFT_KINDS = ("device_field", "interface_missing", "interface_mismatch",
                "interface_stale", "part_status", "part_missing", "lag_membership")

# Drift kinds that name an Interface row Danbyte ALREADY has - the only ones a
# per-interface marker can attach to (``?interfaces=1``).
#
# ``interface_missing`` is excluded because it describes a port Danbyte doesn't
# have: there is no row to mark. ``ip_missing`` is included because, while its
# *address* is unknown to Danbyte, the item names the existing port it was
# observed on. ``switch_link_suggested`` is excluded deliberately: it proposes
# where an *IP* sits, so its interface is the suggested destination rather than a
# record that disagrees with reality.
_INTERFACE_DRIFT_KINDS = (
    "interface_mismatch", "interface_stale", "ip_missing", "lag_membership",
)


@extend_schema(
    summary="Tenant-wide SNMP drift summary, one row per polled device",
    tags=["monitoring"],
    request=None,
    parameters=[
        OpenApiParameter(
            name="status",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Filter rows by drift|in_sync|unreachable.",
        ),
        OpenApiParameter(
            name="interfaces",
            type=OpenApiTypes.BOOL,
            location=OpenApiParameter.QUERY,
            description=(
                "Opt in to an extra top-level `interfaces` object mapping each "
                "drifted interface id → {device, count, kinds}, so a fleet-wide "
                "interface table can mark its rows from this one request. Off by "
                "default: the response is otherwise unchanged."
            ),
        ),
    ],
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="A count and per-device drift summary rows.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def snmp_drift_list_view(request):
    """Tenant-wide SNMP drift: one summary row per polled device, so the
    config-drift page can show observed-vs-intended drift across the fleet
    alongside the Ansible config-drift list. Read-only - accepting a diff still
    happens per-device on the reconcile endpoint (which needs `device.change`).

    Optional ``?status=drift|in_sync|unreachable`` filters the rows.

    Optional ``?interfaces=1`` adds a top-level ``interfaces`` object -
    ``{interface_id: {device, count, kinds}}`` for every drifted interface in the
    rows returned - so the fleet interfaces list can mark drifted ports from the
    same single request the device list already makes. It is derived from the
    drift items this view already computes and discards, so it costs no extra
    query, and it is scoped by exactly the same device filter as the rows: a
    caller who cannot see a device learns nothing about its interfaces.
    """
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)

    # Site-aware: only devices the caller may view appear in the fleet drift list.
    states = list(
        working_site.narrow_linked(_scope_device_keyed(
            request, tenant,
            DeviceSnmp.objects.filter(tenant=tenant, polled_at__isnull=False),
        ), request, "device", Device, "device")
        .select_related("device", "profile")
        .order_by("-polled_at")
    )

    # Only list devices that have SNMP *deliberately configured* - an explicit
    # binding (device / role / type) or a tenant default profile. A device that
    # was only polled because it's the tenant's single fallback profile has no
    # real SNMP intent, so showing it as "unreachable" here would be noise.
    bindings = SnmpProfileBinding.objects.filter(tenant=tenant).values_list(
        "scope", "object_id"
    )
    bound = {SnmpProfileBinding.SCOPE_DEVICE: set(),
             SnmpProfileBinding.SCOPE_ROLE: set(),
             SnmpProfileBinding.SCOPE_TYPE: set()}
    for scope, object_id in bindings:
        if scope in bound:
            bound[scope].add(object_id)
    has_default = SnmpProfile.objects.filter(tenant=tenant, is_default=True).exists()

    def _is_configured(device) -> bool:
        return (
            has_default
            or device.id in bound[SnmpProfileBinding.SCOPE_DEVICE]
            or device.role_id in bound[SnmpProfileBinding.SCOPE_ROLE]
            or device.device_type_id in bound[SnmpProfileBinding.SCOPE_TYPE]
        )

    states = [s for s in states if _is_configured(s.device)]

    # A stack owner's observation covers every member: one row per member,
    # each compared against its own slice (#148). A member polled in its own
    # right keeps its own row instead.
    polled_ids = {s.device_id for s in states}
    targets_by_state: dict = {}
    for state in states:
        targets = [state.device]
        if state.device.virtual_chassis_id:
            targets = [
                m for m in (stack_members(state.device) or [state.device])
                if m.id == state.device_id or m.id not in polled_ids
            ]
        targets_by_state[state.id] = targets

    # Pre-fetch every listed device's intended interfaces in one query (grouped
    # by device) so the per-device drift compare below doesn't issue an N+1.
    ifaces_by_device: dict = {}
    for iface in Interface.objects.filter(
        device_id__in=[t.id for ts in targets_by_state.values() for t in ts]
    ).select_related("vlan"):
        ifaces_by_device.setdefault(iface.device_id, []).append(iface)

    want = request.query_params.get("status")
    # Opt-in per-interface lookup (see the docstring). Built from the same items,
    # never from another query.
    want_ifaces = (request.query_params.get("interfaces") or "").lower() in (
        "1", "true", "yes",
    )
    iface_drift: dict[str, dict] = {}
    rows = []
    # One policy read for the whole fleet, not one per device.
    skip_absent = _skip_not_present(tenant)
    for state, target in (
        (st, t) for st in states for t in targets_by_state[st.id]
    ):
        # Only a confirmed-reachable poll has observed state worth comparing;
        # reachable False *or* None gets its own bucket, never a misleading
        # "in sync". (A reachable device can't match ?status=unreachable, so skip
        # it before doing the comparison work.)
        if state.reachable is not True:
            if want and want != "unreachable":
                continue
            status_, items = "unreachable", []
        else:
            if want == "unreachable":
                continue
            items = compute_device_drift(
                target, tenant, state=state,
                intended_interfaces=ifaces_by_device.get(target.id, []),
                skip_absent=skip_absent,
            )
            status_ = "drift" if items else "in_sync"
            if want and want != status_:
                continue

        by_kind = {k: 0 for k in _DRIFT_KINDS}
        ifaces_drifted = set()
        for it in items:
            k = it.get("kind")
            if k in by_kind:
                by_kind[k] += 1
            # Count distinct interfaces, not items - one interface can drift on
            # both MAC and admin-status (two mismatch items, one interface).
            if k == "interface_missing":
                ifaces_drifted.add(("name", it.get("name")))
            elif k in ("interface_mismatch", "interface_stale"):
                ifaces_drifted.add(("id", it.get("interface_id")))
            # Same pass, no query: fold the item into the per-interface lookup.
            if want_ifaces and k in _INTERFACE_DRIFT_KINDS and it.get("interface_id"):
                entry = iface_drift.setdefault(
                    str(it["interface_id"]),
                    {"device": str(target.id), "count": 0, "kinds": []},
                )
                entry["count"] += 1
                if k not in entry["kinds"]:
                    entry["kinds"].append(k)
        rows.append({
            "device": str(target.id),
            "device_name": target.name,
            "status": status_,
            "reachable": state.reachable,
            "drift_count": len(items),
            "by_kind": by_kind,
            "interfaces_drifted": len(ifaces_drifted),
            "profile_name": state.profile.name if state.profile_id else None,
            "polled_at": state.polled_at,
        })
    if want_ifaces:
        # Extra key only when asked for, so every existing caller keeps the exact
        # response it has today.
        return Response(
            {"count": len(rows), "results": rows, "interfaces": iface_drift}
        )
    return Response({"count": len(rows), "results": rows})


@extend_schema(
    summary="LLDP-derived ghost edges (adjacencies with no cable)",
    tags=["monitoring"],
    request=None,
    parameters=[
        OpenApiParameter(
            name="device",
            type=OpenApiTypes.UUID,
            location=OpenApiParameter.QUERY,
            description="Return a full mini-graph for one device.",
        ),
        OpenApiParameter(
            name="site",
            type=OpenApiTypes.UUID,
            location=OpenApiParameter.QUERY,
            description="Narrow the tenant-wide device set to one site.",
        ),
    ],
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Ghost edges (and nodes for the device-scoped form).",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def snmp_topology_ghosts_view(request):
    """LLDP-derived ghost edges (adjacencies with no cable) for the topology map.
    Same edge shape as ``/api/topology/`` with ``type="ghost"``; the frontend
    merges these in and only renders ones whose endpoints are on screen.

    ``?site=`` narrows the device set the same way the topology page does.
    """
    from .snmp_topology import ghost_edges, ghost_graph_for_device, has_neighbors

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"nodes": [], "edges": []})
    # Row/site scope every device this endpoint touches - a Site-A viewer must
    # not pull a Site-B device's LLDP graph by id, nor see Site-B ghost edges.
    viewable = rbac.restrict_queryset(
        Device.objects.filter(tenant=tenant),
        request.user, tenant, "device", "view",
    )
    # Device-scoped: return a full mini-graph (nodes + ghost edges) so the device
    # detail map can render LLDP links even when nothing is cabled.
    device_id = request.query_params.get("device")
    if device_id:
        device = viewable.filter(pk=device_id).first()
        if device is None:
            return Response({"nodes": [], "edges": []})
        return Response(
            ghost_graph_for_device(tenant, device, candidates_qs=viewable)
        )
    # Site/tenant-wide: edges only (the topology page already has the nodes).
    if not has_neighbors(tenant):
        # No LLDP data anywhere: answer before reading a single device (#528).
        return Response({"edges": []})
    devices = viewable
    site = request.query_params.get("site")
    if site:
        devices = devices.filter(site_id=site)
    # The edges read a device's id, name and stack alone (#528).
    devices = devices.only("id", "name", "virtual_chassis_id")
    return Response({"edges": ghost_edges(tenant, list(devices))})


@extend_schema(
    summary="Turn an LLDP ghost link into a real Cable",
    tags=["monitoring"],
    request=inline_serializer(
        name="MaterializeCableRequest",
        fields={
            "source_device": serializers.UUIDField(),
            "local_port": serializers.CharField(),
            "remote_device": serializers.UUIDField(),
            "remote_port": serializers.CharField(),
            "type": serializers.CharField(required=False, allow_blank=True),
        },
    ),
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="The id of the newly created cable.",
    ),
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def materialize_cable_view(request):
    """Turn an LLDP ghost link into a real ``Cable``. Body:
    ``{source_device, local_port, remote_device, remote_port, type}``. Both
    interfaces must already exist (accept the interface drift first if not).

    Creating a cable is a source-of-truth write, so it needs ``cable.add``.
    """
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    if not rbac.has_action(request.user, tenant, "cable", "add"):
        return Response(
            {"detail": "You do not have permission to add cables."}, status=403
        )

    d = request.data
    # Both endpoints must sit on devices the caller may view in their site scope
    # - otherwise a Site-A grant + type-level cable.add could cable two Site-B
    # devices by interface id. Bound the interface lookup to viewable devices.
    viewable_devices = rbac.restrict_queryset(
        Device.objects.filter(tenant=tenant),
        request.user, tenant, "device", "view",
    )
    local = find_port(viewable_devices, d.get("source_device"), d.get("local_port"))
    remote = find_port(viewable_devices, d.get("remote_device"), d.get("remote_port"))
    if local is None or remote is None:
        missing = []
        if local is None:
            missing.append(f"{d.get('local_port')!r} on the local device")
        if remote is None:
            missing.append(f"{d.get('remote_port')!r} on the remote device")
        return Response(
            {"detail": "Interface not found: " + " and ".join(missing)
             + ". Add it (or accept the interface drift) first."},
            status=400,
        )

    from api.serializers import CableSerializer

    ser = CableSerializer(
        data={
            "type": d.get("type", ""),
            "a": [{"kind": "interface", "id": str(local.id)}],
            "b": [{"kind": "interface", "id": str(remote.id)}],
        },
        context={"request": request},
    )
    ser.is_valid(raise_exception=True)
    from django.db import transaction
    from rest_framework.exceptions import PermissionDenied

    from api.cable_scope import can_act_on_cable

    with transaction.atomic():
        cable = ser.save(tenant=tenant)
        if not can_act_on_cable(request.user, tenant, "add", cable):
            raise PermissionDenied(
                "Your cable-add grant does not cover both endpoint sites."
            )
    return Response({"cable_id": str(cable.id)}, status=201)


@extend_schema(
    summary="Accept one drift item, writing the observed value into intent",
    tags=["monitoring"],
    request=inline_serializer(
        name="DeviceSnmpReconcileRequest",
        fields={
            "action": serializers.DictField(required=False),
        },
    ),
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="The remaining drift after applying the change.",
    ),
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def device_snmp_reconcile_view(request, device_id):
    """Accept one drift item → write the observed value into intent (the only
    place discovery mutates the source of truth). Returns the remaining drift."""
    resolved, err = _resolve_device(request, device_id, "change")
    if err is not None:
        return err
    device, tenant = resolved
    # Writing observed values back into intent is a source-of-truth mutation, so
    # it requires the same `device.change` grant the device form does - not just
    # tenant membership (the read-only drift/poll views stay IsAuthenticated).
    if not rbac.has_action(request.user, tenant, "device", "change"):
        return Response(
            {"detail": "You do not have permission to change devices."}, status=403
        )
    action = request.data.get("action") or {}
    if not apply_drift_action(device, tenant, action):
        return Response({"detail": "Could not apply that change."}, status=400)
    return Response({"drift": compute_device_drift(device, tenant)})


@extend_schema(
    summary="Sync a device from SNMP: create interfaces, fix drift, assign IPs",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="A summary of the sync plus the remaining drift.",
    ),
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def device_snmp_sync_view(request, device_id):
    """"Sync from SNMP": in one shot, create observed interfaces Danbyte lacks,
    fix MAC/admin drift, and assign observed IPs (where a containing prefix
    exists). The device name is left alone. Source-of-truth write → device.change.
    """
    resolved, err = _resolve_device(request, device_id, "change")
    if err is not None:
        return err
    device, tenant = resolved
    if not rbac.has_action(request.user, tenant, "device", "change"):
        return Response(
            {"detail": "You do not have permission to change devices."}, status=403
        )
    summary = sync_device_from_snmp(device, tenant)
    return Response({**summary, "drift": compute_device_drift(device, tenant)})


# ─── Virtual chassis: poll, drift and sync for a whole stack (#148) ────────────

def _resolve_vc(request, vc_id, action="view"):
    tenant = _get_active_tenant(request)
    if tenant is None:
        return None, Response({"detail": "No active tenant."}, status=403)
    vc, _ = _scoped_get(request, VirtualChassis, "virtualchassis", action, vc_id)
    if vc is None:
        return None, Response({"detail": "Virtual chassis not found."}, status=404)
    return (vc, tenant), None


def _vc_member_ref(vc, member) -> dict:
    return {
        "id": str(member.id),
        "name": member.name,
        "vc_position": member.vc_position,
        "is_master": vc.master_id == member.id,
    }


@extend_schema(
    summary="Poll a virtual chassis over SNMP (through its owning member)",
    tags=["monitoring"],
    request=None,
    responses=DeviceSnmpSerializer,
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def vc_snmp_poll_view(request, vc_id):
    """One poll for the whole stack: the designated master (else the lowest
    member) answers for every member, and the observation is stored on it."""
    resolved, err = _resolve_vc(request, vc_id, "change")
    if err is not None:
        return err
    vc, _tenant = resolved
    members = list(vc.members.order_by("vc_position", "name"))
    if not members:
        return Response({"detail": "The stack has no members."}, status=400)
    owner = stack_owner(members[0])
    return _snmp_poll(request, owner, _tenant)


@extend_schema(
    summary="SNMP drift for every member of a virtual chassis, from the stack's one observation",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(response=OpenApiTypes.OBJECT),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def vc_snmp_drift_view(request, vc_id):
    resolved, err = _resolve_vc(request, vc_id)
    if err is not None:
        return err
    vc, tenant = resolved
    members = list(vc.members.order_by("vc_position", "name"))
    if not members:
        return Response({"owner": None, "state": None, "members": []})
    owner = stack_owner(members[0])
    state = stack_state(owner, tenant)
    return Response({
        "owner": _vc_member_ref(vc, owner),
        "state": (
            {
                "polled_at": state.polled_at,
                "reachable": state.reachable,
                "error": state.error,
            }
            if state is not None and state.polled_at
            else None
        ),
        "members": [
            {
                "device": _vc_member_ref(vc, m),
                "drift": compute_device_drift(m, tenant, state=state) if state else [],
            }
            for m in members
        ],
    })


@extend_schema(
    summary="Sync every member of a virtual chassis from the stack's SNMP observation",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(response=OpenApiTypes.OBJECT),
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def vc_snmp_sync_view(request, vc_id):
    """Runs the per-device sync for each member in position order, so each one
    receives only the ports that are its own. Source-of-truth write →
    ``device.change``."""
    resolved, err = _resolve_vc(request, vc_id, "change")
    if err is not None:
        return err
    vc, tenant = resolved
    if not rbac.has_action(request.user, tenant, "device", "change"):
        return Response(
            {"detail": "You do not have permission to change devices."}, status=403
        )
    members = list(vc.members.order_by("vc_position", "name"))
    out = []
    for m in members:
        summary = sync_device_from_snmp(m, tenant)
        out.append({
            "device": _vc_member_ref(vc, m),
            "summary": summary,
            "drift": compute_device_drift(m, tenant),
        })
    return Response({"members": out})


def _binding_payload(tenant, scope, object_id):
    binding = (
        SnmpProfileBinding.objects.filter(
            tenant=tenant, scope=scope, object_id=object_id
        ).select_related("profile").first()
    )
    out = {
        "scope": scope,
        "object_id": str(object_id),
        "profile_id": str(binding.profile_id) if binding else None,
        "profile_name": binding.profile.name if binding else None,
        "target": binding.target if binding else "",
        "effective": None,
    }
    # For a device, also resolve the inherited effective profile (device → role
    # → type → tenant default) so the UI can show where the credential came from.
    if scope == SnmpProfileBinding.SCOPE_DEVICE:
        device = Device.objects.filter(pk=object_id, tenant=tenant).first()
        if device is not None:
            profile, source = resolve_device_profile(device, tenant)
            out["effective"] = {
                "profile_id": str(profile.id) if profile else None,
                "profile_name": profile.name if profile else None,
                "source": source,
            }
    return out


def _device_grant_covers_site(user, tenant, action, site_id) -> bool:
    """One unconstrained device grant must cover an entire binding target."""
    if user.is_superuser:
        return True
    for perm in rbac.applicable_permissions(user, tenant):
        types = perm.object_types or []
        if "device" not in types and "*" not in types:
            continue
        if action not in (perm.actions or []) or perm.constraints:
            continue
        site_ids = {site.pk for site in perm.sites.all()}
        if not site_ids:
            return True
        if site_id is not None and site_id in site_ids:
            return True
    return False


def _binding_target(tenant, scope, object_id):
    models = {
        SnmpProfileBinding.SCOPE_DEVICE: Device,
        SnmpProfileBinding.SCOPE_SITE: Site,
        SnmpProfileBinding.SCOPE_LOCATION: Location,
        SnmpProfileBinding.SCOPE_ROLE: DeviceRole,
        SnmpProfileBinding.SCOPE_TYPE: DeviceType,
    }
    model = models.get(scope)
    return model.objects.filter(tenant=tenant, pk=object_id).first() if model else None


def _can_access_binding_target(user, tenant, scope, target, action) -> bool:
    """Row gate for one binding target - the target's own vocabulary OR devices.

    A site/location binding is reachable two ways: it is an edit of that site
    or location (the site form renders the control next to the site's own
    fields), and it is an SNMP default for every device under it (a
    device-scoped operator's concern). Either grant suffices. It used to
    demand an UNCONSTRAINED device grant alone, so a user whose site edits all
    worked could have exactly the SNMP half refused, with the select snapping
    back and nothing else visibly wrong (#125). Role/type bindings affect a
    fleet with no site of their own, so those stay device-gated.
    """
    if user.is_superuser:
        return True
    if scope == SnmpProfileBinding.SCOPE_DEVICE:
        return rbac.can_act_on(user, tenant, "device", action, target)
    if scope == SnmpProfileBinding.SCOPE_SITE:
        return rbac.can_act_on(
            user, tenant, "site", action, target
        ) or _device_grant_covers_site(user, tenant, action, target.pk)
    if scope == SnmpProfileBinding.SCOPE_LOCATION:
        return rbac.can_act_on(
            user, tenant, "location", action, target
        ) or _device_grant_covers_site(user, tenant, action, target.site_id)
    return _device_grant_covers_site(user, tenant, action, None)


@extend_schema(
    methods=["GET"],
    summary="Get the SNMP profile bound at one hierarchy level",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="The bound profile plus, for devices, the resolved effective "
        "profile.",
    ),
)
@extend_schema(
    methods=["PUT"],
    summary="Set the SNMP profile bound at one hierarchy level",
    tags=["monitoring"],
    request=inline_serializer(
        name="SnmpBindingRequest",
        fields={
            "profile_id": serializers.UUIDField(required=False, allow_null=True),
        },
    ),
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="The binding payload after the update.",
    ),
)
@extend_schema(
    methods=["DELETE"],
    summary="Clear the SNMP profile bound at one hierarchy level",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="The binding payload after clearing.",
    ),
)
@api_view(["GET", "PUT", "DELETE"])
@permission_classes([IsAuthenticated])
def snmp_binding_view(request, scope, object_id):
    """Get / set / clear the SNMP profile bound at one level of the hierarchy.

    ``PUT {profile_id}`` sets it (``profile_id: null`` clears); ``DELETE`` clears.
    GET on a ``device`` scope also returns the resolved ``effective`` profile.
    """
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    if scope not in dict(SnmpProfileBinding.SCOPE_CHOICES):
        return Response({"detail": "Invalid scope."}, status=400)
    action = "change" if request.method in ("PUT", "DELETE") else "view"
    # Site/location bindings accept the scope's own grant as well as a device
    # grant - see _can_access_binding_target for why.
    slugs = {
        SnmpProfileBinding.SCOPE_SITE: ("site", "device"),
        SnmpProfileBinding.SCOPE_LOCATION: ("location", "device"),
    }.get(scope, ("device",))
    if not any(
        rbac.has_action(request.user, tenant, slug, action) for slug in slugs
    ):
        return Response(
            {"detail": f"You do not have permission to {action} {slugs[0]}s."},
            status=403,
        )
    target = _binding_target(tenant, scope, object_id)
    if target is None or not _can_access_binding_target(
        request.user, tenant, scope, target, action
    ):
        return Response({"detail": "Not found."}, status=404)

    if request.method == "PUT":
        pid, bad = _binding_id(request, "profile_id")
        if bad is not None:
            return bad
        if pid is None:
            SnmpProfileBinding.objects.filter(
                tenant=tenant, scope=scope, object_id=object_id
            ).delete()
        else:
            profile = SnmpProfile.objects.filter(pk=pid, tenant=tenant).first()
            if profile is None:
                return Response({"detail": "SNMP profile not found."}, status=400)
            defaults = {"profile": profile}
            # Optional per-device poll-address override (blank = auto-resolve).
            # Left out of the body, the stored one stays: a profile change from
            # the picker sends only ``profile_id`` and must not clear it (#324).
            if "target" in request.data:
                defaults["target"] = (request.data.get("target") or "").strip()[:255]
            SnmpProfileBinding.objects.update_or_create(
                tenant=tenant, scope=scope, object_id=object_id,
                defaults=defaults,
            )
    elif request.method == "DELETE":
        SnmpProfileBinding.objects.filter(
            tenant=tenant, scope=scope, object_id=object_id
        ).delete()

    return Response(_binding_payload(tenant, scope, object_id))


# ─── Redfish (BMC hardware inventory + health) ───────────────────────────────

def _redfish_payload(ep):
    """API shape for a Redfish endpoint - config + last observed state.
    Secrets are write-only; only their PRESENCE is reported."""
    return {
        "device": str(ep.device_id),
        "host": ep.host,
        "port": ep.port,
        "verify_tls": ep.verify_tls,
        "enabled": ep.enabled,
        "timeout_ms": ep.timeout_ms,
        "has_credentials": bool(ep.secret_params),
        # The account is not the secret - without it you can see that BMC
        # auth works but not which login it uses (#84). The password stays
        # write-only.
        "username": (ep.secret_params or {}).get("username", ""),
        "data": ep.data or {},
        "reachable": ep.reachable,
        "error": ep.error,
        "polled_at": ep.polled_at,
    }


@extend_schema(
    summary="The device's BMC (Redfish) endpoint - config + last observed hardware",
    tags=["monitoring"],
    responses=OpenApiTypes.OBJECT,
    methods=["GET"],
)
@extend_schema(
    summary="Create/update the device's BMC endpoint",
    tags=["monitoring"],
    request=inline_serializer(
        name="RedfishEndpointWrite",
        fields={
            "host": serializers.CharField(),
            "port": serializers.IntegerField(required=False),
            "verify_tls": serializers.BooleanField(required=False),
            "enabled": serializers.BooleanField(required=False),
            "timeout_ms": serializers.IntegerField(required=False),
            "username": serializers.CharField(required=False, allow_blank=True),
            "password": serializers.CharField(required=False, allow_blank=True),
        },
    ),
    responses=OpenApiTypes.OBJECT,
    methods=["PUT"],
)
@extend_schema(summary="Remove the device's BMC endpoint", tags=["monitoring"],
               methods=["DELETE"])
@api_view(["GET", "PUT", "DELETE"])
@permission_classes([IsAuthenticated])
def device_redfish_view(request, device_id):
    """Per-device BMC endpoint. GET returns config + the last observed
    hardware (credentials are never returned - only whether they're set).
    PUT upserts config; omitting username/password keeps the stored ones.
    DELETE removes the endpoint (inventory items stay)."""
    from .models import RedfishEndpoint

    action = "view" if request.method == "GET" else "change"
    resolved, err = _resolve_device(request, device_id, action)
    if err is not None:
        return err
    device, tenant = resolved
    ep = RedfishEndpoint.objects.filter(device=device, tenant=tenant).first()

    if request.method == "GET":
        if ep is None:
            return Response({"device": str(device.id), "host": "",
                             "has_credentials": False, "data": {},
                             "reachable": None, "error": "",
                             "polled_at": None})
        return Response(_redfish_payload(ep))

    if request.method == "DELETE":
        if ep is not None:
            ep.delete()
        return Response(status=204)

    host = (request.data.get("host") or "").strip()
    if not host:
        return Response({"host": "Provide the BMC address."}, status=400)
    if ep is None:
        ep = RedfishEndpoint(device=device, tenant=tenant, secret_params={})
    edit = {"host": host, "port": int(request.data.get("port") or ep.port or 443)}
    if "verify_tls" in request.data:
        edit["verify_tls"] = bool(request.data["verify_tls"])
    require_again(
        "password", ep if ep.host else None, edit, given=request.data.get("password"),
        stored=(ep.secret_params or {}).get("password"),
        address=("host", "port"), checks=("verify_tls",),
    )
    ep.host, ep.port = edit["host"], edit["port"]
    if "verify_tls" in request.data:
        ep.verify_tls = bool(request.data["verify_tls"])
    if "enabled" in request.data:
        ep.enabled = bool(request.data["enabled"])
    if "timeout_ms" in request.data:
        ep.timeout_ms = int(request.data["timeout_ms"])
    # Credentials: sent → replace; omitted → keep. The two are kept
    # INDEPENDENT: the form pre-fills the stored username now, so changing
    # the account with the password box left blank must not wipe the
    # password - blank still means "keep the stored one".
    if request.data.get("username") is not None or request.data.get("password") is not None:
        stored = ep.secret_params or {}
        sent_user = request.data.get("username")
        sent_pw = request.data.get("password")
        ep.secret_params = {
            "username": (
                sent_user if sent_user is not None else stored.get("username", "")
            ),
            "password": sent_pw or stored.get("password", ""),
        }
    ep.save()
    return Response(_redfish_payload(ep))


@extend_schema(
    summary="Poll the device's BMC now (collect + reconcile hardware)",
    tags=["monitoring"],
    responses=OpenApiTypes.OBJECT,
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def device_redfish_poll_view(request, device_id):
    """On-demand BMC poll: walk the Redfish tree and reconcile the observed
    drives/CPUs/RAM/PSUs/fans into the device's inventory items (health →
    lifecycle status). Synchronous - a BMC answers in a few seconds."""
    from .models import RedfishEndpoint
    from .redfish import poll_endpoint

    resolved, err = _resolve_device(request, device_id, "change")
    if err is not None:
        return err
    device, tenant = resolved
    ep = RedfishEndpoint.objects.filter(device=device, tenant=tenant).first()
    if ep is None:
        return Response(
            {"detail": "No BMC endpoint configured for this device."}, status=400
        )
    poll_endpoint(ep)
    ep.refresh_from_db()
    return Response(_redfish_payload(ep))


@extend_schema(
    summary="Walk an OID subtree on a device (sensor builder)",
    tags=["monitoring"],
    request=inline_serializer(
        name="DeviceOidWalkRequest",
        fields={
            "oid": serializers.CharField(),
            "walk": serializers.BooleanField(required=False),
            "profile_id": serializers.UUIDField(required=False, allow_null=True),
        },
    ),
    responses=OpenApiTypes.OBJECT,
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def device_oid_walk_view(request, device_id):
    """Read an OID subtree live and return it shaped as a table, so a sensor
    can be built by looking at real values instead of by reading a MIB.

    Read-only against the device and it writes nothing here, but it does make
    the server talk to arbitrary user-supplied OIDs on that host, so it takes
    the same device ``change`` scope the rest of the SNMP tooling does.
    """
    from .oid_walk import walk_device_oid

    resolved, err = _resolve_device(request, device_id, "change")
    if err is not None:
        return err
    device, tenant = resolved
    profile = None
    profile_id = request.data.get("profile_id")
    if profile_id:
        profile = SnmpProfile.objects.filter(pk=profile_id, tenant=tenant).first()
        if profile is None:
            return Response({"detail": "SNMP profile not found."}, status=400)
    return Response(
        walk_device_oid(
            device, tenant,
            request.data.get("oid") or "",
            walk=bool(request.data.get("walk", True)),
            profile=profile,
        )
    )


@extend_schema(
    summary="Poll the device's custom SNMP sensors now (→ inventory health)",
    tags=["monitoring"],
    request=inline_serializer(
        name="DeviceSensorPollRequest",
        fields={"profile_id": serializers.UUIDField(required=False, allow_null=True)},
    ),
    responses=OpenApiTypes.OBJECT,
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def device_sensor_poll_view(request, device_id):
    """Run the device's applicable custom SNMP sensors and reconcile their
    readings into inventory-item statuses. Uses the device's SNMP profile."""
    from .snmp_sensors import poll_device_sensors

    resolved, err = _resolve_device(request, device_id, "change")
    if err is not None:
        return err
    device, tenant = resolved
    profile = None
    profile_id = request.data.get("profile_id")
    if profile_id:
        profile = SnmpProfile.objects.filter(pk=profile_id, tenant=tenant).first()
        if profile is None:
            return Response({"detail": "SNMP profile not found."}, status=400)
    result = poll_device_sensors(device, tenant, profile)
    return Response(result)


@extend_schema(
    summary="Link an SNMP-discovered interface name to an existing interface",
    tags=["monitoring"],
    request=inline_serializer(
        name="SnmpInterfaceLinkRequest",
        fields={
            "interface_id": serializers.UUIDField(),
            "snmp_name": serializers.CharField(allow_blank=True),
        },
    ),
    responses=OpenApiTypes.OBJECT,
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def snmp_interface_link_view(request, device_id):
    """Record that a discovered interface name belongs to an interface the user
    already created - the port silkscreened "Ethernet 1" reporting as "eth0".

    Drift then matches the pair instead of listing it as both new and missing.
    Send an empty ``snmp_name`` to unlink. Source-of-truth write, so it needs
    device change permission like accepting drift does.
    """
    from api.models import Interface

    resolved, err = _resolve_device(request, device_id, "change")
    if err is not None:
        return err
    device, tenant = resolved

    iface = Interface.objects.filter(
        pk=request.data.get("interface_id"), device=device
    ).first()
    if iface is None:
        return Response(
            {"detail": "Interface not found on this device."}, status=400
        )
    name = (request.data.get("snmp_name") or "").strip()[:128]
    if name:
        # Linking onto a name that another port already *is* can never be
        # right: both would answer to it, the match map can only hold one, and
        # the loser turns into a phantom drift row. The duplicate is the real
        # problem, so say so instead of accepting an unusable link.
        clash = (
            Interface.objects.filter(device=device, name__iexact=name)
            .exclude(pk=iface.pk)
            .first()
        )
        if clash is not None:
            return Response(
                {"snmp_name": f'"{clash.name}" is already an interface on this '
                              "device. Delete or rename that one first - a "
                              "discovered name can only belong to one port."},
                status=400,
            )
        # One discovered name maps to one interface - clear any other claim.
        Interface.objects.filter(device=device, snmp_name__iexact=name).exclude(
            pk=iface.pk
        ).update(snmp_name="")
    iface.snmp_name = name
    iface.save(update_fields=["snmp_name", "updated_at"])
    return Response({
        "interface_id": str(iface.id), "name": iface.name,
        "snmp_name": iface.snmp_name,
    })


@extend_schema(
    summary="SNMP profile picker options (id/name/version)",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="The tenant's SNMP profiles as picker options.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def snmp_profile_options_view(request):
    """The profile catalog as picker options - id/name/version only.

    The full /snmp-profiles/ viewset is RBAC-gated as a credential store, but
    anyone who may set or read an SNMP binding (device/site/location grants -
    the binding endpoint's own vocabulary, #125) needs the option list, or the
    saved binding renders as an empty select and reads as "not saved". No
    params and no secrets leave here.
    """
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    u = request.user
    if not (
        u.is_superuser
        or any(
            rbac.has_action(u, tenant, slug, "view")
            for slug in ("snmpprofile", "device", "site", "location")
        )
    ):
        return Response({"detail": "Not allowed."}, status=403)
    rows = SnmpProfile.objects.filter(tenant=tenant).order_by("name")
    return Response({
        "results": [
            {"id": str(p.id), "name": p.name, "version": p.version}
            for p in rows
        ]
    })

@extend_schema(
    summary="Get / set / clear the default SNMP VRF at one hierarchy level",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="The VRF binding at this scope.",
    ),
)
@api_view(["GET", "PUT", "DELETE"])
@permission_classes([IsAuthenticated])
def snmp_vrf_binding_view(request, scope, object_id):
    """The default VRF SNMP-discovered addresses land in, bound at one level
    (device / device_role / device_type / site). ``PUT {vrf_id}`` sets it
    (null clears); ``DELETE`` clears. Same access vocabulary as the profile
    binding: the scope's own grant, or a device grant."""
    from api.models import VRF

    from .models import SnmpVrfBinding
    from .snmp_resolve import resolve_snmp_vrf

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    if scope not in dict(SnmpVrfBinding.SCOPE_CHOICES):
        return Response({"detail": "Invalid scope."}, status=400)
    action = "change" if request.method in ("PUT", "DELETE") else "view"
    slugs = {
        SnmpVrfBinding.SCOPE_SITE: ("site", "device"),
        SnmpVrfBinding.SCOPE_ROLE: ("devicerole", "device"),
        SnmpVrfBinding.SCOPE_TYPE: ("devicetype", "device"),
    }.get(scope, ("device",))
    if not any(
        rbac.has_action(request.user, tenant, slug, action) for slug in slugs
    ):
        return Response(
            {"detail": f"You do not have permission to {action} {slugs[0]}s."},
            status=403,
        )
    # The bound object itself must be in reach, as for the profile binding:
    # a Site-A grant must not read or rebind a Site-B device or site by id.
    target = _binding_target(tenant, scope, object_id)
    if target is None:
        return Response({"detail": "Not found."}, status=404)
    if scope in (SnmpVrfBinding.SCOPE_ROLE, SnmpVrfBinding.SCOPE_TYPE):
        reachable = request.user.is_superuser or rbac.can_act_on(
            request.user, tenant, slugs[0], action, target
        ) or _device_grant_covers_site(request.user, tenant, action, None)
    else:
        reachable = _can_access_binding_target(request.user, tenant, scope, target, action)
    if not reachable:
        return Response({"detail": "Not found."}, status=404)

    def _payload():
        b = (
            SnmpVrfBinding.objects.filter(
                tenant=tenant, scope=scope, object_id=object_id
            )
            .select_related("vrf")
            .first()
        )
        out = {
            "scope": scope,
            "object_id": str(object_id),
            "vrf_id": str(b.vrf_id) if b else None,
            "vrf_name": b.vrf.name if b else None,
            "effective": None,
        }
        if scope == SnmpVrfBinding.SCOPE_DEVICE:
            device = Device.objects.filter(pk=object_id, tenant=tenant).first()
            if device is not None:
                eff = resolve_snmp_vrf(device, tenant)
                if eff is not None:
                    out["effective"] = {"id": str(eff.id), "name": eff.name}
        return out

    if request.method == "PUT":
        vid, bad = _binding_id(request, "vrf_id")
        if bad is not None:
            return bad
        if vid:
            vrf = VRF.objects.filter(pk=vid, tenant=tenant).first()
            if vrf is None:
                return Response({"detail": "VRF not found."}, status=400)
            SnmpVrfBinding.objects.update_or_create(
                tenant=tenant, scope=scope, object_id=object_id,
                defaults={"vrf": vrf},
            )
        else:
            SnmpVrfBinding.objects.filter(
                tenant=tenant, scope=scope, object_id=object_id
            ).delete()
        return Response(_payload())
    if request.method == "DELETE":
        SnmpVrfBinding.objects.filter(
            tenant=tenant, scope=scope, object_id=object_id
        ).delete()
        return Response(_payload())
    return Response(_payload())

