"""When somebody looks at a problem, and whether a rule reaches anybody."""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from django.utils import timezone

from core.effective_settings import effective_datetime_values
from oncall import roster, steps
from oncall import schedule as sc

from .models import EVERYBODY, ME, ProblemRule, work_hours
from .rules import load, rules_for

AHEAD = dt.timedelta(days=8)
#: How far to look for a moment in both the hours of a rule and of its team.
#: They are weekly, so two weeks say it for good.
BOTH_WITHIN = dt.timedelta(days=14)

TEAM_EMPTY, MAIL_OFF, LIMIT_GONE = "team_empty", "mail_off", "limit_gone"
NEVER_OPEN = "never_open"


def _open_times(hours, zone, now) -> list:
    end = now + BOTH_WITHIN
    if not hours:
        return [(now, end)]
    return [(s.start, s.end) for s in sc.Rules(zone=zone, hours=hours).spans(now, end)
            if s.state != sc.OFF_HOURS]


def _both_open(one, two, zone, now) -> dt.datetime | None:
    """The first moment from ``now`` that is in both hours. None: there is none."""
    return min((max(a, c) for a, b in _open_times(one, zone, now)
                for c, d in _open_times(two, zone, now) if max(a, c) < min(b, d)), default=None)


def _rule_hours(rule, affected: str) -> dict:
    """The hours a rule asks for. One that was deleted has the default ones."""
    night, hours = (rule.night, rule.hours) if rule else (ProblemRule.LOUD, work_hours())
    loud = night == ProblemRule.ALWAYS or (night == ProblemRule.LOUD and affected == EVERYBODY)
    return {} if loud else hours


def team_hours(team) -> dict:
    """The hours outside of which nobody of the team is ever asked."""
    return team.hours if team.outside_hours == team.WAIT else {}


def looked_at(rule, team, affected: str, now=None, zone=None) -> dt.datetime:
    """When somebody of ``team`` is asked: the first moment in the hours of the
    rule and in those of a team that waits for its own. When these never meet,
    those of the team count alone: a problem always reaches somebody, and nobody
    is asked outside the hours of the team."""
    now = now or timezone.now()
    zone, theirs = zone or zone_of(team), team_hours(team)
    return (_both_open(_rule_hours(rule, affected), theirs, zone, now)
            or _both_open({}, theirs, zone, now) or now)


def quiet_until(rule, team, affected: str, zone, now) -> dt.datetime | None:
    """Until when nobody is asked about a problem; None: ask now."""
    at = looked_at(rule, team, affected, now, zone)
    return at if at > now else None


def said(at, now) -> str | dt.datetime:
    return "now" if at <= now else at


def zone_of(team) -> ZoneInfo:
    return ZoneInfo(roster.zone_name(team, effective_datetime_values(team.tenant)["timezone"]))


def empty_teams(teams, now=None) -> set:
    """The ids of the teams in which nobody can be reached. The same few queries
    for any number."""
    now = now or timezone.now()
    return _empty(roster.load(teams, now, now + AHEAD), now)


def _empty(book, now) -> set:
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
    now = timezone.now()
    book = roster.load({r.row.team_id: r.row.team for r in rules}.values(), now, now + AHEAD)
    empty = _empty(book, now)

    def why(r) -> str:
        if r.row.team_id in empty:
            return TEAM_EMPTY
        if r.limit_gone:
            return LIMIT_GONE
        ours, theirs = _rule_hours(r.row, ME), team_hours(r.row.team)
        never = ours and theirs and _both_open(
            ours, theirs, book.rules[r.row.team_id].zone, now) is None
        return NEVER_OPEN if never else ""

    return {r.pk: why(r) for r in rules}


def rule_that_answers(tenant, kind, obj):
    """The rule of an object, when a report would reach somebody."""
    loaded = load(tenant)
    rule = rules_for(tenant, kind, [obj.pk], loaded).get(obj.pk)
    if rule is None:
        return None
    mine = next(r for r in loaded if r.pk == rule.pk)
    return None if rule_problems(tenant, [mine])[rule.pk] else rule


def reaches_somebody(tenant, team) -> bool:
    return steps.mail_on(tenant.pk) and not empty_teams([team])
