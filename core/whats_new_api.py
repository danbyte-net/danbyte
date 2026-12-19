"""What's new - the SPA endpoints over core.whats_new.

``GET /api/whats-new/`` and ``POST /api/whats-new/seen/``. Signed-in users
only; the content is the same for everyone apart from ``audience: admin``
items, and nothing in it is tenant data.
"""
from __future__ import annotations

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from auth_api.permissions import can_manage_admin, can_manage_deployment

from . import whats_new


def _payload(request) -> dict:
    from api.views import _get_active_tenant

    user = request.user
    data = whats_new.state_for(user, admin=can_manage_admin(user, _get_active_tenant(request)))
    # Pending operator steps, only for those who may open Settings → Updates.
    if can_manage_deployment(user):
        from .models import DeploymentSettings
        from .upgrade_notes import payload

        data["pending_upgrade_notes"] = len(payload(DeploymentSettings.load())["pending"])
    return data


@extend_schema(
    summary="Highlights of the releases the signed-in user has not seen",
    tags=["deployment"],
    request=None,
    responses=OpenApiResponse(response=OpenApiTypes.OBJECT),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def whats_new_state(request):
    return Response(_payload(request))


@extend_schema(
    summary="Mark the running release's highlights seen",
    tags=["deployment"],
    request=OpenApiTypes.OBJECT,
    responses=OpenApiResponse(response=OpenApiTypes.OBJECT),
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def whats_new_seen(request):
    """``{}`` marks the running release seen (never moves back);
    ``{"muted": bool}`` also stores the per-user switch; ``"advance": false``
    stores the switch alone."""
    body = request.data if isinstance(request.data, dict) else {}
    muted = body.get("muted")
    if muted is not None and not isinstance(muted, bool):
        return Response({"muted": ["Must be true or false."]}, status=400)
    advance = body.get("advance", True)
    if not isinstance(advance, bool):
        return Response({"advance": ["Must be true or false."]}, status=400)
    whats_new.mark_seen(request.user, muted=muted, advance=advance)
    return Response(_payload(request))
