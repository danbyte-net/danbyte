"""Figures over a window, read from the rollups.

Every page that shows availability, incidents or latency for more than one
check at a time - the checks list, the explore view, the latency page, and
later SLAs and dashboards - reads it from here, so they agree.

A window is the last N hours (hourly rows) or the last N days, day-aligned:
N-1 closed days from the daily rows plus today so far from the hourly rows.
Percentiles over a window are the sample-weighted mean of the buckets'
percentiles - close to, but not the same as, the percentile of every probe.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta

from django.db.models import F, Max, Q, Sum
from django.db.models.functions import Greatest
from django.utils import timezone

from .models import LATENCY_EDGES, CheckRollupDaily, CheckRollupHourly
from .rollups import DAY, HOUR, CountingRules, _floor, classify

#: The longest window the hourly rows can answer (they are kept 30 days).
MAX_HOURS = 48
MAX_DAYS = 366

_SECONDS = ("up_s", "down_s", "degraded_s", "stale_s", "unknown_s")


@dataclass(frozen=True)
class Window:
    since: datetime
    until: datetime
    #: (model, bucket >=, bucket <) - one or two slices of rollup rows.
    parts: tuple

    @property
    def daily(self) -> bool:
        return any(m is CheckRollupDaily for m, _a, _b in self.parts)


def window(*, days: int | None = None, hours: int | None = None, now=None) -> Window:
    """The rollup rows that cover the last ``hours`` or ``days``."""
    now = now or timezone.now()
    if hours:
        hours = max(1, min(int(hours), MAX_HOURS))
        since = _floor(now, HOUR) - timedelta(hours=hours - 1)
        return Window(since, now, ((CheckRollupHourly, since, now + HOUR),))
    days = max(1, min(int(days or 7), MAX_DAYS))
    today = _floor(now, DAY)
    since = today - timedelta(days=days - 1)
    parts = [(CheckRollupHourly, today, now + HOUR)]
    if days > 1:
        parts.insert(0, (CheckRollupDaily, since, today))
    return Window(since, now, tuple(parts))


#: The longest window a chart reads hour by hour; past it, a point a day.
CHART_HOURLY_MAX = 168


def chart_window(hours: int, now=None) -> Window:
    """The rollup rows behind a chart over the last ``hours``: the hourly
    rows up to a week (a point an hour, the open hour included), the daily
    rows plus today's hours beyond that (a point a day)."""
    now = now or timezone.now()
    hours = max(1, int(hours))
    if hours <= CHART_HOURLY_MAX:
        top = _floor(now, HOUR)
        since = top - timedelta(hours=hours - 1)
        return Window(since, now, ((CheckRollupHourly, since, top + HOUR),))
    return window(days=max(1, hours // 24), now=now)


FRAMES = ("24h", "7d", "30d", "90d", "mtd", "qtd", "ytd")


def frame_window(frame: str, tz: str = "UTC", now=None) -> Window:
    """A named frame: the last 24 hours / N days, or month, quarter or year
    to date in ``tz``. A to-date frame starts at local midnight on the
    period's first day: the edges from the hourly rows, the whole UTC days
    between from the daily rows. (A local day count fed to :func:`window`,
    which counts from the UTC day, was a day off outside UTC - #270.)"""
    from zoneinfo import ZoneInfo

    now = now or timezone.now()
    if frame == "24h":
        return window(hours=24, now=now)
    if frame in ("7d", "30d", "90d"):
        return window(days=int(frame[:-1]), now=now)
    zone = ZoneInfo(tz or "UTC")
    today = now.astimezone(zone).date()
    if frame == "mtd":
        start = today.replace(day=1)
    elif frame == "qtd":
        start = today.replace(month=3 * ((today.month - 1) // 3) + 1, day=1)
    else:
        start = today.replace(month=1, day=1)
    return span_window(datetime.combine(start, time(0), zone).astimezone(UTC), now)


def span_window(since: datetime, until: datetime) -> Window:
    """The rollup rows covering ``[since, until)``: daily rows for the whole
    UTC days inside it, hourly rows for the edges."""
    first_day = _floor(since, DAY) + (DAY if _floor(since, DAY) < since else timedelta(0))
    last_day = _floor(until, DAY)
    # The hour ``until`` falls in, when it falls inside one; an exact hour
    # (a period's end) is exclusive, so the next period's first row stays out.
    stop = _floor(until, HOUR) + (HOUR if _floor(until, HOUR) < until else timedelta(0))
    if first_day < last_day:
        parts = ((CheckRollupHourly, _floor(since, HOUR), first_day),
                 (CheckRollupDaily, first_day, last_day),
                 (CheckRollupHourly, last_day, stop))
    else:
        parts = ((CheckRollupHourly, _floor(since, HOUR), stop),)
    return Window(since, until, parts)


def window_from_params(params, now=None) -> Window:
    hours = params.get("hours")
    if hours and str(hours).isdecimal():
        return window(hours=int(hours), now=now)
    days = params.get("days")
    return window(days=int(days) if days and str(days).isdecimal() else 7, now=now)


#: Aggregate aliases carry this prefix: Django refuses an alias that
#: shadows a field (``samples`` summed as ``samples``).
_P = "t_"


#: What a chart needs from a summed row: availability and the weighted
#: p50/p95. :func:`sums` with ``only=CHART_KEYS`` sums just these - a week
#: of hourly rows is every check times 168, and the other twenty-odd sums
#: (histogram, p99, incidents) cost a third of the query for nothing.
CHART_KEYS = (*_SECONDS, "lat_n", "p50_w", "p95_w")


def _aggregates(only=None) -> dict:
    has_lat = Q(lat_p50__isnull=False)
    return {_P + k: v for k, v in {
        **{k: Sum(k) for k in _SECONDS},
        "incidents": Sum("incidents"),
        # Rows from before 0.17 only have ``incidents``.
        "blind_incidents": Sum(Greatest("blind_incidents", "incidents")),
        "samples": Sum("samples"),
        "spikes": Sum("spikes"),
        "lat_n": Sum("samples", filter=has_lat),
        "p50_w": Sum(F("lat_p50") * F("samples"), filter=has_lat),
        "p95_w": Sum(F("lat_p95") * F("samples"), filter=has_lat),
        "p99_w": Sum(F("lat_p99") * F("samples"), filter=has_lat),
        "lat_max": Max("lat_max"),
        "lat_hist_n": Sum("lat_hist_n"),
        **{f"lat_le_{e}": Sum(f"lat_le_{e}") for e in LATENCY_EDGES},
    }.items() if only is None or k in only}


def share_within(row: dict, edge: int) -> float | None:
    """Of the probes a summed row has a histogram for, the percentage answered
    within ``edge`` ms. None when none were counted."""
    n = row.get("lat_hist_n") or 0
    if not n:
        return None
    return round(100 * (row.get(f"lat_le_{edge}") or 0) / n, 3)


def _fold(acc: dict, row: dict) -> None:
    """Add one aggregated row (prefixed aliases) into ``acc``."""
    for k, v in row.items():
        if not k.startswith(_P) or v is None:
            continue
        k = k[len(_P):]
        acc[k] = max(acc.get(k) or 0, v) if k == "lat_max" else acc.get(k, 0) + v


def add(acc: dict, row: dict) -> dict:
    """Add one summed row (as :func:`sums` returns them) into ``acc``."""
    for k, v in row.items():
        if v is None:
            continue
        acc[k] = max(acc.get(k) or 0, v) if k == "lat_max" else acc.get(k, 0) + v
    return acc


def sums(win: Window, narrow, group_by: tuple = (), only=None) -> dict:
    """``{group key: summed row}`` over the window.

    ``narrow(qs)`` applies tenant, RBAC scope and filters to one rollup
    queryset; it is called once per slice. ``group_by`` names fields or
    annotations on the rollup rows; the key is a tuple of their values
    (``()`` for no grouping). Each address counts from its availability
    reset (:func:`monitoring.counting.rollup_slices`). ``only`` limits the
    sums to those keys (:data:`CHART_KEYS`)."""
    from .counting import rollup_slices

    out: dict = {}
    aggregates = _aggregates(only)
    for model, where in rollup_slices(win):
        qs = narrow(model.objects.filter(where))
        for row in qs.values(*group_by).annotate(**aggregates).order_by():
            _fold(out.setdefault(tuple(row[g] for g in group_by), {}), row)
    return out


def figures(row: dict, rules: CountingRules = CountingRules()) -> dict:
    """What a summed row says: availability, coverage, incidents, time to
    recover, latency."""
    c = classify(row, rules)
    # Incidents follow the same rules as the seconds: one that goes on as
    # stale is not a second one, and one that is found stale counts.
    incidents = int(row.get("blind_incidents" if rules.stale == "down" else "incidents") or 0)
    n = row.get("lat_n") or 0

    def pct(key):
        return round(row[key] / n, 2) if n and row.get(key) is not None else None

    return {
        "availability": round(100 * c["availability"], 3) if c["availability"] is not None else None,
        "coverage": round(100 * c["coverage"], 1) if c["coverage"] is not None else None,
        "up_s": round(c["up_s"]),
        "down_s": round(c["down_s"]),
        "unmeasured_s": round(c["unmeasured_s"]),
        "incidents": incidents,
        # Down time per incident: the mean time to recover, for incidents
        # that ended inside the window or are still open.
        "mttr_s": round(c["down_s"] / incidents) if incidents else None,
        "samples": int(row.get("samples") or 0),
        "spikes": int(row.get("spikes") or 0),
        "p50": pct("p50_w"),
        "p95": pct("p95_w"),
        "p99": pct("p99_w"),
        "max": round(row["lat_max"], 2) if row.get("lat_max") is not None else None,
    }


def series(win: Window, narrow) -> list[dict]:
    """One point per bucket of the window - hourly for an hours window,
    daily for a days window (today as one point summed from its hours)."""
    from .counting import rollup_slices

    points: dict = {}
    for model, where in rollup_slices(win):
        qs = narrow(model.objects.filter(where))
        for row in qs.values("bucket").annotate(**_aggregates()).order_by("bucket"):
            b = row.pop("bucket")
            if win.daily:
                b = _floor(b, DAY)
            _fold(points.setdefault(b, {}), row)
    return [{"t": b.isoformat(), **figures(points[b])} for b in sorted(points)]
