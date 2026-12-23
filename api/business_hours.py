"""A weekly opening schedule, shared by contacts (#66) and providers (#67).

Both answer the same question - *is this party reachable right now, and if not,
when?* - so both store the same shape rather than each inventing one:

    {"0": [["08:00", "12:00"], ["13:00", "17:00"]], "1": [["08:00", "17:00"]]}

Keys are weekday numbers as strings, ``0=Monday … 6=Sunday`` (the convention
``DeploymentSettings.digest_weekday`` already uses). A day that is absent is
closed; 24/7 is every day set to ``[["00:00", "24:00"]]``.

**Spans, not a span.** A day holds a *list* of intervals so a schedule with a
break - "08:00-12:00, 13:00-17:00", routine for support desks in much of the
world - is representable. A bare ``["08:00", "17:00"]`` pair is accepted on
input and normalised to a one-element list, so older payloads and hand-written
imports keep working.

Times are wall-clock in the record's own ``business_hours_tz``. Storing the
zone beside the schedule is what makes "open now" answerable for a vendor in
another country - the whole point of the field - which is why a schedule
without a zone is refused rather than quietly stored as unanswerable.
"""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

# "24:00" is the end-of-day sentinel: a day that runs to midnight. Python has no
# 24:00 time, so it is normalised to 1440 minutes when comparing.
END_OF_DAY = "24:00"

ALWAYS_OPEN = {str(d): [["00:00", END_OF_DAY]] for d in range(7)}


class ScheduleError(ValueError):
    """The schedule isn't a valid weekly opening schedule."""


def _minutes(value: str) -> int:
    """"HH:MM" → minutes since midnight. Raises ScheduleError on anything else."""
    if not isinstance(value, str):
        raise ScheduleError("Times are 'HH:MM' strings.")
    if value == END_OF_DAY:
        return 24 * 60
    try:
        hh, mm = value.split(":")
        h, m = int(hh), int(mm)
    except (ValueError, AttributeError) as err:
        raise ScheduleError(f"'{value}' isn't a time - use 'HH:MM'.") from err
    if len(hh) != 2 or len(mm) != 2 or not (0 <= h <= 23) or not (0 <= m <= 59):
        raise ScheduleError(f"'{value}' isn't a time - use 'HH:MM'.")
    return h * 60 + m


def _spans_of(day: int, raw) -> list[list[str]]:
    """Normalise one day's value into a sorted, non-overlapping span list."""
    if raw in (None, "", []):
        return []
    if not isinstance(raw, (list, tuple)):
        raise ScheduleError(f"{DAY_NAMES[day]} needs a list of time spans.")
    # A bare ["08:00", "17:00"] pair is one span, not two malformed ones.
    items = (
        [raw]
        if len(raw) == 2 and all(isinstance(x, str) for x in raw)
        else list(raw)
    )
    spans: list[list[str]] = []
    for item in items:
        if not isinstance(item, (list, tuple)) or len(item) != 2:
            raise ScheduleError(
                f"{DAY_NAMES[day]}: each span is a start and an end time."
            )
        start, end = str(item[0]), str(item[1])
        if _minutes(end) <= _minutes(start):
            raise ScheduleError(
                f"{DAY_NAMES[day]}: {start}-{end} ends at or before it starts."
            )
        spans.append([start, end])
    spans.sort(key=lambda s: _minutes(s[0]))
    for earlier, later in zip(spans, spans[1:], strict=False):
        if _minutes(later[0]) < _minutes(earlier[1]):
            raise ScheduleError(
                f"{DAY_NAMES[day]}: {earlier[0]}-{earlier[1]} and "
                f"{later[0]}-{later[1]} overlap."
            )
    return spans


def validate_schedule(value) -> dict:
    """Return the schedule normalised, or raise :class:`ScheduleError`.

    Normalising here (rather than trusting the client) keeps one shape in the
    database whether a row came from the form, the API, or an import.
    """
    if value in (None, "", {}):
        return {}
    if not isinstance(value, dict):
        raise ScheduleError("Expected an object keyed by weekday (0-6).")
    out: dict[str, list[list[str]]] = {}
    for key, raw in value.items():
        try:
            day = int(key)
        except (TypeError, ValueError) as err:
            raise ScheduleError(
                f"'{key}' isn't a weekday - use 0 (Mon) to 6 (Sun)."
            ) from err
        if not 0 <= day <= 6:
            raise ScheduleError(f"'{key}' isn't a weekday - use 0 (Mon) to 6 (Sun).")
        spans = _spans_of(day, raw)
        if spans:  # an explicitly-empty day is simply closed
            out[str(day)] = spans
    return dict(sorted(out.items(), key=lambda kv: int(kv[0])))


