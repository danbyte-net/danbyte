"""Somebody hands over their own turn: the one they have now, or a coming one.

The person asked says yes first. Until then there is only a request
(:class:`oncall.models.OnCallHandOver`): the turn and the alerts stay where they
are. A yes makes the same cover as a take-over. Every change happens under the
lock of the team, and asks again whether it still holds.

docs/architecture/on-call.md#hand-over
"""
from __future__ import annotations

import datetime as dt
import logging
from collections import defaultdict
from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from audit.events import record
from audit.models import ChangeAction
from auth_api import rbac
from auth_api.permissions import user_can_access_tenant

from . import roster, steps
from . import schedule as sc
from .models import AlertDelivery as Delivery
from .models import OnCallHandOver as HandOver
from .models import OnCallTeam
from .takeover import LONGEST, NOT_REACHED, cover, people, viewer

log = logging.getLogger("oncall.handover")

#: How far ahead a turn may begin.
AHEAD = dt.timedelta(days=366)
UNASKED = "hand_over_unasked"
OVER = "This request has ended."
#: The mails about a hand-over (:func:`oncall.mail.compose`).
MAILS = (Delivery.ASKED, Delivery.ANSWERED, Delivery.GIVEN, Delivery.AWAY, Delivery.BACK)


def minute(moment: dt.datetime) -> dt.datetime:
    return moment.replace(second=0, microsecond=0)


# ─── whose turn ──────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Turn:
    """What one person has without a break, but for the hours the team doesn't
    work. ``end`` is None when nobody comes after it."""

    start: dt.datetime
    end: dt.datetime | None

    @property
    def until(self) -> dt.datetime:
        return self.end or self.start + LONGEST


def turn_of(rules, contact, at, now) -> Turn | None:
    """The turn ``contact`` has at ``at``, from ``now`` on. One entry of the
    calendar: a cover in the middle of a week makes three turns."""
    at = max(at, now)
    last = at + sc.LOOK
    spans = [s for s in rules.spans(now, last) if s.state != sc.OFF_HOURS]
    i = next((n for n, s in enumerate(spans) if s.start <= at < s.end), None)
    if i is None or spans[i].state != sc.ON or spans[i].contact != contact:
        return None
    first = end = i
    while first and spans[first - 1].answer == spans[i].answer:
        first -= 1
    while end + 1 < len(spans) and spans[end + 1].answer == spans[i].answer:
        end += 1
    ends = end + 1 < len(spans) or spans[end].end < last
    return Turn(spans[first].start, spans[end].end if ends else None)


@dataclass
class Look:
    """One team at one moment."""

    team: object
    now: dt.datetime
    book: roster.Roster

    @property
    def rules(self):
        return self.book.rules[self.team.pk]

    def people(self) -> set:
        return people(self.team, self.rules, self.now)


def look(team, now, at=None) -> Look:
    return Look(team, now, roster.load([team], now, max(at or now, now) + sc.LOOK))


def locked(team_id, now, at=None) -> Look:
    """As it is once everybody before has finished."""
    team = OnCallTeam.objects.select_for_update(no_key=True, of=("self",)).select_related(
        "tenant").filter(pk=team_id).first()
    if team is None:
        raise NotFound()
    return look(team, now, at)


def own_turn(request, seen: Look, at) -> tuple:
    """``(the caller's contact, their turn at ``at``)``, or an error."""
    if at is not None and at > seen.now + AHEAD:
        raise ValidationError({"at": "Choose a turn of the next year."})
    me = viewer(request, [seen.team]).contact
    turn = me and turn_of(seen.rules, me, at or seen.now, seen.now)
    if not turn:
        raise ValidationError({"detail": "This is not your turn. Look again."})
    return seen.book.contacts[me], turn


def _same_person(a, b) -> bool:
    return a.pk == b.pk or a.user_id is not None and a.user_id == b.user_id


# ─── who can take it ─────────────────────────────────────────────────────────

def _unfit(seen: Look, contact, start, end) -> str:
    """Why this person can't have the turn, or nothing."""
    if why := roster.unreachable(contact):
        return NOT_REACHED[why].format(contact.name)
    if any(a.contact == contact.pk and a.start < end and a.end > start
           for a in seen.rules.absences):
        return f"{contact.name} is away in this time."
    return ""


def _deaf(team, contact) -> str:
    """Why this person can't answer: a yes comes from the mail or the page."""
    if steps.mail_on(team.tenant_id):
        return ""
    user = contact.user if contact.user_id else None
    if user is not None and user_can_access_tenant(user, team.tenant) and rbac.can_act_on(
            user, team.tenant, "oncallteam", "view", team):
        return ""
    return (f"{contact.name} can't answer: email is turned off, and {contact.name} can't open "
            "this team in Danbyte.")


