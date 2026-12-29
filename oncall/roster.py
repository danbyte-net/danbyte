"""The rows of many teams as :class:`oncall.schedule.Rules`, and what the API
says from them. The number of queries is the same for one team and for fifty."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from api.models import Contact
from auth_api.avatars import avatar_for
from core.effective_settings import effective_datetime_values

from . import schedule as sc
from .models import OnCallAbsence, OnCallMember, OnCallRotation, OnCallShift, OnCallTurn


def person(contact) -> dict | None:
    """How a contact reads in every answer about on-call. Not cut by the right on
    contacts: seeing whom to call is what the right on teams is for."""
    if contact is None:
        return None
    return {"id": str(contact.pk), "name": contact.name, "phone": contact.phone,
            "email": contact.email, "user_id": contact.user_id,
            "account_off": contact.account_off, "avatar": avatar_for(contact.user)}


def look_up_access(contacts, tenant) -> None:
    """Whether the accounts of these contacts may still work in ``tenant``, in
    one query. :func:`unreachable` asks for each that wasn't looked up."""
    from django.contrib.auth import get_user_model

    from auth_api.people_api import member_q

    contacts = [c for c in contacts if c.user_id]
    inside = set(get_user_model().objects.filter(
        pk__in={c.user_id for c in contacts}).filter(member_q(tenant)).values_list(
        "pk", flat=True)) if contacts else set()
    for c in contacts:
        c.has_access = c.user_id in inside


def unreachable(contact) -> str | None:
    """Why this contact can't be reached, or None. An account that lost the
    tenant doesn't get its alerts; a contact without an account does."""
    if contact.account_off or (contact.user_id and not contact.user.is_active):
        return sc.ACCOUNT_OFF
    if contact.user_id:
        if not hasattr(contact, "has_access"):
            look_up_access([contact], contact.tenant_id)
        if not contact.has_access:
            return sc.NO_ACCESS
    return None if contact.email else sc.NO_EMAIL


def zone_name(team, tenant_zone: str) -> str:
    return team.timezone or tenant_zone


@dataclass
class Roster:
    """``rules`` by team id, and every contact they name by id."""

    teams: list
    rules: dict
    contacts: dict
    zones: dict

    def person(self, pk) -> dict | None:
        return person(self.contacts.get(pk))


def load(teams, start: dt.datetime, end: dt.datetime) -> Roster:
    """The rules of ``teams`` (of one tenant) as they count from ``start`` to
    ``end``."""
    teams = list(teams)
    if not teams:
        return Roster([], {}, {}, {})
    tenant = teams[0].tenant
    ids = [t.pk for t in teams]
    members = defaultdict(list)
    for m in OnCallMember.objects.filter(rotation__team__in=ids).order_by("position"):
        members[m.rotation_id].append((m.contact_id, m.standby_id))
    rotations = defaultdict(list)
    for r in OnCallRotation.objects.filter(team__in=ids):
        rows = members[r.pk]
        rotations[r.team_id].append(sc.Rotation(
            r.starts_on, r.handover_time, r.turn_days, tuple(m for m, _ in rows),
            tuple(s for _, s in rows), r.name, r.hours or {}))
    shifts = defaultdict(list)
    for s in OnCallShift.objects.filter(team__in=ids, start__lt=end, end__gt=start):
        shifts[s.team_id].append(sc.Shift(
            s.pk, s.contact_id, s.start, s.end, s.is_cover, s.created_at))
    absences = [
        (a.team_id, sc.Absence(a.contact_id, a.start, a.end, a.cover_id, a.created_at,
                               a.skip_next, a.pk))
        for a in OnCallAbsence.objects.filter(tenant=tenant, start__lt=end, end__gt=start)]
    named = {c for rows in members.values() for pair in rows for c in pair}
    named |= {s.contact for rows in shifts.values() for s in rows}
    named |= {who for _, a in absences for who in (a.contact, a.cover)}
    named |= {t.fallback_id for t in teams} | {t.second_id for t in teams}
    contacts = Contact.objects.filter(tenant=tenant).select_related("user__profile").in_bulk(
        [pk for pk in named if pk is not None])
    look_up_access(contacts.values(), tenant)
    off = {pk: why for pk, c in contacts.items() if (why := unreachable(c))}
    tenant_zone = effective_datetime_values(tenant)["timezone"]
    zones = {t.pk: zone_name(t, tenant_zone) for t in teams}
    rules = {t.pk: sc.Rules(
        zone=ZoneInfo(zones[t.pk]), rotations=tuple(rotations[t.pk]),
        shifts=tuple(shifts[t.pk]), absences=tuple(
            a for team, a in absences if team in (None, t.pk)), hours=t.hours or {},
        unreachable=off) for t in teams}
    return Roster(teams, rules, contacts, zones)


