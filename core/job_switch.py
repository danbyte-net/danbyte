"""Which periodic jobs are on, and who said otherwise.

``DANBYTE_SCHEDULER_OFF`` on the server comes first and can't be changed from the
page. After it comes the switch on the Jobs page (:class:`core.models.ScheduledJob`),
which the running scheduler reads again every few seconds. A job with ``fixed`` has
no switch.

A page that depends on a job asks :func:`job_state`::

    state = job_state("discover")
    if not state.on:
        state.off_by   # "server" (.env) or "user"
        state.by       # the username, for "user"
        state.stops    # "New addresses are no longer found."
        state.url      # the job on the Jobs page
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime

from django.conf import settings

from .schedule import SCHEDULE, ScheduledTask, find

log = logging.getLogger("danbyte.scheduler")

#: The scheduler writes this while it runs: what it was started with. Gone
#: shortly after it stops.
ALIVE_KEY = "danbyte:schedule:alive"
ALIVE_EVERY = 15
ALIVE_TTL = 60


@dataclass(frozen=True)
class JobState:
    name: str
    title: str
    on: bool
    #: "" while it is on, "server" for DANBYTE_SCHEDULER_OFF, "user" for the switch.
    off_by: str = ""
    by: str = ""
    at: datetime | None = None
    stops: str = ""

    @property
    def url(self) -> str:
        return f"/jobs?tab=scheduled&job={self.name}"


class Unreachable(Exception):
    """Redis doesn't answer, so nobody knows what the scheduler does."""


def scheduler() -> dict | None:
    """What the running scheduler says of itself (``bare_metal``, ``off``), or
    None when none runs."""
    import django_rq

    try:
        said = django_rq.get_connection().get(ALIVE_KEY)
    except Exception as exc:  # noqa: BLE001
        raise Unreachable from exc
    return json.loads(said) if said else None


def off_on_server(said: dict | None = None) -> frozenset[str]:
    """The names in ``DANBYTE_SCHEDULER_OFF``, as the running scheduler has them:
    it may have been restarted after the web server, or run in a container of its
    own. ``said``: what :func:`scheduler` answered, when that is known."""
    if said is None:
        try:
            said = scheduler()
        except Unreachable:
            pass
    return frozenset(said["off"]) if said else settings.SCHEDULER_OFF


def switched_off() -> frozenset[str]:
    """The names switched off on the Jobs page."""
    from .models import ScheduledJob

    fixed = {t.name for t in SCHEDULE if t.fixed}
    return frozenset(ScheduledJob.objects.filter(on=False).values_list("name", flat=True)) - fixed


def job_states(said: dict | None = None) -> dict[str, JobState]:
    """Every job, by its short name."""
    from .models import ScheduledJob

    server = off_on_server(said)
    rows = {r.name: r for r in ScheduledJob.objects.filter(on=False).select_related("by")}
    return {t.name: _state(t, server, rows.get(t.name)) for t in SCHEDULE}


def job_state(name: str) -> JobState:
    """One job, by its short name (``discover``)."""
    from .models import ScheduledJob

    task = find(name)
    if task is None:
        raise KeyError(name)
    row = ScheduledJob.objects.filter(name=task.name, on=False).select_related("by").first()
    return _state(task, off_on_server(), row)


def _state(task: ScheduledTask, server, row) -> JobState:
    said = {"name": task.name, "title": task.title, "stops": task.stops}
    if task.name in server:
        return JobState(**said, on=False, off_by="server")
    if row is not None and not task.fixed:
        return JobState(**said, on=False, off_by="user", at=row.updated_at,
                        by=row.by.get_username() if row.by else "")
    return JobState(**said, on=True)


def switch(task: ScheduledTask, on: bool, by) -> bool:
    """Save it. The change log has it as an access entry. False when it was that
    already."""
    from django.db import transaction

    from .models import ScheduledJob

    with transaction.atomic():
        row, made = ScheduledJob.objects.select_for_update().get_or_create(name=task.name)
        if row.on == on:
            return False
        row.on, row.by = on, by
        row.save()
    return True
