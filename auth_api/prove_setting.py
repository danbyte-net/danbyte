"""Settings → Security → *Confirm it's you*: how often a person is asked, and how
long the answer counts (:func:`auth_api.prove.needed`).

A page of its own and not a field among the deployment's others: only a
superuser sitting in a browser changes it, never a token, a script, the
assistant or a change set, and asking less asks one last time. The other
superusers hear of it. ``manage.py prove_its_you`` does the same on the server,
for an install whose superusers have nothing to prove it with.
"""
from __future__ import annotations

from django.contrib.auth import get_user_model
from django.db import transaction
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import prove

PAGE = "/settings/security"
#: The strictest first.
ORDER = ("always", "secrets", "off")
#: As the card names them.
WORDS = {"always": "Always", "secrets": "Only before showing or sending a password or key",
         "off": "Never"}


class _In(serializers.Serializer):
    ask = serializers.ChoiceField(choices=ORDER)
    minutes = serializers.IntegerField(min_value=1, max_value=60)


def is_less(old: tuple[str, int], new: tuple[str, int]) -> bool:
    """Whether somebody is asked less after it."""
    return ORDER.index(new[0]) > ORDER.index(old[0]) or new[1] > old[1]


def change(ask: str, minutes: int, by=None, check=None) -> bool:
    """Save it, log it, and tell the other superusers when it asks less.
    ``check(old, new)`` may refuse, with the row held. False when it is that
    already."""
    from core.models import DeploymentSettings, Notification

    DeploymentSettings.load()
    with transaction.atomic():
        row = DeploymentSettings.objects.select_for_update().get(pk=1)
        old, new = (row.prove_ask, row.prove_minutes), (ask, minutes)
        if old == new:
            return False
        if check:
            check(old, new)
        row.prove_ask, row.prove_minutes = new
        row.save(update_fields=["prove_ask", "prove_minutes", "updated_at"])
        if is_less(old, new):
            who = by.get_username() if by else "Someone on the server"
            Notification.push(
                get_user_model().objects.filter(is_active=True, is_superuser=True).exclude(
                    pk=getattr(by, "pk", None)),
                kind="prove_setting", title="Danbyte asks less often who is there",
                body=f"{who} set it to {in_words(*new)}. It was {in_words(*old)}.", url=PAGE,
                actor=by)
    return True


def in_words(ask: str, minutes: int) -> str:
    name = WORDS[ask]
    return name if ask == "off" else (
        f"{name}, again after {minutes} minute{'' if minutes == 1 else 's'}")


class ProveSetting(APIView):
    authentication_classes = [SessionAuthentication]
    permission_classes = [IsAuthenticated]

    @staticmethod
    def _now(request) -> dict:
        from core.models import DeploymentSettings

        row = DeploymentSettings.load()
        return {"ask": row.prove_ask, "minutes": row.prove_minutes,
                "may_change": request.user.is_superuser,
                #: "" for who could not answer the question themselves.
                "method": prove.method(request)[0]}

    @extend_schema(tags=["deployment"], request=None, responses=OpenApiTypes.OBJECT,
                   summary="When Danbyte asks a person to prove it's them")
    def get(self, request):
        from .permissions import can_manage_deployment

        prove.require_browser(request)
        if not can_manage_deployment(request.user):
            raise PermissionDenied("Only an administrator of the installation sees this.")
        return Response(self._now(request))

    @extend_schema(tags=["deployment"], request=_In, responses=OpenApiTypes.OBJECT,
                   summary="Change when it asks, as a superuser in the browser")
    def put(self, request):
        prove.require_browser(request)
        if not request.user.is_superuser:
            raise PermissionDenied("Only a superuser may change this.")
        given = _In(data=request.data)
        given.is_valid(raise_exception=True)

        def ask_once_more(old, new):
            if is_less(old, new):
                prove.require_proof(request, "ask users to confirm less often", prove.ACCOUNT)

        change(**given.validated_data, by=request.user, check=ask_once_more)
        return Response(self._now(request))
