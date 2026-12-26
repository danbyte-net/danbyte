"""The ServiceNow import: read, compare, queue proposals.

A run never changes the inventory while it reads. It queues proposals, and in
Automatic mode applies the ones that need no person once the read is over -
but never what a first run raised. A run of the same data twice queues
nothing new.

Two kinds of run. An incremental one reads the records changed since the last
run; once a night, and for *Sync now*, a full pass reads everything. Only a
full pass that got every counted row of every table may start the clock on a
record it did not meet, because a short answer can mean "not allowed to see".
Nothing is ever deleted from the inventory.
"""
from __future__ import annotations

import logging
import uuid
from contextlib import contextmanager
from datetime import UTC, timedelta
from itertools import batched

from django.db import connection as db_connection
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from core import sync_lanes
from core.storable import store_each

from . import servicenow_runs as runs_
from .accept_runs import alone, going
from .models import (
    ServiceNowAsset,
    ServiceNowChange,
    ServiceNowConnection,
    ServiceNowLink,
    ServiceNowRun,
)
from .servicenow_apply import NeedsChoice, Refused, accept
from .servicenow_assets import ASSET_TABLE
from .servicenow_client import ServiceNowClient, ServiceNowError
from .servicenow_custom import remember_new_choices
from .servicenow_fields import digest
from .servicenow_plan import KEPT_WHEN_CONTESTED, ImportConfig, Planner
from .toggles import integration_enabled

log = logging.getLogger("danbyte.external_sync")

C = ServiceNowChange
#: Seconds one run may spend talking to ServiceNow, and the job around it.
SYNC_BUDGET = 3000
JOB_TIMEOUT = runs_.JOB_TIMEOUT
#: A queue mark older than this belongs to a job that died.
QUEUED_TTL = timedelta(hours=2)
#: How far an incremental run reaches back behind the last one. Wide, because
#: ServiceNow may read a date in a query in the account's time zone.
OVERLAP = timedelta(hours=14)
#: The full pass is due once this hour has passed, in the server's time zone.
FULL_PASS_HOUR = 2
RETRY_SECONDS = 900
LOCK_CLASS = 0x534E  # "SN"


WAITS = "An accept was going on. It starts again when that is through."


class Stopped(Exception):
    """The connection, the tenant or the switch went away during the run."""


# ─── One run at a time ───────────────────────────────────────────────────────


def _lock_key(connection_id) -> int:
    return (uuid.UUID(str(connection_id)).int & 0x7FFFFFFF)


@contextmanager
def connection_lock(connection_id):
    """Yields whether this process may run the connection now."""
    args = [LOCK_CLASS, _lock_key(connection_id)]
    with db_connection.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_lock(%s, %s)", args)
        got = bool(cur.fetchone()[0])
    try:
        yield got
    finally:
        if got:
            try:
                with db_connection.cursor() as cur:
                    cur.execute("SELECT pg_advisory_unlock(%s, %s)", args)
            except Exception:  # noqa: BLE001 - a dropped connection released it
                log.warning("could not release the ServiceNow lock of %s", connection_id)


def skip_reason(conn) -> str:
    """Why a connection may not run, or ""."""
    if conn is None or not conn.enabled:
        return "gone-or-disabled"
    if not conn.tenant.is_active:
        return "tenant-inactive"
    if not integration_enabled(conn.tenant, "servicenow"):
        return "toggle-off"
    if not conn.setup_at or not conn.import_tables:
        return "not-set-up"
    return ""


def _load(conn_id):
    return ServiceNowConnection.objects.filter(pk=conn_id).select_related(
        "tenant", "vrf").first()


def full_pass_due(conn, now) -> bool:
    if conn.last_full_at is None or conn.synced_through is None:
        return True
    local = timezone.localtime(now)
    night = local.replace(hour=FULL_PASS_HOUR, minute=0, second=0, microsecond=0)
    if night > local:
        night -= timedelta(days=1)
    return conn.last_full_at < night


# ─── The run ─────────────────────────────────────────────────────────────────


