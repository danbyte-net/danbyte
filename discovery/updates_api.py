"""Installed updates over the API.

``devices|virtual-machines/<id>/updates/``  the updates of one host
``windows-updates/``                        every update some host has, with the
                                            number of hosts
``windows-updates/<KB or build>/``          one update: which build brought it,
                                            how many hosts have it
``windows-updates/<KB or build>/hosts/``    every Windows host with its verdict,
                                            as a list of ``api.list_table``

Like the packages of a host: hosts the caller may view, and
``installedsoftware`` view. 404 while Discovery is off for the tenant.
"""
from __future__ import annotations

from django.db.models import Count, F, Max, Min, Q
from django.db.models.functions import Coalesce
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.list_table import Facet, Sort, TableListMixin, TableSpec, by
from api.models import Device, VirtualMachine
from api.natural import natural
from api.pagination import StandardResultsSetPagination
from auth_api import rbac, working_site

from . import gate, host_updates, windows_updates
from .api import _paginate, _visible_hosts_q
from .models import HostOsFact, HostUpdate

_HOSTS = {"device": (Device, "device"), "virtual_machine": (VirtualMachine, "virtualmachine")}


def require_software(request, tenant) -> None:
    if not request.user.is_superuser and not rbac.has_action(
            request.user, tenant, "installedsoftware", "view"):
        raise PermissionDenied("installedsoftware.view required.")


def _kind(kind: str, kb: str, data) -> str:
    """Windows' own word, else what Microsoft's security documents show."""
    return kind or ("Security Update" if kb in data.builds else "")


def update_row(u: HostUpdate, data) -> dict:
    kb = u.kb or windows_updates.kb_of(u.build, data)
    return {"id": str(u.pk), "kb": kb, "build": u.build,
            "kind": "Cumulative update" if u.build else _kind(u.kind, u.kb, data),
            "installed_on": u.installed_on, "url": windows_updates.kb_url(kb)}


def host_updates_page(request, kind: str, pk):
    tenant = gate.require(request)
    require_software(request, tenant)
    model, slug = _HOSTS[kind]
    host = rbac.restrict_queryset(model.objects.filter(tenant=tenant), request.user, tenant,
                                  slug, "view").filter(pk=pk).first()
    if host is None:
        raise NotFound("Not found.")
    fact = HostOsFact.objects.filter(**{kind: host}).first()
    rows = HostUpdate.objects.filter(tenant=tenant, **{kind: host})
    q = (request.query_params.get("search") or "").strip()
    if q:
        rows = rows.filter(Q(kb__icontains=q) | Q(build__icontains=q) | Q(kind__icontains=q))
    data = windows_updates.known()
    response = _paginate(request, rows.order_by(
        F("installed_on").desc(nulls_last=True), "-kb", "pk"),
        lambda page: [update_row(u, data) for u in page])
    response.data["updates"] = host_updates.state(fact)
    return response


