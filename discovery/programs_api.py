"""``program-hosts/?name=PostgreSQL 16``: every host that has a program or package now, as
a list of ``api.list_table``. Where a hit of the search leads.

Like the packages of a host: hosts the caller may view, and ``installedsoftware``
view. 404 while Discovery is off for the tenant.
"""
from __future__ import annotations

from django.db.models import Case, CharField, Q, Value, When
from django.db.models.functions import Coalesce
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated

from api.list_table import Facet, Sort, TableListMixin, TableSpec, by
from api.natural import natural
from api.pagination import StandardResultsSetPagination

from .models import HostPackage
from .search import packages_of
from .updates_api import _asked, _NoFields

HOSTS = TableSpec(
    facets={
        "version": Facet(field="version", none_label="Not known", blank=True),
        "kind": Facet(field="kind", labels={"device": "Device", "virtual_machine": "VM"}),
        "site": Facet(field="site_id", label="site_name", none_label="No site", uuid=True),
    },
    sorts={
        "name": Sort((natural("host_name"),)),
        "version": Sort((natural("version"),)),
        "arch": by("arch"),
        "kind": by("kind"),
        "site": Sort((natural("site_name"),)),
        "first_seen": by("first_seen"),
        "last_seen": by("last_seen"),
    },
    default_sort=Sort((natural("host_name"),)),
    expr_fields={
        "name": ("text", "host_name"),
        "version": ("text", "version"),
        "site.name": ("text", "site_name"),
    },
)


class ProgramHostsViewSet(TableListMixin, viewsets.GenericViewSet):
    permission_classes = [IsAuthenticated]
    pagination_class = StandardResultsSetPagination
    queryset = HostPackage.objects.none()
    filter_backends: list = []
    table_spec = HOSTS

    def get_serializer_class(self):
        return _NoFields

    def table_sortable(self) -> list[str]:
        return list(self.table_spec.sorts)

    def get_queryset(self):
        request = self.request
        if getattr(self, "swagger_fake_view", False):
            return HostPackage.objects.none()
        tenant = _asked(request)
        name = request.query_params.get("name") or ""
        if not name:
            raise ValidationError({"name": "The whole name of a program or package."})
        qs = packages_of(request, tenant).filter(name=name[:200]).annotate(
            host_name=Coalesce("device__name", "virtual_machine__name"),
            kind=Case(When(device__isnull=False, then=Value("device")),
                      default=Value("virtual_machine"), output_field=CharField()),
            site_id=Coalesce("device__site_id", "virtual_machine__site_id"),
            site_name=Coalesce("device__site__name", "virtual_machine__site__name"))
        needle = (request.query_params.get("search") or "").strip()[:200]
        if needle:
            qs = qs.filter(Q(host_name__icontains=needle) | Q(version__icontains=needle))
        return qs.order_by(natural("host_name"), "arch", "pk")

    @extend_schema(summary="The hosts that have a program or package",
                   parameters=[OpenApiParameter("name", OpenApiTypes.STR, required=True,
                                                description="Its whole name.")],
                   responses={200: OpenApiTypes.OBJECT})
    def list(self, request, *args, **kwargs):
        page = self.paginate_queryset(self.filter_queryset(self.get_queryset())) or []
        return self.get_paginated_response([{
            "id": str(p.pk),
            "host": {"kind": p.kind, "id": str(p.device_id or p.virtual_machine_id),
                     "name": p.host_name},
            "site": {"id": str(p.site_id), "name": p.site_name} if p.site_id else None,
            "version": p.version, "arch": p.arch, "publisher": p.publisher,
            "first_seen": p.first_seen, "last_seen": p.last_seen,
        } for p in page])
