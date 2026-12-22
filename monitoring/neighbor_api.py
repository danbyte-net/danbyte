"""Neighbours read over LLDP and CDP (#581), mounted under ``/api/monitoring/``.

* ``GET neighbors/`` - the list: who is on which switch port, paged.
* ``GET neighbors/<id>/`` - one, with what the device form starts from.
* ``POST neighbors/ignore/`` - ignore or restore rows.
* ``POST neighbors/<id>/match/`` - say which device it is.
* ``POST neighbors/<id>/add/`` - create the device, both ports and the cable.
* ``GET topology/unknown-neighbors/`` - the undocumented ones for the map.

A row belongs to the switch that reports it: reading needs *view* on that
device, writing *change*. When the neighbour is a device the reader may not
view, the row says that much and keeps back everything it says about itself.
"""
from __future__ import annotations

import re
import uuid
from collections import Counter, defaultdict

from django.db import transaction
from django.db.models import Q
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.models import Device
from api.natural import natural_key
from api.oui import vendors_for
from api.views import _get_active_tenant
from auth_api import rbac, working_site

from .mac_api import _int_param, _uuid_param, _vendor
from .mac_location import viewable_devices
from .mac_tables import hexkey
from .models import NetworkNeighbor
from .neighbors import HIDDEN, keep_fresh, rehome, rematch

_MAX_PAGE = 500
_MAX_BULK = 1000
STATES = ("unknown", "known", "ignored", "gone", "all")
#: More unknown neighbours than this on one switch are drawn as one card.
MAP_SINGLES = 4


class _Reader:
    """What one user may be told about ``rows``."""

    def __init__(self, tenant, user, rows):
        self.scope = viewable_devices(tenant, user)
        rows = [*rows, *(r.seen_by for r in rows if r.seen_by_id)]
        ids = {r.matched_device_id for r in rows if r.matched_device_id}
        for r in rows:
            ids.update(r.candidates or [])
        qs = Device.objects.filter(tenant=tenant, pk__in=ids) if ids else Device.objects.none()
        if self.scope is not None:
            qs = qs.filter(pk__in=self.scope)
        self.names = {str(pk): name for pk, name in qs.values_list("pk", "name")}
        self.vendors = vendors_for({r.mac for r in rows if r.mac}, tenant)

    def _ref(self, pk) -> dict | None:
        name = self.names.get(str(pk))
        return None if name is None else {"id": str(pk), "name": name}

    def state(self, row) -> str:
        if row.matched_device_id:
            return "known" if str(row.matched_device_id) in self.names else "hidden"
        if row.candidates:
            return "ambiguous" if any(c in self.names for c in row.candidates) else "hidden"
        return "unknown"

    def payload(self, row) -> dict:
        state = self.state(row)
        out = {
            "id": str(row.pk),
            "device": {"id": str(row.device_id), "name": row.device.name},
            "interface": (
                {"id": str(row.interface_id), "name": row.interface.name}
                if row.interface_id else None
            ),
            "port_name": row.port_name,
            # Found by following: the unknown box whose port it is on.
            "seen_by": (
                {"id": str(row.seen_by_id), "label": (
                    HIDDEN if self.state(row.seen_by) == "hidden" else row.seen_by.label)}
                if row.seen_by_id else None
            ),
            "state": state,
            "first_seen": row.first_seen, "last_seen": row.last_seen, "gone_at": row.gone_at,
            "ignored": row.ignored,
        }
        if state == "hidden":
            return out
        return {
            **out,
            "label": row.label,
            "name": row.name, "mac": row.mac, "vendor": _vendor(self.vendors, row.mac),
            "address": row.address, "addresses": row.addresses,
            "remote_port": row.remote_port, "platform": row.platform, "serial": row.serial,
            "description": row.description, "capabilities": row.capabilities,
            "kind": row.kind, "kind_label": row.get_kind_display(), "protocols": row.protocols,
            "matched_device": self._ref(row.matched_device_id),
            "matched_by": row.matched_by,
            "candidates": [r for r in map(self._ref, row.candidates or []) if r],
        }


def _rows(request, tenant, action="view"):
    """The neighbours of the devices the caller may ``action``."""
    qs = NetworkNeighbor.objects.filter(tenant=tenant).select_related(
        "device", "interface", "seen_by")
    if getattr(request.user, "is_superuser", False):
        return qs
    devices = rbac.restrict_queryset(
        Device.objects.filter(tenant=tenant), request.user, tenant, "device", action)
    return qs.filter(device_id__in=devices.values("pk"))