def unasked(request, team) -> bool:
    """Whether the caller's own turn goes to somebody without a yes first."""
    from .api import teams_of

    return any(teams_of(request, action).filter(pk=team.pk).exists()
               for action in ("change", UNASKED))


def my_turn(request, team, at=None, until=None) -> dict:
    """What the form needs: the turn, who can take it, and who gets the alerts
    when the caller is away ``until`` then."""
    from . import stepaway

    now = minute(timezone.now())
    seen = look(team, now, at and min(at, now + AHEAD))
    me, turn = own_turn(request, seen, at)
    free = unasked(request, team)
    waiting = open_of(me, team, turn.start, turn.until).select_related("contact__user__profile").first()
    found = (seen.book.contacts.get(pk) for pk in seen.people())
    return {
        **stepaway.offer(seen, me, turn, until),
        "start": turn.start, "end": turn.until, "asks": not free,
        "waiting_for": waiting and roster.person(waiting.contact),
        "people": [{**roster.person(c), "problem": _unfit(seen, c, turn.start, turn.until)
                    or ("" if free else _deaf(team, c))}
                   for c in sorted((c for c in found if c and not _same_person(c, me)),
                                   key=lambda c: (c.name.lower(), str(c.pk)))],
    }


# ─── the history of the team, and the mails ──────────────────────────────────

class _Person:
    """The contact, as the change log names who did something."""

    def __init__(self, contact):
        self.contact = contact

    def get_username(self) -> str:
        return self.contact.name


def _log(team, field: str, old, new, by=None) -> None:
    """``by`` is a contact who answered from the mail, without signing in."""
    record(team, ChangeAction.UPDATE, {field: {"old": old, "new": new}},
           user=by and _Person(by), cause="From an on-call mail" if by else "")


def _line(row) -> str:
    start, end = (t.astimezone(dt.UTC) for t in (row.start, row.end))
    return (f"{row.asker.name} asks {row.contact.name}, "
            f"{start:%Y-%m-%d %H:%M} to {end:%Y-%m-%d %H:%M} UTC")


def mail_to(row, contact, reason, turn_at=None) -> None:
    if steps.mail_on(row.tenant_id):
        Delivery.objects.create(
            tenant_id=row.tenant_id, team_id=row.team_id, hand_over=row, contact=contact,
            contact_name=contact.name, address=contact.email, reason=reason, turn_at=turn_at)


# ─── asking, answering, withdrawing ──────────────────────────────────────────

def open_of(asker, team, start, end):
    return HandOver.objects.filter(
        team=team, asker=asker, state=HandOver.OPEN, start__lt=end, end__gt=start)


def withdraw_rows(rows) -> None:
    for row in rows.select_related("team", "asker", "contact"):
        row.state = HandOver.WITHDRAWN
        row.save()
        _log(row.team, "hand_over", _line(row), "Withdrawn")


def _give(row, begins, by=None) -> None:
    """The cover of a yes."""
    from .api import shift_line

    row.state, row.answered_at = HandOver.ACCEPTED, timezone.now()
    row.save()
    _log(row.team, "shift", None, shift_line(
        cover(row.team, row.contact, begins, row.end, row.note)), by)


def hand_over(request, team, *, contact, at=None, note="") -> HandOver:
    """Ask ``contact`` (an id) to take the caller's turn at ``at``, or give it to
    them when the caller may do that without asking."""
    now = minute(timezone.now())
    with transaction.atomic():
        seen = locked(team.pk, now, at and min(at, now + AHEAD))
        team = seen.team
        me, turn = own_turn(request, seen, at)
        other = seen.book.contacts.get(contact) if contact in seen.people() else None
        if other is None:
            raise ValidationError({"contact_id": "Choose somebody of this team."})
        if _same_person(other, me):
            raise ValidationError({"contact_id": "Choose somebody else. This is your own turn."})
        free = unasked(request, team)
        if why := _unfit(seen, other, turn.start, turn.until) or not free and _deaf(team, other):
            raise ValidationError({"contact_id": why})
        withdraw_rows(open_of(me, team, turn.start, turn.until))
        row = HandOver(tenant_id=team.tenant_id, team=team, asker=me, contact=other,
                       start=turn.start, end=turn.until, note=note)
        if free:
            _give(row, turn.start)
            mail_to(row, other, Delivery.GIVEN, turn.start)
        else:
            row.save()
            _log(team, "hand_over", None, _line(row))
            mail_to(row, other, Delivery.ASKED)
    return row


def holds(row, seen: Look) -> bool:
    """Whether the request still means what it said: open, the whole rest of the
    turn is still the asker's, and the person asked is there to take it."""
    if row.state != HandOver.OPEN or row.end <= seen.now:
        return False
    begins = max(row.start, seen.now)
    turn = turn_of(seen.rules, row.asker_id, begins, seen.now)
    return (turn is not None and turn.start <= begins
            and (turn.end is None or turn.end >= row.end)
            and row.contact_id in seen.people()
            and roster.unreachable(row.contact) != sc.ACCOUNT_OFF)


