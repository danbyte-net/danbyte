"""The links of on-call mails: to acknowledge alerts, and to answer a hand-over.
They work without signing in, so each is all the security there is (docs/architecture/on-call.md#link):

* 32 random bytes. Only their SHA-256 is stored, with the messages of one mail.
* It stands after the ``#`` of the address, and comes here in the body of a POST:
  never in a log, never as a referrer.
* Looking changes nothing: mail scanners open links.
* Whatever is wrong with it, the answer is the same.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import re
import secrets

from django.db import transaction
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from audit.context import cause

from . import handover, roster
from .models import AlertDelivery as Delivery
from .steps import _over

LIVES = dt.timedelta(days=7)
#: Requests per address and minute, right or wrong. A team behind one address
#: stays far below it.
PER_MINUTE = 60
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
ENDED = {"detail": "This link has ended."}


def digest(token: str) -> str:
    """What is stored of a token."""
    return hashlib.sha256(token.encode()).hexdigest()


def is_token(token) -> bool:
    """Whether it looks like one."""
    return isinstance(token, str) and _TOKEN.fullmatch(token) is not None


def make_token() -> tuple[str, str]:
    """``(token, what is stored of it)``."""
    token = secrets.token_urlsafe(32)
    return token, digest(token)


def _messages(token, now) -> list:
    """The messages about alerts and problems of the mail this link is from. Empty
    when it is none, or has ended."""
    if not is_token(token):
        return []
    rows = list(Delivery.objects.filter(
        link_hash=digest(token), step__isnull=False, claimed_at__gt=now - LIVES,
        contact__isnull=False, tenant__is_active=True, tenant__deleting_at__isnull=True,
    ).select_related(
        "contact__user", "team__tenant", "alert__target_ip__assigned_device", "alert__template",
        "alert__watched_endpoint", "alert__acknowledged_by", "alert__acknowledged_by_contact",
        "problem",
    ).order_by("alert__opened_at", "alert"))
    # One that is with another team by now isn't theirs to take or to read.
    rows = [d for d in rows if d.problem_id is None or d.problem.team_id == d.team_id]
    if not rows or all(_over(d.subject) for d in rows):
        return []
    contact = rows[0].contact
    if (roster.unreachable(contact) is not None
            or contact.email.lower() != rows[0].address.lower()
            or not still_in(contact.pk, {d.team_id: d.team for d in rows}.values(),
                            rows[0].claimed_at, now)):
        return []
    return rows


def still_in(contact_id, teams, since, now) -> bool:
    """Whether this person is still part of one of ``teams``: its fallback or
    second, in the rotation that counts now or a later one (also on standby), or
    planned at some time after ``since`` by a shift or as somebody's cover."""
    teams = list(teams)
    if any(contact_id in (t.fallback_id, t.second_id) for t in teams):
        return True
    rules = roster.load(teams, since, max(now, since) + dt.timedelta(minutes=1)).rules
    return any(contact_id in rules[t.pk].part_of(now, t.fallback_id, t.second_id)
               for t in teams)


def _who(alert) -> str:
    """Who acknowledged, by name. A user name that is an address loses the rest
    of it: no addresses of others here."""
    if alert.acknowledged_by_contact_id:
        return alert.acknowledged_by_contact.name
    if alert.acknowledged_by_id:
        from auth_api.people_scope import full_name

        return full_name(alert.acknowledged_by).split("@")[0]
    return alert.acknowledged_by_other.split("@")[0]


def _said(rows) -> dict:
    from .mail import alert_target, alert_title

    alerts = {d.alert_id: d.alert for d in rows if d.alert_id}.values()
    problems = {d.problem_id: d.problem for d in rows if d.problem_id}.values()
    said = {
        "contact_name": rows[0].contact.name,
        "team_names": sorted({d.team.name for d in rows}),
        "alerts": [{
            "title": alert_title(a), "target": alert_target(a), "severity": a.severity,
            "opened_at": a.opened_at,
            "state": "resolved" if a.status != "firing" else
                     "acknowledged" if a.acknowledged_at else "open",
            "acknowledged_by": _who(a), "acknowledged_at": a.acknowledged_at,
        } for a in alerts],
    }
    if problems:
        said["problems"] = [_problem(p) for p in problems]
    return said


def _problem(problem) -> dict:
    """What stood in the mail, and who has it now."""
    first = problem.first_report()
    return {
        "id": str(problem.pk), "number": problem.code, "object": problem.object_name, "text": first.text if first else "",
        "affected": problem.affected, "reported_at": problem.created_at,
        "state": "resolved" if not problem.is_open else
                 "acknowledged" if problem.taken_at else "open",
        "acknowledged_by": problem.taken_by_name.split("@")[0],
        "acknowledged_at": problem.taken_at,
    }


class _Person:
    """The contact, as the change log names who did something."""

    def __init__(self, contact):
        self.contact = contact

    def get_username(self) -> str:
        return self.contact.name


