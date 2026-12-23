"""Removing the entries earlier versions wrote for every sync and poll.

Up to 0.22 each read of a source was logged as an edit of its connection, with
two copies of it: hundreds of thousands of entries that say when something was
last read. Nothing removes them by itself. A superuser does, from **After an
upgrade**, **Settings** or ``manage.py remove_sync_entries``.

An entry is removed only when all of this holds (:data:`_ROUTINE`):

- it is an update, by no person: no account and no name;
- the system wrote it, and gives no cause for it;
- every column in its diff is bookkeeping (audit.bookkeeping) of that model,
  or it was written as ``routine``;
- it is no access entry.

So an entry that shows a person's change, or a change a sync made to the
object, stays, also when bookkeeping moved in the same save. With **Change log
detail** on *Everything* only those past their own retention go.

It works by blocks of the timestamp index, each in a transaction of its own:
rows are locked for moments, the table never.
"""
from __future__ import annotations

import json
import time
from datetime import timedelta

from django.core.cache import cache
from django.db import connection, transaction
from django.utils import timezone

from .bookkeeping import BOOKKEEPING, everything
from .context import current_request_id, current_user, current_via
from .models import ChangeAction, ChangeLogEntry

#: Rows looked at per transaction.
BLOCK = 5000

_ROUTINE = """
    t.action = 'update' AND NOT t.access AND t.user_id IS NULL AND t.user_name = ''
    AND t.cause = '' AND t.via IN ('', 'system')
    AND (t.routine OR (
        jsonb_exists(%(own)s::jsonb, t.object_type)
        AND CASE WHEN jsonb_typeof(t.changes) = 'object' AND t.changes <> '{}'::jsonb
            THEN NOT EXISTS (
                SELECT 1 FROM jsonb_object_keys(t.changes) AS k
                WHERE NOT jsonb_exists((%(own)s::jsonb) -> t.object_type, k))
            ELSE FALSE END))
"""

# Stored sizes: what the row and its values take on disk.
_BYTES = ("coalesce(pg_column_size(t.changes), 0) + coalesce(pg_column_size(t.pre_change), 0)"
          " + coalesce(pg_column_size(t.post_change), 0) + 250")


def _params(before) -> dict:
    return {"own": json.dumps({k: sorted(v) for k, v in BOOKKEEPING.items()}), "before": before}


def until():
    """Entries before this may go; None when none may (kept forever)."""
    from core.models import DeploymentSettings

    if not everything():
        return timezone.now()
    days = DeploymentSettings.load().routine_log_retention_days
    return timezone.now() - timedelta(days=days) if days else None


def count() -> dict:
    """``{"entries", "bytes", "kinds": [{"label", "entries", "bytes"}]}``."""
    before = until()
    kinds = []
    if before is not None:
        with connection.cursor() as c:
            c.execute(
                f"SELECT max(t.object_label), count(*), sum({_BYTES}) "  # noqa: S608
                f"FROM audit_changelogentry t WHERE t.timestamp < %(before)s AND {_ROUTINE} "
                "GROUP BY t.object_type ORDER BY 3 DESC", _params(before))
            kinds = [{"label": label, "entries": n, "bytes": int(size)}
                     for label, n, size in c.fetchall()]
    return {"entries": sum(k["entries"] for k in kinds),
            "bytes": sum(k["bytes"] for k in kinds), "kinds": kinds}


_BLOCK_SQL = f"""
WITH block AS (
    SELECT id, timestamp FROM audit_changelogentry
    WHERE timestamp >= %(at)s AND (timestamp, id) > (%(at)s, %(id)s)
      AND timestamp < %(before)s
    ORDER BY timestamp, id LIMIT %(limit)s
), gone AS (
    DELETE FROM audit_changelogentry t USING block
    WHERE t.id = block.id AND {_ROUTINE}
    RETURNING {_BYTES} AS size
)
SELECT (SELECT count(*) FROM gone), (SELECT coalesce(sum(size), 0) FROM gone),
       last.timestamp, last.id
FROM (SELECT timestamp, id FROM block ORDER BY timestamp DESC, id DESC LIMIT 1) last
"""  # noqa: S608


