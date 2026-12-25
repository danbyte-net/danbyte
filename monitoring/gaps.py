"""When nobody could look: time in which an engine or the scheduler was away.

No answer is not an answer. While an Outpost is unreachable, or the scheduler
stands still, a check's last status would count on as if it had been measured.
The time is written as a :class:`~monitoring.models.MonitoringGap` when it is
noticed and closed when the engine is back, and every figure reads it as *not
measured*: ``timeline.segments_for_pairs`` lays it over a check's segments, and
the stored rows are written from those.

What a gap takes from a check depends on the check. Its last answer stands until
it should have run again, and one missed turn is a late one: only from two on
nobody looked. So a daily check loses nothing in an evening's outage. An
administrator can mark a time by hand, for an Outpost that ran but was cut off
from its network; that takes all of it.

A gap belongs to an engine, and a check to the engine that runs it, since
``CheckState.engine_since``. When it moves, the gaps of its old engine come along
as rows of their own that name the checks (:func:`moved`).
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from django.db import IntegrityError, transaction
from django.db.models import Q

from core.tenant_lock import leave_out

log = logging.getLogger("monitoring.gaps")

#: The segment note, and what it reads as on a page: *Not measured*.
AWAY = "away"
#: The scheduler starts a round every minute; this much without one is a stop.
STOPPED = timedelta(minutes=3)


# ─── reading ────────────────────────────────────────────────────────────────


def overlapping(tenant_id, since, until) -> list:
    """The gaps that touch a window. Usually none, and then nothing more is asked."""
    from .models import MonitoringGap

    return list(
        MonitoringGap.objects.filter(
            Q(tenant_id=tenant_id) | Q(tenant__isnull=True), removed_at__isnull=True,
            starts_at__lt=until,
        ).filter(Q(ends_at__isnull=True) | Q(ends_at__gt=since)).order_by("starts_at"))


def lay_over(tenant_id, by_pair: dict, since, until) -> None:
    """Mark in ``{(ip, template): segments}`` the time nobody could look."""
    gaps = overlapping(tenant_id, since, until)
    if not gaps:
        return
    from .models import CheckState
    from .worker import _cfg, _load_settings

    cfg = _cfg(_load_settings([tenant_id]), tenant_id)
    states = CheckState.objects.filter(
        tenant_id=tenant_id, target_ip_id__in={ip for ip, _t in by_pair},
        template_id__in={t for _ip, t in by_pair},
    ).select_related("template", "assignment", "engine")
    named = [(gap, set(gap.states) if gap.states is not None else None) for gap in gaps]
    for state in states:
        segments = by_pair.get((str(state.target_ip_id), str(state.template_id)))
        if not segments:
            continue
        for gap, only in named:
            lost = _lost(state, gap, only, cfg, until)
            if lost is not None:
                segments = _cut(segments, *lost, gap.why)
        by_pair[(str(state.target_ip_id), str(state.template_id))] = segments


def _lost(state, gap, only, cfg, until):
    """``(from, to)`` that this gap takes from this check, or None."""
    from .engines import executing_engine
    from .models import MonitoringGap
    from .worker import effective_interval, turn_in

    start, end = gap.starts_at, gap.ends_at or until
    if only is not None:
        if state.pk not in only:
            return None
    else:
        engine = executing_engine(state)
        remote = engine is not None and engine.kind == engine.REMOTE
        if gap.kind == MonitoringGap.ENGINE:
            if engine is None or engine.pk != gap.engine_id:
                return None
        elif remote or (state.fast_owned and not gap.lane_too):
            # An Outpost keeps its own time, and so does the fast lane.
            return None
        if state.engine_since is not None:
            start = max(start, state.engine_since)
    back = (gap.answered or {}).get(str(state.pk))
    if back:
        # It went on probing and reported later: only what it had thrown away.
        end = min(end, datetime.fromisoformat(back))
    if not gap.by_hand:
        interval = effective_interval(state, cfg)
        if not interval:
            return None  # its own schedule is off: it is not waited for
        if state.fast_owned and state.interval_ms:
            interval = max(1, state.interval_ms // 1000)
        start += timedelta(seconds=turn_in(state, interval, start))
        if end - start <= timedelta(seconds=interval):
            return None
    return (start, end) if end > start else None


def _cut(segments, start, end, why) -> list[dict]:
    out = []
    laid = False
    for seg in segments:
        if seg["end"] <= start or seg["start"] >= end or seg.get("note"):
            out.append(seg)
            continue
        if seg["start"] < start:
            out.append({**seg, "end": start})
        lo, hi = max(seg["start"], start), min(seg["end"], end)
        if laid and out[-1].get("note") == AWAY and out[-1]["end"] == lo:
            out[-1] = {**out[-1], "end": hi}
        else:
            out.append({"start": lo, "end": hi, "status": "skipped", "note": AWAY, "why": why})
            laid = True
        if seg["end"] > end:
            out.append({**seg, "start": end})
    return out


# ─── writing ────────────────────────────────────────────────────────────────


def engines_away(away: dict, now) -> None:
    """``{engine: since}`` of the engines that are away now: open the gaps that
    are missing and close those of engines that are back. Compared with what is
    stored, so a restart in between loses nothing."""
    from .models import MonitoringGap

    still = {engine.pk: (engine, since) for engine, since in away.items()}
    for gap in MonitoringGap.objects.filter(
            kind=MonitoringGap.ENGINE, ends_at__isnull=True, by_hand=False, states__isnull=True):
        if still.pop(gap.engine_id, None) is None:
            _close(gap, now)
    for engine, since in still.values():
        try:
            with transaction.atomic():
                MonitoringGap.objects.bulk_create([MonitoringGap(
                    kind=MonitoringGap.ENGINE, tenant_id=engine.tenant_id, engine=engine,
                    name=engine.name, starts_at=min(since, now))])
        except IntegrityError:
            pass  # another round was first


def _close(gap, now) -> None:
    from .models import MonitoringGap

    # Written again as a whole: how much a check lost shows only at the end.
    MonitoringGap.objects.filter(pk=gap.pk).update(ends_at=now, rolled=False, rolled_to=None)


def after_a_stop(now) -> bool:
    """Called as a round begins: when the one before ended too long ago, nobody
    looked in between. True when that was so."""
    from core.models import ScheduledRun

    from .models import CheckResult, MonitoringGap

    last = ScheduledRun.objects.filter(
        name="dispatch", finished_at__isnull=False, started_at__lt=now,
    ).order_by("-started_at").values_list("finished_at", flat=True).first()
    if last is None or now - last <= STOPPED:
        return False
    # The fast lane is a service of its own. With a result from this server in
    # the middle of the stop it was running, and its checks were watched.
    ran = CheckResult.objects.filter(
        timestamp__gt=last + timedelta(minutes=1), timestamp__lt=now - timedelta(minutes=2),
        engine__isnull=True).exists()
    MonitoringGap.objects.bulk_create([MonitoringGap(
        kind=MonitoringGap.SERVER, starts_at=last, ends_at=now, lane_too=not ran)])
    log.warning("the scheduler stood still for %s", now - last)
    return True


def moved(states, now) -> None:
    """These checks (their old engine still on them) go to another engine now:
    keep what their old one missed."""
    from .engines import executing_engine
    from .models import MonitoringGap

    by_engine: dict = {}
    for state in states:
        engine = executing_engine(state)
        by_engine.setdefault((engine.pk if engine else None, state.engine_since), []).append(state)
    copies = []
    for (engine_id, since), group in by_engine.items():
        engine = group[0].engine if engine_id else None
        q = Q(kind=MonitoringGap.ENGINE, engine_id=engine_id) if engine_id else Q(pk__in=[])
        if engine is None or engine.kind != engine.REMOTE:
            q |= Q(kind=MonitoringGap.SERVER) & (
                Q(tenant__isnull=True) | Q(tenant_id=group[0].tenant_id))
        gaps = MonitoringGap.objects.filter(q, states__isnull=True, removed_at__isnull=True)
        if since is not None:
            gaps = gaps.filter(Q(ends_at__isnull=True) | Q(ends_at__gt=since))
        for gap in gaps:
            hit = [s for s in group if gap.kind == MonitoringGap.ENGINE
                   or not s.fast_owned or gap.lane_too]
            if hit:
                copies.append(MonitoringGap(
                    kind=gap.kind, tenant_id=group[0].tenant_id, name=gap.name, reason=gap.reason,
                    by_hand=gap.by_hand, starts_at=max(gap.starts_at, since or gap.starts_at),
                    ends_at=min(gap.ends_at or now, now), states=[s.pk for s in hit],
                    # Its hours are written already, except those of an open one.
                    rolled=gap.ends_at is not None))
    MonitoringGap.objects.bulk_create(copies)


def answered(engine, first_by_state: dict, now) -> None:
    """An Outpost that kept probing while it was cut off reports what it kept:
    ``{state id: first probe}``. From there on it was measured."""
    from .models import MonitoringGap

    earliest = min(first_by_state.values(), default=now)
    for gap in MonitoringGap.objects.filter(
            kind=MonitoringGap.ENGINE, engine=engine, by_hand=False, removed_at__isnull=True,
            starts_at__lt=now).filter(Q(ends_at__isnull=True) | Q(ends_at__gt=earliest)):
        new = {str(pk): at.isoformat() for pk, at in first_by_state.items()
               if at < (gap.ends_at or now) and str(pk) not in (gap.answered or {})}
        if new:
            MonitoringGap.objects.filter(pk=gap.pk).update(
                answered={**(gap.answered or {}), **new}, rolled=False, rolled_to=None)


# ─── the stored figures ─────────────────────────────────────────────────────

#: Hours of a gap written again per run: a stop of days is worked off in turns.
HOURS_PER_RUN = 48


def rewrite(now) -> int:
    """Write the stored hours and days of the gaps again that are new, closed,
    changed or taken away. A row is made from the raw results of its time, so
    only as far back as those are kept. Returns the rows written."""
    from django.conf import settings

    from core.models import Tenant

    from .models import CheckState, MonitoringGap
    from .rollups import DAY, HOUR, _floor, roll

    kept = _floor(now, DAY) - timedelta(
        days=max(0, min(int(settings.MONITORING_RESULT_RETENTION_DAYS), 28) - 1))
    written = 0
    for gap in MonitoringGap.objects.filter(rolled=False).order_by("starts_at")[:20]:
        end = min(gap.ends_at or now, now)
        at = max(gap.rolled_to or _floor(gap.starts_at, HOUR), kept)
        stop = min(at + HOURS_PER_RUN * HOUR, end)
        tenants = [gap.tenant_id] if gap.tenant_id else list(
            leave_out(Tenant.objects.all(), "pk").values_list("pk", flat=True))
        for tenant_id in tenants if stop > at else ():
            only = None
            if gap.states is not None:
                only = CheckState.objects.filter(pk__in=gap.states)
            elif gap.kind == MonitoringGap.ENGINE:
                only = CheckState.objects.filter(engine_id=gap.engine_id)
            written += roll(tenant_id, HOUR, at, stop, now=now, only=only)
            day = _floor(at, DAY)
            while day < min(stop, _floor(now, DAY)):
                written += roll(tenant_id, DAY, day, day + DAY, now=now, only=only)
                day += DAY
        if stop < end:
            MonitoringGap.objects.filter(pk=gap.pk).update(rolled_to=_floor(stop, HOUR))
        elif gap.removed_at is not None:
            MonitoringGap.objects.filter(pk=gap.pk).delete()
        else:
            # Only if nothing about it changed while this ran.
            MonitoringGap.objects.filter(
                pk=gap.pk, ends_at=gap.ends_at, answered=gap.answered,
                removed_at__isnull=True).update(rolled=True, rolled_to=None)
    return written
