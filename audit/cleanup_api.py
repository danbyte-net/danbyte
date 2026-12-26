"""The entries of syncs from earlier versions, for After an upgrade and the
change log settings. Superusers only."""
from __future__ import annotations

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from . import cleanup


@extend_schema(
    summary="Count or remove change log entries of syncs",
    description="GET answers with the last count and starts one when there is none; "
                "`state` is `counting`, `ready` or `removing`. POST removes them in the "
                "background. Superusers only.",
    tags=["deployment"], request=None,
    responses=OpenApiResponse(response=OpenApiTypes.OBJECT),
)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def sync_entries(request):
    if not request.user.is_superuser:
        return Response({"detail": "Only a superuser removes change log entries."}, status=403)
    now = cleanup.state()
    if request.method == "POST" and now["state"] != "ready":
        return Response({"detail": "Wait until the entries are counted."}, status=409)
    if request.method == "POST" or now["state"] == "unknown":
        try:
            cleanup.start("remove" if request.method == "POST" else "count", request.user)
        except Exception:  # noqa: BLE001 - Redis is down
            return Response({"detail": "The job queue is not reachable."}, status=503)
        now = cleanup.state()
    now.pop("at", None)
    return Response(now, status=202 if request.method == "POST" else 200)