def _hidden_q(tenant, user, base) -> Q | None:
    """The rows whose neighbour is a device this user may not view, or None
    when they may view every device."""
    scope = viewable_devices(tenant, user)
    if scope is None:
        return None
    unsure = base.filter(matched_device__isnull=True).exclude(candidates=[])
    reader_rows = list(unsure.select_related(None).only("id", "candidates", "mac", "seen_by"))
    reader = _Reader(tenant, user, reader_rows)
    hidden = [r.pk for r in reader_rows if reader.state(r) == "hidden"]
    return (Q(matched_device__isnull=False) & ~Q(matched_device_id__in=scope)) | Q(pk__in=hidden)


def _text_q(q: str) -> Q:
    """A neighbour's own words; ``q`` is a name, address, MAC or type."""
    out = (
        Q(name__icontains=q) | Q(remote_port__icontains=q) | Q(platform__icontains=q)
        | Q(description__icontains=q) | Q(chassis_id__icontains=q)
        | Q(address__startswith=q.lower())
    )
    key = hexkey(q)
    if re.fullmatch(r"[0-9a-fA-F:.\-]+", q) and len(key) >= 4:
        text = ":".join(key[i:i + 2] for i in range(0, len(key), 2))
        out |= Q(mac__contains=text)
    return out


_LIST_RESPONSE = (
    "{count, page, page_size, num_pages, results:[{id, device, interface, port_name, state: "
    "unknown|ambiguous|known|hidden, label, name, mac, vendor, address, addresses, remote_port, "
    "platform, serial, description, capabilities, kind, kind_label, protocols, matched_device, "
    "matched_by, candidates, first_seen, last_seen, gone_at, ignored}]}. A hidden row carries "
    "only the port, the state and the times."
)


