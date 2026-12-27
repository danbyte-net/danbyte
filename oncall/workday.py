"""When a mail that isn't urgent may reach somebody: in the working hours they
state, else in :data:`USUAL`. Mails about alerts and problems never ask this."""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from api.business_hours import ScheduleError, _minutes, availability, validate_schedule

from .schedule import instant

#: For somebody who states no hours, on the clock of the team.
USUAL = {str(day): [["08:00", "17:00"]] for day in range(5)}
#: How many days back the last workday before a turn is looked for.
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


def at_work(hours: tuple[dict, str], moment: dt.datetime) -> dt.datetime:
    """``moment`` when it is in the hours, else when they next begin."""
    now = availability(*hours, moment)
    return moment if now is None or now["open"] else now["changes_at"]


def day_before(hours: tuple[dict, str], start: dt.datetime) -> dt.datetime | None:
    """The start of the last workday on a day before that of ``start``."""
    schedule, name = hours
    zone = ZoneInfo(name)
    first = start.astimezone(zone).date()
    for n in range(1, BACK + 1):
        day = first - dt.timedelta(days=n)
        spans = schedule.get(str(day.weekday()))
        if not spans:
            continue
        # A night's work that goes on over midnight began the day before.
        night = schedule.get(str((day.weekday() - 1) % 7))
        goes_on = spans[0][0] == "00:00" and night and night[-1][1] == "24:00"
        begins = [s[0] for s in spans[1 if goes_on else 0:]]
        if begins:
            return instant(day, _minutes(begins[0]), zone)
    return None
