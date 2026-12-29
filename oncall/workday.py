"""When a mail that isn't urgent may reach somebody: in the working hours they
state, else in :data:`USUAL`. Mails about alerts and problems never ask this."""
from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from zoneinfo import ZoneInfo

from api.business_hours import ScheduleError, _minutes, availability, validate_schedule

from .schedule import instant

#: For somebody who states no hours, on the clock of the team.
USUAL = {str(day): [["08:00", "17:00"]] for day in range(5)}
#: How many days the last or next workday is looked for.
BACK = 14


def hours_of(contact, team_zone: str) -> tuple[dict, str]:
    """``(schedule, zone)`` that counts for this contact."""
    profile = getattr(contact.user, "profile", None) if contact.user_id else None
    for hours, zone in (
        (contact.business_hours, contact.business_hours_tz),
        (profile and profile.working_hours, profile and profile.working_hours_tz),
    ):
        try:
            if hours and zone and (found := validate_schedule(hours)):
                ZoneInfo(zone)
                return found, zone
        except (ScheduleError, ValueError, OSError):
            continue
    return USUAL, team_zone


def holidays(calendar) -> Callable[[dt.date], str | None]:
    """The name of the holiday a day is, or None. ``calendar`` may be None."""
    from monitoring.sla_time import holiday

    once, yearly = {}, {}
    for raw in (calendar.dates if calendar else None) or ():
        try:
            day, name, every_year = holiday(raw)
        except ValueError:
            continue
        if every_year:
            yearly[day.month, day.day] = name or "Holiday"
        else:
            once[day] = name or "Holiday"
    return lambda day: once.get(day) or yearly.get((day.month, day.day))


def holidays_of(teams, start, end, zones) -> list[dict]:
    """The holidays from ``start`` to ``end``, each once, with whose they are."""
    rows: dict = {}
    for t in teams:
        if t.holiday_calendar is None:
            continue
        named, zone = holidays(t.holiday_calendar), ZoneInfo(zones[t.pk])
        day, last = start.astimezone(zone).date(), end.astimezone(zone)
        while instant(day, 0, zone) < last:
            if name := named(day):
                rows.setdefault((day, name), []).append(str(t.pk))
            day += dt.timedelta(days=1)
    return [{"date": day, "name": name, "team_ids": ids}
            for (day, name), ids in sorted(rows.items(), key=lambda r: r[0])]


def _none(_day) -> None:
    return None


def at_work(hours: tuple[dict, str], moment: dt.datetime, holiday=_none) -> dt.datetime:
    """``moment`` when it is in the hours, else when they next begin. A holiday
    is no workday."""
    zone = ZoneInfo(hours[1])
    for _ in range(BACK):
        now = availability(*hours, moment)
        if now is not None and not now["open"]:
            moment = now["changes_at"]
        day = moment.astimezone(zone).date()
        if not holiday(day):
            break
        moment = instant(day, 1440, zone)
    return moment


def day_before(hours: tuple[dict, str], start: dt.datetime,
               holiday=_none) -> dt.datetime | None:
    """The start of the last workday on a day before that of ``start``."""
    schedule, name = hours
    zone = ZoneInfo(name)
    first = start.astimezone(zone).date()
    for n in range(1, BACK + 1):
        day = first - dt.timedelta(days=n)
        spans = schedule.get(str(day.weekday()))
        if not spans or holiday(day):
            continue
        # A night's work that goes on over midnight began the day before.
        night = schedule.get(str((day.weekday() - 1) % 7))
        goes_on = spans[0][0] == "00:00" and night and night[-1][1] == "24:00"
        begins = [s[0] for s in spans[1 if goes_on else 0:]]
        if begins:
            return instant(day, _minutes(begins[0]), zone)
    return None
