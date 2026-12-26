"""One row per address with what its checks say: the table of the Monitoring tab
of a prefix, a device and a VM. Trouble first, a page at a time, so it answers
for four thousand addresses as it does for twelve."""
from __future__ import annotations

import ipaddress
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.models import Device, IPAddress, Prefix, VirtualMachine

from .history import PAGE_SIZE_DEFAULT, PAGE_SIZE_MAX
from .models import CheckAssignment, CheckState, CheckTemplate
from .rollup import status_counts, status_rank, worst_status
from .timeline import merge_worst, segments_for_pairs

#: The states that are no check's: an address that nothing checks, and one
#: that is kept out of monitoring on purpose.
UNMONITORED, EXCLUDED = "not_monitored", "excluded"
FLAPPING = "flapping"
#: Where they come in the order: after everything that is checked.
_RANK = {UNMONITORED: -2, EXCLUDED: -1}
TROUBLE = ("down", "stale", "degraded", "unknown")
STRIP_DAYS = 7

_SORTS = ("status", "ip", "name", "device", "latency", "since", "last_checked")


class _Row:
    __slots__ = ("excluded", "id", "ip", "name", "place", "states")

    def __init__(self, pk, ip, name, excluded, place):
        self.id, self.ip, self.name, self.excluded, self.place = pk, ip, name, excluded, place
        self.states: list[dict] = []

    @property
    def status(self) -> str:
        if self.excluded:
            return EXCLUDED
        return worst_status(s["status"] for s in self.states) or UNMONITORED

    @property
    def has(self) -> set[str]:
        """What it is counted under and found by: its status, and every trouble
        that one of its checks has beside that."""
        if self.excluded or not self.states:
            return {self.status}
        out = {self.status} | {s["status"] for s in self.states if s["status"] in TROUBLE}
        if any(s["flapping_since"] for s in self.states):
            out.add(FLAPPING)
        return out

    @property
    def worst(self) -> dict | None:
        """The check that decides its status, the longest so when several do."""
        now = timezone.now()
        return min(self.states, default=None, key=lambda s: (
            -status_rank(s["status"]), s["since"] or now))

    def key(self, sort: str):
        if sort == "status":
            status = self.status
            return -_RANK.get(status, status_rank(status))
        if sort == "ip":
            return 0
        if sort in ("name", "device"):
            text = (self.name if sort == "name" else self.place) or ""
            return (not text, text.casefold())
        worst = self.worst
        value = (max((s["last_checked"] for s in self.states if s["last_checked"]), default=None)
                 if sort == "last_checked" else worst and worst[
                     "last_latency_ms" if sort == "latency" else "since"])
        return (value is None, value or 0)


def _scope(request):
    """``(addresses, tenant)`` of the one object asked about, as far as the
    caller may view them; None when there is no such object for them."""
    from .views import _child_ip_ids, _scoped_get, _viewable_ips

    p = request.query_params
    for name, model, slug, where in (
            ("prefix", Prefix, "prefix", None),
            ("device", Device, "device", "assigned_device"),
            ("virtual_machine", VirtualMachine, "virtualmachine", "assigned_vm")):
        if not p.get(name):
            continue
        obj, tenant = _scoped_get(request, model, slug, "view", p[name])
        if obj is None:
            return None, tenant
        ips = (IPAddress.objects.filter(id__in=_child_ip_ids(obj, tenant)) if where is None
               else IPAddress.objects.filter(**{where: obj}))
        return _viewable_ips(request, tenant, ips), tenant
    raise ValidationError({"prefix": "Name a prefix, a device or a virtual_machine."})


def _found(ips, text: str):
    for word in text.split():
        ips = ips.filter(
            Q(ip_address__startswith=word) | Q(dns_name__icontains=word)
            | Q(description__icontains=word) | Q(assigned_device__name__icontains=word)
            | Q(assigned_vm__name__icontains=word)
            | Q(pk__in=CheckState.objects.filter(
                template__name__icontains=word).values("target_ip_id")))
    return ips


