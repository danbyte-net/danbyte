"""I/O systems and their I/O devices over the API (#570).

An I/O device has no permission of its own: it is read with its I/O system
and added, changed and removed with ``iosystem.change`` at the system's
site, which is its controller's (``auth_api.site_paths``)."""
from __future__ import annotations

from django.db import connection
from django.db.models import Count, Q
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers
from rest_framework.exceptions import PermissionDenied

from auth_api import rbac
from auth_api.drf import restrict_for_view
from core.models import Tag

from . import io_systems
from .bulk_delete import SafeBulkDeleteMixin
from .cf_search import cf_text_q
from .models import Device, IoDevice, IoSystem
from .serializers import (
    CustomFieldsSerializerMixin,
    DeviceSerializer,
    NumIdModelSerializer,
    ObjectPermsSerializerMixin,
    TaggableSerializerMixin,
    TagSerializer,
    TenantScopedPrimaryKeyRelatedField,
)
from .topology_views import _uuid_param
from .views import _get_active_tenant
from .viewsets import NATURAL_NAME, TAGS, StandardPagination, TenantScopedViewSet
from .visible_ips import may_name, named, visible_devices


class VisibleDeviceField(TenantScopedPrimaryKeyRelatedField):
    """A device of the active tenant that the caller may view. Any other id
    answers as one that does not exist."""

    def get_queryset(self):
        qs = super().get_queryset()
        request = self.context.get("request")
        if request is None:
            return qs
        return rbac.restrict_queryset(
            qs, request.user, _get_active_tenant(request), "device", "view")


def _seen(device, context) -> bool:
    return may_name(device, context, "device")


def _name(device, context) -> str:
    return named(device, context, "device", "another device")


def _lock(io_system):
    """The system as it is now, its row held, so two writes can't take the
    same number. Its devices are locked before it (``lock_devices``)."""
    qs = IoSystem.objects.select_related("controller", "site")
    if connection.in_atomic_block:
        qs = qs.select_for_update(of=("self",))
    return qs.filter(pk=io_system.pk).first() or io_system


class IoSystemSerializer(
    CustomFieldsSerializerMixin, TaggableSerializerMixin, ObjectPermsSerializerMixin,
    NumIdModelSerializer,
):
    """An I/O system. ``controller_id`` is required on create; the system is
    at the controller's site."""

    cf_model = "iosystem"
    controller = serializers.SerializerMethodField()
    controller_id = VisibleDeviceField(
        source="controller", queryset=Device.objects.all(),
        write_only=True, required=False, allow_null=False,
    )
    protocol_display = serializers.CharField(source="get_protocol_display", read_only=True)
    #: There is a controller, one the caller may not view.
    controller_hidden = serializers.SerializerMethodField()
    site = serializers.SerializerMethodField()
    device_count = serializers.SerializerMethodField()
    tags = TagSerializer(many=True, read_only=True)
    tag_ids = TenantScopedPrimaryKeyRelatedField(
        source="tags", queryset=Tag.objects.all(),
        write_only=True, required=False, many=True,
    )

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_controller(self, obj):
        c = obj.controller
        return {"id": str(c.id), "name": c.name} if _seen(c, self.context) else None

    def get_controller_hidden(self, obj) -> bool:
        return obj.controller is not None and not _seen(obj.controller, self.context)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_site(self, obj):
        site = obj.site
        return {"id": str(site.id), "name": site.name} if site else None

    def get_device_count(self, obj) -> int:
        n = getattr(obj, "device_n", None)
        return obj.devices.count() if n is None else n

    def validate(self, attrs):
        attrs = super().validate(attrs)
        inst = self.instance
        controller = attrs.get("controller")
        if inst is None:
            if controller is None:
                raise serializers.ValidationError({"controller_id": "Pick the controller."})
            # As it is now: a move under way ends first, and the system
            # starts at the site it moved to.
            attrs["controller"] = io_systems.lock_devices([controller.pk]).get(
                controller.pk, controller)
            return attrs
        protocol = attrs.get("protocol", inst.protocol)
        moved = controller is not None and controller.pk != inst.controller_id
        if not moved and protocol == inst.protocol:
            return attrs
        locked = io_systems.lock_devices([
            getattr(controller, "pk", None), inst.controller_id,
            *inst.devices.values_list("device_id", flat=True)])
        held = _lock(inst)
        rows = list(inst.devices.select_related("device"))
        if moved:
            controller = attrs["controller"] = locked.get(controller.pk, controller)
            if held.controller is not None and not _seen(held.controller, self.context):
                raise serializers.ValidationError({"controller_id": (
                    "The I/O system has a controller you may not view.")})
            if held.controller is None and held.site_id is not None \
                    and controller.site_id != held.site_id:
                raise serializers.ValidationError({"controller_id": (
                    f"The I/O system is at {held.site.name}: pick a controller there.")})
            for row in rows:
                if row.device_id == controller.pk:
                    raise serializers.ValidationError({"controller_id": (
                        f"{controller.name} is an I/O device here: remove it first.")})
                if row.device.site_id != controller.site_id:
                    raise serializers.ValidationError({"controller_id": (
                        f"{controller.name} is at another site than the I/O devices.")})
        if protocol != inst.protocol:
            for row in rows:
                why = io_systems.address_errors(protocol, row.device_number, row.device_name)
                if why:
                    raise serializers.ValidationError({"protocol": (
                        f"{_name(row.device, self.context)}: {next(iter(why.values()))}")})
        return attrs

    class Meta:
        model = IoSystem
        fields = ["id", "numid", "name", "controller", "controller_hidden",
                  "controller_id", "protocol", "protocol_display", "number", "site", "device_count", "description",
                  "tags", "tag_ids", "custom_fields", "permissions",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "numid", "created_at", "updated_at"]


