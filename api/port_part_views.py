"""``/api/port-parts/``: the port parts generated models place at their
ports (api.port_parts, docs/dcim/model-packs.md → Port parts).

Port parts come with model packs and change only with them: read-only
here. Reading needs view on device types (they are part of how a type is
drawn); a part's ``model/`` is also served to a reader who may view module
types, whose generated models place them too. A reader who may view a
device but neither gets the parts through the device
(``/api/devices/<id>/port-part/<part>/``). Every row is the active
tenant's own.
"""
from __future__ import annotations

from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import permissions, serializers, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response

from . import port_parts
from .models import PortPart
from .pagination import StandardResultsSetPagination


class PortPartSerializer(serializers.ModelSerializer):
    model_url = serializers.SerializerMethodField()
    seat_mm = serializers.SerializerMethodField()

    class Meta:
        model = PortPart
        fields = ["id", "name", "opening_mm", "depth_mm", "pitch_mm", "seat_mm", "port_types",
                  "leds", "covers", "comments", "sha256", "triangles", "model_url",
                  "pack_import", "created_at", "updated_at"]
        read_only_fields = fields

    def get_model_url(self, obj) -> str | None:
        if not obj.model_3d:
            return None
        return port_parts.model_url(obj.pk, obj.sha256)

    def get_seat_mm(self, obj) -> list[float]:
        """Where a plug seats: the index's ``seat_mm``, else the default
        for the part's name."""
        return port_parts.seat_of(obj)


def _may(user, tenant, slug: str) -> bool:
    from auth_api import rbac

    return rbac.has_action(user, tenant, slug, "view")


class PortPartViewSet(viewsets.GenericViewSet):
    permission_classes = [permissions.IsAuthenticated]
    pagination_class = StandardResultsSetPagination
    serializer_class = PortPartSerializer
    queryset = PortPart.objects.all()

    def _tenant(self):
        from .views import _get_active_tenant

        tenant = _get_active_tenant(self.request)
        if tenant is None:
            raise PermissionDenied("No active tenant selected.")
        return tenant

    def get_queryset(self):
        tenant = self._tenant()
        if not _may(self.request.user, tenant, "devicetype"):
            raise PermissionDenied("You can't view device types.")
        return PortPart.objects.filter(tenant=tenant)

    def _get(self, qs, pk):
        try:
            obj = qs.filter(pk=pk).first()
        except (ValueError, DjangoValidationError):  # a malformed id
            obj = None
        if obj is None:
            raise NotFound()
        return obj

    def list(self, request):
        """The tenant's port parts by name. Filters: ``port_type`` (a type
        slug the part stands for), ``search`` (its name)."""
        qs = self.get_queryset()
        p = request.query_params
        if t := p.get("port_type", "").strip().lower():
            qs = qs.filter(port_types__contains=[t])
        if s := p.get("search", "").strip():
            qs = qs.filter(name__icontains=s)
        page = self.paginate_queryset(qs)
        rows = PortPartSerializer(page if page is not None else qs, many=True).data
        return self.get_paginated_response(rows) if page is not None else Response(rows)

    def retrieve(self, request, pk=None):
        return Response(PortPartSerializer(self._get(self.get_queryset(), pk)).data)

    @extend_schema(responses={200: OpenApiTypes.BINARY})
    @action(detail=True, methods=["get"], url_path="model")
    def model(self, request, pk=None):
        """The part's ``.glb`` (api.model_3d.serve), for a reader who may
        view device types or module types."""
        from . import model_3d

        tenant = self._tenant()
        if not (_may(request.user, tenant, "devicetype")
                or _may(request.user, tenant, "moduletype")):
            raise PermissionDenied("You can't view device or module types.")
        obj = self._get(PortPart.objects.filter(tenant=tenant), pk)
        if not obj.model_3d:
            raise NotFound("No 3D model.")
        return model_3d.serve(obj.model_3d, port_parts.filename_of(obj))
