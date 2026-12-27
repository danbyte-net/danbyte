"""Alerts and on-call over the API: which alerts went to whom, the test mail,
and what an alert says about its steps (:mod:`oncall.steps`)."""
from __future__ import annotations

import datetime as dt

from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import permissions
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from api.pagination import StandardResultsSetPagination
from api.views import _get_active_tenant
from auth_api.avatars import avatar_for
from auth_api.people_scope import ANOTHER, current

from . import roster, steps
from .models import AlertDelivery as Delivery
from .models import OnCallAlert, OnCallTeam

#: Between two test mails of a team.
TEST_EVERY = dt.timedelta(minutes=1)


def outlook_for(request, alerts) -> dict:
    """:func:`oncall.steps.outlook` as the API writes it, from the teams this
    caller may view."""
    if request is None:
        return {}
    from .api import teams_of

    return steps.outlook(alerts, teams_of(request))


def mail_problem(teams) -> str:
    """Why no alert reaches the person on call in any of ``teams`` by mail."""
    if not teams:
        return ""
    tenant_id = teams[0].tenant_id
    if not steps.mail_on(tenant_id):
        return "no_server"
    ready = steps.teams_with_mail(tenant_id).filter(pk__in=[t.pk for t in teams]).exists()
    return "" if ready else "no_channel"


def _alerts_seen(request):
    from monitoring.views import _alert_base

    return _alert_base(request, _get_active_tenant(request))


def _team(team) -> dict:
    return {"id": str(team.pk), "name": team.name, "color": team.color}


def _contact(delivery) -> dict | None:
    if delivery.contact_id is None:
        return {"id": None, "name": delivery.contact_name, "avatar": None} if delivery.contact_name else None
    return {"id": str(delivery.contact_id), "name": delivery.contact.name,
            "avatar": avatar_for(delivery.contact.user)}


def _paged(request, rows, said) -> Response:
    pages = StandardResultsSetPagination()
    return pages.get_paginated_response(said(pages.paginate_queryset(rows, request)))


# ─── deliveries ──────────────────────────────────────────────────────────────

#: Queued is a matter of a second, or of a mail server that doesn't answer.
_STATUS = {Delivery.QUEUED: Delivery.SENDING}


def _delivery(d) -> dict:
    from .mail import alert_target, alert_title

    return {
        "id": str(d.pk),
        "alert": d.alert and {
            "id": str(d.alert_id), "title": alert_title(d.alert), "severity": d.alert.severity,
            "status": d.alert.status, "target": alert_target(d.alert)},
        "problem": d.problem and {
            "id": str(d.problem_id), "number": d.problem.code, "object": d.problem.object_name,
            "status": d.problem.status},
        "root_cause": d.incident and {"id": str(d.incident_id), "name": d.incident.device.name},
        "team": _team(d.team), "contact": _contact(d), "address": d.address, "step": d.step,
        "reason": d.reason, "status": _STATUS.get(d.status, d.status), "error": d.error,
        "created_at": d.created_at, "sent_at": d.sent_at,
    }


@extend_schema(
    summary="Mails to people on call", tags=["oncall"], responses=OpenApiTypes.OBJECT,
    parameters=[OpenApiParameter("alert", OpenApiTypes.UUID, many=True),
                OpenApiParameter("problem", OpenApiTypes.UUID, many=True),
                OpenApiParameter("team", OpenApiTypes.UUID, many=True)])
@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def deliveries(request):
    """Newest first. Those about something the caller may not see are left out."""
    from monitoring.root_cause_api import _incidents
    from problems.access import problems_of

    from .api import _teams, _uuids

    teams = _teams(request)
    rows = Delivery.objects.filter(team__in=[t.pk for t in teams]).filter(
        Q(alert__isnull=True) | Q(alert__in=_alerts_seen(request).values("pk"))).filter(
        Q(incident__isnull=True)
        | Q(incident__in=_incidents(request, _get_active_tenant(request)).values("pk"))
    ).filter(
        Q(problem__isnull=True)
        | Q(problem__in=problems_of(request, _get_active_tenant(request)).values("pk"))
    ).select_related(
        "team", "problem", "contact__user__profile", "incident__device",
        "alert__target_ip__assigned_device", "alert__template",
        "alert__watched_endpoint").order_by("-created_at", "pk")
    for name in ("alert", "problem", "team"):
        if wanted := _uuids(request.query_params, name):
            rows = rows.filter(**{f"{name}__in": wanted})
    return _paged(request, rows, lambda page: [_delivery(d) for d in page])


# ─── alerts that had steps ───────────────────────────────────────────────────

_STATES = {
    "open": Q(status="firing", acknowledged_at__isnull=True),
    "acknowledged": Q(status="firing", acknowledged_at__isnull=False),
    "resolved": ~Q(status="firing"),
}


