"""Whether the scheduler runs, how long it hasn't, and telling the
administrators (#620).

The scheduler can't report its own end, so everything else that runs all the
time looks once a minute: the worker pool, the fast lane, and the web server
when it answers a request that comes by itself (``/api/health/``, ``/api/me/``,
an Outpost's hello). One of them looks each minute, whichever is first
(:data:`TURN_KEY`), so any one of them is enough.

What counts:

- the scheduler renews ``ALIVE_KEY`` in Redis and writes the time to
  ``LAST_KEY``. The first runs out after a minute, the second stays;
- it is stopped when somebody *saw* that for :data:`ALARM_AFTER`. A server that
  was off all night has an old last run and a scheduler that just starts, so
  the age alone says nothing;
- an upgrade or a restore stops it on purpose and starts the count again;
- without Redis nobody knows, and nobody is told.

That it was told is in the database, not in Redis: one conditional UPDATE, which
exactly one process wins, whatever the number of web servers. The mail goes out
from here and not through a queue.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from django.conf import settings
from django.db import connections, transaction
from django.utils import timezone

from .job_switch import ALIVE_KEY, LAST_KEY, Unreachable, redis_now

log = logging.getLogger("danbyte.scheduler")

RUNNING, STOPPED, UNKNOWN = "running", "stopped", "unknown"

#: Longer than any restart. An upgrade that takes longer says that it runs.
ALARM_AFTER = timedelta(minutes=10)
LOOK_EVERY = 60
#: Who holds it looks this minute.
TURN_KEY = "danbyte:schedule:watched"
#: Since when the watchers see no scheduler. Runs out when nobody looks, so a
#: server that was off counts from its start.
MISSING_KEY = "danbyte:schedule:missing"
MISSING_TTL = 5 * LOOK_EVERY
PAGE = "/jobs?tab=scheduled"


@dataclass(frozen=True)
class State:
    #: ``running``, ``stopped``, or ``unknown`` when Redis doesn't answer.
    state: str
    #: When it last ran. None: never, or not known.
    last: datetime | None = None
    #: What the running scheduler says of itself (core.job_switch.scheduler).
    said: dict | None = None

    def age(self, now: datetime | None = None) -> int | None:
        """Seconds since it last ran."""
        if self.last is None:
            return None
        return max(0, int(((now or timezone.now()) - self.last).total_seconds()))


def state() -> State:
    try:
        with redis_now() as redis:
            said, last = redis.get(ALIVE_KEY), _time(redis.get(LAST_KEY))
    except Unreachable:
        return State(UNKNOWN)
    if said:
        # A scheduler from before 0.22 keeps no last time: it runs now.
        return State(RUNNING, last or timezone.now(), json.loads(said))
    return State(STOPPED, last or _last_logged())


def _time(value) -> datetime | None:
    return datetime.fromtimestamp(float(value), UTC) if value else None


def _last_logged() -> datetime | None:
    """From the log of the runs, when Redis was emptied."""
    from .models import ScheduledRun
    from .schedule import SCHEDULE

    names = [n for t in SCHEDULE if not t.own_timer for n in t.run_names]
    return (ScheduledRun.objects.filter(name__in=names).order_by("-started_at")
            .values_list("started_at", flat=True).first())


# ── looking ──────────────────────────────────────────────────────────────────


def look() -> None:
    """One look, when no other process looked this minute. Never raises, and
    leaves no database connection open: the caller may be about to fork."""
    try:
        _look(timezone.now())
    except Unreachable:
        pass
    except Exception:  # noqa: BLE001 - the watcher has work of its own
        log.warning("could not look after the scheduler", exc_info=True)
    finally:
        if not settings.TESTING:
            connections.close_all()


def _look(now: datetime) -> None:
    with redis_now() as redis:
        if not redis.set(TURN_KEY, "1", nx=True, ex=LOOK_EVERY - 5):
            return
        runs = bool(redis.get(ALIVE_KEY))
        if runs or _on_purpose():
            redis.delete(MISSING_KEY)
            missing = None
        else:
            redis.set(MISSING_KEY, now.timestamp(), nx=True, ex=MISSING_TTL)
            redis.expire(MISSING_KEY, MISSING_TTL)
            missing = _time(redis.get(MISSING_KEY))
        last = _time(redis.get(LAST_KEY))
    if runs:
        _tell_back(now)
        return
    if missing is None or now - missing < ALARM_AFTER:
        return
    last = last or _last_logged()
    # `run_scheduler --once` from cron: never there for long, and still at work.
    if last is None or now - last >= ALARM_AFTER:
        _tell_stopped(last, missing, now)


def _on_purpose() -> bool:
    from backups.maintenance import active

    from .upgrade import _upgrade_running

    return active() is not None or _upgrade_running()


_next_glance = 0.0


def glance() -> None:
    """:func:`look` from a request: at most once a minute in this process, and
    beside the answer, which must not wait for a mail server."""
    global _next_glance
    if settings.TESTING or time.monotonic() < _next_glance:
        return
    _next_glance = time.monotonic() + LOOK_EVERY
    threading.Thread(target=look, name="scheduler-watch", daemon=True).start()


# ── telling ──────────────────────────────────────────────────────────────────


def _tell_stopped(last, missing, now) -> None:
    from .models import DeploymentSettings

    DeploymentSettings.load()
    with transaction.atomic():
        if not DeploymentSettings.objects.filter(pk=1, scheduler_down_since=None).update(
                scheduler_down_since=last or missing):
            return
        _bell("scheduler_stopped", *stopped_words(last, now))
    log.error("the scheduler has stopped; the administrators are told")
    _mail(stopped_mail(last, now))


def _tell_back(now) -> None:
    from .models import DeploymentSettings

    since = (DeploymentSettings.objects.filter(pk=1)
             .values_list("scheduler_down_since", flat=True).first())
    if since is None:
        return
    with transaction.atomic():
        if not DeploymentSettings.objects.filter(pk=1, scheduler_down_since=since).update(
                scheduler_down_since=None):
            return
        _bell("scheduler_back", *back_words(since, now))
    _mail(back_mail(since, now))


def forget() -> None:
    """After a restore: what the database says of a stop is from the day of the
    backup."""
    from .models import DeploymentSettings

    DeploymentSettings.objects.filter(pk=1).update(scheduler_down_since=None)


def how_long(since: datetime, now: datetime) -> str:
    """"26 minutes", "3 hours", "2 days"."""
    minutes = max(1, int((now - since).total_seconds() // 60))
    for size, word in ((24 * 60, "day"), (60, "hour")):
        # From two on: "90 minutes" says more than "1 hour".
        if minutes >= 2 * size:
            return f"{minutes // size} {word}s"
    return f"{minutes} minute{'' if minutes == 1 else 's'}"


def stopped_words(last, now) -> tuple[str, str]:
    ago = (f"The scheduler hasn't run for {how_long(last, now)}." if last
           else "The scheduler is not running.")
    return "The scheduler has stopped", (
        f"{ago} Checks, alerts, syncs and the summary email don't start until it runs again.")


def back_words(since, now) -> tuple[str, str]:
    return "The scheduler runs again", f"It did not run for {how_long(since, now)}."


def start_command() -> str:
    from .version import deployment_method

    return ("docker compose -f docker-compose.prod.yml up -d scheduler" if deployment_method() == "docker"
            else "systemctl --user restart danbyte-scheduler")


def _superusers():
    from django.contrib.auth import get_user_model

    return get_user_model().objects.filter(is_active=True, is_superuser=True)


def _bell(kind: str, title: str, body: str) -> None:
    from .models import Notification

    Notification.push(_superusers(), kind=kind, title=title, body=body, url=PAGE)


def stopped_mail(last, now):
    title, lead = stopped_words(last, now)
    return _compose(title, lead, [
        ("Last run", lambda clock: clock.at(last) if last else "Not known"),
        ("Start it on the server with", start_command())])


def back_mail(since, now):
    title, lead = back_words(since, now)
    return _compose(title, lead, [("Last run before", lambda clock: clock.at(since))])


def _compose(subject, lead, facts):
    from auth_api.user_prefs import Clock

    from . import email as ek

    clock = Clock()
    return ek.compose(
        subject, lead, ek.facts([(k, v(clock) if callable(v) else v) for k, v in facts]),
        path=PAGE, action="Open the jobs", kicker="Jobs",
        why="This goes to the administrators of this installation.")


def _mail(mail) -> None:
    """To who gets the summary email for all tenants, else to the superusers."""
    from backups.notify import digest_recipients

    from . import email as ek

    to = digest_recipients() or [
        e for e in _superusers().values_list("email", flat=True) if e]
    if to:
        ek.send_mail(mail, to)
