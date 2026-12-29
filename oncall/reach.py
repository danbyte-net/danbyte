"""Whether alerts reach the people of a team, and a test mail to one of them.

Each reason has a ``code``. One that ``blocks`` keeps every alert from the person
until somebody mends it. The others only say why an alert would not go to them
at this moment. No personal setting turns off the mails about alerts, so none is
among the reasons.
"""
from __future__ import annotations

import datetime as dt
from functools import cached_property

from django.db import transaction
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from api.contact_people import display_name
from auth_api import rbac
from auth_api.people_scope import for_viewer

from . import roster, steps
from . import schedule as sc
from .models import AlertDelivery as Delivery
from .models import OnCallTeam
from .takeover import people

#: One test to the same person in this time, and so many of a team.
TEST_EVERY, AT_ONCE = dt.timedelta(minutes=1), 5

NO_SERVER, NO_CHANNEL = "no_server", "no_channel"
OFF_HOURS, NOT_NOW = "off_hours", "not_now"


class Look:
    """One team at one moment, as its alerts see it."""

    def __init__(self, team, now, request):
        self.team, self.now = team, now
        self.book = roster.load([team], now - sc.LOOK, now + sc.LOOK)
        self.rules = self.book.rules[team.pk]
        self.span = self.rules.at(now)[0]
        #: ``(contact id, reason)`` of whoever gets an alert now, or None.
        self.first = steps.who_now(team, self.rules, self.span, now)
        mail_on = steps.mail_on(team.tenant_id)
        self.no_mail = NO_SERVER if not mail_on else NO_CHANNEL if not steps.teams_with_mail(
            team.tenant_id).filter(pk=team.pk).exists() else ""
        # Time away has a right of its own.
        self.sees_away = rbac.has_action(request.user, team.tenant, "oncallabsence", "view")

    def people(self) -> list:
        found = (self.book.contacts.get(pk) for pk in people(self.team, self.rules, self.now))
        return sorted((c for c in found if c), key=lambda c: (c.name.lower(), str(c.pk)))

    def role(self, contact) -> str:
        """The part they have in the steps of an alert that opens now."""
        if self.first and self.first[0] == contact.pk:
            return "first"
        if self.span.state != sc.OFF_HOURS and self.rules.standby(self.now) == contact.pk:
            return "standby"
        if not self.team.skip_second and (
                contact.pk == self.rules.here(self.team.second_id, self.now)):
            return "second"
        last = self.rules.last_resort(self.team.fallback_id, self.now)
        return "fallback" if contact.pk == last else ""

    @cached_property
    def _turns(self) -> dict:
        """The start of the next turn of each person, as far as it is planned."""
        out: dict = {}
        for s in self.rules.spans(self.now, self.now + sc.LOOK):
            if s.state == sc.ON:
                out.setdefault(s.contact, s.start)
        return out

    def reasons(self, contact) -> list[dict]:
        """Why an alert would not reach them now, the ones that block first."""
        lost = roster.unreachable(contact)
        out = [{"code": code, "blocks": True, "until": None}
               for code in (self.no_mail, lost) if code]

        def tell(code, until):
            out.append({"code": code, "blocks": False, "until": until})

        away = self.rules.away_until(contact.pk, self.now) if self.sees_away else None
        if away is not None:
            tell(sc.AWAY, away)
        elif self.role(contact) == "first" or (lost and self.span.contact == contact.pk):
            pass  # their turn
        elif self.span.state == sc.OFF_HOURS:
            # Hours that don't come in the time looked at have no moment.
            tell(OFF_HOURS, self.span.end if self.span.end < self.now + sc.LOOK else None)
        else:
            tell(NOT_NOW, self._turns.get(contact.pk))
        return out


def listed(request, team) -> Response:
    look = Look(team, timezone.now(), request)
    return Response({"people": [{
        **roster.person(c), "role": look.role(c), "reasons": look.reasons(c),
    } for c in look.people()]})


def _picked(look, raw):
    """The person that was asked for, or whoever gets an alert now."""
    if raw is None:
        return look.first and look.book.contacts.get(look.first[0])
    try:
        pk = serializers.UUIDField().run_validation(raw)
    except serializers.ValidationError as err:
        raise ValidationError({"contact_id": err.detail}) from None
    found = next((c for c in look.people() if c.pk == pk), None)
    if found is None:
        # The same for somebody who doesn't exist: a test tells nothing of others.
        raise ValidationError({"contact_id": "Choose somebody of this team."})
    return found


def _sender(request, contact) -> str:
    """The name of whoever sends it, unless the reader may not see them."""
    if contact.user_id is None:
        return display_name(request.user)
    return for_viewer(contact.user, contact.tenant).name(request.user)


def send_test(request, team) -> Response:
    """The team may already be read by ``change``; its row is locked only to
    count, not while the mail is sent."""
    from .mail import compose_test, send

    now = timezone.now()
    look = Look(team, now, request)
    contact = _picked(look, request.data.get("contact_id"))
    row = Delivery(tenant_id=team.tenant_id, team=team, reason=Delivery.TEST, claimed_at=now,
                   created_at=now, status=Delivery.SENDING, tries=1)
    if contact is not None:
        row.contact, row.contact_name, row.address = contact, contact.name, contact.email
    why = contact and roster.unreachable(contact)
    if contact is None and look.first is None:
        row.status = Delivery.SKIPPED
        row.error = "Nobody is asked now. The team waits until its hours start."
    elif contact is None:
        row.status, row.error = Delivery.SKIPPED, "The team has no fallback."
    elif look.no_mail == NO_SERVER:
        row.status, row.error = Delivery.FAILED, steps.why_no_mail(team.tenant_id)
    elif why:
        row.status, row.error = Delivery.SKIPPED, steps.WHY_NOT[why]
    with transaction.atomic():
        OnCallTeam.objects.select_for_update().get(pk=team.pk)
        lately = list(Delivery.objects.filter(
            team=team, reason=Delivery.TEST, created_at__gt=now - TEST_EVERY,
        ).values_list("contact", flat=True))
        if row.contact_id in lately:
            return Response({"detail": "One test a minute to the same person. Try again in a "
                                       "moment."}, status=429)
        if len(lately) >= AT_ONCE:
            return Response({"detail": f"At most {AT_ONCE} tests a minute. Try again in a "
                                       "moment."}, status=429)
        row.save()
    if row.status == Delivery.SENDING:
        try:
            send(compose_test(team, contact, _sender(request, contact)), contact)
        except Exception as exc:  # noqa: BLE001 - the answer says what went wrong
            steps.log.warning("on-call test mail of team %s failed: %s", team.pk, exc)
            row.status, row.error = Delivery.FAILED, steps.error_text(exc)
        else:
            row.status, row.sent_at = Delivery.SENT, timezone.now()
        row.save(update_fields=["status", "error", "sent_at"])
    return Response({
        "contact": contact and {"id": str(contact.pk), "name": contact.name},
        "address": row.address, "status": row.status, "error": row.error,
        "reason": look.first[1] if contact and look.first and look.first[0] == contact.pk else "",
        "reasons": look.reasons(contact) if contact else [],
    })
