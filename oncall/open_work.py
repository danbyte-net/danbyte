"""What is open for the people on call: the tab Work, and the line of the badge.

Problems are those the caller may view (:mod:`problems.access`). Alerts are those
they may view, whatever team they are in, that

* had steps in one of the teams, sent or not, or
* are on a device or virtual machine a team is responsible for, by the rules for
  reported problems.

One that a down upstream explains isn't listed, as on the page Alerts. The working
site doesn't count here: whoever is on call has to see all of it.
"""
from __future__ import annotations

from collections import defaultdict

from django.db.models import Case, Exists, IntegerField, OuterRef, Q, Value, When
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import permissions
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from api.pagination import StandardResultsSetPagination
from api.views import _get_active_tenant
from auth_api import rbac

from .models import OnCallAlert

#: A badge counts no further.
MOST = 100

#: The kinds a rule can name that an address belongs to.
_OWNERS = {"device": "assigned_device", "virtualmachine": "assigned_vm"}

TEAM = OpenApiParameter(
    "team", OpenApiTypes.STR, many=True,
    description="Ids of teams, or `all`. Left out: the teams you are in, or all when you are "
                "in none.")


def _tenant(request):
    tenant = _get_active_tenant(request)
    if tenant is None:
        raise PermissionDenied("No active tenant selected.")
    return tenant


# ─── which alerts ────────────────────────────────────────────────────────────

def sees_alerts(request, tenant) -> bool:
    return any(rbac.has_action(request.user, tenant, slug, "view")
               for slug in ("ipaddress", "watchedendpoint"))


def _firing(tenant):
    from monitoring.models import Alert

    return Alert.objects.filter(tenant=tenant, status="firing").exclude(
        notify_state=Alert.NOTIFY_EXPLAINED)


def _responsible(tenant, teams) -> Q:
    """Alerts on what a rule gives to one of ``teams``."""
    from problems.kinds import KINDS
    from problems.rules import RULE, load, with_rule

    rules = load(tenant)
    ours, q = [r.pk for r in rules if r.row.team_id in teams], Q()
    if not ours:
        return q
    for slug, field in _OWNERS.items():
        at = f"target_ip__{field}"
        # Only those with an alert: the rules aren't worked out for the rest.
        objects = KINDS[slug].of_tenant(tenant).filter(
            pk__in=_firing(tenant).filter(**{f"{at}__isnull": False}).values(at)).order_by()
        q |= Q(**{f"{at}__in": with_rule(objects, KINDS[slug], rules).filter(
            **{f"{RULE}__in": ours}).values("pk")})
    return q


def open_alerts(request, tenant, teams):
    """The firing alerts of ``teams``, ids, that the caller may view."""
    from monitoring.views import _alert_base

    teams = set(teams)
    if not teams:
        return _firing(tenant).none()
    return _firing(tenant).filter(
        Exists(OnCallAlert.objects.filter(alert=OuterRef("pk"), team__in=teams))
        | _responsible(tenant, teams)
    ).filter(pk__in=_alert_base(request, tenant).values("pk"))


def _teams_of(tenant, alerts, teams) -> dict:
    """``{alert id: the ids of its teams}``, of ``teams`` only."""
    from problems.kinds import KINDS
    from problems.rules import load, rules_for

    out = defaultdict(set)
    if not alerts:
        return out
    for alert, team in OnCallAlert.objects.filter(
            alert__in=[a.pk for a in alerts], team__in=teams).values_list("alert", "team"):
        out[alert].add(team)
    rules = load(tenant)
    for slug, field in _OWNERS.items():
        on = {a.pk: getattr(a.target_ip, f"{field}_id") for a in alerts if a.target_ip}
        found = rules_for(tenant, KINDS[slug], set(on.values()) - {None}, rules)
        for alert, owner in on.items():
            if owner in found and found[owner].team_id in teams:
                out[alert].add(found[owner].team_id)
    return out


def _objects(user, tenant, alerts) -> dict:
    """``{alert id: the device or virtual machine it is on}``, when the caller may
    view that."""
    from problems.kinds import KINDS

    out = {}
    for slug, field in _OWNERS.items():
        on = {a.pk: getattr(a.target_ip, f"{field}_id") for a in alerts if a.target_ip}
        ids = set(on.values()) - {None}
        names = dict(KINDS[slug].seen(user, tenant).filter(pk__in=ids).values_list(
            "pk", "name")) if ids else {}
        out |= {alert: {"object_type": slug, "id": str(pk), "name": names[pk]}
                for alert, pk in on.items() if pk in names}
    return out


