"""Handing over one's own turn over the API (:mod:`oncall.handover`)."""
from __future__ import annotations

from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import permissions, serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from . import handover, roster
from .models import OnCallHandOver


class HandOverSerializer(serializers.Serializer):
    contact_id = serializers.UUIDField(source="contact", help_text="Somebody of the team.",
                                       error_messages={"required": "Choose a person.",
                                                       "null": "Choose a person."})
    at = serializers.DateTimeField(
        required=False, allow_null=True,
        help_text="A moment in your turn. Left out: the turn you have now.")
    note = serializers.CharField(required=False, allow_blank=True, max_length=255)


def said(row, user=None) -> dict:
    """A request, as both sides read it."""
    team = row.team
    return {
        "id": str(row.pk), "state": row.state, "start": row.start, "end": row.end,
        "team": {"id": str(team.pk), "name": team.name, "color": team.color},
        "asker": roster.person(row.asker), "contact": roster.person(row.contact),
        "note": row.note,
        "for_me": user is not None and row.contact.user_id == user.pk,
    }


def _mine(request, who: str):
    """The requests of the caller, as ``asker`` or as the ``contact`` asked."""
    from .api import teams_of

    return OnCallHandOver.objects.filter(
        team__in=teams_of(request), **{f"{who}__user": request.user})


def _one(request, pk, who: str):
    row = _mine(request, who).filter(pk=pk).first()
    if row is None:
        raise NotFound()
    return row


@extend_schema(summary="Hand-overs that wait for an answer", tags=["oncall"],
               responses=OpenApiTypes.OBJECT)
@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def hand_overs(request):
    """Those you are asked about, and those you asked for."""
    rows = _mine(request, "contact") | _mine(request, "asker")
    return Response([said(r, request.user) for r in handover.open_rows(rows, timezone.now())])


@extend_schema(summary="Accept or decline a hand-over", tags=["oncall"],
               request=inline_serializer("OnCallHandOverAnswer", {
                   "accept": serializers.BooleanField()}),
               responses=OpenApiTypes.OBJECT)
@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def answer(request, pk):
    """Only by the person who is asked."""
    accept = serializers.BooleanField().run_validation(request.data.get("accept"))
    row = handover.answer(_one(request, pk, "contact").pk, accept)
    return Response(said(row, request.user))


@extend_schema(summary="Withdraw a hand-over you asked for", tags=["oncall"],
               responses={204: None})
@api_view(["DELETE"])
@permission_classes([permissions.IsAuthenticated])
def withdraw(request, pk):
    handover.withdraw(_one(request, pk, "asker"))
    return Response(status=204)
