"""Stored device configs: configuration text people keep in Danbyte themselves.

A device's Config tab can hold its running config without Danbyte rendering it
or Oxidized backing it up: a person pastes the text or uploads the file, and
each save is a new :class:`~integrations.models.DeviceConfigVersion`.

Access follows the Oxidized config views: the device must be visible to the
user (404 otherwise), and reading any config text needs ``view_config`` on the
device (403). Adding a version also needs ``change`` on that device, so a
site-scoped editor stores configs only at their own sites.

The newest version stands in as the device's *actual* config for drift
(:func:`apply_to_drift`), the way a runner's report does, with source
``manual``. Retention (:func:`prune`) follows the tenant settings and never
deletes a device's newest version.
"""
from __future__ import annotations

import hashlib
import logging
import os
import uuid
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from api.models import Device
from api.views import _get_active_tenant
from auth_api import rbac
from auth_api.people_scope import PersonId
from auth_api.people_scope import current as people_now
from core.text_id import text_id

from .models import DeviceConfigState, DeviceConfigVersion

logger = logging.getLogger("danbyte.stored_configs")

#: Largest config accepted, in bytes of UTF-8 text.
MAX_CONFIG_BYTES = 2 * 1024 * 1024
#: The longest diff compared line by line (as the Oxidized diff).
DIFF_MAX_LINES = 50_000


def clean_config(raw) -> str:
    """The config text from an upload's bytes or a posted string.

    Refuses empty, binary (a NUL byte, or bytes that are not UTF-8) and
    anything over :data:`MAX_CONFIG_BYTES`, with a message a person can act
    on. A leading byte-order mark is dropped.
    """
    if isinstance(raw, (bytes, bytearray)):
        data = bytes(raw)
        if len(data) > MAX_CONFIG_BYTES:
            raise ValidationError({"config": _too_large(len(data))})
        if b"\x00" in data:
            raise ValidationError(
                {"config": "This file is binary. Store the config as text."}
            )
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise ValidationError(
                {"config": "This file is not UTF-8 text. Save it as UTF-8 and try again."}
            ) from None
    elif isinstance(raw, str):
        text = raw
        if "\x00" in text:
            raise ValidationError(
                {"config": "The text holds a NUL character. Store the config as text."}
            )
        size = len(text.encode("utf-8"))
        if size > MAX_CONFIG_BYTES:
            raise ValidationError({"config": _too_large(size)})
    else:
        raise ValidationError({"config": "The config as text, or a file."})
    text = text.removeprefix("﻿")
    if not text.strip():
        raise ValidationError({"config": "The config is empty."})
    return text


def _too_large(size: int) -> str:
    limit = MAX_CONFIG_BYTES // (1024 * 1024)
    return f"The config is {size / (1024 * 1024):.1f} MB; at most {limit} MB is stored."


def create_version(device, text: str, *, source: str, user=None, file_name: str = "",
                   note: str = "") -> DeviceConfigVersion:
    """Store ``text`` as the device's newest config and update its drift."""
    data = text.encode("utf-8")
    version = DeviceConfigVersion.objects.create(
        tenant=device.tenant,
        device=device,
        config=text,
        size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        source=source,
        file_name=os.path.basename((file_name or "").replace("\\", "/"))[:255],
        note=(note or "")[:255],
        created_by=user if getattr(user, "is_authenticated", False) else None,
    )
    apply_to_drift(device, text, user=user)
    return version


def _intended(device, state, user) -> tuple[str, object]:
    """The intended config to compare against, and the template it came from.

    The template a runner last named wins, then the device's bound template
    (own, role, platform); a directory template has no single text. Without a
    template the last reported intended text is reused.
    """
    from jinja2 import TemplateError

    from api.export_templates import is_directory_target, render_device_config
    from api.models import resolve_config_template

    tmpl = (state.template if state is not None else None) or resolve_config_template(device)
    if tmpl is not None and tmpl.tenant_id != device.tenant_id:
        tmpl = None
    if tmpl is not None and not is_directory_target(tmpl):
        try:
            return render_device_config(tmpl, device, tmpl.tenant, user), tmpl
        except (TemplateError, ValueError):
            logger.info("stored config: intended render failed for %s", device.pk)
    return (state.intended_config if state is not None else ""), (
        state.template if state is not None else None
    )


