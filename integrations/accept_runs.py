"""Accepting many proposals of an import as a background run (``jobs.runs``).

Shared by the imports that queue proposals for a person to accept: Catalyst
Center and ServiceNow. What differs between them is a :class:`Source`.

The run keeps the ids it was given, new sites first, and takes them one by one
as the person who asked, a batch at a time. It and a sync keep out of each
other's way: a sync writes only while no accept is going on (:func:`alone`),
and an accept that finds one writing gives its worker back until it is through.
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from importlib import import_module

from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import DatabaseError, transaction
from django.db import connection as db_connection
from django.db.models import Q
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from auth_api import rbac
from jobs import run_files, runs
from jobs.models import BackgroundRun, RunIssue
from jobs.runs import Handler, KeyReused, Later, QueueDown, Stop, create, register

from .toggles import integration_enabled

log = logging.getLogger("danbyte.external_sync")

KIND = "accept"
#: Fewer are taken in the request itself.
DIRECT = 10
MAX_IDS = 10_000
#: Seconds after which a batch is saved: the pace of the count, and how long a
#: lock on a device is held.
BATCH_SECONDS = 1.0
ODD = "It stopped on an error in Danbyte. See the server log."
START_LOCK = 0x4344  # "CD": one start at a time per connection
WRITE_LOCK = 0x4345  # "CE": held by a sync while it compares and writes


# ─── What differs per import ─────────────────────────────────────────────────


@dataclass(frozen=True)
class Source:
    #: The switch, the start of its modules' names, and its page.
    key: str
    label: str
    connection: str
    change: str

    @property
    def connections(self):
        return apps.get_model("integrations", self.connection).objects

    @property
    def changes(self):
        return apps.get_model("integrations", self.change).objects

    @property
    def apply(self):
        return import_module(f"integrations.{self.key}_apply")

    @property
    def sync(self):
        return import_module(f"integrations.{self.key}_sync")

    @property
    def slug(self) -> str:
        return self.change.lower()

    def visible(self, request, tenant):
        """The review rows the reader may see. A row shows the device's
        values, so it takes seeing the device."""
        from api.models import Device

        rows = rbac.restrict_queryset(
            self.changes.filter(tenant=tenant), request.user, tenant, self.slug, "view")
        if request.user.is_superuser:
            return rows
        return rows.filter(Q(device=None) | Q(device__in=rbac.restrict_queryset(
            Device.objects.filter(tenant=tenant), request.user, tenant, "device", "view",
        ).values("pk")))

    def prepare(self, conn):
        """What the changes of a run share, for :meth:`accept`."""

    def check(self, run, request) -> None:
        """Before each batch; raises ``Stop``."""

    def accept(self, pk, run, shared, **who) -> None:
        self.apply.accept(pk, **who)


class CatalystSource(Source):
    def prepare(self, conn):
        from .catalyst_modules import Modules

        return Modules(conn)

    def check(self, run, request):
        from .catalyst_api import visible_module_types

        types = {t for picks in (run.params.get("modules") or {}).values()
                 for t in picks.values() if t}
        if types and visible_module_types(request).filter(pk__in=types).count() < len(types):
            raise Stop("A chosen module type is no longer there.")

    def accept(self, pk, run, shared, **who):
        self.apply.accept(pk, bays=run.params.get("modules"), modules=shared, **who)


CATALYST = CatalystSource(
    "catalyst", "Catalyst Center", "CatalystConnection", "CatalystChange")
SERVICENOW = Source(
    "servicenow", "ServiceNow", "ServiceNowConnection", "ServiceNowChange")
SOURCES = {s.connection.lower(): s for s in (CATALYST, SERVICENOW)}


# ─── One at a time ───────────────────────────────────────────────────────────


class Going(Exception):
    """An accept of this connection is under way; ``run`` is it."""

    def __init__(self, run):
        super().__init__("An accept is already going on.")
        self.run = run


def _key(lock: int, conn_id) -> list[int]:
    return [lock, uuid.UUID(str(conn_id)).int & 0x7FFFFFFF]


def _call(function: str, lock: int, conn_id) -> bool:
    with db_connection.cursor() as cur:
        cur.execute(f"SELECT {function}(%s, %s)", _key(lock, conn_id))
        return bool(cur.fetchone()[0])


@contextmanager
def alone(conn_id):
    """The part of a sync that no accept may overlap; yields whether it may
    run. The lock first and then the look: an accept that starts in between
    sees the lock and waits."""
    if not _call("pg_try_advisory_lock", WRITE_LOCK, conn_id):
        yield False
        return
    try:
        yield going(conn_id) is None
    finally:
        try:
            _call("pg_advisory_unlock", WRITE_LOCK, conn_id)
            _wake(conn_id)
        except DatabaseError:
            # A dropped connection released it, and the minute sweep asks for
            # the accept again.
            log.warning("could not release the write lock of %s", conn_id)


def _wake(conn_id) -> None:
    """An accept that waited for the sync."""
    run = _of(conn_id).filter(state=BackgroundRun.QUEUED).first()
    if run is not None:
        runs.nudge(run)


def writing(conn_id) -> bool:
    """Whether a sync is in that part now."""
    with db_connection.cursor() as cur:
        cur.execute(
            "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE locktype = 'advisory' AND granted"
            " AND classid = %s AND objid = %s AND objsubid = 2 AND database ="
            " (SELECT oid FROM pg_database WHERE datname = current_database()))",
            _key(WRITE_LOCK, conn_id))
        return bool(cur.fetchone()[0])


@contextmanager
def _starting(conn_id):
    with db_connection.cursor() as cur:
        cur.execute("SELECT pg_advisory_lock(%s, %s)", _key(START_LOCK, conn_id))
    try:
        yield
    finally:
        _call("pg_advisory_unlock", START_LOCK, conn_id)


def _of(conn_id):
    return BackgroundRun.objects.filter(kind=KIND, params__connection=str(conn_id))


def going(conn_id) -> BackgroundRun | None:
    return _of(conn_id).filter(state__in=BackgroundRun.ACTIVE).first()


def start(request, source: Source, conn, ids: list[str], **params) -> BackgroundRun:
    """Open the run; :class:`Going` when the connection has one."""
    with _starting(conn.pk):
        now = going(conn.pk)
        if now is not None:
            raise Going(now)
        return create(
            request, conn.tenant, kind=KIND, title=conn.name,
            object_type=source.connection.lower(),
            params={"connection": str(conn.pk), **params}, total=len(ids),
            chunks=[json.dumps(ids).encode()])


# ─── The run ─────────────────────────────────────────────────────────────────


class AcceptRun(Handler):
    kind = KIND
    unit = "change"

    def open(self, run, beat):
        try:
            ids = json.loads(run_files.input_path(run).read_bytes())
        except FileNotFoundError:
            raise Stop("The list of changes is no longer there.") from None
        source, conn = self._connection(run)
        if writing(conn.pk):
            raise Later
        return ids, source.prepare(conn)

    @staticmethod
    def _connection(run):
        source = SOURCES[run.object_type]
        conn = source.connections.filter(
            pk=run.params["connection"], tenant_id=run.tenant_id).select_related("tenant").first()
        if conn is None:
            raise Stop(f"The {source.label} connection was removed.")
        if not integration_enabled(conn.tenant, source.key):
            raise Stop(f"{source.label} was turned off for the tenant.")
        return source, conn

    def step(self, run, opened, request, tenant, limit):
        ids, shared = opened
        source, conn = self._connection(run)
        if not rbac.has_action(request.user, tenant, source.slug, "change"):
            raise Stop("You may no longer accept changes.")
        source.check(run, request)
        rows, why = source.changes, source.apply
        end = time.monotonic() + BATCH_SECONDS
        first = run.done
        while run.done < len(ids):
            if run.done > first and (time.monotonic() > end or limit and run.done - first >= limit):
                break
            pk = ids[run.done]
            run.done += 1
            row = source.visible(request, tenant).filter(
                pk=pk, connection=conn, ignored=False).only("id", "name").first()
            try:
                if row is None:
                    raise why.Gone
                source.accept(pk, run, shared, tenant=tenant, user=request.user, request=request)
                self._count(run, "accepted")
            except why.Gone:
                self._count(run, "gone")  # somebody else was quicker
            except why.NeedsChoice as exc:
                rows.filter(pk=pk).update(needs_choice=True)
                self._left(run, "needs_choice", row, str(exc) or "Needs a choice.")
            except why.Refused as exc:
                rows.filter(pk=pk).update(error=str(exc)[:500])
                self._left(run, "failed", row, str(exc))
            except DatabaseError:
                raise  # a lock somebody holds: the batch is tried again
            except Exception as exc:  # noqa: BLE001 - one odd change never stops a run
                # The type only: the text may quote the record.
                log.error("%s accept: %s broke off: %s", source.key, pk, type(exc).__name__)
                rows.filter(pk=pk).update(error=ODD)
                self._left(run, "failed", row, ODD)
        return run.done >= len(ids)

    @staticmethod
    def _count(run, what: str) -> None:
        run.counts[what] = run.counts.get(what, 0) + 1

    def _left(self, run, what: str, row, why: str) -> None:
        self._count(run, what)
        RunIssue.objects.create(run=run, number=run.done, message=why,
                                data={"id": str(row.pk), "name": row.name})

    def ended(self, run):
        """A sync that had to wait goes on. Looked for once the end is
        written: one that saw this run going on has left its word by then."""
        source, conn_id = SOURCES[run.object_type], run.params["connection"]

        def go_on():
            conn = source.connections.filter(pk=conn_id).first()
            if conn is not None:
                source.sync.go_on(conn)

        transaction.on_commit(go_on, robust=True)

    def page(self, run):
        url = f"/{SOURCES[run.object_type].key}/{run.params['connection']}?tab=review"
        return f"{url}&left={run.pk}" if _rest(run) else url

    def notice(self, run):
        said = f"{run.counts.get('accepted', 0):,} accepted"
        rest = _rest(run)
        if run.state == run.FAILED:
            return (f"{run.title}: accepting stopped after {run.done:,}",
                    ", ".join([said, *rest]) + f". {run.detail}")
        return f"{run.title}: {said}", ", ".join(rest)

    def issues_file(self, run):
        """The changes that were not taken, and why."""
        from api.bulk_runs import BulkRun

        return BulkRun.issues_file(self, run)


def _rest(run) -> list[str]:
    choice, failed = run.counts.get("needs_choice", 0), run.counts.get("failed", 0)
    return [f"{n:,} {word}" for n, word in (
        (choice, "needs a choice" if choice == 1 else "need a choice"), (failed, "failed")) if n]


register(AcceptRun())


# ─── The API ─────────────────────────────────────────────────────────────────


def status(run, request) -> dict:
    """What the connection's page shows of it, to anybody who sees the review
    list: a second person must not wonder where the rows go."""
    from jobs.runs_api import run_json, visible

    out = run_json(run, request)
    waits = run.state == BackgroundRun.QUEUED and writing(run.params["connection"])
    return {k: out[k] for k in (
        "id", "state", "total", "done", "counts", "detail", "cancelling",
        "started_by", "mine", "created_at", "started_at", "finished_at")} | {
        "waiting": "Waiting for the sync to finish" if waits else out["waiting"],
        "may_stop": run.active and visible(request).filter(pk=run.pk).exists(),
    }


def _remaining(run) -> list[str]:
    if not run.active:
        return []
    try:
        return json.loads(run_files.input_path(run).read_bytes())[run.done:]
    except FileNotFoundError:
        return []


class Ids(serializers.Serializer):
    ids = serializers.ListField(
        child=serializers.UUIDField(), allow_empty=False, max_length=MAX_IDS)


class AcceptingActions:
    """For the connections' viewset."""

    accept_source: Source

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"])
    def accepting(self, request, pk=None):
        """The accept that is going on, else the last one, whoever started it;
        ``run`` is null without one. ``?ids=1`` adds the changes it has not
        come to. ``?left=<run id>`` answers only ``left``: the changes that
        run could not accept."""
        conn = self.get_object()
        if not rbac.has_action(request.user, conn.tenant, self.accept_source.slug, "view"):
            raise PermissionDenied
        left = request.query_params.get("left")
        if left:
            try:
                run = _of(conn.pk).filter(pk=left).first()
            except (ValueError, ValidationError):
                run = None
            return Response({"left": [
                i["id"] for i in run.issues.values_list("data", flat=True)] if run else []})
        run = going(conn.pk) or _of(conn.pk).first()
        out = {"run": status(run, request) if run else None}
        if request.query_params.get("ids"):
            out["ids"] = _remaining(run) if run else []
        return Response(out)


