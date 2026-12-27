"""When somebody looks at a problem, and whether a rule reaches anybody."""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from django.utils import timezone

from core.effective_settings import effective_datetime_values
from oncall import roster, steps
from oncall import schedule as sc

from .models import EVERYBODY, ProblemRule, work_hours

AHEAD = dt.timedelta(days=8)

TEAM_EMPTY, MAIL_OFF, LIMIT_GONE = "team_empty", "mail_off", "limit_gone"


def _opens(hours, zone, now) -> dt.datetime:
    """``now``, or the start of ``hours`` when it is outside of them."""
    if not hours:
        return now
    span = sc.Rules(zone=zone, hours=hours).spans(now, now + AHEAD)[0]
    return span.end if span.state == sc.OFF_HOURS else now


def quiet_until(rule, affected: str, zone, now) -> dt.datetime | None:
    """Until when nobody is asked about a problem under ``rule``; None: ask now.
    A rule that was deleted counts as one with the default hours."""
    night, hours = (rule.night, rule.hours) if rule else (ProblemRule.LOUD, work_hours())
    if night == ProblemRule.ALWAYS or (night == ProblemRule.LOUD and affected == EVERYBODY):
        return None
    at = _opens(hours, zone, now)
    return at if at > now else None


def looked_at(rule, team, affected: str, now=None, zone=None) -> dt.datetime:
    """When somebody of ``team`` is asked. A team that waits for its own hours
    waits here too."""
    now = now or timezone.now()
    zone = zone or zone_of(team)
    at = quiet_until(rule, affected, zone, now) or now
    return _opens(team.hours, zone, at) if team.outside_hours == team.WAIT else at


def said(at, now) -> str | dt.datetime:
    return "now" if at <= now else at


def zone_of(team) -> ZoneInfo:
    return ZoneInfo(roster.zone_name(team, effective_datetime_values(team.tenant)["timezone"]))


def empty_teams(teams, now=None) -> set:
    """The ids of the teams in which nobody can be reached. The same few queries
    for any number."""
    now = now or timezone.now()
    book = roster.load(teams, now, now + AHEAD)
    out = set()
    for t in book.teams:
        rules = book.rules[t.pk]
        people = rules.part_of(now) | {t.fallback_id, t.second_id} - {None}
        if not any(p in book.contacts and p not in rules.unreachable for p in people):
            out.add(t.pk)
    return out


def rule_problems(tenant, rules) -> dict:
    """``{rule id: why its reports would reach nobody}``, "" when they do.
    ``rules`` as :func:`problems.rules.load` gives them."""
    if not rules:
        return {}
    if not steps.mail_on(tenant.pk):
        return {r.pk: MAIL_OFF for r in rules}
    empty = empty_teams({r.row.team_id: r.row.team for r in rules}.values())
    return {r.pk: TEAM_EMPTY if r.row.team_id in empty else LIMIT_GONE if r.limit_gone else ""
            for r in rules}


def reaches_somebody(tenant, team) -> bool:
    return steps.mail_on(tenant.pk) and not empty_teams([team])