# ─── counts ──────────────────────────────────────────────────────────────────

def _open_problems(request, tenant, teams=None):
    from problems.access import problems_of
    from problems.models import Problem

    rows = problems_of(request, tenant).filter(status__in=Problem.OPEN)
    return rows if teams is None else rows.filter(team__in=teams)


def mine(request, tenant) -> dict | None:
    """For the badge: how much is open for the teams the caller is in, up to
    :data:`MOST` of each. None when they are in none. The problems of one's own
    teams take no other right (:func:`problems.access.problems_of`)."""
    from problems.access import my_teams
    from problems.models import Problem

    teams = my_teams(request.user, tenant)
    if not teams:
        return None
    problems = Problem.objects.filter(tenant=tenant, team__in=teams, status__in=Problem.OPEN)
    return {"problems": problems[:MOST].count(),
            "alerts": open_alerts(request, tenant, teams)[:MOST].count()
            if sees_alerts(request, tenant) else 0}


def _wanted(request, teams, own) -> set | None:
    """The ids of the teams asked for. None: all, and what has no team."""
    from .api import _uuids

    asked = request.query_params.getlist("team")
    if "all" in asked:
        return None
    if any(asked):
        return set(_uuids(request.query_params, "team")) & {t.pk for t in teams}
    return set(own) or None


# ─── the calls ───────────────────────────────────────────────────────────────

@extend_schema(summary="How much is open for the people on call", tags=["oncall"],
               responses=OpenApiTypes.OBJECT, parameters=[TEAM])
@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def work(request):
    """Whether there is anything for the caller here, the teams to choose from,
    and the counts. The problems are at `/api/problems/`."""
    from problems.access import my_teams, teams_for, works

    tenant = _tenant(request)
    teams, own = list(teams_for(request, tenant).order_by("name")), my_teams(request.user, tenant)
    problems = bool(teams) and works(request, tenant)
    alerts = bool(teams) and sees_alerts(request, tenant)
    wanted = _wanted(request, teams, own)
    every = [t.pk for t in teams] if wanted is None else wanted
    return Response({
        "sees": {"problems": problems, "alerts": alerts},
        "teams": [{"id": str(t.pk), "name": t.name, "color": t.color, "mine": t.pk in own}
                  for t in teams],
        "problems": _open_problems(request, tenant, wanted).count() if problems else 0,
        "alerts": open_alerts(request, tenant, every).count() if alerts else 0,
    })


@extend_schema(summary="Open alerts of on-call teams", tags=["oncall"],
               responses=OpenApiTypes.OBJECT, parameters=[TEAM])
@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def work_alerts(request):
    """What nobody has acknowledged first, then the most severe, then the oldest.
    An alert as in `/api/monitoring/alerts/`, with its `teams` and the `object` it
    is on. Alerts that the caller may not view are left out."""
    from monitoring.serializers import AlertSerializer
    from monitoring.views import _annotate_silenced
    from problems.access import my_teams, teams_for

    tenant = _tenant(request)
    teams = {t.pk: t for t in teams_for(request, tenant)}
    wanted = _wanted(request, teams.values(), my_teams(request.user, tenant))
    wanted = set(teams) if wanted is None else wanted
    rows = open_alerts(request, tenant, wanted).select_related(
        "target_ip", "template", "rule", "acknowledged_by", "acknowledged_by_contact",
        "root_cause__device", "watched_endpoint",
    ).prefetch_related("target_ip__tags").annotate(
        has=Case(When(acknowledged_at__isnull=True, then=Value(0)), default=Value(1),
                 output_field=IntegerField()),
        rank=Case(When(severity="critical", then=Value(0)), When(severity="warning", then=Value(1)),
                  default=Value(2), output_field=IntegerField()),
    ).order_by("has", "rank", "opened_at", "pk")
    pages = StandardResultsSetPagination()
    page = list(pages.paginate_queryset(rows, request))
    _annotate_silenced(tenant, page)
    of, on = _teams_of(tenant, page, set(teams)), _objects(request.user, tenant, page)
    said = AlertSerializer(page, many=True, context={"request": request}).data
    return pages.get_paginated_response([{
        **row, "object": on.get(a.pk),
        "teams": [{"id": str(t.pk), "name": t.name, "color": t.color} for t in sorted(
            (teams[pk] for pk in of[a.pk]), key=lambda t: t.name.lower())],
    } for a, row in zip(page, said, strict=True)])
