"""Who may work on which problem.

The people of an on-call team see and work on the problems of their team, by the
contact that is linked to their account, without any other right. Others need
the right on problems, reach the site, and may view the object. Whoever runs the
tenant sees all: they also set who is told what.
"""
from __future__ import annotations

import datetime as dt

from django.db.models import Q
from django.utils import timezone

from api.models import Contact
from audit.api import scope_generic_links
from auth_api import rbac
from auth_api.object_types import grant_covers, model_for
from auth_api.permissions import can_manage_admin, user_perms
from oncall import roster
from oncall.api import teams_of
from oncall.models import OnCallShift, OnCallTeam

from .models import Problem


def my_teams(user, tenant) -> set:
    """The ids of the teams this person is part of now or later: as fallback or
    second, in the rotation that counts or a later one, on standby, covering, or
    with a shift that isn't over. Somebody who left the rotation isn't."""
    if tenant is None:
        return set()
    memo, key = rbac.request_memo(), ("problem_teams", user.pk, tenant.pk)
    if memo is not None and key in memo:
        return memo[key]
    mine = set(Contact.objects.filter(tenant=tenant, user=user)
               .values_list("pk", flat=True)) if user.is_active else set()
    out: set = set()
    if mine:
        now = timezone.now()
        teams = list(OnCallTeam.objects.filter(tenant=tenant).select_related("tenant"))
        book = roster.load(teams, now, now + dt.timedelta(minutes=1))
        out = {t.pk for t in teams if mine & {t.fallback_id, t.second_id}
               or mine & book.rules[t.pk].part_of(now)}
        out |= set(OnCallShift.objects.filter(
            team__tenant=tenant, contact__in=mine, end__gt=now).values_list("team", flat=True))
    if memo is not None:
        memo[key] = out
    return out


def sees_all(user, tenant) -> bool:
    """Whoever manages the accounts of the whole tenant. Of one site isn't
    enough: the problems of the others are none of theirs."""
    if user.is_superuser:
        return True
    if not can_manage_admin(user, tenant):
        return False
    return "users.manage" in user_perms(user) or any(
        "change" in (p.actions or []) and grant_covers(p.object_types, "user")
        and not p.constraints and not p.sites.all()
        for p in rbac.applicable_permissions(user, tenant))


def teams_for(request, tenant):
    """The teams a problem can be handed to: those this person may view, and
    their own."""
    return OnCallTeam.objects.filter(tenant=tenant).filter(
        Q(pk__in=teams_of(request).values("pk")) | Q(pk__in=my_teams(request.user, tenant)))


def problems_of(request, tenant, action: str = "view"):
    """The problems this person may view, or with ``change`` work on."""
    rows, user = Problem.objects.filter(tenant=tenant), request.user
    if sees_all(user, tenant):
        return rows
    by_right = scope_generic_links(
        request, rbac.restrict_queryset(rows, user, tenant, "problem", action), resolve=model_for)
    return rows.filter(Q(team__in=my_teams(user, tenant)) | Q(pk__in=by_right.values("pk")))


def works(request, tenant) -> bool:
    """Whether the list of problems is there for this person at all."""
    user = request.user
    return (sees_all(user, tenant) or bool(my_teams(user, tenant))
            or rbac.has_action(user, tenant, "problem", "view"))
