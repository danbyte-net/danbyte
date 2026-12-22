"""Presence endpoints - heartbeat (write+read) and an explicit leave.

The heartbeat returns the current presence list in the same round-trip, so the
SPA polls one endpoint to both announce itself and learn who else is here.
"""
from __future__ import annotations

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    inline_serializer,
)
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status as drf_status

from auth_api import object_types as ot_registry
from auth_api import rbac
from core import presence
from .views import _get_active_tenant

VALID_MODES = {"viewing", "editing"}

_PAYLOAD = (
    "`present`: the other people on the object (`user_id`, `name`, `avatar`, "
    "`mode`, `since`), one entry each. `others`: how many more there are that "
    "you may not see (`count`, `editing`). `saved`: the last save made while "
    "the object was open (`by`, `at`, `version`, `you`), or null."
)


def avatar_for(user):
    from auth_api.avatars import avatar_for as _avatar_for

    return _avatar_for(user)


def _display_name(user) -> str:
    full = (user.get_full_name() or "").strip()
    return full or user.get_username()


def _args(data):
    ot = presence_slug(str(data.get("object_type") or ""))
    oid = str(data.get("object_id") or "").strip()
    return ot, oid


def _client(data) -> str:
    """The caller's own name for this open page, so two tabs are two."""
    return str(data.get("client") or "")[:64]


def _may_view(user, tenant, object_type: str) -> bool:
    """Whether ``user`` may see presence on ``object_type`` in ``tenant``.

    The SPA sends the bare RBAC slug (``model._meta.model_name`` - e.g.
    ``"device"``, ``"vlan"``); an ``app_label.`` prefix is tolerated. Gate on
    the viewer's ``view`` action for that model so a member with no read access
    to, say, Devices can't harvest which devices are being edited or which
    colleagues are active on them (presence carries display names). Models not
    in the RBAC registry fall through to allowed, matching the DRF enforcement
    layer's legacy "any authenticated tenant member" behaviour for unregistered
    models.
    """
    slug = _slug(object_type)
    if not slug:
        return False
    if not ot_registry.is_registered(slug):
        return True
    return rbac.has_action(user, tenant, slug, "view")


def presence_slug(object_type: str) -> str:
    """The bare type slug both ends key presence by: ``api.device`` and
    ``device`` are one object."""
    return object_type.rsplit(".", 1)[-1].strip().lower()


_slug = presence_slug


def presence_payload(user, tenant, object_type: str, object_id: str) -> dict:
    """Who else is on the object, as ``user`` may see them.

    ``present`` names the people the pickers would show them; everyone else
    is counted in ``others`` (``{"count", "editing"}``) and nothing about them
    is sent. ``saved`` is the last save while the object was open, with the
    version it left, so a page knows whether that is news to it."""
    from .edit_version import person_for

    here = presence.present(tenant.id, object_type, object_id, exclude_user_id=user.id)
    saved = presence.last_saved(tenant.id, object_type, object_id)
    ids = {p["user_id"] for p in here}
    if saved:
        ids.add(saved["user_id"])
    seen = person_for(user, tenant, ids)
    hidden = [p for p in here if p["user_id"] not in seen]
    out = {
        "present": [p for p in here if p["user_id"] in seen],
        "others": {
            "count": len(hidden),
            "editing": sum(p["mode"] == "editing" for p in hidden),
        },
        "saved": None,
    }
    if saved:
        person = seen.get(saved["user_id"])
        out["saved"] = {
            "at": saved["at"], "version": saved["version"],
            "you": saved["user_id"] == str(user.id),
            "by": {k: person[k] for k in ("id", "name", "avatar")} if person else None,
        }
    return out