def hand_over(request, source: Source, rows, params=None, started=None) -> Response | None:
    """With ``background`` in the body: more than a few ids go to a run. None:
    the caller takes them itself. ``rows`` are those the caller may see;
    ``started`` is called with the connection once the run is open."""
    from api.io_views import KEY_REUSED, truthy

    if not truthy(request.data.get("background")):
        return None
    ser = Ids(data=request.data)
    ser.is_valid(raise_exception=True)
    ids = set(ser.validated_data["ids"])
    if len(ids) <= DIRECT:
        return None
    found = list(rows.filter(pk__in=ids, ignored=False).select_related(None).values_list(
        "pk", "kind", "name", "connection_id"))
    if not found:
        return Response({"accepted": 0, "needs_choice": 0, "failed": [], "left": []})
    if len({r[3] for r in found}) > 1:
        raise serializers.ValidationError({"ids": "Changes of one connection at a time."})
    # New sites first: the devices wait for them.
    found.sort(key=lambda r: (r[1] != "site", r[2], str(r[0])))
    conn = source.connections.select_related("tenant").get(pk=found[0][3])
    try:
        run = start(request, source, conn, [str(r[0]) for r in found], **(params or {}))
    except Going as exc:
        return Response({"detail": str(exc), "code": "accepting",
                         "run": status(exc.run, request)}, status=409)
    except QueueDown:
        return Response({"detail": "The job queue can't be reached. Try again in a minute."},
                        status=503)
    except KeyReused:
        return Response({"detail": KEY_REUSED}, status=409)
    if started is not None:
        started(conn)
    return Response({"run": status(run, request)}, status=202)
