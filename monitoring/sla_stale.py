"""Agreements from before 0.22 change over to *down for long counts as down*.

Stale used to count as not measured by default, as if a probe had gone blind. It
is a host that failed its checks for long, so it counts as down now. An
agreement that had the old default finishes the period it is in and changes with
the next one; a rolling one has no next period and changes at once. The upgrade
sets ``SlaAgreement.stale_down_from`` to that moment and :func:`switch` does the
rest, as a new revision of the rules, so closed and frozen periods keep theirs.

Until then the agreement's page and an upgrade note have both figures. A rule
somebody chose since is left alone: choosing clears ``stale_down_from``.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone

FIELD = "count_stale_as"
#: How long a rolling agreement's page says that it changed, and from what.
SAID_FOR = timedelta(days=30)


def pending(agreement) -> bool:
    return agreement.stale_down_from is not None and agreement.count_stale_as != "down"


def new_rules(rules: dict) -> dict:
    return {**rules, FIELD: "down"}


def switch(agreement, now) -> bool:
    """Change the rule when its moment has come. True when it did."""
    from .models import SlaAgreement, SlaAgreementRevision

    if not pending(agreement) or agreement.stale_down_from > now:
        return False
    with transaction.atomic():
        row = SlaAgreement.objects.select_for_update().get(pk=agreement.pk)
        if not pending(row):
            agreement.refresh_from_db()
            return False
        # The periods that ran under it name this revision; without the row
        # they would be read under the new rules.
        SlaAgreementRevision.objects.get_or_create(
            agreement=row, number=row.revision, defaults={"rules": row.rules()})
        if row.period.startswith("rolling_"):
            row.stale_switched = {"at": now.isoformat(), **_rolling_figures(row, now)}
        row.count_stale_as = "down"
        row.stale_down_from = None
        row.revision += 1
        row.save(update_fields=[
            FIELD, "stale_down_from", "stale_switched", "revision", "updated_at"])
        SlaAgreementRevision.objects.create(
            agreement=row, number=row.revision, rules=row.rules())
    agreement.refresh_from_db()
    return True


def _rolling_figures(agreement, now) -> dict:
    from . import sla

    _key, start, end = sla.period_for(agreement, now)
    before = sla.compute(agreement, start, end, now=now)
    after = compare(agreement, start, end, before, now)
    was = before["figures"].get("availability")
    return {"before": was, "after": after["availability"] if after else was}


def compare(agreement, start, end, data: dict, now) -> dict | None:
    """The running period's figure under the new rule, for ``data`` computed
    under the old one. None when nothing was down for long: they are the same,
    and it is not worked out twice."""
    from . import sla

    if not data["stale"]:
        return None
    figures = sla.compute(
        agreement, start, end, rules=new_rules(agreement.rules()), now=now)["figures"]
    return {k: figures.get(k) for k in ("availability", "state")}


def told(agreement, result, whole: bool) -> dict | None:
    """What the agreement's page says about it. ``whole``: the reader sees every
    member; the figures are of all of them."""
    if pending(agreement):
        figures = result.figures if result is not None and whole else {}
        after = figures.get("stale_down")
        now = figures.get("availability")
        return {"from": agreement.stale_down_from, "now": now,
                "then": after["availability"] if after else now, "done": False}
    done = agreement.stale_switched or {}
    if done and timezone.now() - datetime.fromisoformat(done["at"]) < SAID_FOR:
        return {"from": done["at"], "now": done.get("before") if whole else None,
                "then": done.get("after") if whole else None, "done": True}
    return None


def differing() -> list[dict]:
    """The agreements whose figure changes with the rule, for the upgrade note."""
    from .models import SlaAgreement, SlaPeriodResult

    out = []
    waiting = SlaAgreement.objects.filter(
        status="active", stale_down_from__isnull=False).select_related("tenant")
    results = {r.agreement_id: r for r in SlaPeriodResult.objects.filter(
        agreement__in=waiting, state="open").order_by("period_start")}
    done = SlaAgreement.objects.filter(
        status="active").exclude(stale_switched={}).select_related("tenant")
    for agreement in [*waiting, *done]:
        said = told(agreement, results.get(agreement.pk), True)
        if said is None or said["now"] is None or said["now"] == said["then"]:
            continue
        out.append({"page": f"/monitoring/sla/{agreement.pk}", "label": (
            f"{agreement.name} ({agreement.tenant.name}): "
            f"{_pct(said['now'])} before, {_pct(said['then'])} now" if said["done"] else
            f"{agreement.name} ({agreement.tenant.name}): {_pct(said['now'])} this period, "
            f"{_pct(said['then'])} with the new rule")})
    return out


def _pct(value) -> str:
    return "-" if value is None else f"{value:.2f}%"
