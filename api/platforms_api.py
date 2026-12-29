"""Platforms over the API.

``/api/platforms/`` - CRUD, ``?picker=1``, ``?search=``, ``?group=``,
``?lifecycle=`` and the end-of-life status filters, plus the shared bulk
endpoints of :class:`~api.bulk_edit.BulkEditMixin`:

* ``bulk-update`` / ``bulk-edit-fields`` - group, manufacturer, config
  template, target version, description and tags;
* ``bulk-delete`` - a platform devices or virtual machines run is kept, as
  its single delete refuses it; a device profile that names it keeps it too
  (``PROTECT``).

Platforms are global, or local to a site under enhanced site separation
(``CATALOG_SITE_PATHS``): ``promote``, ``assign-site`` and, for a global one,
``copy-sites`` and ``copy`` (api.catalog_copies), as device roles.
"""
from __future__ import annotations

from django.db.models import Count
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework import status as drf_status
from rest_framework.decorators import action
from rest_framework.response import Response

from core.tags import TAGS

from . import software_versions
from .bulk_delete import plural_label
from .bulk_edit import BulkEditMixin, BulkEditSpec
from .catalog_copies import COPY_ACTIONS
from .catalog_slug import check_name_and_slug
from .cf_search import cf_text_q
from .models import Device, Platform, VirtualMachine
from .serializers import PlatformSerializer
from .viewsets import (
    NATURAL_NAME,
    DeviceRoleViewSet,
    TenantScopedViewSet,
    _apply_lifecycle_filter,
    _visible_n,
    usable_at_filter,
)

_COUNTS = {k: serializers.IntegerField() for k in ("on", "off", "unknown", "no_target")}
PLATFORM_SOFTWARE_SCHEMA = inline_serializer("PlatformSoftware", {
    "devices": inline_serializer("PlatformSoftwareDevices", _COUNTS),
    "virtual_machines": inline_serializer("PlatformSoftwareVms", _COUNTS),
    "running": inline_serializer("PlatformSoftwareRunning", {
        "version": serializers.CharField(),
        "devices": serializers.IntegerField(),
        "virtual_machines": serializers.IntegerField(),
    }, many=True),
})


class PlatformViewSet(BulkEditMixin, DeviceRoleViewSet):
    queryset = Platform.objects.all().order_by(NATURAL_NAME)
    serializer_class = PlatformSerializer
    bulk_edit = BulkEditSpec(fields=(
        "group_id", "manufacturer_id", "config_template_id", "target_version",
        "description",
    ))
    rbac_action_map = {**BulkEditMixin.rbac_action_map, **COPY_ACTIONS}
    copy_fields = ("group", "manufacturer", "config_template", "target_version",
                   "version_pattern", "license", "purl_template", "cpe_template",
                   "release_date", "end_of_sale", "end_of_security_updates", "end_of_support",
                   "lifecycle_url",
                   "description")

    def get_serializer_class(self):
        if self.action == "list" and self.request and \
                self.request.query_params.get("picker") == "1":
            from .serializers import PlatformMiniSerializer
            return PlatformMiniSerializer
        return PlatformSerializer

    def get_queryset(self):
        qs = TenantScopedViewSet.get_queryset(self).select_related(
            "manufacturer", "group", "eol_mapping", "config_template", "owning_site"
        ).prefetch_related(TAGS)
        qs = usable_at_filter(self.request, qs)
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(description__icontains=s) | qs.filter(cf_text_q(qs.model, s))
            g = self.request.query_params.get("group")
            if g:
                qs = qs.filter(group_id=g)
            lc = self.request.query_params.get("lifecycle")
            if lc:
                qs = _apply_lifecycle_filter(qs, lc)
            from compliance.eol import apply_status_filter

            qs = apply_status_filter(qs, self.request, "eol_mapping__")
        if getattr(self, "action", None) in ("list", "retrieve"):
            # One query for the list's VM counts, not one per platform.
            qs = qs.annotate(
                device_count_annotated=_visible_n(self, "devices"),
                vm_count_annotated=_visible_n(self, "virtual_machines"),
            )
        return qs.order_by(NATURAL_NAME)

    def _slug(self, serializer, tenant):
        check_name_and_slug(serializer, tenant, Platform)

    def perform_create(self, serializer):
        super().perform_create(serializer)
        if serializer.instance.version_pattern:
            software_versions.enqueue_reextract(serializer.instance)

    def perform_update(self, serializer):
        before = serializer.instance.version_pattern
        super().perform_update(serializer)
        # A new pattern reads the stored sysDescr again (#451).
        if serializer.instance.version_pattern != before:
            software_versions.enqueue_reextract(serializer.instance)

    def destroy(self, request, *args, **kwargs):
        obj = self.get_object()
        n = obj.devices.count() + obj.virtual_machines.count()
        if n:
            return Response(
                {"detail": f"{n} object{'s' if n != 1 else ''} use this platform."},
                status=drf_status.HTTP_409_CONFLICT,
            )
        return TenantScopedViewSet.destroy(self, request, *args, **kwargs)

    @extend_schema(responses=PLATFORM_SOFTWARE_SCHEMA,
                   summary="How many of a platform's devices and VMs are on target")
    @action(detail=True, methods=["get"])
    def software(self, request, pk=None):
        from .platform_software_api import platform_software

        return Response(platform_software(request, self._tenant_or_403(), self.get_object()))

    def bulk_blockers(self, rows) -> dict:
        """The single delete's rule for every row at once: a platform any
        device or virtual machine runs stays - counted across the tenant,
        not only the rows the caller may view."""
        out = super().bulk_blockers(rows)
        ids = [r.pk for r in rows]
        uses: dict = {}
        for model in (Device, VirtualMachine):
            found = (
                model._base_manager.filter(platform_id__in=ids)
                .values("platform_id").annotate(n=Count("pk"))
            )
            for row in found:
                n = row["n"]
                label = plural_label(model) if n != 1 else str(model._meta.verbose_name)
                uses.setdefault(row["platform_id"], []).append(f"{n} {label}")
        for pk, parts in uses.items():
            out.setdefault(pk, "In use: " + ", ".join(parts) + ".")
        return out
