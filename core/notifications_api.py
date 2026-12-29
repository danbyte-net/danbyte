"""The topbar bell's endpoints - a user's own notifications, nothing else.

Deliberately not an RBAC-registered object type: rows are personal (always
filtered to ``request.user``), so the only gate that matters is being signed
in - the same stance as ``/api/me/prefs/``.
"""
from __future__ import annotations

from django.utils import timezone
from rest_framework import permissions, serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.response import Response

from auth_api.people_scope import current as people_now
from core.json_body import uuids_of

from .models import Notification

#: What the bell asks for each minute.
NEWEST = 30


def _limit(request) -> int:
    asked = request.query_params.get("limit")
    if asked is None:
        return NEWEST
    try:
        return serializers.IntegerField(
            min_value=1, max_value=Notification.KEEP).run_validation(asked)
    except serializers.ValidationError as exc:
        raise serializers.ValidationError({"limit": exc.detail}) from None


def _payload(request, limit: int = NEWEST):
    """``tenant`` is set on a row of another tenant than the active one: its page opens
    only there. ``reachable`` is false, and the name left out, when the user may not go
    there (any more)."""
    from api.views import _get_active_tenant
    from auth_api.permissions import user_tenants

    user, active = request.user, _get_active_tenant(request)
    qs = Notification.objects.filter(user=user)
    newest = list(qs[:limit])
    people = people_now()
    elsewhere = {n.tenant_id for n in newest if n.tenant_id} - {active and active.pk}
    names = dict(user_tenants(user).filter(pk__in=elsewhere, is_active=True)
                 .values_list("pk", "name")) if elsewhere else {}
    rows = [
        {
            "id": str(n.id),
            "kind": n.kind,
            "title": people.scrub(n.title),
            "body": people.scrub(n.body),
            "url": n.url,
            "actor_name": people.stored(n.actor_name),
            "read_at": n.read_at.isoformat() if n.read_at else None,
            "created_at": n.created_at.isoformat(),
            "tenant": {"id": str(n.tenant_id), "name": names.get(n.tenant_id, ""),
                       "reachable": n.tenant_id in names}
            if n.tenant_id in elsewhere else None,
        }
        for n in newest
    ]
    return {"unread": qs.filter(read_at__isnull=True).count(), "results": rows}


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def notifications(request):
    """The newest notifications of the signed-in user, 30 or ``?limit=`` up to all that
    are kept, and how many are unread."""
    return Response(_payload(request, _limit(request)))


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def notifications_read(request):
    """Mark ``{"ids": [...]}`` - or ``{"all": true}`` - as read."""
    qs = Notification.objects.filter(user=request.user, read_at__isnull=True)
    if not request.data.get("all"):
        ids = uuids_of(request.data, "ids")
        qs = qs.filter(pk__in=ids[:200])
    qs.update(read_at=timezone.now())
    return Response(_payload(request))