def apply_to_drift(device, actual: str, *, user=None) -> DeviceConfigState | None:
    """Record ``actual`` as the device's running config for drift, as a runner
    report would, with source ``manual``.

    A device that has never reported drift and renders no intended config
    gets no drift row: there is nothing to compare against. Best-effort: a
    failure here never loses the stored version.
    """
    from .drift import compute_drift

    try:
        state = DeviceConfigState.objects.filter(device=device).first()
        intended, tmpl = _intended(device, state, user)
        if state is None and not intended.strip():
            return None
        status_val, diff = compute_drift(intended, actual)
        state, _ = DeviceConfigState.objects.update_or_create(
            device=device,
            defaults={
                "tenant": device.tenant,
                "template": tmpl,
                "status": status_val,
                "intended_config": intended,
                "actual_config": actual,
                "diff": diff,
                "source": "manual",
                "reported_at": timezone.now(),
            },
        )
        return state
    except Exception:  # noqa: BLE001 - the stored version stands regardless
        logger.exception("stored config: drift update failed for %s", device.pk)
        return None


# ─── retention ───────────────────────────────────────────────────────────────


def prune(now=None) -> dict:
    """Apply every tenant's stored-config retention.

    ``config_retention_days`` deletes versions older than that; and
    ``config_retention_versions`` keeps that many per device. Both empty
    keeps everything. A device's newest version always stays. Rows are
    deleted one at a time so each deletion reaches the change log.
    """
    from audit.context import cause
    from core.models import TenantSettings

    now = now or timezone.now()
    deleted = 0
    tenants = 0
    rules = TenantSettings.objects.filter(
        Q(config_retention_days__isnull=False) | Q(config_retention_versions__isnull=False)
    ).values_list("tenant_id", "config_retention_days", "config_retention_versions")
    with cause("Stored config retention"):
        for tenant_id, days, keep in rules:
            n = prune_tenant(tenant_id, days=days, keep=keep, now=now)
            if n:
                tenants += 1
                deleted += n
    return {"deleted": deleted, "tenants": tenants}


def prune_tenant(tenant_id, *, days=None, keep=None, now=None) -> int:
    """Delete one tenant's versions past its retention; returns the count."""
    if not days and not keep:
        return 0
    now = now or timezone.now()
    cutoff = now - timedelta(days=days) if days else None
    doomed: list = []
    device_ids = (
        DeviceConfigVersion.objects.filter(tenant_id=tenant_id)
        .order_by().values_list("device_id", flat=True).distinct()
    )
    for device_id in device_ids:
        rows = list(
            DeviceConfigVersion.objects.filter(tenant_id=tenant_id, device_id=device_id)
            .order_by("-created_at", "-id").values_list("id", "created_at")
        )
        # The newest is never a candidate.
        for i, (pk, created) in enumerate(rows[1:], start=1):
            if (keep and i >= keep) or (cutoff is not None and created < cutoff):
                doomed.append(pk)
    for version in DeviceConfigVersion.objects.filter(pk__in=doomed):
        version.delete()
    return len(doomed)


# ─── API ─────────────────────────────────────────────────────────────────────


class DeviceConfigVersionSerializer(serializers.ModelSerializer):
    created_by = PersonId(source="created_by_id")
    created_by_name = serializers.SerializerMethodField()

    class Meta:
        model = DeviceConfigVersion
        fields = ["id", "device", "source", "file_name", "note", "size", "sha256",
                  "created_by", "created_by_name", "created_at"]
        read_only_fields = fields

    def get_created_by_name(self, obj) -> str:
        return people_now().username(obj.created_by) or ""


class DeviceConfigVersionDetailSerializer(DeviceConfigVersionSerializer):
    """One version with its text."""

    text_id = serializers.SerializerMethodField()

    class Meta(DeviceConfigVersionSerializer.Meta):
        fields = [*DeviceConfigVersionSerializer.Meta.fields, "config", "text_id"]
        read_only_fields = fields

    def get_text_id(self, obj) -> str:
        return text_id(obj.tenant_id, obj.config)


class _StoredConfigView(APIView):
    """Shared gate: tenant, the device visible to the user (404), then
    ``view_config`` on it (403). Writes also need ``change`` on it."""

    permission_classes = [IsAuthenticated]

    def _device(self, request, device_id, *, write: bool = False):
        tenant = _get_active_tenant(request)
        if tenant is None:
            raise NotFound("No active tenant.")
        qs = rbac.restrict_queryset(
            Device.objects.filter(tenant=tenant), request.user, tenant, "device", "view"
        )
        device = qs.filter(pk=device_id).first()
        if device is None:
            raise NotFound("No such device.")
        if not rbac.can_act_on(request.user, tenant, "device", "view_config", device):
            raise PermissionDenied(
                "Device configurations need the view config permission on devices."
            )
        if write and not rbac.can_act_on(request.user, tenant, "device", "change", device):
            raise PermissionDenied("Storing a config needs the change permission on this device.")
        return device

    def _versions(self, device):
        return DeviceConfigVersion.objects.filter(
            tenant=device.tenant, device=device
        ).select_related("created_by")