def announce_save(request, obj, version) -> None:
    """Tell the other pages that have ``obj`` open that it was just saved.
    Best-effort: a save never fails, or waits, over it."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        return
    slug, oid = obj._meta.model_name, str(obj.pk)
    if not presence.note_saved(tenant.id, slug, oid, user_id=request.user.pk, version=version):
        return
    try:
        from asgiref.sync import async_to_sync
        from channels.layers import get_channel_layer

        async_to_sync(get_channel_layer().group_send)(
            presence.group_name(str(tenant.id), slug, oid), {"type": "presence.refresh"}
        )
    except Exception:  # noqa: BLE001 - a polling client still learns it
        pass


def may_see_presence(user, tenant, object_type: str, object_id: str) -> bool:
    """Whether ``user`` may see (and announce) presence on one object.

    :func:`_may_view` on the type, then the object itself: it must belong to
    ``tenant`` and pass the caller's row-level ``view`` filter (site scope and
    constraints), so a grant on some devices doesn't open presence on every
    device id a caller can guess. Shared by the HTTP endpoints and the
    ``/ws/presence/`` socket (#323). Unregistered types keep the type-level
    behaviour of :func:`_may_view`.
    """
    if tenant is None or not object_id or not _may_view(user, tenant, object_type):
        return False
    slug = _slug(object_type)
    model = ot_registry.model_for(slug)
    if model is None:
        return True
    from django.core.exceptions import ValidationError
    from django.db.models import Q

    from .export_templates import _tenant_path

    qs = model._default_manager.all()
    path = _tenant_path(model)
    if path == "tenant" and model._meta.get_field("tenant").null:
        # Deployment-global rows (tenant NULL) are visible to every tenant.
        qs = qs.filter(Q(tenant=tenant) | Q(tenant__isnull=True))
    elif path is not None:
        qs = qs.filter(**{path: tenant})
    try:
        qs = qs.filter(pk=object_id)
        return rbac.restrict_queryset(qs, user, tenant, slug, "view").exists()
    except (ValidationError, ValueError, TypeError):
        return False  # not a valid primary key for this model


@extend_schema(
    summary="Announce presence on an object and get who else is present",
    tags=["presence"],
    request=inline_serializer(
        name="PresenceHeartbeatRequest",
        fields={
            "object_type": serializers.CharField(
                help_text="RBAC model slug (e.g. 'device'); app_label. prefix tolerated."
            ),
            "object_id": serializers.CharField(),
            "mode": serializers.ChoiceField(
                choices=["viewing", "editing"], required=False, default="viewing"
            ),
            "client": serializers.CharField(
                required=False, help_text="Names this open page, so a person's tabs "
                "are told apart. Send the same value when leaving."
            ),
        },
    ),
    responses={
        200: OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description=_PAYLOAD,
        ),
        400: OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description="object_type and object_id are required.",
        ),
    },
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def presence_heartbeat(request):
    """Announce presence on an object + get who else is here back."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"present": []})
    data = request.data or {}
    ot, oid = _args(data)
    if not ot or not oid:
        return Response(
            {"detail": "object_type and object_id are required."},
            status=drf_status.HTTP_400_BAD_REQUEST,
        )
    if not may_see_presence(request.user, tenant, ot, oid):
        return Response({"present": []})
    mode = data.get("mode") if data.get("mode") in VALID_MODES else "viewing"
    presence.heartbeat(
        tenant.id, ot, oid,
        user_id=request.user.id, name=_display_name(request.user), mode=mode,
        avatar=avatar_for(request.user), client=_client(data),
    )
    return Response(presence_payload(request.user, tenant, ot, oid))


@extend_schema(
    summary="Read who is present on an object without announcing yourself",
    tags=["presence"],
    request=None,
    parameters=[
        OpenApiParameter(
            name="object_type",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="RBAC model slug (e.g. 'device'); app_label. prefix tolerated.",
        ),
        OpenApiParameter(
            name="object_id",
            type=OpenApiTypes.STR,
            location=OpenApiParameter.QUERY,
            description="Target object id.",
        ),
    ],
    responses={
        200: OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description=_PAYLOAD,
        )
    },
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def presence_list(request):
    """Read-only: who is present on an object (without announcing yourself)."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"present": []})
    ot, oid = _args(request.query_params)
    if not ot or not oid:
        return Response({"present": []})
    if not may_see_presence(request.user, tenant, ot, oid):
        return Response({"present": []})
    return Response(presence_payload(request.user, tenant, ot, oid))


@extend_schema(
    summary="Drop your presence on an object (best-effort, on unmount)",
    tags=["presence"],
    request=inline_serializer(
        name="PresenceLeaveRequest",
        fields={
            "object_type": serializers.CharField(
                help_text="RBAC model slug (e.g. 'device'); app_label. prefix tolerated."
            ),
            "object_id": serializers.CharField(),
            "client": serializers.CharField(required=False),
        },
    ),
    responses={
        200: OpenApiResponse(
            response=OpenApiTypes.OBJECT,
            description="{'ok': true}.",
        )
    },
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def presence_leave(request):
    """Drop your presence on an object (best-effort, on unmount)."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"ok": True})
    ot, oid = _args(request.data or {})
    if ot and oid:
        presence.leave(
            tenant.id, ot, oid, user_id=request.user.id, client=_client(request.data or {})
        )
    return Response({"ok": True})