def run_sync(conn_id: str, full: bool = False) -> dict:
    """RQ job: one run of one connection. A scheduled run (``full`` false)
    waits for ``retry_at``; a full one is asked for and runs."""
    try:
        conn = _load(conn_id)
        why = skip_reason(conn)
        if why:
            return {"skipped": why}
        if not full and conn.retry_at and conn.retry_at > timezone.now():
            return {"skipped": "waiting"}
        with connection_lock(conn_id) as got:
            if not got:
                return {"skipped": "running"}
            with alone(conn_id) as free:
                result = _run(conn, full) if free else _wait(conn, full)
                if result.get("skipped") == "setup-changed":
                    # Again under the new setup, if its save asked for a run.
                    conn = _load(conn_id)
                    why = skip_reason(conn) or ("" if conn.setup_sync else "waiting")
                    result = {"skipped": why} if why else _run(conn, True)
        if not free and going(conn_id) is None:
            go_on(conn)  # it ended before the record was there
        return result
    finally:
        ServiceNowConnection.objects.filter(pk=conn_id).update(queued_at=None)


def _wait(conn, full: bool) -> dict:
    """An accept is going on. The record says so, and :func:`go_on` finds it."""
    record = ServiceNowRun(
        tenant_id=conn.tenant_id, connection=conn, started_at=timezone.now(), full=full)
    runs_.finish(record, state=ServiceNowRun.STOPPED, error=WAITS)
    return {"skipped": "accepting"}


def go_on(conn) -> None:
    """The accept a run waited for is through."""
    last = conn.runs.order_by("-started_at").first()
    if last is None or last.error != WAITS or skip_reason(_load(conn.pk)):
        return
    ServiceNowConnection.objects.filter(pk=conn.pk).update(queued_at=None)
    enqueue(conn.pk, full=last.full)


#: What a run that stopped early says in its record.
_STOPPED = {
    "setup-changed": "The import setup changed during the run.",
    "toggle-off": "ServiceNow was turned off for the tenant.",
    "gone-or-disabled": "The connection was disabled.",
    "tenant-inactive": "The tenant was deactivated.",
    "not-set-up": "The import setup was removed.",
}


def _run(conn, full: bool) -> dict:
    now = timezone.now()
    full = full or full_pass_due(conn, now)
    record = runs_.start(conn, full=full, now=now)
    R = ServiceNowRun
    with runs_.collecting() as made:
        try:
            counts = scan(conn, full=full, now=now)
            applied: dict = {}
            if conn.sync_mode == "auto":
                counts["applied"] = apply_unattended(conn, tally=applied)
                ServiceNowConnection.objects.filter(pk=conn.pk).update(
                    last_sync_counts=counts)
            runs_.finish(record, state=R.OK, made=made, counts=counts, applied=applied,
                         unmatched_since=now)
        except Stopped as exc:
            runs_.finish(record, state=R.STOPPED, made=made,
                         error=_STOPPED.get(str(exc), str(exc)))
            return {"skipped": str(exc)}
        except ServiceNowError as exc:
            wait = exc.retry_after or RETRY_SECONDS
            _finish(conn, last_sync_status="failed", last_sync_error=str(exc),
                    retry_at=now + timedelta(seconds=min(wait, 86_400))
                    if exc.code == "rate_limited" else None)
            runs_.finish(record, state=R.FAILED, made=made, error=str(exc))
            log.warning("servicenow sync %s failed: %s", conn.name, exc)
            return {"error": str(exc)}
        except BaseException as exc:
            # Every exit closes the record: a job timeout or a worker shutting
            # down too, as far as the database still answers.
            text = "The import stopped on an error in Danbyte. See the server log."
            try:
                _finish(conn, last_sync_status="failed", last_sync_error=text)
                runs_.finish(record, state=R.FAILED, made=made, error=text)
            except Exception:  # noqa: BLE001 - the first error is the one to raise
                log.warning("could not close the ServiceNow run of %s", conn.name)
            # The type only: the text may quote a record.
            log.error("servicenow sync %s stopped: %s", conn.name, type(exc).__name__)
            raise
    log.info("servicenow sync %s: %s", conn.name, counts)
    return counts


def _finish(conn, **fields) -> None:
    """A queryset update: a run is not an edit, so the change log skips it."""
    ServiceNowConnection.objects.filter(pk=conn.pk).update(
        last_sync_at=timezone.now(), **fields)


