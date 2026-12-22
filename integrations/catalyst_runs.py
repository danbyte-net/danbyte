"""Accepting many Catalyst Center changes as a background run (``jobs.runs``).

The run keeps the ids it was given, new sites first, and takes them one by one
as the person who asked, a batch at a time. It and a sync keep out of each
other's way: a sync reads the controller whenever it likes, but compares and
writes only while no accept is going on (:func:`going`), and an accept waits
for a comparison that is under way (:func:`comparing`).
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from contextlib import contextmanager

from django.db import DatabaseError, transaction
from django.db import connection as db_connection

from auth_api import rbac
from jobs import run_files
from jobs.models import BackgroundRun, RunIssue
from jobs.runs import Handler, Stop, create, register

from .models import CatalystChange, CatalystConnection
from .toggles import integration_enabled

log = logging.getLogger("danbyte.external_sync")

C = CatalystChange
KIND = "accept"
#: Fewer are taken in the request itself.
DIRECT = 10
#: Seconds after which a batch is saved: the pace of the count, and how long a
#: lock on a device is held.
BATCH_SECONDS = 1.0
ODD = "It stopped on an error in Danbyte. See the server log."
START_LOCK = 0x4344  # "CD": one start at a time per connection
COMPARE_LOCK = 0x4345  # "CE": held by a sync while it compares and writes


class Going(Exception):
    """An accept of this connection is under way; ``run`` is it."""

    def __init__(self, run):
        super().__init__("An accept is already going on.")
        self.run = run


def _key(lock: int, conn_id) -> list[int]:
    return [lock, uuid.UUID(str(conn_id)).int & 0x7FFFFFFF]


def _take(lock: int, conn_id, how: str = "pg_try_advisory_lock") -> bool:
    with db_connection.cursor() as cur:
        cur.execute(f"SELECT {how}(%s, %s)", _key(lock, conn_id))
        return bool(cur.fetchone()[0])


def take_compare(conn_id) -> bool:
    return _take(COMPARE_LOCK, conn_id)


def give_compare(conn_id) -> None:
    _take(COMPARE_LOCK, conn_id, "pg_advisory_unlock")


def comparing(conn_id) -> bool:
    """Whether a sync is comparing and writing now."""
    with db_connection.cursor() as cur:
        cur.execute(
            "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND granted"
            " AND classid = %s AND objid = %s AND objsubid = 2 AND database ="
            " (SELECT oid FROM pg_database WHERE datname = current_database()))",
            _key(COMPARE_LOCK, conn_id))
        return bool(cur.fetchone()[0])


@contextmanager
def _starting(conn_id):
    with db_connection.cursor() as cur:
        cur.execute("SELECT pg_advisory_lock(%s, %s)", _key(START_LOCK, conn_id))
    try:
        yield
    finally:
        _take(START_LOCK, conn_id, "pg_advisory_unlock")


def _of(conn_id):
    return BackgroundRun.objects.filter(kind=KIND, params__connection=str(conn_id))


def going(conn_id) -> BackgroundRun | None:
    return _of(conn_id).filter(state__in=BackgroundRun.ACTIVE).first()


def latest(conn_id) -> BackgroundRun | None:
    """The one going on, else the last one."""
    return going(conn_id) or _of(conn_id).first()


def remaining(run) -> list[str]:
    """The ids it has not come to."""
    if not run.active:
        return []
    try:
        return json.loads(run_files.input_path(run).read_bytes())[run.done:]
    except FileNotFoundError:
        return []


def start(request, conn, ids: list[str], bays: dict | None) -> BackgroundRun:
    """Open the run; :class:`Going` when the connection has one."""
    with _starting(conn.pk):
        now = going(conn.pk)
        if now is not None:
            raise Going(now)
        return create(
            request, conn.tenant, kind=KIND, title=conn.name, object_type="catalystconnection",
            params={"connection": str(conn.pk), "modules": bays}, total=len(ids),
            chunks=[json.dumps(ids).encode()])


class _Opened:
    def __init__(self, ids, conn):
        from .catalyst_modules import Modules

        self.ids, self.modules = ids, Modules(conn)


class AcceptRun(Handler):
    kind = KIND
    unit = "change"

    def open(self, run, beat):
        try:
            ids = json.loads(run_files.input_path(run).read_bytes())
        except FileNotFoundError:
            raise Stop("The list of changes is no longer there.") from None
        conn = self._connection(run)
        while comparing(conn.pk):
            beat()
            time.sleep(1)
        return _Opened(ids, conn)

    @staticmethod
    def _connection(run):
        conn = CatalystConnection.objects.filter(
            pk=run.params["connection"], tenant_id=run.tenant_id).select_related("tenant").first()
        if conn is None:
            raise Stop("The Catalyst Center connection was removed.")
        if not integration_enabled(conn.tenant, "catalyst"):
            raise Stop("Catalyst Center was turned off for the tenant.")
        return conn

    def step(self, run, opened, request, tenant, limit):
        from .catalyst_api import visible_changes, visible_module_types
        from .catalyst_apply import Gone, NeedsChoice, Refused, accept

        conn = self._connection(run)
        if not rbac.has_action(request.user, tenant, "catalystchange", "change"):
            raise Stop("You may no longer accept changes.")
        bays = run.params.get("modules")
        types = {t for picks in (bays or {}).values() for t in picks.values() if t}
        if types and visible_module_types(request).filter(pk__in=types).count() < len(types):
            raise Stop("A chosen module type is no longer there.")
        end = time.monotonic() + BATCH_SECONDS
        first = run.done
        while run.done < len(opened.ids):
            if run.done > first and (time.monotonic() > end or limit and run.done - first >= limit):
                break
            pk = opened.ids[run.done]
            run.done += 1
            row = visible_changes(request, tenant).filter(
                pk=pk, connection=conn, ignored=False).only("id", "name").first()
            try:
                if row is None:
                    raise Gone
                accept(pk, tenant=tenant, user=request.user, request=request, bays=bays,
                       modules=opened.modules)
                self._count(run, "accepted")
            except Gone:
                self._count(run, "gone")  # somebody else was quicker
            except NeedsChoice as exc:
                C.objects.filter(pk=pk).update(needs_choice=True)
                self._left(run, "needs_choice", row, str(exc) or "Needs a choice.")
            except Refused as exc:
                C.objects.filter(pk=pk).update(error=str(exc)[:500])
                self._left(run, "failed", row, str(exc))
            except DatabaseError:
                raise  # a lock somebody holds: the batch is tried again
            except Exception as exc:  # noqa: BLE001 - one odd change never stops a run
                # The type only: the text may quote the record.
                log.error("catalyst accept: %s broke off: %s", pk, type(exc).__name__)
                C.objects.filter(pk=pk).update(error=ODD)
                self._left(run, "failed", row, ODD)
        return run.done >= len(opened.ids)

    @staticmethod
    def _count(run, what: str) -> None:
        run.counts[what] = run.counts.get(what, 0) + 1

    def _left(self, run, what: str, row, why: str) -> None:
        self._count(run, what)
        RunIssue.objects.create(run=run, number=run.done, message=why,
                                data={"id": str(row.pk), "name": row.name})

    def ended(self, run):
        """A sync that read meanwhile goes on now."""
        from . import catalyst_sync as sync

        conn_id = run.params["connection"]
        conn = CatalystConnection.objects.filter(pk=conn_id).first()
        if conn is not None and sync.waits_for_accept(conn):
            transaction.on_commit(lambda: sync.enqueue(conn_id, asked=True), robust=True)

    def page(self, run):
        url = f"/catalyst/{run.params['connection']}?tab=review"
        if run.counts.get("needs_choice") and not run.counts.get("failed"):
            return f"{url}&state=choice"
        return f"{url}&state=failed" if run.counts.get("failed") else url

    def notice(self, run):
        n = run.counts
        rest = [f"{n[k]:,} {word}" for k, word in (
            ("needs_choice", "need a choice"), ("failed", "failed")) if n.get(k)]
        said = f"{n.get('accepted', 0):,} accepted"
        if run.state == run.FAILED:
            return f"{run.title}: accepting stopped after {run.done:,}", \
                ", ".join([said, *rest]) + f". {run.detail}"
        return f"{run.title}: {said}", ", ".join(rest)

    def issues_file(self, run):
        """The changes that were not taken, and why."""
        from api.bulk_runs import BulkRun

        return BulkRun.issues_file(self, run)


register(AcceptRun())


def run_status(run, request) -> dict:
    """What the connection's page shows of it, to anybody who sees the review
    list: a second person must not wonder where the rows go."""
    from jobs.runs_api import run_json, visible

    out = run_json(run, request)
    return {k: out[k] for k in (
        "id", "state", "waiting", "total", "done", "counts", "detail", "cancelling",
        "started_by", "mine", "created_at", "started_at", "finished_at")} | {
        "waiting": out["waiting"] or (
            "Waiting for the sync to finish"
            if run.active and not run.done and comparing(run.params["connection"]) else ""),
        "may_stop": run.active and visible(request).filter(pk=run.pk).exists(),
    }
