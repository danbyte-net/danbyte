"""SLA templates: compare an agreement with its template, and sync it.

A sync copies the template's rules into the agreement. When that changes a
rule, the agreement gets a new revision exactly as an edit would: the
running period follows the new rules at once, and closed and frozen periods
keep the revision they ran under (monitoring.sla.rules_for).
"""
from __future__ import annotations

from django.db import transaction

#: The template fields that are money.
CREDIT_FIELDS = ("credit_tiers", "period_fee", "currency")


def differs(agreement, template) -> list[str]:
    """The template fields whose value on the agreement is not the template's. A
    rule that changes by itself with the next period is no difference."""
    from .sla_stale import FIELD, pending

    soon = FIELD if pending(agreement) and template.count_stale_as == "down" else None
    return [f for f in template.FIELDS
            if f != soon and getattr(agreement, f) != getattr(template, f)]


def _percent(v) -> str:
    """99.20%, and the third decimal only where it says something."""
    if v is None:
        return "None"
    return f"{float(v):.3f}".removesuffix("0") + "%"


def _hours(v) -> str:
    if not v:
        return "Around the clock"
    days = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
    runs: list = []         # [first day, last day, spans]: Mon-Fri 08:00-17:00
    for day in days:
        spans = ", ".join(f"{a}-{b}" for a, b in v.get(day) or [])
        if runs and runs[-1][2] == spans and days.index(runs[-1][1]) == days.index(day) - 1:
            runs[-1][1] = day
        else:
            runs.append([day, day, spans])
    return "; ".join(
        f"{a.title()}{'' if a == b else f'-{b.title()}'} {spans}" for a, b, spans in runs if spans
    ) or "Closed"


def _objective(o) -> str:
    under = f"{o.get('target_pct', 0):g}% under {o.get('threshold_ms')} ms"
    kind = str(o.get("kind") or "")
    return f"{kind.upper()} {under}" if kind else under


def shown(row, field: str) -> str:
    """A rule's value as a person reads it."""
    v = getattr(row, field)
    if field in ("target_pct", "warning_pct"):
        return _percent(v)
    if field == "holiday_calendar_id":
        return row.holiday_calendar.name if row.holiday_calendar_id else "None"
    if field == "service_hours":
        return _hours(v)
    if field == "min_outage_seconds":
        return f"{v} s"
    if field == "objectives":
        return ", ".join(_objective(o) for o in v) or "None"
    if field == "credit_tiers":
        return ", ".join(f"{t.get('credit_pct', 0):g}% below {t.get('below', 0):g}%" for t in v) or "None"
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if v in (None, ""):
        return "Install default" if field == "timezone" else "None"
    named = getattr(row, f"get_{field}_display", None)
    return str(named() if named else v)


def changes(agreement, template) -> list[dict]:
    """What a sync would change: ``[{field, here, template}]``, both values as
    they read."""
    return [{"field": f, "here": shown(agreement, f), "template": shown(template, f)}
            for f in differs(agreement, template)]


def apply_values(agreement, template, fields=None) -> None:
    for f in fields if fields is not None else template.FIELDS:
        setattr(agreement, f, getattr(template, f))


def sync(agreement, template, user=None) -> bool:
    """Copy the template into the agreement. True when a rule changed and a
    revision was written."""
    from .models import SlaAgreement, SlaAgreementRevision

    with transaction.atomic():
        a = SlaAgreement.objects.select_for_update().get(pk=agreement.pk)
        changed = differs(a, template)
        if not changed:
            return False
        before = a.rules()
        apply_values(a, template, changed)
        revised = a.rules() != before
        if revised:
            a.revision += 1
        a.save()
        if revised:
            SlaAgreementRevision.objects.create(
                agreement=a, number=a.revision, rules=a.rules(), created_by=user)
    agreement.refresh_from_db()
    return True