def scan(conn, *, full: bool, now) -> dict:
    """Read and queue. Raises rather than finish half a job quietly: what was
    queued so far is true, but nothing is concluded from what was not read."""
    first = conn.last_full_at is None
    config = ImportConfig.stored(conn)
    scans: dict = {}
    query = ""
    if not full:
        since = (conn.synced_through - OVERLAP).astimezone(UTC)
        query = f"sys_updated_on>={since:%Y-%m-%d %H:%M:%S}"
    with ServiceNowClient(conn, budget=SYNC_BUDGET) as client:
        planner = Planner(conn, config, client, full=full)
        queue_sites(conn, planner, held=first, now=now)
        for _table, outcomes in planner.read(scans, query=query):
            fresh = _load(conn.pk)
            why = skip_reason(fresh)
            if why:
                raise Stopped(why)
            if fresh.setup_at != conn.setup_at:
                raise Stopped("setup-changed")
            store_each(
                lambda some: store_page(conn, some, held=first, now=now), outcomes,
                lambda o: planner.unstorable(o.record))
            contest_earlier(conn, planner, now=now)

    # Assets are judged apart: a category without assets reads as no rows,
    # which must not hold back the devices' clock.
    devices = [s for t, s in scans.items() if t != ASSET_TABLE]
    complete = full and bool(devices) and all(s.complete for s in devices)
    assets = full and ASSET_TABLE in scans and scans[ASSET_TABLE].complete
    counts = {
        **planner.counts, "full": full, "complete": complete,
        "hidden": sum(s.hidden for s in scans.values()),
        "skipped_by": dict(planner.skipped.most_common(20)),
    }
    if complete or assets:
        counts["missing"] = flag_missing(conn, config, now, devices=complete, assets=assets)
    if complete:
        drop_stale(conn, now, **({} if assets else {"exclude": ASSET_TABLE}))
    elif full:
        drop_stale(conn, now, kinds=(C.SITE,))
        if assets:
            drop_stale(conn, now, table=ASSET_TABLE)
    remember_new_choices(conn, planner.new_choices)
    summary = ", ".join(f"{n} {why}" for why, n in planner.skipped.most_common(5))
    conn.record_skipped(planner.skip_samples, summary=summary)
    fields = {
        "last_sync_status": "ok", "last_sync_error": "", "retry_at": None,
        "last_sync_counts": counts, "synced_through": now,
        "last_sync_skipped": conn.last_sync_skipped,
    }
    if full:
        fields.update(last_full_at=now, unmatched_models=planner.unmatched_models())
    # Only if the setup is still the one this run worked with.
    ServiceNowConnection.objects.filter(pk=conn.pk, setup_at=conn.setup_at).update(
        last_sync_at=timezone.now(), **fields)
    return counts


def store_page(conn, outcomes, *, held: bool, now) -> None:
    """Queue, refresh or drop the proposals of one page."""
    ids = [o.record.sys_id for o in outcomes]
    with transaction.atomic():
        rows = {
            c.sys_id: c for c in C.objects.select_for_update(of=("self",)).filter(
                connection=conn, sys_id__in=ids).order_by("pk")
        }
        # Read after the lock: an accept may have linked a record since the
        # page was compared. Its proposal is then settled, not due again.
        linked = dict(ServiceNowLink.objects.filter(
            connection=conn, sys_id__in=ids, device__isnull=False,
        ).values_list("sys_id", "device_id"))
        linked.update(ServiceNowAsset.objects.filter(
            Q(device__isnull=False) | Q(item__isnull=False), connection=conn, sys_id__in=ids,
        ).values_list("sys_id", "device_id"))
        ServiceNowLink.objects.filter(connection=conn, sys_id__in=ids).update(
            last_seen_at=now, missing_since=None)
        ServiceNowAsset.objects.filter(connection=conn, sys_id__in=ids).update(
            last_seen_at=now, missing_since=None)
        create, update, drop = [], [], []
        for o in outcomes:
            row = rows.get(o.record.sys_id)
            # An asset that is linked and now has nothing to say drops its row.
            quiet = o.record.table == ASSET_TABLE and o.kind == "skipped"
            if o.kind not in (C.UPDATE, "same") and not quiet and o.record.sys_id in linked:
                continue
            if o.kind in ("same", "skipped"):
                if row is None:
                    continue
                if o.settled and row.ignored and row.kind == C.UPDATE:
                    row.last_seen_at = now
                    update.append(row)
                else:
                    drop.append(row.pk)
                continue
            if row is None:
                row = C(tenant_id=conn.tenant_id, connection=conn,
                        sys_id=o.record.sys_id, held=held)
                create.append(row)
            else:
                if row.ignored and (o.kind == C.UPDATE or row.fingerprint != o.fingerprint):
                    row.ignored = False
                if row.kind != o.kind or row.detail != o.detail:
                    row.error = ""
                update.append(row)
            row.kind, row.table, row.name = o.kind, o.record.table, o.record.name or row.name
            row.device_id, row.site_id = o.device_id, o.site_id
            row.detail, row.fingerprint = o.detail, o.fingerprint
            row.needs_choice, row.held = o.needs_choice, row.held or o.held
            row.last_seen_at, row.updated_at = now, now
        C.objects.bulk_create(create)
        C.objects.bulk_update(update, [
            "kind", "table", "name", "device", "site", "detail", "fingerprint",
            "needs_choice", "held", "ignored", "error", "last_seen_at", "updated_at"])
        C.objects.filter(pk__in=drop).delete()