def answer(pk, accept: bool, *, by_mail=False) -> HandOver:
    """The answer of the person asked. The caller has made sure it is them. Of
    two answers the first counts."""
    now = minute(timezone.now())
    with transaction.atomic():
        found = HandOver.objects.filter(pk=pk).values_list("team", "start").first()
        if found is None:
            raise NotFound()
        seen = locked(found[0], now, found[1])
        # Read again: somebody else may have been first.
        row = HandOver.objects.select_related("asker__user", "contact__user").filter(pk=pk).first()
        if row is None or not holds(row, seen):
            raise ValidationError({"detail": OVER})
        row.team = seen.team
        by = row.contact if by_mail else None
        if accept:
            begins = max(row.start, now)
            if why := _unfit(seen, row.contact, begins, row.end):
                raise ValidationError({"detail": why})
            _give(row, begins, by)
            mail_to(row, row.asker, Delivery.ANSWERED, begins)
        else:
            row.state, row.answered_at = HandOver.DECLINED, timezone.now()
            row.save()
            _log(row.team, "hand_over", _line(row), "Declined", by)
            mail_to(row, row.asker, Delivery.ANSWERED)
    return row


def withdraw(row) -> None:
    with transaction.atomic():
        locked(row.team_id, minute(timezone.now()))
        withdraw_rows(HandOver.objects.filter(pk=row.pk, state=HandOver.OPEN))


def open_rows(rows, now) -> list:
    """Those of ``rows`` that still hold."""
    rows = list(rows.filter(state=HandOver.OPEN, end__gt=now).select_related(
        "team__tenant", "asker__user__profile", "contact__user__profile").order_by("start", "pk"))
    teams = {r.team_id: r.team for r in rows}
    looks = {pk: look(t, minute(now), max(r.start for r in rows if r.team_id == pk))
             for pk, t in teams.items()}
    return [r for r in rows if holds(r, looks[r.team_id])]


# ─── every minute ────────────────────────────────────────────────────────────

def end_over(now) -> int:
    """End the requests that no longer hold. One that ended stays so, also when
    the plan is changed back."""
    n, by_team = 0, defaultdict(list)
    for pk, team in HandOver.objects.filter(state=HandOver.OPEN).values_list("pk", "team"):
        by_team[team].append(pk)
    for team, ids in by_team.items():
        try:
            with transaction.atomic():
                rows = HandOver.objects.filter(pk__in=ids, state=HandOver.OPEN)
                far = rows.order_by("-start").values_list("start", flat=True).first()
                seen = locked(team, minute(now), far)
                for row in rows.select_related("contact__user"):
                    if not holds(row, seen):
                        n += HandOver.objects.filter(pk=row.pk).update(
                            state=HandOver.ENDED, updated_at=now)
        except Exception:  # noqa: BLE001 - one team must not stop the others
            log.exception("hand-overs of on-call team %s", team)
    return n


def heard_of(teams, since) -> dict:
    """``{(team, contact, moment): [when]}``: who was told, or decided
    themselves, that something begins or ends for them at ``moment``."""
    out = defaultdict(list)
    for d in Delivery.objects.filter(team__in=teams, hand_over__isnull=False,
                                     turn_at__isnull=False, created_at__gte=since):
        out[d.team_id, d.contact_id, d.turn_at].append(d.created_at)
    for row in HandOver.objects.filter(
            team__in=teams, state__in=[HandOver.ACCEPTED, HandOver.AWAY, HandOver.BACK],
            updated_at__gte=since):
        if row.state == HandOver.ACCEPTED:
            begins = max(row.start, minute(row.answered_at))
            for who in (row.asker_id, row.contact_id):
                out[row.team_id, who, begins].append(row.answered_at)
            continue
        out[row.team_id, row.asker_id, row.start].append(row.created_at)
        if row.answered_at:
            out[row.team_id, row.asker_id, minute(row.answered_at)].append(row.answered_at)
    return out


def still_worth(rows) -> list:
    """``rows`` without the mails about what is over meanwhile."""
    def over(d) -> bool:
        row = d.hand_over
        return row is None or d.reason == Delivery.ASKED and row.state != HandOver.OPEN or (
            d.reason == Delivery.AWAY and (row.state != HandOver.AWAY or row.absence is None))

    old = [d for d in rows if d.reason in MAILS and over(d)]
    if old:
        Delivery.objects.filter(pk__in=[d.pk for d in old]).update(
            status=Delivery.SKIPPED, error="Not sent: it is over.")
    return [d for d in rows if d not in old]
