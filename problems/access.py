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


# ─── who can be named with @ ─────────────────────────────────────────────────

def may_open(user, problem) -> bool:
    """Asked for somebody else than who makes the request, also in a job."""
    from auth_api.people_api import member_q
    from planning.change_set_mail import Asking

    tenant = problem.tenant
    return (user.is_active
            and type(user)._default_manager.filter(member_q(tenant), pk=user.pk).exists()
            and problems_of(Asking(user, tenant), tenant).filter(pk=problem.pk).exists())


def team_accounts(problem) -> set:
    """The accounts of the people :func:`my_teams` finds in the team."""
    if problem.team_id is None:
        return set()
    now, team = timezone.now(), problem.team
    book = roster.load([team], now, now + dt.timedelta(minutes=1))
    people = {team.fallback_id, team.second_id} | set(book.rules[team.pk].part_of(now)) | set(
        OnCallShift.objects.filter(team=team, end__gt=now).values_list("contact", flat=True))
    return set(Contact.objects.filter(tenant=problem.tenant, pk__in=people - {None}).exclude(
        user=None).values_list("user", flat=True))


#: Asked one by one whether they may open the problem.
_ASKED = 60


def people_for(author, problem, search="", names=None, most=8) -> list:
    """``[(account, whether they are in the team)]`` of who ``author`` can name:
    only those who may open the problem, the team first. ``names``: just these
    usernames, in small letters."""
    from django.contrib.auth import get_user_model
    from django.db.models.functions import Lower

    from auth_api.models import ObjectPermission
    from auth_api.people_api import member_q, named_members

    team, User = team_accounts(problem), get_user_model()
    grants = ObjectPermission.objects.filter(enabled=True).filter(
        Q(object_types__contains=["problem"]) | Q(object_types__contains=["user"]))
    # Who else could: the question itself is asked below.
    could = (Q(is_superuser=True) | Q(profile__role="admin")
             | Q(profile__permissions__contains=["users.manage"])
             | Q(pk__in=grants.exclude(users=None).values("users"))
             | Q(groups__in=grants.exclude(groups=None).values("groups")))
    rows = User.objects.filter(member_q(problem.tenant), is_active=True).filter(
        Q(pk__in=team) | could & Q(pk__in=named_members(problem.tenant, author).values("pk"))
    ).exclude(pk=author.pk).annotate(low=Lower("username"))
    if names is not None:
        rows = rows.filter(low__in=names)
    for word in search.split():
        rows = rows.filter(Q(username__icontains=word) | Q(first_name__icontains=word)
                           | Q(last_name__icontains=word))
    found = sorted(rows.select_related("profile").distinct()[:500],
                   key=lambda u: (u.pk not in team, u.low))
    out = []
    for user in found[:_ASKED]:
        if may_open(user, problem):
            out.append((user, user.pk in team))
            if len(out) == most:
                break
    return out


def named_in(text: str, author, problem) -> list:
    """The people @named in ``text`` who may open the problem."""
    from planning.notifications import MENTION_RE

    names = {m.rstrip(".,:;!?").lower() for m in MENTION_RE.findall(text)} - {""}
    return [u for u, _team in people_for(author, problem, names=names, most=50)] if names else []