def contest_earlier(conn, planner, *, now) -> None:
    """Records of earlier pages whose match turned out not to be the only one.
    One an earlier run queued was not counted by this one: it only adds to
    the ambiguous. One a person ignored stays as it is."""
    if not planner.contested:
        return
    for row in C.objects.filter(
        connection=conn, sys_id__in=planner.contested, kind__in=(C.LINK, C.NEW),
        ignored=False,
    ):
        row.detail = {
            **{k: row.detail[k] for k in KEPT_WHEN_CONTESTED if k in row.detail},
            "reason": planner.contested[row.sys_id],
            "candidates": [str(row.device_id)] if row.device_id else [],
        }
        C.objects.filter(pk=row.pk, kind=row.kind).update(
            kind=C.AMBIGUOUS, device=None, needs_choice=True, detail=row.detail)
        if row.last_seen_at == now and planner.counts[row.kind] > 0:
            planner.counts[row.kind] -= 1
        planner.counts[C.AMBIGUOUS] += 1
    planner.contested.clear()


def queue_sites(conn, planner, *, held: bool, now) -> None:
    """One proposal per ticked location that has no site yet."""
    for sys_id, spot in planner.config.places.items():
        if spot.site_id or not spot.create:
            continue
        node = planner.tree.nodes.get(sys_id, {})
        mark = digest([spot.name])
        row, made = C.objects.get_or_create(
            connection=conn, sys_id=sys_id,
            defaults={"tenant_id": conn.tenant_id, "kind": C.SITE, "table": "cmn_location",
                      "name": spot.name, "held": held, "fingerprint": mark},
        )
        if not made and row.fingerprint != mark:
            row.ignored, row.error = False, ""
        row.name, row.fingerprint, row.last_seen_at = spot.name, mark, now
        row.detail = {"address": node.get("address", ""),
                      "info": {"location": planner.tree.path(sys_id)}}
        row.save()


def flag_missing(conn, config, now, *, devices: bool = True, assets: bool = False) -> int:
    """After a complete full pass: start or check the clock of every linked
    record it did not meet. Returns how many are missing. ``devices`` and
    ``assets`` say which reads were complete."""
    unseen = Q(last_seen_at__lt=now) | Q(last_seen_at__isnull=True)
    sets = []
    if devices:
        sets.append(ServiceNowLink.objects.filter(
            connection=conn, table__in=[t["table"] for t in config.tables],
            device__isnull=False,
        ).filter(unseen))
    if assets and config.assets:
        sets.append(ServiceNowAsset.objects.filter(
            Q(device__isnull=False) | Q(item__isnull=False), connection=conn,
        ).filter(unseen).annotate(missing_site_id=F("item__site_id")))
    total = 0
    for gone in sets:
        gone.filter(missing_since=None).update(missing_since=now)
        due = gone.filter(missing_since__lte=now - timedelta(days=conn.grace_days))
        for links in batched(due.order_by("pk").iterator(chunk_size=500), 500, strict=False):
            _queue_missing(conn, links, now)
        total += gone.count()
    return total


