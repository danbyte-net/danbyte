"""A platform's versions and targets (#395).

* ``/api/platform-versions/`` - the versions of a platform: status, checksum,
  where the file is;
* ``/api/platform-targets/`` - the version some of its devices should run,
  by device type, role and site (``api.software_target`` has the rule);
* ``GET /api/platforms/<id>/software/`` - how many of its devices and VMs are
  on target, and which versions they run.

Both lists are part of their platform: whoever may view it reads them and
whoever may change it writes them. ``?platform=`` narrows them.
"""
from __future__ import annotations

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied, ValidationError

from auth_api import rbac, working_site
from auth_api.drf import _action_for

from . import software_target
from .models import (
    Device,
    DeviceRole,
    DeviceType,
    Platform,
    PlatformTarget,
    PlatformVersion,
    Site,
    VirtualMachine,
)
from .natural import natural
from .serializers import TenantScopedPrimaryKeyRelatedField
from .software_files import clean_checksum
from .viewsets import TenantScopedViewSet


class _PartSerializer(serializers.ModelSerializer):
    """A row of a platform. It stays with the platform it was made for."""

    platform = serializers.SerializerMethodField()
    platform_id = TenantScopedPrimaryKeyRelatedField(
        source="platform", queryset=Platform.objects.all(), write_only=True, required=False,
    )

    def get_platform(self, obj) -> dict:
        return {"id": str(obj.platform_id), "name": obj.platform.name}

    def validate(self, attrs):
        platform = attrs.get("platform")
        if self.instance is not None:
            if platform is not None and platform.pk != self.instance.platform_id:
                raise ValidationError({"platform_id": "This can't move to another platform."})
        elif platform is None:
            raise ValidationError({"platform_id": "This field is required."})
        return attrs

    def _value(self, attrs, name):
        return attrs[name] if name in attrs else getattr(self.instance, name, None)

    def _taken(self, attrs, *names) -> bool:
        rows = type(self).Meta.model.objects.filter(
            **{n: self._value(attrs, n) for n in ("platform", *names)
               if self._value(attrs, n) is not None},
            **{f"{n}__isnull": True for n in names if self._value(attrs, n) is None},
        )
        return rows.exclude(pk=getattr(self.instance, "pk", None)).exists()


class PlatformVersionSerializer(_PartSerializer):
    status = serializers.ChoiceField(
        choices=PlatformVersion.STATUS_CHOICES, default=PlatformVersion.NOT_APPROVED)
    checksum_type = serializers.ChoiceField(
        choices=["", "md5", "sha1", "sha256", "sha512"], read_only=True)

    class Meta:
        model = PlatformVersion
        fields = ["id", "platform", "platform_id", "version", "status", "checksum",
                  "checksum_type", "file_address", "release_notes_url", "note",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]
        # The pair is checked in validate(), which knows platform_id.
        validators: list = []

    def to_internal_value(self, data):
        if isinstance(data, dict) or hasattr(data, "copy"):
            data = data.copy()
            if isinstance(data.get("checksum"), str):
                data["checksum"] = clean_checksum(data["checksum"])
        return super().to_internal_value(data)

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if self._taken(attrs, "version"):
            raise ValidationError({"version": "This platform already has this version."})
        return attrs


def _mini(obj, **more) -> dict | None:
    return {"id": str(obj.pk), "name": obj.name, **more} if obj else None