def _host_view(kind: str):
    @extend_schema(summary=f"Installed updates of one {kind.replace('_', ' ')}",
                   tags=["discovery"],
                   responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    def view(request, pk):
        return host_updates_page(request, kind, pk)

    view.__name__ = f"{kind}_updates"
    return view


device_updates = _host_view("device")
virtual_machine_updates = _host_view("virtual_machine")


# ─── across all hosts ────────────────────────────────────────────────────────

LIST_MAX = 5000


def _at_site(request, qs):
    """The lists at the working site: a filter on rows already cut."""
    site = working_site.active_site(request)
    if site is None:
        return qs
    devices = working_site.narrow_to(Device.objects.filter(tenant=site.tenant), site, "device")
    vms = working_site.narrow_to(VirtualMachine.objects.filter(tenant=site.tenant), site,
                                 "virtualmachine")
    return qs.filter(Q(device__in=devices) | Q(virtual_machine__in=vms))


def _asked(request):
    tenant = gate.require(request)
    require_software(request, tenant)
    return tenant


def windows_hosts(request, tenant):
    """What was read of the Windows hosts the caller may view."""
    return HostOsFact.objects.filter(_visible_hosts_q(request, tenant), tenant=tenant,
                                     os_id="windows")


@extend_schema(summary="Every Windows update some host has", tags=["discovery"],
               responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def windows_update_list(request):
    """One row per update with the number of hosts, most hosts first. A
    cumulative update that a host names by build counts under its KB when
    Microsoft's data has it."""
    tenant = _asked(request)
    data = windows_updates.known()
    rows = _at_site(request, HostUpdate.objects.filter(
        _visible_hosts_q(request, tenant), tenant=tenant))
    merged: dict[str, dict] = {}
    for r in rows.order_by().values("kb", "build").annotate(
            kind=Max("kind"), hosts=Count("pk"), first=Min("installed_on"),
            last=Max("installed_on")):
        kb = r["kb"] or windows_updates.kb_of(r["build"], data)
        key = kb or r["build"]
        kind = "Cumulative update" if r["build"] else _kind(r["kind"], r["kb"], data)
        have = merged.get(key)
        if have is None:
            merged[key] = {"id": key, "kb": kb, "build": r["build"], "kind": kind,
                           "hosts": r["hosts"], "first_installed_on": r["first"],
                           "last_installed_on": r["last"], "url": windows_updates.kb_url(kb)}
            continue
        have["hosts"] += r["hosts"]
        have["build"] = have["build"] or r["build"]
        have["kind"] = kind if r["build"] else have["kind"] or kind
        for name, value, pick in (("first_installed_on", r["first"], min),
                                  ("last_installed_on", r["last"], max)):
            have[name] = pick((d for d in (have[name], value) if d), default=None)
    found = sorted(merged.values(), key=lambda r: (-r["hosts"], r["id"]))
    return Response({"count": len(found), "results": found[:LIST_MAX]})


def _update_or_404(key: str):
    update = windows_updates.update_for(key)
    if update is None:
        raise NotFound("A KB (KB5044281) or a build (26100.2033).")
    return update


@extend_schema(summary="One Windows update and how many hosts have it", tags=["discovery"],
               responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def windows_update(request, key):
    tenant = _asked(request)
    update = _update_or_404(key)
    counts = dict.fromkeys(windows_updates.LABELS, 0)
    hosts = windows_updates.verdicts(_at_site(request, windows_hosts(request, tenant)), update)
    for r in hosts.order_by().values("verdict").annotate(n=Count("pk")):
        counts[r["verdict"]] = r["n"]
    return Response({
        "id": update.key, "kb": update.kb, "build": update.build,
        "url": windows_updates.kb_url(update.kb), "hosts": counts,
        # Empty when Microsoft's data does not name it: then nobody can say
        # whether a newer update holds it.
        "builds": [f"{line}.{ubr}" for line, ubr in sorted(update.builds.items())]})


HOSTS = TableSpec(
    facets={
        "verdict": Facet(field="verdict", labels=windows_updates.LABELS),
        "os": Facet(field="pretty_name", none_label="Not known", blank=True),
        "site": Facet(field="site_id", label="site_name", none_label="No site", uuid=True),
        "os_updated": Facet(
            kind="buckets", labels=host_updates.LABELS,
            buckets=lambda request: host_updates.buckets(request, "")),
    },
    sorts={
        "name": Sort((natural("host_name"),)),
        "verdict": by("verdict"),
        "site": Sort((natural("site_name"),)),
        "os": Sort((natural("pretty_name"),)),
        "build": Sort((natural("version_id"),)),
        "os_updated": by("last_updated_on"),
        "read": by("updates_read_at"),
    },
    default_sort=Sort((natural("host_name"),)),
    expr_fields={
        "name": ("text", "host_name"),
        "verdict": ("text", "verdict"),
        "os": ("text", "pretty_name"),
        "site.name": ("text", "site_name"),
        "last_updated_on": ("date", "last_updated_on"),
    },
)


class _NoFields(serializers.Serializer):
    class Meta:
        fields = ()


class WindowsUpdateHostsViewSet(TableListMixin, viewsets.GenericViewSet):
    permission_classes = [IsAuthenticated]
    pagination_class = StandardResultsSetPagination
    queryset = HostOsFact.objects.none()
    filter_backends: list = []
    table_spec = HOSTS

    def get_serializer_class(self):
        return _NoFields

    def table_sortable(self) -> list[str]:
        return list(self.table_spec.sorts)

    def get_queryset(self):
        request = self.request
        if getattr(self, "swagger_fake_view", False):
            return HostOsFact.objects.none()
        tenant = _asked(request)
        request.windows_update = _update_or_404(self.kwargs["key"])
        qs = windows_updates.verdicts(
            _at_site(request, windows_hosts(request, tenant)), request.windows_update)
        qs = qs.annotate(
            host_name=Coalesce("device__name", "virtual_machine__name"),
            site_id=Coalesce("device__site_id", "virtual_machine__site_id"),
            site_name=Coalesce("device__site__name", "virtual_machine__site__name"))
        needle = (request.query_params.get("search") or "").strip()
        if needle:
            qs = qs.filter(Q(host_name__icontains=needle[:200])
                           | Q(pretty_name__icontains=needle[:200]))
        return qs.order_by(natural("host_name"), "pk")

    @extend_schema(summary="Facet counts and sortable columns of the hosts",
                   responses={200: OpenApiTypes.OBJECT})
    @action(detail=False, methods=["get"], url_path="facets")
    def table_facets(self, request, key=None):
        return super().table_facets(request)

    @extend_schema(summary="Every id the filters of the hosts match",
                   responses={200: OpenApiTypes.OBJECT})
    @action(detail=False, methods=["get"], url_path="table-ids")
    def table_ids(self, request, key=None):
        return super().table_ids(request)

    @extend_schema(summary="The Windows hosts, and whether each has one update",
                   responses={200: OpenApiTypes.OBJECT})
    def list(self, request, *args, **kwargs):
        qs = self.filter_queryset(self.get_queryset())
        page = self.paginate_queryset(qs) or []
        update = request.windows_update
        ids = {"device": [f.device_id for f in page if f.device_id],
               "virtual_machine": [f.virtual_machine_id for f in page if f.virtual_machine_id]}
        on = {(u.device_id, u.virtual_machine_id): u.installed_on
              for u in HostUpdate.objects.filter(
                  update.rows(), Q(device__in=ids["device"])
                  | Q(virtual_machine__in=ids["virtual_machine"]))}
        return self.get_paginated_response([{
            "id": str(f.pk),
            "host": {"kind": "device" if f.device_id else "virtual_machine",
                     "id": str(f.device_id or f.virtual_machine_id), "name": f.host_name},
            "site": {"id": str(f.site_id), "name": f.site_name} if f.site_id else None,
            "os": f.pretty_name, "build": f"{f.build}.{f.ubr}" if f.ubr is not None else f.build,
            "verdict": f.verdict,
            "installed_on": on.get((f.device_id, f.virtual_machine_id)),
            "last_updated_on": f.last_updated_on, "updates_read_at": f.updates_read_at,
        } for f in page])