class IoSystemViewSet(SafeBulkDeleteMixin, TenantScopedViewSet):
    """I/O systems: the I/O devices a controller talks to over one bus.
    Deleting one takes its device list along, never the devices."""

    rbac_action_map = {"bulk_delete": "delete"}
    queryset = (
        IoSystem.objects.select_related("controller", "site")
        .prefetch_related(TAGS)
        .order_by(NATURAL_NAME)
    )
    serializer_class = IoSystemSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        qs = super().get_queryset().annotate(device_n=Count("devices", distinct=True))
        if not self.request:
            return qs
        params = self.request.query_params
        search = params.get("search", "").strip()
        if search:
            qs = qs.filter(
                Q(name__icontains=search) | Q(description__icontains=search)
                | Q(controller__in=visible_devices(self.request).filter(name__icontains=search))
                | cf_text_q(qs.model, search)
            )
        for param, field in (("site", "site_id"),
                             ("controller", "controller_id"),
                             ("station", "controller__station_id")):
            value = _uuid_param(params, param)
            if value:
                qs = qs.filter(**{field: value})
        protocol = params.get("protocol")
        if protocol:
            qs = qs.filter(protocol=protocol)
        return qs


class _SystemField(TenantScopedPrimaryKeyRelatedField):
    """An I/O system the caller may change."""

    def get_queryset(self):
        qs = super().get_queryset().select_related("controller", "site")
        request = self.context.get("request")
        if request is None:
            return qs
        return rbac.restrict_queryset(
            qs, request.user, _get_active_tenant(request), "iosystem", "change")