def now_of(teams, now: dt.datetime, viewer=None) -> dict:
    """``{team id: {state, contact, standby, fallback, start, end, reason, cover,
    next}}``. ``end`` is null when nothing changes in the next 100 days. ``away`` is
    whose turn it is by the plan, while they are away. With a ``viewer``
    (:class:`oncall.takeover.Viewer`) also what they may do."""
    from .takeover import without

    roster = load(teams, now - sc.LOOK, now + sc.LOOK)
    out = {}
    for team in roster.teams:
        rules = roster.rules[team.pk]
        span, ends, after = rules.at(now)
        standby = None if span.state == sc.OFF_HOURS else rules.standby(now)
        covers = span.source == sc.COVER
        under = without(rules, span.shift, now).contact if covers else None
        out[team.pk] = {
            "state": span.state,
            "contact": roster.person(span.contact),
            "standby": None if standby == span.contact else roster.person(standby),
            "fallback": roster.person(rules.last_resort(team.fallback_id, now)),
            "uses_standby": span.state == sc.GAP and standby is not None
            and standby not in rules.unreachable,
            "start": span.start,
            "end": span.end if ends else None,
            "reason": span.reason,
            "rotation": span.rotation,
            "away": roster.person(span.instead_of or (
                span.contact if span.reason == sc.AWAY else None)),
            "cover": {"shift_id": str(span.shift), "instead_of": None if under == span.contact
                      else roster.person(under)} if covers else None,
            "next": after and {
                "contact": None if after.state == sc.GAP else roster.person(after.contact),
                "start": after.start},
            **(viewer.may(team, rules, span, under, now) if viewer else {}),
        }
    return out


def uses_fallback(team, state: str) -> bool:
    return state == sc.GAP or (
        state == sc.OFF_HOURS and team.outside_hours == team.FALLBACK)


# ─── past and future ─────────────────────────────────────────────────────────

def _past(rules, rows, start, end) -> list:
    """What was written down, and by the rules what wasn't: from before the team
    was made, or the last minute."""
    out, at = [], start
    for row in rows:
        a, b = max(row.start, at), min(row.end, end)
        if a >= b:
            continue
        if a > at:
            out += rules.spans(at, a)
        # A contact deleted since is known by name alone.
        out.append(sc.Span(
            a, b, row.state, row.contact_id or row.contact_name or None, row.source or None,
            row.reason or None, row.shift_id, row.instead_of_id or row.instead_of_name or None,
            row.rotation))
        at = b
    if at < end:
        out += rules.spans(at, end)
    return out


def spans(teams, start: dt.datetime, end: dt.datetime, now: dt.datetime) -> tuple:
    """``(roster, {team id: spans})``: what happened until ``now``, the rules
    from then on."""
    roster = load(teams, start, end)
    split = min(max(now, start), end)
    turns = defaultdict(list)
    if start < split:
        for row in OnCallTurn.objects.filter(
                team__in=[t.pk for t in roster.teams], start__lt=split, end__gt=start,
        ).order_by("start").select_related(
            "contact__user__profile", "instead_of__user__profile"):
            turns[row.team_id].append(row)
            for c in (row.contact, row.instead_of):
                if c is not None:
                    roster.contacts.setdefault(c.pk, c)
    out = {}
    for team in roster.teams:
        rules = roster.rules[team.pk]
        before = _past(rules, turns[team.pk], start, split) if start < split else []
        out[team.pk] = sc.joined([*before, *rules.spans(split, end)])
    return roster, out


def named(roster, who) -> dict | None:
    """A span's contact; one that is gone has only the name it had."""
    if isinstance(who, str):
        return {"id": None, "name": who, "phone": "", "email": "", "user_id": None,
                "account_off": False, "avatar": None}
    return roster.person(who)
