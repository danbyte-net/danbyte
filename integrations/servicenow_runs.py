"""The run history of a ServiceNow connection: one short record per run.

A run opens its record when it starts and closes it when it ends. What it
made on the way - sites and tags in Automatic mode, and the custom fields the
setup before it made - is collected here, capped, with ids and names. The
records it could not match are listed, capped, never resolved.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from .models import ServiceNowChange, ServiceNowConnection, ServiceNowRun

#: Runs kept per connection; older ones are dropped as new ones are written.
KEEP = 200
#: Objects listed per kind, and records listed as not matched.
MAX_MADE = 100
MAX_UNMATCHED = 100
MADE_KINDS = ("sites", "custom_fields", "tags")
#: Seconds the job of one run may take. A record still running after that
#: belongs to a job that died.
JOB_TIMEOUT = 5400
DIED = "The run ended without a result."

C = ServiceNowChange

#: The open collector of the run in progress, if any.
_collector: ContextVar[dict | None] = ContextVar("servicenow_made", default=None)


@contextmanager
def collecting():
    """Collect what :func:`note` is told about inside this block."""
    made: dict = {k: [] for k in MADE_KINDS}
    token = _collector.set(made)
    try:
        yield made
    finally:
        _collector.reset(token)


@contextmanager
def tentative():
    """Notes inside this block count only if it ends without an error: an
    accept that fails undoes what it made."""
    outer = _collector.get()
    if outer is None:
        yield
        return
    with collecting() as mine:
        yield
    for kind, rows in mine.items():
        merge(outer, kind, rows)


def note(kind: str, obj) -> None:
    """Record that the run made ``obj``. Outside a run it does nothing."""
    made = _collector.get()
    if made is not None:
        merge(made, kind, [{"id": str(obj.pk), "name": str(obj.name)[:255]}])


def merge(made: dict, kind: str, rows: list[dict]) -> None:
    have = made.setdefault(kind, [])
    known = {r["id"] for r in have}
    for row in rows:
        if row["id"] not in known and len(have) < MAX_MADE:
            have.append(row)
            known.add(row["id"])


def start(conn, *, full: bool, now) -> ServiceNowRun:
    # Only one run of a connection at a time (the advisory lock): one still
    # marked running died without closing its record.
    ServiceNowRun.objects.filter(connection=conn, state=ServiceNowRun.RUNNING).update(
        state=ServiceNowRun.FAILED, finished_at=now, error=DIED)
    return ServiceNowRun.objects.create(
        tenant_id=conn.tenant_id, connection=conn, started_at=now, full=full)


def finish(run: ServiceNowRun, *, state: str, made: dict | None = None, counts=None,
           applied=None, error: str = "", unmatched_since=None) -> None:
    """Close the record and drop the oldest beyond :data:`KEEP`."""
    conn_id = run.connection_id
    made = {k: list(v) for k, v in (made or {}).items() if v}
    # The custom fields of the setup this run was the first under. Locked:
    # a setup saved meanwhile appends to the list this clears.
    if state == ServiceNowRun.OK:
        with transaction.atomic():
            setup = ServiceNowConnection.objects.select_for_update().filter(
                pk=conn_id).values_list("setup_made", flat=True).first()
            if setup:
                made.setdefault("custom_fields", [])
                merge(made, "custom_fields", setup)
                ServiceNowConnection.objects.filter(pk=conn_id).update(setup_made=[])
    counts = counts or {}
    applied = applied or {}
    run.finished_at = timezone.now()
    run.state = state
    run.error = (error or "")[:2000]
    run.made = made
    run.created = applied.get(C.NEW, 0)
    run.updated = applied.get(C.LINK, 0) + applied.get(C.UPDATE, 0)
    run.skipped = counts.get("skipped", 0) or 0
    run.waiting = C.objects.filter(connection_id=conn_id, ignored=False).count()
    if unmatched_since is not None:
        run.unmatched = [
            {"sys_id": c.sys_id, "name": c.name, "table": c.table,
             "reason": (c.detail or {}).get("reason", "")}
            for c in C.objects.filter(
                connection_id=conn_id, kind=C.AMBIGUOUS, last_seen_at__gte=unmatched_since,
            ).order_by("name")[:MAX_UNMATCHED]
        ]
    run.save()
    old = ServiceNowRun.objects.filter(connection_id=conn_id).order_by(
        "-started_at").values_list("pk", flat=True)[KEEP:]
    ServiceNowRun.objects.filter(pk__in=list(old)).delete()


def shown_state(run: ServiceNowRun) -> tuple[str, str]:
    """``(state, error)``: a record running longer than a job may is failed."""
    if run.state == ServiceNowRun.RUNNING and run.started_at < timezone.now() - timedelta(
            seconds=JOB_TIMEOUT):
        return ServiceNowRun.FAILED, DIED
    return run.state, run.error


def summary(run: ServiceNowRun) -> dict:
    """The fields of the connection's ``last_run``."""
    state, _error = shown_state(run)
    return {
        "id": str(run.pk), "started_at": run.started_at, "finished_at": run.finished_at,
        "state": state,
        "counts": {"created": run.created, "updated": run.updated,
                   "skipped": run.skipped, "waiting": run.waiting},
    }


def row(run: ServiceNowRun, *, unmatched: bool = True, visible: dict | None = None) -> dict:
    """``visible``: per kind, the ids the reader may see, or None for all.
    The others are only counted, in ``made_hidden``."""
    state, error = shown_state(run)
    made, hidden = {}, {}
    for k in MADE_KINDS:
        rows = run.made.get(k, [])
        ids = (visible or {}).get(k)
        if ids is not None:
            shown = [r for r in rows if r.get("id") in ids]
            hidden[k] = len(rows) - len(shown)
            rows = shown
        made[k] = rows
        hidden.setdefault(k, 0)
    return {
        **summary(run), "full": run.full, "state": state,
        "made": made, "made_hidden": hidden,
        "unmatched": run.unmatched if unmatched else [],
        "unmatched_count": len(run.unmatched or []),
        "error": error,
    }