def remove(progress=None) -> dict:
    """Remove them, a block at a time, and log that it was done."""
    before = until()
    out = {"entries": 0, "bytes": 0}
    first = ChangeLogEntry.objects.order_by("timestamp").values_list(
        "timestamp", flat=True).first()
    if before is None or first is None:
        return out
    at = {"at": first, "id": "00000000-0000-0000-0000-000000000000"}
    params = _params(before)
    try:
        while True:
            with transaction.atomic(), connection.cursor() as c:
                c.execute(_BLOCK_SQL, {**params, **at, "limit": BLOCK})
                row = c.fetchone()
            if row is None:
                break
            out["entries"] += row[0]
            out["bytes"] += int(row[1])
            at = {"at": row[2], "id": str(row[3])}
            if progress is not None:
                progress(out)
    finally:
        # Also when it was stopped half way: that many are gone.
        if out["entries"]:
            _say_so(out)
    return out


def _say_so(out) -> None:
    from .signals import _actor

    user, name = _actor(current_user())
    ChangeLogEntry.objects.create(
        access=True, about_tenants=[], about=[], user=user, user_name=name,
        action=ChangeAction.DELETE, object_type="audit.changelogentry",
        object_label="Change log", object_id="syncs", object_repr="Entries of syncs",
        changes={"entries": {"old": out["entries"], "new": None},
                 "bytes": {"old": out["bytes"], "new": None}},
        request_id=current_request_id(), via=current_via() or "system")


def reuse_space() -> None:
    """Let the table use the space again. Blocks nobody; Postgres gives back
    to the disk what lies at the end of the table."""
    if connection.in_atomic_block:
        return
    with connection.cursor() as c:
        c.execute("VACUUM (ANALYZE) audit_changelogentry")


def give_back_space(wait_seconds: int = 10) -> None:
    """Rewrite the table with what is left. Every save waits meanwhile, so it
    gives up when it can't have the table within ``wait_seconds``."""
    with connection.cursor() as c:
        c.execute("SET lock_timeout = %s", [f"{int(wait_seconds)}s"])
        try:
            c.execute("VACUUM (FULL, ANALYZE) audit_changelogentry")
        finally:
            c.execute("RESET lock_timeout")


# ─── In the background, for the page ─────────────────────────────────────────

_STATE = "audit:sync-entries"
_KEEP = 24 * 3600
#: A job that said nothing for this long is dead.
_SILENT = 1800
JOB_TIMEOUT = 6 * 3600


def state() -> dict:
    said = cache.get(_STATE) or {"state": "unknown"}
    if said["state"] in ("counting", "removing") and time.time() - said["at"] > _SILENT:
        return {"state": "unknown"}
    return said


def forget_count() -> None:
    if state()["state"] == "ready":
        cache.delete(_STATE)


def _set(name: str, **more) -> None:
    cache.set(_STATE, {"state": name, "at": time.time(), **more}, _KEEP)


def start(what: str, user=None) -> bool:
    """Queue ``count`` or ``remove``; False when one is under way."""
    import django_rq

    if state()["state"] in ("counting", "removing"):
        return False
    had = state()
    _set("counting" if what == "count" else "removing",
         total=had.get("entries", 0), removed=0)
    try:
        django_rq.get_queue("low").enqueue(
            run_job, what, getattr(user, "pk", None), job_timeout=JOB_TIMEOUT)
    except Exception:
        cache.delete(_STATE)
        raise
    return True


def run_job(what: str, user_id=None) -> None:
    from django.contrib.auth import get_user_model

    from .context import clear_context, set_context

    had = cache.get(_STATE) or {}
    try:
        if what == "remove":
            user = get_user_model().objects.filter(pk=user_id, is_active=True,
                                                   is_superuser=True).first()
            if user is None:
                cache.delete(_STATE)
                return
            set_context(user, "", via="ui")
            try:
                out = remove(lambda o: _set("removing", total=had.get("total", 0),
                                            removed=o["entries"]))
            finally:
                clear_context()
            reuse_space()
            _set("ready", entries=0, bytes=0, kinds=[], removed=out["entries"],
                 freed=out["bytes"])
        else:
            _set("ready", **count())
    except Exception:
        cache.delete(_STATE)
        raise