def _acknowledge(rows) -> None:
    """Acknowledge the alerts and take the problems that are still open, once
    however often this is asked."""
    from audit.events import record
    from audit.models import ChangeAction
    from monitoring.alerts import set_acknowledged
    from monitoring.models import Alert
    from problems.work import Actor, take

    from .mail import alert_title

    contact = rows[0].contact
    with cause(f"{contact.name}, from an on-call mail"):
        for problem in {d.problem_id: d.problem for d in rows if d.problem_id}.values():
            take(problem, Actor(contact=contact), only_new=True,
                 teams={d.team_id for d in rows if d.problem_id == problem.pk})
    with transaction.atomic():
        mine = Alert.objects.select_for_update(of=("self",), no_key=True).filter(
            pk__in={d.alert_id for d in rows}, status="firing", acknowledged_at__isnull=True,
        ).select_related("target_ip", "template", "watched_endpoint").order_by("pk")
        for alert in mine:
            set_acknowledged(alert, True, contact=contact)
            record(alert.target_ip or alert.watched_endpoint, ChangeAction.UPDATE, {
                "alert": alert_title(alert),
                "acknowledged": {"old": False, "new": True},
            }, user=_Person(contact), cause="From an on-call mail")


_ANSWER = inline_serializer("OnCallLinkAnswer", {
    "contact_name": serializers.CharField(),
    "team_names": serializers.ListField(child=serializers.CharField()),
    "alerts": serializers.ListField(child=serializers.DictField()),
    "problems": serializers.ListField(
        child=serializers.DictField(), required=False,
        help_text="Problems people reported. Only there when the mail is about some."),
})
_ASK = inline_serializer("OnCallLinkAsk", {"token": serializers.CharField()})


def _too_many(request) -> Response | None:
    from auth_api.login_api import _client_ip, _count_attempt

    if _count_attempt(f"oncall-link:{_client_ip(request)}", 60) <= PER_MINUTE:
        return None
    out = Response({"detail": "Too many tries. Try again in a minute."}, status=429)
    out["Retry-After"] = "60"
    return out


def _sent(request, name: str):
    return request.data.get(name) if hasattr(request.data, "get") else None


def _answer(request, *, acknowledge: bool) -> Response:
    if out := _too_many(request):
        return out
    now = timezone.now()
    token = _sent(request, "token")
    rows = _messages(token, now)
    if rows and acknowledge:
        _acknowledge(rows)
        rows = _messages(token, now)
    out = Response(_said(rows)) if rows else Response(ENDED, status=404)
    out["Cache-Control"] = "no-store"
    return out


@extend_schema(summary="The alerts of an on-call mail", tags=["oncall"], request=_ASK, auth=[],
               responses={200: _ANSWER, 404: OpenApiTypes.OBJECT, 429: OpenApiTypes.OBJECT})
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def look(request):
    """What the link of an on-call mail is about. Changes nothing."""
    return _answer(request, acknowledge=False)


@extend_schema(summary="Acknowledge the alerts of an on-call mail", tags=["oncall"], auth=[],
               request=_ASK,
               responses={200: _ANSWER, 404: OpenApiTypes.OBJECT, 429: OpenApiTypes.OBJECT})
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def acknowledge(request):
    """Acknowledges all alerts of the mail that are still open, and takes its
    problems, as its person."""
    return _answer(request, acknowledge=True)


# ─── a hand-over ─────────────────────────────────────────────────────────────

_ASKED = inline_serializer("OnCallHandOverLinkAnswer", {
    "contact_name": serializers.CharField(),
    "requests": serializers.ListField(child=serializers.DictField()),
})


def _requests(token, now) -> list:
    """The hand-overs this link asks about, as far as they still hold."""
    if not is_token(token):
        return []
    mails = Delivery.objects.filter(
        link_hash=digest(token), reason=Delivery.ASKED, tenant__is_active=True,
        tenant__deleting_at__isnull=True).values_list("hand_over", "address")
    to = {pk: address.lower() for pk, address in mails if pk}
    rows = handover.open_rows(
        handover.HandOver.objects.filter(pk__in=to), now) if to else []
    return [r for r in rows if r.contact.email.lower() == to[r.pk]
            and roster.unreachable(r.contact) is None]


def _asked(rows) -> Response:
    out = Response({"contact_name": rows[0].contact.name, "requests": [{
        "id": str(r.pk), "state": r.state, "team_name": r.team.name,
        "asker_name": r.asker.name, "start": r.start, "end": r.end, "note": r.note,
    } for r in rows]}) if rows else Response(ENDED, status=404)
    out["Cache-Control"] = "no-store"
    return out


@extend_schema(summary="The hand-over an on-call mail asks about", tags=["oncall"], request=_ASK,
               auth=[], responses={200: _ASKED, 404: OpenApiTypes.OBJECT, 429: OpenApiTypes.OBJECT})
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def hand_over_look(request):
    """Changes nothing."""
    return _too_many(request) or _asked(_requests(_sent(request, "token"), timezone.now()))


@extend_schema(
    summary="Accept or decline a hand-over from an on-call mail", tags=["oncall"], auth=[],
    request=inline_serializer("OnCallHandOverLinkAsk", {
        "token": serializers.CharField(), "id": serializers.UUIDField(),
        "accept": serializers.BooleanField()}),
    responses={200: _ASKED, 400: OpenApiTypes.OBJECT, 404: OpenApiTypes.OBJECT,
               429: OpenApiTypes.OBJECT})
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
def hand_over_answer(request):
    """As the person the mail went to. ``id`` is one of those the link shows."""
    if out := _too_many(request):
        return out
    rows = _requests(_sent(request, "token"), timezone.now())
    row = next((r for r in rows if str(r.pk) == str(_sent(request, "id"))), None)
    accept = _sent(request, "accept")
    if row is None or not isinstance(accept, bool):
        return _asked([])
    with cause(f"{row.contact.name}, from an on-call mail"):
        done = handover.answer(row.pk, accept, by_mail=True)
    return _asked([done if r.pk == done.pk else r for r in rows])