def is_open_at(schedule, tz_name: str, moment: dt.datetime) -> bool | None:
    """Is the schedule open at ``moment``? ``None`` when unanswerable - no
    schedule set, or no zone to read the wall-clock times in.

    ``None`` is deliberately not ``False``: "we don't know their hours" and
    "they are closed" lead to different decisions during an incident.
    """
    schedule = schedule or {}
    if not schedule or not tz_name:
        return None
    try:
        local = moment.astimezone(ZoneInfo(tz_name))
    except Exception:
        return None
    try:
        spans = _spans_of(local.weekday(), schedule.get(str(local.weekday())))
    except ScheduleError:
        return None
    now = local.hour * 60 + local.minute
    return any(_minutes(s[0]) <= now < _minutes(s[1]) for s in spans)


#: How far :func:`availability` looks for the next change: a week and a day.
_LOOK = 8


def availability(schedule, tz_name: str, moment: dt.datetime) -> dict | None:
    """``{"open", "changes_at"}`` at ``moment``: whether the schedule is open,
    and when that next changes, in UTC. ``changes_at`` is None when it never
    does (24/7). None when unanswerable, as :func:`is_open_at`.

    A night's work is two spans, ``22:00-24:00`` and ``00:00-06:00`` the day
    after; they are one stretch here. Each time is read on its own date, so
    the hours keep to the wall clock when the clocks change."""
    if not schedule or not tz_name:
        return None
    try:
        zone = ZoneInfo(tz_name)
        today = moment.astimezone(zone).date()
        spans = {d: _spans_of(d, schedule.get(str(d))) for d in range(7)}
    except Exception:
        return None

    def at(day: dt.date, minutes: int) -> dt.datetime:
        day += dt.timedelta(days=minutes // 1440)
        clock = dt.time(minutes % 1440 // 60, minutes % 60)
        return dt.datetime.combine(day, clock, zone).astimezone(dt.UTC)

    runs: list[list[dt.datetime]] = []
    for n in range(-_LOOK, _LOOK + 1):
        day = today + dt.timedelta(days=n)
        for start, end in spans[day.weekday()]:
            a, b = at(day, _minutes(start)), at(day, _minutes(end))
            if runs and a <= runs[-1][1]:
                runs[-1][1] = max(b, runs[-1][1])
            else:
                runs.append([a, b])
    if not runs:
        return None
    last = at(today + dt.timedelta(days=_LOOK), 1440)
    for a, b in runs:
        if a <= moment < b:
            return {"open": True, "changes_at": None if b >= last else b}
        if a > moment:
            return {"open": False, "changes_at": a}
    return None


def _nights_joined(schedule: dict) -> dict:
    """For reading only: ``Mon 22:00-24:00`` and ``Tue 00:00-06:00`` as one
    span on Monday, ``22:00-06:00``. Whole days stay as they are."""
    out = {d: [list(s) for s in spans] for d, spans in schedule.items()}
    for day in range(7):
        here, after = schedule.get(str(day)), str((day + 1) % 7)
        there = schedule.get(after)
        if here and there and here[-1][1] == END_OF_DAY and here[-1][0] != "00:00" and (
                there[0][0] == "00:00" and there[0][1] != END_OF_DAY):
            out[str(day)][-1][1] = there[0][1]
            out[after].remove(there[0])
    return {d: spans for d, spans in out.items() if spans}


def _day_text(spans: list[list[str]]) -> str:
    return ", ".join(f"{s[0]}-{s[1]}" for s in spans)


def describe(schedule, tz_name: str = "") -> str:
    """A one-line human summary: "Mon-Fri 08:00-17:00 Europe/Copenhagen".

    Consecutive days sharing the same spans collapse into a range, so the common
    weekday schedule reads as one phrase instead of five. Day groups are
    separated by "; " because "," already separates spans within a day.
    """
    schedule = validate_schedule(schedule)
    if not schedule:
        return ""
    if len(schedule) == 7 and schedule == ALWAYS_OPEN:
        return "24/7"
    schedule = _nights_joined(schedule)
    parts: list[str] = []
    run: list[int] = []
    last: list[list[str]] | None = None

    def flush() -> None:
        if not run or last is None:
            return
        label = (
            DAY_NAMES[run[0]]
            if len(run) == 1
            else f"{DAY_NAMES[run[0]]}-{DAY_NAMES[run[-1]]}"
        )
        parts.append(f"{label} {_day_text(last)}")

    for day in range(7):
        spans = schedule.get(str(day))
        if spans and spans == last and run and run[-1] == day - 1:
            run.append(day)
            continue
        flush()
        run = [day] if spans else []
        last = spans
    flush()
    line = "; ".join(parts)
    return f"{line} {tz_name}".strip() if line else ""