class DeviceConfigVersionsView(_StoredConfigView):
    """``GET`` a device's stored config versions, newest first (no text).
    ``POST`` a new version: a multipart ``file``, or ``config`` as text;
    ``note`` optional."""

    @extend_schema(
        operation_id="device_stored_configs_list",
        tags=["devices"],
        responses=inline_serializer(
            name="DeviceConfigVersionList",
            fields={
                "results": DeviceConfigVersionSerializer(many=True),
                "count": serializers.IntegerField(),
            },
        ),
    )
    def get(self, request, device_id):
        device = self._device(request, device_id)
        rows = self._versions(device).defer("config")
        data = DeviceConfigVersionSerializer(rows, many=True).data
        return Response({"results": data, "count": len(data)})

    @extend_schema(
        operation_id="device_stored_configs_create",
        tags=["devices"],
        request={
            "application/json": inline_serializer(
                name="DeviceConfigVersionText",
                fields={
                    "config": serializers.CharField(),
                    "note": serializers.CharField(required=False),
                    "file_name": serializers.CharField(required=False),
                },
            ),
            "multipart/form-data": inline_serializer(
                name="DeviceConfigVersionUpload",
                fields={
                    "file": serializers.FileField(),
                    "note": serializers.CharField(required=False),
                },
            ),
        },
        responses={201: DeviceConfigVersionDetailSerializer},
    )
    def post(self, request, device_id):
        device = self._device(request, device_id, write=True)
        upload = request.FILES.get("file")
        if upload is not None:
            if upload.size > MAX_CONFIG_BYTES:
                raise ValidationError({"config": _too_large(upload.size)})
            text = clean_config(upload.read())
            source, file_name = "upload", upload.name or ""
        else:
            text = clean_config(request.data.get("config"))
            source, file_name = "manual", str(request.data.get("file_name") or "")
        note = request.data.get("note") or ""
        if not isinstance(note, str):
            raise ValidationError({"note": "Text."})
        if len(note) > 255:
            raise ValidationError({"note": "At most 255 characters."})
        # The same text as the newest version adds nothing to the history:
        # answer with that version, marked unchanged.
        latest = DeviceConfigVersion.objects.filter(device=device).order_by("-created_at").first()
        if latest is not None and latest.sha256 == hashlib.sha256(text.encode("utf-8")).hexdigest():
            return Response({**DeviceConfigVersionDetailSerializer(latest).data,
                             "unchanged": True}, status=200)
        version = create_version(
            device, text, source=source, user=request.user, file_name=file_name,
            note=note.strip(),
        )
        return Response(DeviceConfigVersionDetailSerializer(version).data, status=201)


class DeviceConfigVersionView(_StoredConfigView):
    """One stored version, with its text."""

    @extend_schema(
        operation_id="device_stored_configs_retrieve",
        tags=["devices"],
        responses=DeviceConfigVersionDetailSerializer,
    )
    def get(self, request, device_id, version_id):
        device = self._device(request, device_id)
        version = self._versions(device).filter(pk=version_id).first()
        if version is None:
            raise NotFound("No such config version.")
        return Response(DeviceConfigVersionDetailSerializer(version).data)


class DeviceConfigVersionDiffView(_StoredConfigView):
    """A unified diff between two stored versions: ``?from=<id>&to=<id>``."""

    @extend_schema(
        operation_id="device_stored_configs_diff",
        tags=["devices"],
        parameters=[
            OpenApiParameter("from", OpenApiTypes.UUID, required=True),
            OpenApiParameter("to", OpenApiTypes.UUID, required=True),
        ],
        responses=inline_serializer(
            name="DeviceConfigVersionDiff",
            fields={
                "from": serializers.UUIDField(),
                "to": serializers.UUIDField(),
                "diff": serializers.CharField(),
                "too_large": serializers.BooleanField(),
                "added": serializers.IntegerField(),
                "removed": serializers.IntegerField(),
            },
        ),
    )
    def get(self, request, device_id):
        from oxidized.configs import unified_diff

        device = self._device(request, device_id)
        ids = {}
        for name in ("from", "to"):
            value = request.query_params.get(name, "")
            try:
                ids[name] = uuid.UUID(value)
            except ValueError:
                raise ValidationError({name: "A version id."}) from None
        rows = {
            v.pk: v for v in self._versions(device).filter(pk__in=ids.values())
        }
        if ids["from"] not in rows or ids["to"] not in rows:
            raise NotFound("No such config version.")
        old, new = rows[ids["from"]], rows[ids["to"]]

        def label(v):
            return f"{v.created_at:%Y-%m-%d %H:%M}"

        diff = unified_diff(old.config, new.config, label(old), label(new))
        return Response({"from": str(old.pk), "to": str(new.pk), **diff})