def _alert_rows(request, teams, page) -> list:
    from .mail import alert_target, alert_title

    ids = [a.pk for a in page]
    mine = {t.pk: t for t in teams}
    in_teams: dict = {}
    for alert, team in OnCallAlert.objects.filter(alert__in=ids, team__in=mine).values_list(
            "alert", "team"):
        in_teams.setdefault(alert, []).append(mine[team])
    sent = Delivery.objects.filter(
        alert__in=ids, team__in=mine, step__isnull=False, status=Delivery.SENT)
    mails = dict(sent.order_by().values_list("alert").annotate(n=Count("pk")))
    last = {d.alert_id: d for d in sent.order_by("alert_id", "-sent_at").distinct("alert_id")
            .select_related("contact__user__profile")}
    outlook = outlook_for(request, page)
    people = current()

    def who(a):
        if a.acknowledged_by_contact_id:
            contact = a.acknowledged_by_contact
            return ANOTHER if people.hides(contact) else contact.name
        return people.name(a.acknowledged_by)

    return [{
        "id": str(a.pk), "title": alert_title(a), "severity": a.severity, "status": a.status,
        "target": alert_target(a),
        "state": "resolved" if a.status != "firing" else
                 "acknowledged" if a.acknowledged_at else "open",
        "opened_at": a.opened_at, "acknowledged_at": a.acknowledged_at, "resolved_at": a.resolved_at,
        "acknowledged_by": who(a),
        "minutes_to_ack": max(0, int((a.acknowledged_at - a.opened_at).total_seconds() // 60))
        if a.acknowledged_at else None,
        "steps": mails.get(a.pk, 0),
        "last_contact": _contact(last[a.pk]) if a.pk in last else None,
        "teams": [_team(t) for t in sorted(in_teams.get(a.pk, []), key=lambda t: t.name.lower())],
        "oncall": outlook.get(a.pk),
    } for a in page]


@extend_schema(
    summary="Alerts that went to people on call", tags=["oncall"], responses=OpenApiTypes.OBJECT,
    parameters=[OpenApiParameter("team", OpenApiTypes.UUID, many=True),
                OpenApiParameter("state", OpenApiTypes.STR, enum=list(_STATES))])
@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def alerts(request):
    """Newest first. Takes the right to view teams, and the alert."""
    from .api import _teams, _uuids

    teams = _teams(request)
    if wanted := set(_uuids(request.query_params, "team")):
        teams = [t for t in teams if t.pk in wanted]
    rows = _alerts_seen(request).filter(Exists(OnCallAlert.objects.filter(
        alert=OuterRef("pk"), team__in=[t.pk for t in teams])))
    if state := request.query_params.get("state"):
        if state not in _STATES:
            raise ValidationError({"state": f"One of {', '.join(_STATES)}."})
        rows = rows.filter(_STATES[state])
    rows = rows.select_related(
        "target_ip__assigned_device", "template", "watched_endpoint", "acknowledged_by",
        "acknowledged_by_contact").order_by("-opened_at", "pk")
    return _paged(request, rows, lambda page: _alert_rows(request, teams, page))


# ─── the test mail ───────────────────────────────────────────────────────────

def send_test(team) -> Response:
    """To whoever an alert would go to now. The team may already be read by
    ``change``; its row is locked only to count, not while the mail is sent."""
    from .mail import compose_test, send

    now = timezone.now()
    row = Delivery(tenant_id=team.tenant_id, team=team, reason=Delivery.TEST, claimed_at=now,
                   created_at=now, status=Delivery.SENDING, tries=1)
    with transaction.atomic():
        OnCallTeam.objects.select_for_update().get(pk=team.pk)
        if Delivery.objects.filter(team=team, reason=Delivery.TEST,
                                   created_at__gt=now - TEST_EVERY).exists():
            return Response({"detail": "One test a minute. Try again in a moment."}, status=429)
        book = steps.Book([team], now)
        who = steps.who_now(team, book.span(team, now))
        contact = book.contacts.get(who[0]) if who else None
        if contact is not None:
            row.contact, row.contact_name, row.address = contact, contact.name, contact.email
        why = contact and roster.unreachable(contact)
        if who is None:
            row.status = Delivery.SKIPPED
            row.error = "Nobody is asked now. The team waits until its hours start."
        elif contact is None:
            row.status, row.error = Delivery.SKIPPED, "The team has no fallback."
        elif not steps.mail_on(team.tenant_id):
            row.status, row.error = Delivery.FAILED, "Email is turned off."
        elif why:
            row.status, row.error = Delivery.SKIPPED, steps.WHY_NOT[why]
        row.save()
    if row.status == Delivery.SENDING:
        try:
            send(compose_test(team, contact), contact, team.tenant_id)
        except Exception as exc:  # noqa: BLE001 - the answer says what went wrong
            steps.log.warning("on-call test mail of team %s failed: %s", team.pk, exc)
            row.status, row.error = Delivery.FAILED, steps.error_text(exc)
        else:
            row.status, row.sent_at = Delivery.SENT, timezone.now()
        row.save(update_fields=["status", "error", "sent_at"])
    return Response({
        "contact": contact and {"id": str(contact.pk), "name": contact.name},
        "address": row.address, "status": row.status, "error": row.error,
        "reason": who[1] if who else "",
    })