class IoDeviceSerializer(serializers.ModelSerializer):
    """A device in an I/O system. ``device`` is null when the caller may not
    view it; its number and name still count as taken."""

    io_system = serializers.SerializerMethodField()
    io_system_id = _SystemField(
        source="io_system", queryset=IoSystem.objects.all(), write_only=True)
    device = serializers.SerializerMethodField()
    device_id = VisibleDeviceField(
        source="device", queryset=Device.objects.all(), write_only=True)

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_io_system(self, obj):
        s = obj.io_system
        c = s.controller
        return {
            "id": str(s.id), "name": s.name, "protocol": s.protocol,
            "controller": ({"id": str(c.id), "name": c.name}
                           if _seen(c, self.context) else None),
        }

    @extend_schema_field(OpenApiTypes.OBJECT)
    def get_device(self, obj):
        d = obj.device
        if not _seen(d, self.context):
            return None
        return {
            "id": str(d.id), "name": d.name,
            "device_type": ({"id": str(d.device_type_id), "name": d.device_type.name}
                            if d.device_type_id else None),
            "station": ({"id": str(d.station_id), "name": d.station.name}
                        if d.station_id else None),
            "status": ({"id": str(d.status_id), "name": d.status.name,
                        "color": d.status.color, "text_color": d.status.text_color}
                       if d.status_id else None),
            "primary_ip": DeviceSerializer._ip_mini(d.primary_ip),
        }

    def validate(self, attrs):
        inst = self.instance
        system = attrs.get("io_system", getattr(inst, "io_system", None))
        device = attrs.get("device", getattr(inst, "device", None))
        if inst is not None and system.pk != inst.io_system_id:
            raise serializers.ValidationError({"io_system_id": (
                "An I/O device stays in its I/O system: remove it and add it there.")})
        # The devices first, then the system: a device's move holds its own
        # row, so its site can't change under this write.
        locked = io_systems.lock_devices([device.pk, system.controller_id])
        device = locked.get(device.pk, device)
        before = system.controller_id
        system = _lock(system)
        if system.controller_id != before:
            raise serializers.ValidationError({"io_system_id": (
                "Its controller was just changed. Try again.")})
        others = system.devices.exclude(pk=getattr(inst, "pk", None)).select_related("device")
        number = attrs.get("device_number", getattr(inst, "device_number", None))
        name = attrs.get("device_name", getattr(inst, "device_name", ""))
        errors: dict[str, str] = {}

        if inst is None or device.pk != inst.device_id:
            controller = locked.get(system.controller_id)
            if controller is None:
                errors["io_system_id"] = f"{system.name} has no controller: pick one first."
            elif device.pk == controller.pk:
                errors["device_id"] = f"{device.name} is the controller of {system.name}."
            elif device.site_id != controller.site_id:
                where = controller.site.name if controller.site else "no site"
                errors["device_id"] = (
                    f"{system.name} is at {where}; its I/O devices must be too.")
            elif others.filter(device=device).exists():
                errors["device_id"] = f"{device.name} is in {system.name} already."

        errors.update(io_systems.address_errors(system.protocol, number, name))
        if number is not None and "device_number" not in errors:
            clash = others.filter(device_number=number).first()
            if clash is not None:
                free = io_systems.next_number(system, exclude=getattr(inst, "pk", None))
                errors["device_number"] = (
                    f"{number} is taken by {_name(clash.device, self.context)}"
                    + (f"; the next free one is {free}." if free is not None else "."))
        if name and "device_name" not in errors:
            clash = others.filter(device_name__iexact=name).first()
            if clash is not None:
                errors["device_name"] = (
                    f"{name} is taken by {_name(clash.device, self.context)}.")
        if errors:
            raise serializers.ValidationError(errors)
        return attrs

    class Meta:
        model = IoDevice
        fields = ["id", "io_system", "io_system_id", "device", "device_id",
                  "device_number", "device_name", "description",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]
        # The three uniques are checked above, each on its own field.
        validators = []


class IoDeviceViewSet(SafeBulkDeleteMixin, TenantScopedViewSet):
    """The devices in I/O systems, with their numbers and names. Every write
    needs change on the I/O system."""

    rbac_object_type = "iosystem"
    rbac_action_map = {"create": "change", "destroy": "change", "bulk_delete": "change"}
    queryset = IoDevice.objects.select_related(
        "io_system", "io_system__controller", "device", "device__device_type",
        "device__station", "device__status", "device__primary_ip",
    ).order_by("io_system__name", "io_system_id", "device_number", "device_name", "pk")
    serializer_class = IoDeviceSerializer
    pagination_class = StandardPagination

    def get_queryset(self):
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return self.queryset.none()
        systems = restrict_for_view(self, IoSystem.objects.filter(tenant=tenant))
        qs = self.queryset.filter(io_system__in=systems)
        params = self.request.query_params
        search = params.get("search", "").strip()
        if search:
            devices = visible_devices(self.request).filter(name__icontains=search)
            qs = qs.filter(
                Q(device_name__icontains=search) | Q(description__icontains=search)
                | Q(device__in=devices))
        for param, field in (("io_system", "io_system_id"), ("device", "device_id"),
                             ("controller", "io_system__controller_id")):
            value = _uuid_param(params, param)
            if value:
                qs = qs.filter(**{field: value})
        return qs

    def perform_create(self, serializer):
        self._tenant_or_403()
        serializer.save()

    def _assert_write_in_site_scope(self, response, action):
        """The saved row's I/O system is one the caller may change."""
        tenant = _get_active_tenant(self.request)
        pk = (response.data or {}).get("id")
        systems = rbac.restrict_queryset(
            IoSystem.objects.filter(tenant=tenant, devices=pk),
            self.request.user, tenant, "iosystem", "change")
        if not systems.exists():
            raise PermissionDenied(
                "The created or updated object is outside your permission scope.")