def _queue_missing(conn, links, now) -> None:
    rows = {c.sys_id: c for c in C.objects.filter(
        connection=conn, sys_id__in=[k.sys_id for k in links])}
    create, update = [], []
    for link in links:
        row = rows.get(link.sys_id)
        if row is None:
            row = C(tenant_id=conn.tenant_id, connection=conn, sys_id=link.sys_id)
            create.append(row)
        else:
            update.append(row)
        if row.kind != C.MISSING:
            row.ignored, row.error = False, ""
        row.kind, row.table, row.name = C.MISSING, link.table, link.name or link.sys_id
        row.device_id, row.needs_choice = link.device_id, False
        row.site_id = getattr(link, "missing_site_id", None)
        row.detail = {"since": link.missing_since.isoformat()}
        row.fingerprint = digest(row.detail)
        row.last_seen_at, row.updated_at = now, now
    C.objects.bulk_create(create)
    C.objects.bulk_update(update, [
        "kind", "table", "name", "device", "site", "needs_choice", "detail", "fingerprint",
        "ignored", "error", "last_seen_at", "updated_at"])


def drop_stale(conn, now, kinds=None, *, table: str = "", exclude: str = "") -> None:
    """Proposals this pass did not make again: their record is gone, or their
    location is no longer ticked."""
    rows = C.objects.filter(connection=conn).filter(
        Q(last_seen_at__lt=now) | Q(last_seen_at__isnull=True))
    if kinds:
        rows = rows.filter(kind__in=kinds)
    if table:
        rows = rows.filter(table=table)
    if exclude:
        rows = rows.exclude(table=exclude)
    rows.delete()


def apply_unattended(conn, tally: dict | None = None) -> int:
    """Automatic mode: accept what needs no person, sites first. ``tally``
    gets the number accepted per kind."""
    done = 0
    tally = {} if tally is None else tally
    for kinds in ((C.SITE,), (C.NEW, C.LINK, C.UPDATE)):
        ids = list(C.objects.filter(
            connection=conn, kind__in=kinds, ignored=False, needs_choice=False, held=False,
        ).order_by("name").values_list("pk", "kind"))
        for n, (pk, kind) in enumerate(ids):
            if n % 50 == 0:
                fresh = _load(conn.pk)
                if skip_reason(fresh) or fresh.sync_mode != "auto":
                    return done
            try:
                accept(pk, tenant=conn.tenant)
                done += 1
                tally[kind] = tally.get(kind, 0) + 1
            except NeedsChoice:
                C.objects.filter(pk=pk).update(needs_choice=True)
            except Refused as exc:
                C.objects.filter(pk=pk).update(error=str(exc)[:500])
    return done


# ─── Queueing ────────────────────────────────────────────────────────────────


def lane(conn_id) -> str:
    return f"servicenow-{conn_id}"


def enqueue(conn_id, *, full: bool = False, queue=None) -> bool:
    """Queue a run unless one is queued or going; True when this call did."""
    now = timezone.now()
    took = ServiceNowConnection.objects.filter(pk=conn_id).filter(
        Q(queued_at=None) | Q(queued_at__lt=now - QUEUED_TTL)).update(queued_at=now)
    if not took:
        # One is there already. If a person asks and it only waits, its place
        # behind the scheduled work is taken by theirs.
        return full and sync_lanes.submit(
            lane(conn_id), run_sync, str(conn_id), full, timeout=JOB_TIMEOUT, asked=True,
        ) == sync_lanes.QUEUED
    try:
        sync_lanes.put(lane(conn_id), run_sync, str(conn_id), full, timeout=JOB_TIMEOUT,
                       asked=full, queue=queue)
    except Exception:
        ServiceNowConnection.objects.filter(pk=conn_id).update(queued_at=None)
        raise
    return True


def due(conn, now) -> bool:
    if conn.sync_mode == "manual" or (conn.retry_at and conn.retry_at > now):
        return False
    if conn.last_sync_at is None:
        return True
    return now - conn.last_sync_at >= timedelta(minutes=max(conn.poll_interval_minutes, 5))


def enqueue_due(now=None, queue=None) -> int:
    """Called by the ``external_sync`` beat."""
    now = now or timezone.now()
    return sum(
        enqueue(conn.pk, queue=queue)
        for conn in ServiceNowConnection.objects.filter(
            enabled=True, tenant__is_active=True, setup_at__isnull=False,
        ).select_related("tenant")
        if not skip_reason(conn) and due(conn, now) and not going(conn.pk)
        and not sync_lanes.resting(lane(conn.pk), now=now)
    )