class PlatformTargetSerializer(_PartSerializer):
    device_type = serializers.SerializerMethodField()
    device_type_id = TenantScopedPrimaryKeyRelatedField(
        source="device_type", queryset=DeviceType.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    role = serializers.SerializerMethodField()
    role_id = TenantScopedPrimaryKeyRelatedField(
        source="role", queryset=DeviceRole.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    site = serializers.SerializerMethodField()
    site_id = TenantScopedPrimaryKeyRelatedField(
        source="site", queryset=Site.objects.all(),
        write_only=True, required=False, allow_null=True,
    )

    class Meta:
        model = PlatformTarget
        fields = ["id", "platform", "platform_id", "device_type", "device_type_id",
                  "role", "role_id", "site", "site_id", "version", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]
        validators: list = []

    def get_device_type(self, obj) -> dict | None:
        return _mini(obj.device_type)

    def get_role(self, obj) -> dict | None:
        return _mini(obj.role, color=obj.role.color) if obj.role else None

    def get_site(self, obj) -> dict | None:
        return _mini(obj.site)

    def _check_visible(self, attrs):
        """Only what the writer may see can be named."""
        request = self.context.get("request")
        if request is None:
            return
        for name in software_target.MATCH:
            obj = attrs.get(name)
            if obj is None or obj.pk == getattr(self.instance, f"{name}_id", None):
                continue
            if not rbac.restrict_queryset(
                type(obj).objects.filter(pk=obj.pk), request.user, obj.tenant,
                obj._meta.model_name, "view",
            ).exists():
                raise ValidationError({f"{name}_id": "Not found."})

    def validate(self, attrs):
        attrs = super().validate(attrs)
        self._check_visible(attrs)
        if all(self._value(attrs, m) is None for m in software_target.MATCH):
            raise ValidationError("Choose a device type, a role or a site.")
        if self._taken(attrs, *software_target.MATCH):
            raise ValidationError("This platform already has a target for this choice.")
        return attrs


_PLATFORM_PARAMETER = OpenApiParameter(
    "platform", OpenApiTypes.UUID, OpenApiParameter.QUERY, description="Of one platform.")


class _PartViewSet(TenantScopedViewSet):
    """A list that belongs to a platform and has its rights."""

    rbac_object_type = "platform"
    rbac_action_map = {"create": "change", "destroy": "change"}

    def _platforms(self, action):
        tenant = self._tenant_or_403()
        return rbac.restrict_queryset(
            Platform.objects.filter(tenant=tenant), self.request.user, tenant,
            "platform", action)

    def get_queryset(self):
        qs = self.queryset.filter(
            platform__in=self._platforms(_action_for(self, self.request)).order_by().values("pk"))
        platform = self.request.query_params.get("platform")
        if platform:
            try:
                qs = qs.filter(platform_id=serializers.UUIDField().to_internal_value(platform))
            except serializers.ValidationError:
                raise ValidationError({"platform": "A valid UUID."}) from None
        return qs

    def _assert_write_in_site_scope(self, response, action):
        pk = (response.data or {}).get("id")
        if not self.queryset.filter(pk=pk, platform__in=self._platforms("change")).exists():
            raise PermissionDenied("You can't change this platform.")


@extend_schema_view(list=extend_schema(parameters=[_PLATFORM_PARAMETER]))
class PlatformVersionViewSet(_PartViewSet):
    queryset = PlatformVersion.objects.select_related("platform").order_by(natural("version"))
    serializer_class = PlatformVersionSerializer


@extend_schema_view(list=extend_schema(parameters=[_PLATFORM_PARAMETER]))
class PlatformTargetViewSet(_PartViewSet):
    queryset = PlatformTarget.objects.select_related(
        "platform", "device_type", "role", "site"
    ).order_by(natural("device_type__name"), natural("role__name"), natural("site__name"))
    serializer_class = PlatformTargetSerializer

    def get_queryset(self):
        """Without the targets for a site the reader can't see."""
        tenant = self._tenant_or_403()
        sites = rbac.restrict_queryset(
            Site.objects.filter(tenant=tenant), self.request.user, tenant, "site", "view")
        qs = super().get_queryset()
        return qs.filter(site__isnull=True) | qs.filter(site__in=sites.order_by().values("pk"))


def platform_software(request, tenant, platform) -> dict:
    """The counts on a platform's page, of the devices and VMs the reader may
    view. ``unknown`` has no version; ``no_target`` has one, and no target."""
    out: dict = {}
    running: dict[str, dict] = {}
    for key, model in (("devices", Device), ("virtual_machines", VirtualMachine)):
        slug = model._meta.model_name
        out[key] = counts = {"on": 0, "off": 0, "unknown": 0, "no_target": 0}
        if not rbac.has_action(request.user, tenant, slug, "view"):
            continue
        qs = rbac.restrict_queryset(
            model.objects.filter(software_target.runs_q(model, platform.pk), tenant=tenant),
            request.user, tenant, slug, "view")
        for version, target, n in software_target.grouped(
                working_site.narrow(qs, request, slug)):
            state = software_target.state_for(version, target)
            if state == "unknown" and version:
                state = "no_target"
            counts[state] += n
            row = running.setdefault(
                version, {"version": version, "devices": 0, "virtual_machines": 0})
            row[key] += n
    out["running"] = sorted(running.values(), key=lambda r: r["version"])
    return out
