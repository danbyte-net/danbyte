"""Write down who was on call, every minute, so the past stays as it was.

Each run continues where the last one stopped: it asks the rules for the time
since then, and makes the newest row longer when the answer is still the same.
A run that comes late leaves no hole, and one that comes twice finds nothing to
do.
"""
from __future__ import annotations

import datetime as dt
import logging

from django.db import transaction
from django.utils import timezone

from core.models import Tenant
from core.tenant_lock import leave_out

from . import handover, roster
from . import schedule as sc
from .models import OnCallTeam, OnCallTurn

logger = logging.getLogger(__name__)

#: After a longer stop than this, the time before is left to the rules.
CATCH_UP = dt.timedelta(days=31)


def record(now: dt.datetime | None = None) -> dict:
    now = (now or timezone.now()).replace(second=0, microsecond=0)
    done = {"teams": 0, "changes": 0, "failed": 0}
    tenants = leave_out(Tenant.objects.filter(
        is_active=True, pk__in=OnCallTeam.objects.values("tenant")), "pk")
    for tenant in tenants:
        try:
            teams, changes = _record(tenant, now)
        except Exception:  # noqa: BLE001 - one tenant must not stop the others
            logger.exception("on-call turns of tenant %s", tenant.pk)
            done["failed"] += 1
            continue
        done["teams"] += teams
        done["changes"] += changes
    handover.end_over(now)
    return done


@transaction.atomic
def _record(tenant, now) -> tuple[int, int]:
    # The rows are the lock: a second worker waits for nothing, and leaves these
    # teams to the first. A team somebody is saving is written a minute later.
    teams = list(OnCallTeam.objects.select_for_update(
        skip_locked=True, no_key=True, of=("self",)).filter(tenant=tenant).select_related("tenant"))
    if not teams:
        return 0, 0
    last = {t.team_id: t for t in OnCallTurn.objects.filter(team__in=[t.pk for t in teams])
            .order_by("team_id", "-start").distinct("team_id")}
    since = {t.pk: max(last[t.pk].end if t.pk in last else t.created_at, now - CATCH_UP)
             for t in teams}
    due = [t for t in teams if since[t.pk] < now]
    if not due:
        return len(teams), 0
    rules = roster.load(due, min(since[t.pk] for t in due), now)
    new, longer = [], []
    for team in due:
        for span in rules.rules[team.pk].spans(since[team.pk], now):
            row = last.get(team.pk)
            if row is not None and row.end == span.start and _answer(row) == span.answer:
                row.end = span.end
                if not row._state.adding:
                    longer.append(row)
                continue
            last[team.pk] = row = _row(team, span, rules.contacts)
            new.append(row)
    OnCallTurn.objects.bulk_update(longer, ["end"])
    OnCallTurn.objects.bulk_create(new)
    return len(teams), len(new)


def _answer(row) -> tuple:
    return (row.state, row.contact_id, row.source or None, row.reason or None, row.shift_id,
            row.instead_of_id, row.rotation)


def _row(team, span: sc.Span, contacts) -> OnCallTurn:
    def name(pk):
        return contacts[pk].name if pk in contacts else ""

    return OnCallTurn(
        tenant_id=team.tenant_id, team=team, start=span.start, end=span.end, state=span.state,
        contact_id=span.contact, contact_name=name(span.contact), source=span.source or "",
        reason=span.reason or "", shift_id=span.shift, instead_of_id=span.instead_of,
        instead_of_name=name(span.instead_of), rotation=span.rotation)
