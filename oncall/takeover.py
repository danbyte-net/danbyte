"""Somebody else is on call from now on: take over, and give it back.

A take-over is a cover (:class:`oncall.models.OnCallShift`) that starts now, so
the calendar, the past and the alerts need to know nothing new. What is special
is who may do it: people of the team for themselves, until the turn is over.
Anything more takes the right to change the team.
"""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, replace

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from api.models import Contact
from audit.bulk import log_field_change

from . import roster
from . import schedule as sc
from .models import AlertDelivery, OnCallShift, OnCallTeam

#: How long somebody may take over when nobody comes after the turn.
LONGEST = dt.timedelta(days=7)
NOT_REACHED = {sc.ACCOUNT_OFF: "{} can't be reached: the account is turned off.",
               sc.NO_ACCESS: "{} can't be reached: the account may not open this tenant.",
               sc.NO_EMAIL: "{} can't be reached: no email address."}


@dataclass(frozen=True)
class Viewer:
    """Who asks: their own contact, and the teams they may change."""

    contact: object = None
    changes: frozenset = frozenset()

    def may(self, team, rules, span, under, now) -> dict:
        """``under`` is who would be on call without the cover, if there is one."""
        change = team.pk in self.changes
        me = self.contact
        mine = me is not None and span.state == sc.ON and span.contact == me
        return {
            "can_take_over": span.state != sc.OFF_HOURS and (
                change or me is not None and me != span.contact and me in people(team, rules, now)
                and not rules.is_away(me, now)),
            "can_give_back": span.source == sc.COVER and (
                change or me is not None and me in (span.contact, under)),
            # With the right to change the team, taking over does it.
            "can_hand_over": mine and not change,
            "can_step_away": mine and team.self_away,
        }


def viewer(request, teams) -> Viewer:
    from .api import teams_of

    teams = list(teams)
    if not teams:
        return Viewer()
    return Viewer(
        Contact.objects.filter(tenant=teams[0].tenant_id, user=request.user)
        .values_list("pk", flat=True).first(),
        frozenset(teams_of(request, "change").filter(
            pk__in=[t.pk for t in teams]).values_list("pk", flat=True)))


def people(team, rules, now) -> set:
    """Everybody the team has from now on."""
    ahead = replace(rules, shifts=tuple(s for s in rules.shifts if s.end > now))
    return ahead.part_of(now, team.fallback_id, team.second_id)


def without(rules, shift, now) -> sc.Span:
    """What would hold now if there were no such shift."""
    left = replace(rules, shifts=tuple(s for s in rules.shifts if s.id != shift))
    return left.spans(now, now + dt.timedelta(minutes=1))[0]


def _locked(team, now) -> tuple:
    """Two people who press at once come one after the other."""
    OnCallTeam.objects.select_for_update(no_key=True).get(pk=team.pk)
    book = roster.load([team], now - sc.LOOK, now + sc.LOOK)
    return book, book.rules[team.pk]


def cover(team, contact, start, end, note="") -> OnCallShift:
    """``contact`` is on call instead of whoever the plan says."""
    return OnCallShift.objects.create(
        tenant_id=team.tenant_id, team=team, contact=contact, start=start, end=end,
        is_cover=True, note=note)


def _tell(team, contacts, actor, now) -> None:
    """A mail to those it concerns, but for whoever did it."""
    from .steps import mail_on, teams_with_mail

    if not mail_on(team.tenant_id) or not teams_with_mail(team.tenant_id).filter(
            pk=team.pk).exists():
        return
    told = {c.pk: c for c in contacts if c is not None and c.user_id != actor.pk}
    AlertDelivery.objects.bulk_create([AlertDelivery(
        tenant_id=team.tenant_id, team=team, contact=c, contact_name=c.name, address=c.email,
        reason=AlertDelivery.CHANGED, turn_at=now) for c in told.values()])


def take_over(request, team, line, *, contact=None, until=None, note="", instead_of=None):
    """``contact`` None is the caller. ``instead_of`` is who the caller saw on
    call: somebody else by now is an error, not a surprise."""
    real = timezone.now()
    now = real.replace(second=0, microsecond=0)
    with transaction.atomic():
        book, rules = _locked(team, now)
        span, ends, after = rules.at(now)
        who = viewer(request, [team])
        change = team.pk in who.changes
        me = contact is None or contact.pk == who.contact
        if contact is None:
            if who.contact is None:
                raise PermissionDenied("You are not in this team.")
            contact = Contact.objects.select_related("user").get(pk=who.contact)
        if not change and not (me and contact.pk in people(team, rules, now)):
            raise PermissionDenied(
                "You are not in this team." if me else "You can only take over yourself.")
        if span.state == sc.OFF_HOURS:
            raise ValidationError({"detail": "The team is outside its hours. Nobody is on call now."})
        held = span.contact if span.state == sc.ON else None
        if instead_of is not None and instead_of != held:
            name = book.contacts[held].name if held else "Nobody"
            raise ValidationError({"detail": f"{name} is on call now. Look again."})
        if contact.pk == held:
            raise ValidationError({"contact_id": f"{contact.name} is on call already."})
        if why := roster.unreachable(contact):
            raise ValidationError({"contact_id": NOT_REACHED[why].format(contact.name)})
        if rules.is_away(contact.pk, now):
            raise ValidationError({"contact_id": f"{contact.name} is away now."})
        turn_end = after.start if after else span.end if ends else None
        until = until or turn_end
        if until is None:
            raise ValidationError({"until": "Choose until when."})
        until = until.replace(second=0, microsecond=0)
        if until <= now:
            raise ValidationError({"until": "Choose a time that is still to come."})
        if not change and until > (turn_end or now + LONGEST):
            raise ValidationError({"until": "You can take over until this turn ends. For longer, "
                                            "ask somebody who may change the team."})
        shift = cover(team, contact, now, until, note)
        log_field_change(team, "shift", None, line(shift))
        _tell(team, [contact, book.contacts.get(held)], request.user, real)
    return shift


def give_back(request, team, line) -> None:
    """End the cover that holds now. The plan counts again."""
    real = timezone.now()
    now = real.replace(second=0, microsecond=0)
    with transaction.atomic():
        book, rules = _locked(team, now)
        span, _, _ = rules.at(now)
        if span.source != sc.COVER:
            raise ValidationError({"detail": "Nobody has taken over now. Look again."})
        under = without(rules, span.shift, now)
        if not viewer(request, [team]).may(team, rules, span, under.contact, now)["can_give_back"]:
            raise PermissionDenied("You may not end this cover.")
        shift = OnCallShift.objects.select_related("contact").get(pk=span.shift)
        old = line(shift)
        if shift.start >= now:
            shift.delete()
            log_field_change(team, "shift", old, None)
        else:
            shift.end = now
            shift.save()
            log_field_change(team, "shift", old, line(shift))
        _tell(team, [book.contacts.get(span.contact), book.contacts.get(under.contact)],
              request.user, real)
