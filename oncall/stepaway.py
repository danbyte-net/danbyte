"""Somebody says that they can't be on call, in a team that allows it
(``OnCallTeam.self_away``). It counts at once: nobody has to say yes first.

It is time away (:class:`oncall.models.OnCallAbsence`) for this team alone, with
``skip_next``: the standby stands in, or else alerts go to the fallback. The next
in the rotation gets no turn from it. The :class:`~oncall.models.OnCallHandOver`
beside it is for the mails and for coming back.

Why somebody is away is never asked, and never said.

docs/architecture/on-call.md#step-away
"""
from __future__ import annotations

import datetime as dt
from dataclasses import replace

from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from . import handover, roster, steps, workday
from . import schedule as sc
from .handover import minute
from .models import AlertDelivery as Delivery
from .models import OnCallAbsence
from .models import OnCallHandOver as HandOver

#: How long after it somebody who is only told still gets the mail.
TELL = dt.timedelta(days=9)


# ─── who gets the alerts ─────────────────────────────────────────────────────

def instead(team, before, after, who, start, end) -> list[dict]:
    """Who gets the alerts in the time ``who`` had by ``before``, by ``after``.
    ``problem`` is why they can't be reached."""
    out: list[dict] = []
    for was in before.spans(start, end):
        if was.state != sc.ON or was.contact != who:
            continue
        for s in after.spans(was.start, was.end):
            if s.state == sc.ON:
                contact, problem = s.contact, ""
                role = "standby" if after.standby(s.start) == contact else "cover"
            else:
                contact, reason = steps.who_now(team, after, s, s.start)
                role = "standby" if reason == Delivery.STANDBY else "fallback"
                problem = after.unreachable.get(contact) or (sc.AWAY if any(
                    a.contact == contact and a.start < s.end and a.end > s.start
                    for a in after.absences) else "")
            row = {"contact": contact, "role": role, "problem": problem,
                   "start": s.start, "end": s.end}
            last = out[-1] if out else None
            if last and all(last[k] == row[k] for k in ("contact", "role", "problem")):
                last["end"] = s.end
            else:
                out.append(row)
    return out


def _until(turn, until, now) -> dt.datetime:
    if until is None:
        return turn.until
    until = minute(until)
    if until <= max(turn.start, now):
        raise ValidationError({"until": "Choose a time after the start."})
    if until > turn.start + sc.LOOK:
        raise ValidationError({"until": f"At most {sc.LOOK.days} days."})
    return until


def _load(team, start, end):
    """The rules for all of a time away."""
    book = roster.load([team], start, end + dt.timedelta(minutes=1))
    return book, book.rules[team.pk]


def _away(rules, who, start, end, now):
    return replace(rules, absences=(
        *rules.absences, sc.Absence(who, start, end, made=now, skip_next=True)))


def offer(seen, me, turn, until=None) -> dict:
    """The part of the form about being away, before anything is done."""
    if not seen.team.self_away:
        return {"can_step_away": False, "instead": []}
    end = _until(turn, until, seen.now)
    book, rules = _load(seen.team, turn.start, end)
    return {"can_step_away": True, "instead": [
        {**row, "contact": book.person(row["contact"])} for row in instead(
            seen.team, rules, _away(rules, me.pk, turn.start, end, timezone.now()),
            me.pk, turn.start, end)]}


# ─── away, and back ──────────────────────────────────────────────────────────

def step_away(request, team, *, at=None, until=None, note="") -> HandOver:
    real = timezone.now()
    now = minute(real)
    with transaction.atomic():
        seen = handover.locked(team.pk, now, at and min(at, now + handover.AHEAD))
        team = seen.team
        if not team.self_away:
            raise PermissionDenied("This team doesn't have this turned on.")
        me, turn = handover.own_turn(request, seen, at)
        end = _until(turn, until, now)
        handover.withdraw_rows(handover.open_of(me, team, turn.start, end))
        book, rules = _load(team, turn.start, end)
        absence = OnCallAbsence.objects.create(
            tenant_id=team.tenant_id, team=team, contact=me, start=turn.start, end=end, note=note,
            skip_next=True)
        row = HandOver.objects.create(
            tenant_id=team.tenant_id, team=team, asker=me, absence=absence, start=turn.start,
            end=end, note=note, state=HandOver.AWAY)
        takers: dict = {}
        for r in instead(team, rules, _away(rules, me.pk, turn.start, end, real), me.pk,
                         turn.start, end):
            takers.setdefault(r["contact"], r["start"])
        with steps._locked(team.tenant_id):
            for pk, start in takers.items():
                contact = book.contacts.get(pk)
                if contact and pk != me.pk and not roster.unreachable(contact):
                    handover.mail_to(row, contact, Delivery.AWAY, start)
        first = next(iter(takers), None)
        if turn.start <= now and first and first != me.pk:
            steps.ask_now(team, first, now)
    return row