@extend_schema(
    summary="Neighbours seen over LLDP and CDP, one row per neighbour and port",
    tags=["monitoring"],
    request=None,
    parameters=[
        OpenApiParameter("state", OpenApiTypes.STR, OpenApiParameter.QUERY, enum=STATES,
                         description="unknown (default): no device, or more than one fits."),
        OpenApiParameter("q", OpenApiTypes.STR, OpenApiParameter.QUERY,
                         description="Device, port, name, address, MAC or type."),
        OpenApiParameter("site", OpenApiTypes.UUID, OpenApiParameter.QUERY),
        OpenApiParameter("device", OpenApiTypes.UUID, OpenApiParameter.QUERY),
        OpenApiParameter("kind", OpenApiTypes.STR, OpenApiParameter.QUERY,
                         enum=[k for k, _ in NetworkNeighbor.KINDS]),
        OpenApiParameter("page", OpenApiTypes.INT, OpenApiParameter.QUERY),
        OpenApiParameter("page_size", OpenApiTypes.INT, OpenApiParameter.QUERY,
                         description=f"Default 50, max {_MAX_PAGE}."),
    ],
    responses=OpenApiResponse(response=OpenApiTypes.OBJECT, description=_LIST_RESPONSE),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def neighbors_view(request):
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    params = request.query_params
    state = params.get("state") or "unknown"
    kind = params.get("kind") or ""
    site_id, bad_site = _uuid_param(request, "site")
    device_id, bad_device = _uuid_param(request, "device")
    page = _int_param(request, "page", 1, 1, 10**6)
    size = _int_param(request, "page_size", 50, 1, _MAX_PAGE)
    if (
        state not in STATES or (kind and kind not in dict(NetworkNeighbor.KINDS))
        or bad_site or bad_device or page is None or size is None
    ):
        return Response({"detail": "Bad filter value."}, status=400)
    keep_fresh(tenant)

    base = _rows(request, tenant)
    if site_id:
        base = base.filter(device__site_id=site_id)
    elif not device_id and (at := working_site.active_site(request)) is not None:
        base = base.filter(device__site=at)
    if device_id:
        base = base.filter(device_id=device_id)
    base = base.filter(gone_at__isnull=state != "gone") if state != "all" else base
    hidden = _hidden_q(tenant, request.user, base)
    if state == "unknown":
        base = base.filter(matched_device__isnull=True, ignored=False)
        if hidden is not None:
            base = base.exclude(hidden)
    elif state == "known":
        found = Q(matched_device__isnull=False)
        base = base.filter(found if hidden is None else found | hidden)
    elif state == "ignored":
        base = base.filter(ignored=True)
    # What a hidden neighbour says about itself is not to be found by asking.
    if kind:
        base = base.filter(kind=kind)
        base = base if hidden is None else base.exclude(hidden)
    if q := (params.get("q") or "").strip():
        own = _text_q(q)
        if hidden is not None:
            own &= ~hidden
        base = base.filter(Q(device__name__icontains=q) | Q(port_name__icontains=q) | own)

    # Ports sort by number, which the database can't do.
    keys = sorted(
        base.order_by().values_list("pk", "device__name", "port_name"),
        key=lambda r: (natural_key(r[1]), natural_key(r[2]), str(r[0])),
    )
    total = len(keys)
    wanted = [r[0] for r in keys[(page - 1) * size:page * size]]
    by_id = {r.pk: r for r in base.filter(pk__in=wanted)}
    rows = [by_id[pk] for pk in wanted if pk in by_id]
    reader = _Reader(tenant, request.user, rows)
    return Response({
        "count": total, "page": page, "page_size": size,
        "num_pages": max(1, -(-total // size)),
        "results": [reader.payload(r) for r in rows],
    })


def _one(request, pk, action="view", lock=False):
    tenant = _get_active_tenant(request)
    if tenant is None:
        raise PermissionDenied("No active tenant.")
    qs = _rows(request, tenant, action).filter(pk=pk)
    row = (qs.select_for_update(of=("self",)) if lock else qs).first()
    if row is None:
        if action != "view" and _rows(request, tenant).filter(pk=pk).exists():
            raise PermissionDenied("You may not change the device that reports this neighbour.")
        raise NotFound("Neighbour not found.")
    return row, tenant


@extend_schema(
    summary="One neighbour, with what a new device would start from",
    tags=["monitoring"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="A list row plus prefill:{name, site_id, device_type_id, serial, "
        "description, address, address_note, port, cable, cable_note}.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def neighbor_view(request, neighbor_id):
    row, tenant = _one(request, neighbor_id)
    rematch(tenant, NetworkNeighbor.objects.filter(pk=row.pk))
    row.refresh_from_db()
    reader = _Reader(tenant, request.user, [row])
    out = reader.payload(row)
    if out["state"] in ("unknown", "ambiguous"):
        from .neighbor_add import prefill

        out["prefill"] = prefill(row, tenant, request.user)
    return Response(out)


@extend_schema(
    summary="Ignore neighbours, or list them again",
    tags=["monitoring"],
    request=OpenApiTypes.OBJECT,
    responses=OpenApiResponse(response=OpenApiTypes.OBJECT, description="{updated}"),
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def neighbor_ignore_view(request):
    """``{ids: [...], ignored: true}``. Needs *change* on every device that
    reports one. The same box on another port follows."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=403)
    ids, ignored = request.data.get("ids"), request.data.get("ignored", True)
    if not isinstance(ids, list) or not ids or len(ids) > _MAX_BULK:
        return Response({"ids": f"Give 1 to {_MAX_BULK} ids."}, status=400)
    if not isinstance(ignored, bool):
        return Response({"ignored": "true or false."}, status=400)
    try:
        ids = {uuid.UUID(str(i)) for i in ids}
    except ValueError:
        return Response({"ids": "Not an id."}, status=400)
    mine = _rows(request, tenant, "change")
    with transaction.atomic():
        rows = list(mine.filter(pk__in=ids).values_list("pk", "remote_key"))
        if len(rows) != len(ids):
            raise PermissionDenied("You may not change the device that reports a neighbour.")
        updated = NetworkNeighbor.objects.filter(
            Q(pk__in=ids) | Q(pk__in=mine.filter(remote_key__in={k for _, k in rows}).values("pk"))
        ).update(ignored=ignored, ignored_by=request.user if ignored else None)
    return Response({"updated": updated})


@extend_schema(
    summary="Say which device a neighbour is",
    tags=["monitoring"],
    request=OpenApiTypes.OBJECT,
    responses=OpenApiResponse(response=OpenApiTypes.OBJECT, description="The row."),
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def neighbor_match_view(request, neighbor_id):
    """``{device: id}``, or ``{device: null}`` to go back to matching it
    automatically. The choice outlives polls."""
    with transaction.atomic():
        row, tenant = _one(request, neighbor_id, "change", lock=True)
        reader = _Reader(tenant, request.user, [row])
        if reader.state(row) == "hidden":
            raise PermissionDenied("This neighbour is a device you can't view.")
        raw = request.data.get("device")
        if raw in (None, ""):
            row.matched_device, row.matched_by = None, ""
            row.save(update_fields=["matched_device", "matched_by"])
            rematch(tenant, NetworkNeighbor.objects.filter(pk=row.pk))
        else:
            scope = rbac.restrict_queryset(
                Device.objects.filter(tenant=tenant), request.user, tenant, "device", "view")
            try:
                device = scope.filter(pk=uuid.UUID(str(raw))).first()
            except ValueError:
                device = None
            if device is None:
                raise ValidationError({"device": "Unknown device."})
            settle(row, device)
    row, tenant = _one(request, neighbor_id)
    return Response(_Reader(tenant, request.user, [row]).payload(row))


def settle(row, device) -> None:
    """``row`` is ``device``, by a person's word. So is the same box wherever
    else it shows up under an id of its own."""
    same = Q(pk=row.pk)
    if row.remote_key.startswith(("mac:", "id:")):
        same |= Q(tenant_id=row.tenant_id, remote_key=row.remote_key, matched_device__isnull=True)
    NetworkNeighbor.objects.filter(same).update(
        matched_device=device, matched_by=NetworkNeighbor.USER, candidates=[], ignored=False)
    rehome(row.tenant)
    rematch(row.tenant, NetworkNeighbor.objects.filter(
        tenant_id=row.tenant_id, gone_at__isnull=True, matched_device__isnull=True))


@extend_schema(
    summary="Create the device a neighbour is, with both ports and the cable",
    tags=["monitoring"],
    request=OpenApiTypes.OBJECT,
    responses={
        201: OpenApiResponse(response=OpenApiTypes.OBJECT, description="The device."),
        400: OpenApiResponse(response=OpenApiTypes.OBJECT, description="Field errors."),
    },
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def neighbor_add_view(request, neighbor_id):
    """The device create payload plus ``connection``: ``{address, port, cable,
    cable_type}``. ``port`` is the port on the new device, created unless its
    type brings it. All or nothing."""
    from .neighbor_add import add_device

    with transaction.atomic():
        row, tenant = _one(request, neighbor_id, "change", lock=True)
        data = add_device(request, row, tenant)
    return Response(data, status=201)


# ─── the map ─────────────────────────────────────────────────────────────────


def _card(row, reader) -> dict:
    return {k: v for k, v in reader.payload(row).items() if k in (
        "id", "label", "address", "mac", "vendor", "remote_port", "platform", "kind",
        "kind_label", "port_name", "device", "seen_by", "state", "last_seen")}


@extend_schema(
    summary="Undocumented neighbours for the topology map",
    tags=["monitoring"],
    request=None,
    parameters=[OpenApiParameter("site", OpenApiTypes.UUID, OpenApiParameter.QUERY)],
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="{nodes, edges} in the topology shape. A switch with more than "
        f"{MAP_SINGLES} gets one card for all of them, with counts per kind.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def unknown_neighbors_topology_view(request):
    """Nodes of type ``unknown_neighbor``: ``{kind, name, count, kinds,
    neighbors}``, one box or a switch's many. Edges are ``ghost`` edges to the
    switches that report them, with ``neighbor: true``; the page drops a card
    none of whose switches is on the map."""
    tenant = _get_active_tenant(request)
    site_id, bad = _uuid_param(request, "site")
    if tenant is None or bad:
        return Response({"nodes": [], "edges": []})
    keep_fresh(tenant)
    qs = _rows(request, tenant).filter(
        matched_device__isnull=True, gone_at__isnull=True, ignored=False)
    if site_id:
        qs = qs.filter(device__site_id=site_id)
    hidden = _hidden_q(tenant, request.user, qs)
    if hidden is not None:
        qs = qs.exclude(hidden)
    rows = sorted(qs, key=lambda r: (natural_key(r.device.name), natural_key(r.port_name)))
    reader = _Reader(tenant, request.user, rows)
    boxes: dict = defaultdict(set)
    for r in rows:
        boxes[r.seen_by_id or r.device_id].add(r.remote_key)

    def card_of(r) -> str:
        on = r.seen_by_id or r.device_id
        if len(boxes[on]) > MAP_SINGLES:
            return f"unknown:{on}"
        if r.remote_key.startswith(("mac:", "id:")):
            return f"unknown:{r.remote_key}"  # one card for a box two switches report
        return f"unknown:{r.pk}"

    card = {r.pk: card_of(r) for r in rows}
    nodes: dict = {}
    edges: dict = {}
    for r in rows:
        node_id = card[r.pk]
        # A box found by following hangs on the unknown box that reports it.
        source = card.get(r.seen_by_id) if r.seen_by_id else f"dev:{r.device_id}"
        if source is None or source == node_id:
            continue
        data = nodes.setdefault(node_id, {
            "id": node_id, "type": "unknown_neighbor",
            "data": {"kind": "unknown_neighbor", "name": r.label, "count": 0, "kinds": [],
                     "neighbors": []},
        })["data"]
        data["neighbors"].append(_card(r, reader))
        pair = edges.setdefault((source, node_id), {
            "id": f"unknown:{r.seen_by_id or r.device_id}:{node_id}", "source": source,
            "target": node_id, "type": "ghost",
            "data": {"neighbor": True, "target_node": node_id, "pairs": []},
        })["data"]["pairs"]
        pair.append({"a": r.port_name, "b": r.remote_port})
    for node in nodes.values():
        data = node["data"]
        found = {n["mac"] or n["label"]: n["kind"] for n in data["neighbors"]}
        data["count"] = len(found)
        counts = Counter(found.values())
        data["kinds"] = [{"kind": k, "count": n} for k, n in counts.most_common()]
        if data["count"] > 1:
            data["name"] = f"{data['count']} neighbours"
    return Response({"nodes": list(nodes.values()), "edges": list(edges.values())})