def _rows(ips) -> dict:
    rows = {}
    for pk, ip, dns, excluded, device, vm in ips.order_by().values_list(
            "pk", "ip_address", "dns_name", "monitoring_excluded", "assigned_device__name",
            "assigned_vm__name"):
        rows[pk] = _Row(pk, ipaddress.ip_address(ip), dns, excluded, device or vm)
    for s in CheckState.objects.filter(target_ip__in=ips.order_by().values("pk")).values(
            "target_ip_id", "template_id", "status", "since", "last_checked", "last_latency_ms",
            "flapping_since"):
        if s["target_ip_id"] in rows:
            rows[s["target_ip_id"]].states.append(s)
    return rows


def _number(raw, default, most):
    try:
        return max(1, min(int(raw), most))
    except (TypeError, ValueError):
        return default


@extend_schema(
    summary="The addresses of a prefix, device or VM with what their checks say",
    tags=["monitoring"], request=None,
    parameters=[
        *(OpenApiParameter(n, OpenApiTypes.UUID, description="Of this object. Name one.")
          for n in ("prefix", "device", "virtual_machine")),
        OpenApiParameter("state", OpenApiTypes.STR, description=(
            "Comma-separated: up, down, degraded, stale, unknown, skipped, excluded, "
            "not_monitored, flapping, or problem for every state that isn't fine.")),
        OpenApiParameter("search", OpenApiTypes.STR, description=(
            "Address, DNS name, description, device, VM or check.")),
        OpenApiParameter("ordering", OpenApiTypes.STR, description=(
            f"{', '.join(_SORTS)}; - turns it around. Without it, trouble first.")),
        OpenApiParameter("at", OpenApiTypes.UUID, description=(
            "The page that has this address, instead of ``page``.")),
        OpenApiParameter("page", OpenApiTypes.INT), OpenApiParameter("page_size", OpenApiTypes.INT),
    ],
    responses=OpenApiResponse(response=OpenApiTypes.OBJECT, description=(
        "``counts`` per state over every address (one with two troubles is in both), and a page of ``results``, each with its "
        "checks and its status over the last 7 days.")),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def addresses_view(request):
    ips, tenant = _scope(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    if ips is None:
        return Response({"detail": "Not found."}, status=404)
    p = request.query_params
    rows = _rows(ips)
    total = len(rows)
    counts = status_counts(s for r in rows.values() for s in r.has)
    if text := (p.get("search") or "").strip():
        found = set(_found(ips, text).values_list("pk", flat=True))
        rows = {pk: r for pk, r in rows.items() if pk in found}
    wanted = {s for s in (p.get("state") or "").split(",") if s}
    if "problem" in wanted:
        wanted = wanted - {"problem"} | set(TROUBLE)
    shown = [r for r in rows.values() if not wanted or r.has & wanted]
    ordering = p.get("ordering") or "status"
    sort = ordering.lstrip("-")
    if sort not in _SORTS:
        raise ValidationError({"ordering": f"One of {', '.join(_SORTS)}."})
    back = ordering.startswith("-")
    shown.sort(key=lambda r: (r.ip.version, r.ip), reverse=back and sort == "ip")
    if sort != "ip":
        shown.sort(key=lambda r: r.key(sort), reverse=back)
    size = _number(p.get("page_size"), PAGE_SIZE_DEFAULT, PAGE_SIZE_MAX)
    page = _number(p.get("page"), 1, 1_000_000)
    if at := p.get("at"):
        # The page this one address is on, for a click on its square.
        page = next((n // size + 1 for n, r in enumerate(shown) if str(r.id) == at), page)
    until = timezone.now()
    since = until - timedelta(days=STRIP_DAYS)
    return Response({
        "counts": counts, "total": total,
        "count": len(shown), "page": page, "page_size": size, "since": since, "until": until,
        "results": _page(tenant, shown[(page - 1) * size:page * size], since, until),
    })


# ── the board ────────────────────────────────────────────────────────────────

#: Up to this many addresses each has a square: four /24s beside each other.
BOARD_ADDRESSES = 1024
PROBLEMS = 5
#: And up to this many blocks or child prefixes when there are more.
BOARD_BLOCKS = 256


@extend_schema(
    summary="A square per address of a prefix, or per block of a larger one",
    tags=["monitoring"], request=None,
    parameters=[
        OpenApiParameter("prefix", OpenApiTypes.UUID, required=True),
        OpenApiParameter("glance", OpenApiTypes.BOOL, description=(
            "For the Overview: nothing when no address is monitored, and in ``discovery`` "
            "why auto-discovery can't run, if it can't.")),
    ],
    responses=OpenApiResponse(response=OpenApiTypes.OBJECT, description=(
        "``kind``: addresses (known ones as offset, id, status, name, since, everything it has), "
        "blocks (each /24, or each child prefix, with the worst state in it) or none. "
        "``counts`` per state are those of the table.")),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def board_view(request):
    from .views import _scoped_get

    prefix, tenant = _scoped_get(
        request, Prefix, "prefix", "view", request.query_params.get("prefix"))
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    if prefix is None:
        return Response({"detail": "Not found."}, status=404)
    net = prefix.network
    if net is None:
        return Response({"kind": "none", **_problems([])})
    extra = {}
    if request.query_params.get("glance"):
        ips, _tenant = _scope(request)
        if not CheckState.objects.filter(target_ip__in=ips.order_by().values("pk")).exists():
            return Response({"kind": "none", **_problems([])})
        extra = {"discovery": _discovery_stopped(request, prefix)}
    if net.num_addresses <= BOARD_ADDRESSES:
        ips, _tenant = _scope(request)
        rows = _rows(ips).values()
        return Response({"kind": "addresses", "network": str(net), "size": net.num_addresses,
                         **_problems(rows), "cells": _address_cells(net, rows), **extra})
    blocks = _blocks(request, tenant, prefix, net)
    ips, _tenant = _scope(request)
    rows = _rows(ips).values()
    if not blocks:
        return Response({"kind": "none", **_problems(rows), **extra})
    return Response({"kind": "blocks", **_problems(rows),
                     "cells": _block_cells(blocks, rows), **extra})


def _discovery_stopped(request, prefix) -> dict | None:
    """Why auto-discovery is on for this prefix and can't run."""
    from . import next_discovery

    said = next_discovery.describe(prefix)
    if said["state"] != "blocked":
        return None
    return {"why": next_discovery.for_reader(said["why"], request.user),
            "engine": said.get("engine")}


def _problems(rows) -> dict:
    """What is wrong, the worst first and of those the newest; and when nothing
    is, since when."""
    long_ago = timezone.now() - timedelta(days=36_500)
    checked = [(r, r.worst) for r in rows if r.states and not r.excluded]
    bad = sorted((x for x in checked if x[0].status in TROUBLE), reverse=True,
                 key=lambda x: (status_rank(x[0].status), x[1]["since"] or long_ago))
    since = None if bad else max(
        (s["since"] for r, _w in checked for s in r.states if s["since"]), default=None)
    return {
        "problems": [{
            "id": str(r.id), "ip_address": str(r.ip), "name": r.name or r.place or "",
            "status": r.status, "since": worst["since"]} for r, worst in bad[:PROBLEMS]],
        "problem_count": len(bad), "checked": len(checked),
        "up": sum(r.status == "up" for r, _w in checked), "total": len(rows),
        "fine_since": since, "counts": status_counts(s for r in rows for s in r.has),
    }


def _address_cells(net, rows) -> list[list]:
    base = int(net.network_address)
    out = []
    for r in rows:
        worst = r.worst
        out.append([int(r.ip) - base, str(r.id), r.status, r.name or r.place or "",
                    worst and worst["since"], sorted(r.has)])
    return sorted(out, key=lambda c: c[0])


def _blocks(request, tenant, prefix, net) -> list[tuple]:
    """``(network, id or None)`` in order. Every /24 while they fit, so that a
    hole shows; else the prefixes right under this one."""
    from auth_api import rbac

    inside = rbac.restrict_queryset(
        Prefix.objects.filter(tenant=tenant, vrf_id=prefix.vrf_id).exclude(pk=prefix.pk),
        request.user, tenant, "prefix", "view")
    if net.version == 4 and 24 - net.prefixlen <= 8:
        known = {p.cidr: str(p.pk) for p in inside.filter(cidr__endswith="/24").only("pk", "cidr")}
        return [(b, known.get(str(b))) for b in net.subnets(new_prefix=24)]
    children, around = [], None
    nets = sorted(((p.network, p.pk) for p in inside.only("pk", "cidr") if p.network is not None
                   and p.network.version == net.version and p.network.subnet_of(net)),
                  key=lambda n: (n[0].network_address, n[0].prefixlen))
    for child, pk in nets:
        if around is not None and child.subnet_of(around):
            continue
        around = child
        children.append((child, str(pk)))
    return children if len(children) <= BOARD_BLOCKS else []


def _block_cells(blocks, rows) -> list[dict]:
    from bisect import bisect_right

    starts = [int(b.network_address) for b, _pk in blocks]
    states: list[list[str]] = [[] for _ in blocks]
    for r in rows:
        n = bisect_right(starts, int(r.ip)) - 1
        if n >= 0 and r.ip in blocks[n][0]:
            states[n].extend(r.has)
    return [{
        "cidr": str(b), "id": pk, "counts": status_counts(mine),
        "status": worst_status(s for s in mine if s not in _RANK and s != FLAPPING) or (
            UNMONITORED if mine else None),
    } for (b, pk), mine in zip(blocks, states, strict=True)]


def _page(tenant, rows, since, until) -> list[dict]:
    from .views import _external_detail, _flap_rollup, check_row

    ids = [r.id for r in rows]
    ips = {ip.pk: ip for ip in IPAddress.objects.filter(pk__in=ids).select_related(
        "assigned_device", "assigned_vm", "assigned_interface")}
    states: dict = {}
    for st in CheckState.objects.filter(target_ip__in=ids).select_related(
            "template", "engine", "target_ip__site", "target_ip__prefix__site",
            "target_ip__assigned_device__site"):
        states.setdefault(st.target_ip_id, []).append(st)
    segments = segments_for_pairs(
        tenant.pk, [(st.target_ip_id, st.template_id) for sts in states.values() for st in sts],
        since, until)
    out = []
    for r in rows:
        ip = ips.get(r.id)
        if ip is None:
            continue  # deleted meanwhile
        worst, mine = r.worst, states.get(r.id, [])
        # The same order in every row, so that a check is found by its place.
        mine.sort(key=lambda s: (s.template.name.casefold(), str(s.pk)))
        out.append({
            "id": str(r.id), "ip_address": str(r.ip), "dns_name": ip.dns_name,
            "description": ip.description,
            "device": _named(ip.assigned_device), "virtual_machine": _named(ip.assigned_vm),
            "status": r.status, "excluded": r.excluded,
            "since": worst and worst["since"], "last_latency_ms": worst and worst["last_latency_ms"],
            "last_checked": max((s["last_checked"] for s in r.states if s["last_checked"]),
                                default=None),
            "checks": [{**{k: v for k, v in check_row(st).items() if k in _CHECK},
                        "last_detail": st.last_detail} for st in mine],
            "segments": merge_worst([segments.get((str(st.target_ip_id), str(st.template_id)), [])
                                     for st in mine]),
            **_external_detail([st.last_detail for st in mine]),
            **_flap_rollup(st.flapping_since for st in mine),
        })
    return out


_CHECK = ("id", "template", "kind", "status", "last_latency_ms", "last_checked", "since")


def _named(obj) -> dict | None:
    return {"id": str(obj.pk), "name": obj.name} if obj is not None else None


def runs_every(tenant):
    """``of(template, assignment, interval)``: seconds between two runs as the
    scheduler has it, None when the check doesn't run. A check that follows the
    tenant takes the tenant's interval, whatever its template says."""
    from types import SimpleNamespace

    from .worker import _cfg, _load_settings, effective_interval

    cfg = _cfg(_load_settings([tenant.pk]), tenant.pk)

    def of(template, assignment, interval=None) -> int | None:
        return effective_interval(SimpleNamespace(
            assignment=assignment, template=template, interval_seconds=interval), cfg)

    return of


def inherited_checks(request, tenant, own_ids, ip_ids) -> list[dict]:
    """The checks that run on these addresses and are not the prefix's own: what
    they are, where they come from, and on how many. One row for a check that is
    set on several addresses; what differs between them is in ``varies``. A
    prefix the caller may not view is not named."""
    from django.db.models import Count, Min

    from auth_api import rbac

    groups = list(
        CheckState.objects.filter(target_ip_id__in=ip_ids).exclude(assignment_id__in=own_ids)
        .values("template_id", "assignment_id", "interval_seconds", "interval_ms")
        .annotate(addresses=Count("target_ip_id", distinct=True), one=Min("target_ip__ip_address"))
        .order_by())
    templates = CheckTemplate.objects.in_bulk({g["template_id"] for g in groups})
    set_by = {a.pk: a for a in CheckAssignment.objects.filter(
        pk__in={g["assignment_id"] for g in groups}).select_related("prefix")}
    out: dict = {}
    every_of = runs_every(tenant)
    for g in groups:
        template, a = templates[g["template_id"]], set_by.get(g["assignment_id"])
        around = a.prefix if a is not None and a.prefix_id else None
        source = "policy" if a is None else "prefix" if around else "address"
        row = out.setdefault((template.pk, source, around and around.pk), {
            "template": {"id": str(template.pk), "name": template.name, "kind": template.kind},
            "source": source,
            "prefix": {"id": str(around.pk), "cidr": around.cidr} if around else None,
            "addresses": 0, "one": g["one"], "every": set(), "fast": set(), "modes": set(),
        })
        row["addresses"] += g["addresses"]
        every = every_of(template, a, g["interval_seconds"])
        row["every"].add(every)
        row["fast"].add(g["interval_ms"] if every is not None else None)
        row["modes"].add(a.schedule_mode if a is not None else None)
    named = {row["prefix"]["id"] for row in out.values() if row["prefix"]}
    seen = {str(pk) for pk in rbac.restrict_queryset(
        Prefix.objects.filter(tenant=tenant, pk__in=named), request.user, tenant, "prefix",
        "view").values_list("pk", flat=True)} if named else set()
    rows = sorted(out.values(), key=lambda r: (r["template"]["name"].casefold(), r["source"]))
    for n, row in enumerate(rows):
        every, fast, modes = row.pop("every"), row.pop("fast"), row.pop("modes")
        one = row.pop("one")
        row |= {
            "id": str(n),
            "runs_every": next(iter(every)) if len(every) == 1 else None,
            "interval_ms": next(iter(fast)) if len(fast) == 1 else None,
            "schedule_mode": next(iter(modes)) if len(modes) == 1 else None,
            "varies": [name for name, differs in (
                ("interval", len(every) > 1 or len(fast) > 1), ("schedule", len(modes) > 1),
            ) if differs],
            "address": str(one) if row["source"] == "address" and row["addresses"] == 1 else None,
        }
        if row["prefix"] and row["prefix"]["id"] not in seen:
            row["prefix"] = None
    return rows