def come_back(pk) -> HandOver:
    """The caller has made sure that it is their own."""
    real = timezone.now()
    now = minute(real)
    with transaction.atomic():
        team = HandOver.objects.filter(pk=pk).values_list("team", flat=True).first()
        if team is None:
            raise NotFound()
        seen = handover.locked(team, now)
        row = HandOver.objects.select_related(
            "asker__user__profile", "absence__contact").filter(pk=pk).first()
        if row is None or row.state != HandOver.AWAY or not row.absence or row.absence.end <= now:
            raise ValidationError({"detail": "This time away is over."})
        row.team, absence, began = seen.team, row.absence, row.absence.start < now
        if began:
            absence.end = now
            absence.save()
        else:
            row.absence = None
            absence.delete()
        with steps._locked(row.tenant_id):
            row.state, row.answered_at = HandOver.BACK, real
            row.save()
            mails = Delivery.objects.filter(hand_over=row, reason=Delivery.AWAY)
            mails.filter(status=Delivery.QUEUED).update(
                status=Delivery.SKIPPED, error="Not sent: it is over.")
            # The others hear of it in their working hours: tell_others().
            for d in _told(mails).filter(turn_at__isnull=False).select_related("contact"):
                handover.mail_to(row, d.contact, Delivery.BACK, now if began else None)
    return row


def _told(mails):
    return mails.filter(status__in=[Delivery.SENDING, Delivery.SENT], contact__isnull=False)


def away_rows(rows, now) -> list:
    """The time away of ``rows`` that isn't over."""
    return list(rows.filter(state=HandOver.AWAY, absence__end__gt=now).select_related(
        "team", "absence", "asker__user__profile").order_by("absence__start", "pk"))


# ─── the mails ───────────────────────────────────────────────────────────────

def recent(now):
    """What people may still have to be told of."""
    return HandOver.objects.filter(updated_at__gt=now - TELL).filter(
        Q(state=HandOver.AWAY, absence__end__gt=now) | Q(state=HandOver.BACK))


def tell_others(tenant_id, now) -> None:
    """Queue the mails to those of the team who don't get the alerts: that
    somebody is away, or is back when they were told of it. When they are at
    work, as :mod:`oncall.workday` says."""
    with steps._locked(tenant_id):
        rows = list(recent(now).filter(tenant=tenant_id).select_related(
            "team__tenant", "team__holiday_calendar", "absence"))
        for row in rows:
            seen = handover.look(row.team, minute(now))
            zone, holiday = seen.book.zones[row.team_id], workday.holidays(row.team.holiday_calendar)
            mails = Delivery.objects.filter(hand_over=row)
            if row.state == HandOver.AWAY:
                reason, since = Delivery.AWAY, row.created_at
                whom = [seen.book.contacts.get(pk) for pk in seen.people() - {row.asker_id}]
            else:
                reason, since = Delivery.BACK, row.answered_at
                whom = [d.contact for d in _told(mails.filter(
                    reason=Delivery.AWAY)).select_related("contact__user__profile")]
            had = set(mails.filter(reason=reason).values_list("contact", flat=True))
            for contact in whom:
                if contact is None or contact.pk in had or roster.unreachable(contact):
                    continue
                hours = workday.hours_of(contact, zone)
                if workday.at_work(hours, since, holiday) <= now and (
                        workday.at_work(hours, now, holiday) == now):
                    handover.mail_to(row, contact, reason)


def facts(row, now) -> dict:
    """What a mail that somebody is away says: who gets the alerts from now on,
    by the plan as it is."""
    absence = row.absence
    start = max(absence.start, minute(now))
    if absence.end <= start:
        return {"start": absence.start, "end": absence.end, "instead": []}
    book, rules = _load(row.team, start, absence.end)
    before = replace(rules, absences=tuple(a for a in rules.absences if a.id != absence.pk))
    return {"start": absence.start, "end": absence.end, "instead": [
        {**r, "contact": str(r["contact"]), "name": getattr(
            book.contacts.get(r["contact"]), "name", "")}
        for r in instead(row.team, before, rules, row.asker_id, start, absence.end)]}
