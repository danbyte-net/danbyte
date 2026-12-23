"""The Catalyst Center import: read, compare, queue proposals.

A run never changes the inventory while it reads. It queues proposals, and in
Automatic mode applies the ones that need no person once the read is over -
but never what a first run raised. A run of the same data twice queues
nothing new. Nothing is ever deleted from the inventory.

Reading goes in steps (:data:`STEPS`), a page at a time. Every page is stored
with where the run stands (``CatalystConnection.progress``, ``CatalystPage``),
so one that hits the controller's request limit, runs out of time or dies with
its worker goes on from there. Only then is anything compared, from what was
read; a device that disturbs the comparison is skipped with a reason.
"""
from __future__ import annotations

import logging
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta
from itertools import batched

from django.db import connection as db_connection
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from core import sync_lanes
from core.storable import store_each

from . import catalyst_client as api
from .accept_runs import alone, going
from .catalyst_apply import NeedsChoice, Refused, accept
from .catalyst_client import CatalystClient, CatalystError
from .catalyst_diagnostics import CallLog
from .catalyst_fields import SiteTree, device_row, digest, member_rows, port_row, site_row, text
from .catalyst_modules import MAX_PARTS, part_row
from .catalyst_plan import Config, Inventory, Planner
from .models import (
    CatalystChange,
    CatalystConnection,
    CatalystLink,
    CatalystPage,
    CatalystParts,
    CatalystRun,
)
from .servicenow_fields import TypeIndex
from .toggles import integration_enabled

log = logging.getLogger("danbyte.external_sync")

C = CatalystChange
R = CatalystRun
STEPS = ("sites", "assigned", "devices", "stacks", "interfaces", "modules")
#: Seconds one run may spend talking to the controller, and the job around it.
SYNC_BUDGET = 3000
JOB_TIMEOUT = 5400
#: A queue mark older than this belongs to a job that died.
QUEUED_TTL = timedelta(hours=2)
#: What an unfinished run read is worth this long.
RESUME_FOR = timedelta(hours=12)
RETRY_SECONDS = 900
#: Devices whose modules one run reads, a call each: the new and changed ones
#: first, then those read longest ago.
MODULE_READS = 300
MODULES_AGAIN = timedelta(days=7)
#: Interfaces kept of one controller.
MAX_PORTS = 500_000
KEEP_RUNS = 100
MAX_PROBLEMS = 100
LOCK_CLASS = 0x4343  # "CC"
#: The run goes on later from where it stood.
PAUSES = ("rate_limited", "timeout")
WAITS = "Goes on when the accept is through."
DIED = "The run ended without a result."


class Waits(Exception):
    """An accept is going on: what was read is compared once it is through."""


class Stopped(Exception):
    """The connection, the tenant or the switch went away during the run."""


@contextmanager
def connection_lock(connection_id):
    """Yields whether this process may run the connection now."""
    args = [LOCK_CLASS, uuid.UUID(str(connection_id)).int & 0x7FFFFFFF]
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
                log.warning("could not release the Catalyst Center lock of %s", connection_id)


def skip_reason(conn) -> str:
    """Why a connection may not run, or ""."""
    if conn is None or not conn.enabled:
        return "gone-or-disabled"
    if not conn.tenant.is_active:
        return "tenant-inactive"
    if not integration_enabled(conn.tenant, "catalyst"):
        return "toggle-off"
    if not conn.setup_at or not conn.groups:
        return "not-set-up"
    return ""


def _load(conn_id):
    return CatalystConnection.objects.filter(pk=conn_id).select_related("tenant", "vrf").first()


# ─── What was read so far ────────────────────────────────────────────────────


class Memory:
    """Keeps the pages of a preview, which reads in one go."""

    def __init__(self):
        self.state: dict = {}
        self.pages: dict[str, list] = {}

    def save(self, kind: str, rows: list, /, **state) -> None:
        self.pages.setdefault(kind, []).extend(rows)
        self.state.update(state)

    def rows(self, step: str):
        yield from self.pages.get(step, [])

    def check(self) -> None:
        pass


class Stored:
    """Keeps the pages of a run in the database, with where it stands."""

    def __init__(self, conn, client_log: CallLog, now):
        self.conn, self.log = conn, client_log
        self.mark = progress_mark(conn)
        state = conn.progress or {}
        self.resumed = _resumable(conn, now)
        if not self.resumed:
            CatalystPage.objects.filter(connection=conn).delete()
            state = {"started": now.isoformat(), "mark": self.mark, "number": 0}
        self.state = dict(state)

    def save(self, kind: str, rows: list, /, **state) -> None:
        self.check()
        self.state.update(state)
        with transaction.atomic():
            if rows:
                self.state["number"] += 1
                CatalystPage.objects.create(
                    connection=self.conn, step=kind, number=self.state["number"], rows=rows)
            CatalystConnection.objects.filter(pk=self.conn.pk).update(
                progress={**self.state, "log": self.log.dump()})

    def rows(self, step: str):
        pages = CatalystPage.objects.filter(connection=self.conn, step=step).order_by("number")
        for page in pages.iterator(chunk_size=20):
            yield from page.rows

    def check(self) -> None:
        """Stop when the connection may no longer run as it started."""
        fresh = _load(self.conn.pk)
        why = skip_reason(fresh)
        if why:
            raise Stopped(why)
        if progress_mark(fresh) != self.mark:
            raise Stopped("setup-changed")

    def clear(self) -> None:
        clear_progress(self.conn.pk)


def progress_mark(conn) -> str:
    """Changes with anything that decides what a run reads."""
    return digest([conn.address, conn.setup_at.isoformat() if conn.setup_at else ""])


def _resumable(conn, now) -> bool:
    state = conn.progress or {}
    try:
        started = datetime.fromisoformat(state["started"])
    except (KeyError, TypeError, ValueError):
        return False
    return state.get("mark") == progress_mark(conn) and now - started < RESUME_FOR


def clear_progress(conn_id) -> None:
    CatalystPage.objects.filter(connection_id=conn_id).delete()
    CatalystConnection.objects.filter(pk=conn_id).update(progress={})


# ─── Reading ─────────────────────────────────────────────────────────────────


class Reader:
    """Walks the steps, from wherever ``store.state`` says it stood.

    ``state``: ``step`` (its index), ``offset`` and ``before`` (inside a list),
    ``index`` (inside a list of ids), ``total``, ``problems`` (step → why it
    could not be read)."""

    def __init__(self, client: CatalystClient, config: Config, store, *, quick: bool = False):
        self.client, self.config, self.store = client, config, store
        #: A preview leaves out what takes one call per device.
        self.quick = quick
        store.state.setdefault("problems", {})

    def run(self) -> Inventory:
        state = self.store.state
        for n, step in enumerate(STEPS):
            if state.get("step", 0) > n:
                continue
            try:
                getattr(self, f"_{step}")()
            except CatalystError as exc:
                if exc.code in api.FATAL and exc.code != "api_unauthorized":
                    raise
                if step in ("devices", "sites"):
                    raise  # nothing can be said without them
                state["problems"][step] = exc.code
                log.warning("catalyst: %s could not be read: %s", step, exc.code)
            self.store.save(step, [], step=n + 1, offset=1, before="", index=0, total=None)
        return self._inventory()

    def _walk(self, template: str, step: str, clean, params=None, total=None) -> None:
        """Every page of a list from the stored offset."""
        state = self.store.state
        offset, before = state.get("offset") or 1, state.get("before") or ""
        while offset is not None:
            page = self.client.page(template, offset, total=total, params=params, before=before)
            rows = []
            for raw in page.rows:
                try:
                    row = clean(raw)
                except Exception:  # noqa: BLE001 - one odd record never stops a run
                    self.client.log.note(f"unreadable_{step}")
                    continue
                if row:
                    rows.append(row)
            state[f"{step}_odd"] = state.get(f"{step}_odd", 0) + page.odd
            offset = page.next
            before = api._id(page.rows[0]) if page.rows else ""
            self.store.save(step, rows, offset=offset or -1, before=before)

    def _done(self) -> bool:
        return self.store.state.get("offset") == -1

    def _sites(self) -> None:
        state = self.store.state
        if state.get("sites_api") != api.OLD_SITES:
            try:
                state["sites_api"] = api.SITES
                if not self._done():
                    self._walk(api.SITES, "sites", site_row)
                return
            except CatalystError as exc:
                if exc.code in api.FATAL or exc.code == "forbidden" or (state.get("offset") or 1) > 1:
                    raise
                state["sites_api"] = api.OLD_SITES
        if not self._done():
            self._walk(api.OLD_SITES, "sites", site_row)

    def _assigned(self) -> None:
        state = self.store.state
        tree = SiteTree(list(self.store.rows("sites")))
        if not self.config.places:
            return
        if state.get("sites_api") == api.SITES and not state.get("assigned_old"):
            try:
                self._assigned_new(tree)
                return
            except CatalystError as exc:
                if exc.code != "not_found":
                    raise
            state.update(assigned_old=True, index=0, offset=1, before="")
        self._assigned_old(tree)

    def _assigned_new(self, tree) -> None:
        state, tops = self.store.state, tree.tops()
        while (index := state.get("index") or 0) < len(tops):
            if not self._done():
                self._walk(
                    api.ASSIGNED, "assigned",
                    lambda r: {"d": text(r, "deviceId", limit=64), "s": text(r, "siteId", limit=64)},
                    params={"siteId": tops[index]})
            state.update(index=index + 1, offset=1, before="")

    def _assigned_old(self, tree) -> None:
        """One call per mapped building, then per floor it did not cover."""
        state, spots = self.store.state, tree.below(self.config.places)
        covered = {r["s"] for r in self.store.rows("assigned")}
        while (index := state.get("index") or 0) < len(spots):
            spot, rows = spots[index], []
            if spot not in covered:
                try:
                    rows = member_devices(self.client.get(api.OLD_MEMBERS, ext_id=spot), spot)
                except CatalystError as exc:
                    if exc.code in (*api.FATAL, "forbidden"):
                        raise
                    self.client.log.note("unreadable_place")
                covered |= {r["s"] for r in rows}
            self.store.save("assigned", rows, index=index + 1)

    def _devices(self) -> None:
        state = self.store.state
        if state.get("total") is None:
            state["total"] = self.client.total(api.DEVICE_COUNT)
        state["device_count"] = state["total"]
        if not self._done():
            self._walk(api.DEVICES, "devices", device_row, total=state["total"])

    def _wanted(self) -> list[dict]:
        return [d for d in self.store.rows("devices")
                if d["id"] and d["group"] in self.config.groups]

    def _stacks(self) -> None:
        if self.quick:
            return
        state = self.store.state
        ids = [d["id"] for d in self._wanted() if len(d["serials"]) > 1]
        while (index := state.get("index") or 0) < len(ids):
            rows = []
            try:
                rows = [{"d": ids[index], "m": member_rows(
                    self.client.get(api.STACK, ext_id=ids[index]))}]
            except CatalystError as exc:
                if exc.code in api.FATAL or exc.code == "forbidden":
                    raise
                self.client.log.note("unreadable_stack")
            self.store.save("stacks", rows, index=index + 1)

    def _interfaces(self) -> None:
        if self.quick or not self.config.interfaces:
            return
        state = self.store.state
        wanted = {d["id"] for d in self._wanted()}
        if state.get("total") is None:
            state["total"] = self.client.total(api.INTERFACE_COUNT)

        def keep(raw):
            row = port_row(raw)
            return row if row and row["dev"] in wanted else None

        if not self._done():
            self._walk(api.INTERFACES, "interfaces", keep, total=state["total"])

    def _modules(self) -> None:
        """What sits in the bays, for the devices whose type has any."""
        if self.quick or not self.config.modules:
            return
        state, conn = self.store.state, self.store.conn
        if state.get("module_ids") is None:
            state["module_ids"] = module_reads(conn, self._wanted(), timezone.now())
        ids = state["module_ids"]
        while (index := state.get("index") or 0) < len(ids):
            ext_id, mark = ids[index]
            try:
                rows = self._equipment(ext_id)
                state["modules_failed"] = 0
            except CatalystError as exc:
                failed = state["modules_failed"] = state.get("modules_failed", 0) + 1
                if exc.code in api.FATAL or exc.code == "forbidden" or failed >= 3:
                    raise
                self.client.log.note("unreadable_modules")
            else:
                CatalystParts.objects.update_or_create(
                    connection=conn, ext_id=ext_id,
                    defaults={"mark": mark, "read_at": timezone.now(), "rows": rows})
            self.store.save("modules", [], index=index + 1)

    def _equipment(self, ext_id: str) -> list[dict]:
        state, raw = self.store.state, None
        if not state.get("equipment_by_type"):
            try:
                raw = api.rows_of(self.client.get(api.EQUIPMENT, ext_id=ext_id))
            except CatalystError as exc:
                if exc.code != "refused":
                    raise
                state["equipment_by_type"] = True  # 2.3.5 wants to be told which
        if raw is None:
            raw = [r for kind in ("PowerSupply", "Fan") for r in api.rows_of(
                self.client.get(api.EQUIPMENT, ext_id=ext_id, params={"type": kind}))]
        rows = [r for x in raw if isinstance(x, dict) and (r := part_row(x))]
        self.client.log.rows(api.EQUIPMENT, len(rows), odd=len(raw) - len(rows))
        if any(r.get("k") not in ("power", "fan") for r in rows):
            state["equipment_full"] = True
        if not state.get("equipment_full"):
            # An older release: the modules themselves are another call.
            page = self.client.page(api.MODULES, params={"deviceId": ext_id})
            rows += [r for x in page.rows if (r := part_row(x))]
        return rows[:MAX_PARTS]

    def _inventory(self) -> Inventory:
        out = Inventory(placed="assigned" not in self.store.state["problems"])
        out.sites = list(self.store.rows("sites"))
        for r in self.store.rows("assigned"):
            if r["d"] and r["s"]:
                out.assigned[r["d"]] = r["s"]
        out.devices = list(self.store.rows("devices"))
        for r in self.store.rows("stacks"):
            out.members[r["d"]] = r["m"]
        if not self.quick and self.config.modules:
            out.parts = dict(CatalystParts.objects.filter(
                connection=self.store.conn).values_list("ext_id", "rows"))
        met = set()
        for r in self.store.rows("interfaces"):
            if len(met) >= MAX_PORTS:
                self.client.log.note("too_many_interfaces")
                break
            if (mark := (r["dev"], r["n"])) not in met:
                met.add(mark)
                out.ports.setdefault(r["dev"], []).append(r)
        return out


def module_reads(conn, devices: list[dict], now) -> list[list[str]]:
    """``[[device id, mark]]`` to read the modules of: never read or changed
    since, then those not read for a week, at most :data:`MODULE_READS`."""
    from .catalyst_modules import Modules
    from .catalyst_plan import MAKER

    types, modules = TypeIndex(conn.tenant), Modules(conn)
    cache: dict[str, bool] = {}

    def has_bays(model: str) -> bool:
        if model not in cache:
            found = types.match(MAKER, [model]) or types.match("", [model])
            cache[model] = bool(found and modules.types.of(found))
        return cache[model]

    known = {p.ext_id: p for p in CatalystParts.objects.filter(connection=conn).defer("rows")}
    fresh, old, met = [], [], set()
    for d in devices:
        if d["id"] in met or not any(has_bays(m) for m in d["models"] if m):
            continue
        met.add(d["id"])
        mark = digest([d["serials"], d["models"], d.get("cards", "")])
        last = known.get(d["id"])
        if last is None or last.mark != mark:
            fresh.append([d["id"], mark])
        elif now - last.read_at >= MODULES_AGAIN:
            old.append((last.read_at, [d["id"], mark]))
    old.sort(key=lambda x: x[0])
    return [*fresh, *(row for _at, row in old)][:MODULE_READS]


def member_devices(answer, spot: str) -> list[dict]:
    """The devices in a membership answer with the place each is in: under
    ``device`` with their site, or under ``site``."""
    out: dict[str, str] = {}
    if not isinstance(answer, dict):
        raise CatalystError("shape", "The answer is not an object.")
    groups = answer.get("device")
    for group in groups if isinstance(groups, list) else [groups]:
        if not isinstance(group, dict):
            continue
        where = text(group, "siteId", limit=64) or spot
        found = group.get("response")
        for d in found if isinstance(found, list) else []:
            if isinstance(d, dict) and (key := text(d, "id", "instanceUuid", limit=64)):
                out[key] = where
    site = answer.get("site")
    found = site.get("response") if isinstance(site, dict) else None
    for d in found if isinstance(found, list) else []:
        # A child site sits in the same list: only a device has an address.
        if isinstance(d, dict) and ("managementIpAddress" in d or "serialNumber" in d):
            if key := text(d, "id", "instanceUuid", limit=64):
                out.setdefault(key, spot)
    return [{"d": k, "s": v} for k, v in out.items()]


# ─── The run ─────────────────────────────────────────────────────────────────


def run_sync(conn_id: str, asked: bool = False) -> dict:
    """RQ job: one run of one connection. A scheduled run waits for
    ``retry_at``; one that was ``asked`` for by hand runs."""
    try:
        conn = _load(conn_id)
        why = skip_reason(conn)
        if why:
            return {"skipped": why}
        if not asked and conn.retry_at and conn.retry_at > timezone.now():
            return {"skipped": "waiting"}
        with connection_lock(conn_id) as got:
            if not got:
                return {"skipped": "running"}
            result = _run(conn)
            if result.get("skipped") == "setup-changed":
                conn = _load(conn_id)
                why = skip_reason(conn)
                result = {"skipped": why} if why else _run(conn)
            return result
    finally:
        CatalystConnection.objects.filter(pk=conn_id).update(queued_at=None)


#: What a run that stopped early says in its record.
_STOPPED = {
    "setup-changed": "The import setup changed during the run.",
    "toggle-off": "Catalyst Center was turned off for the tenant.",
    "gone-or-disabled": "The connection was disabled.",
    "tenant-inactive": "The tenant was deactivated.",
    "not-set-up": "The import setup was removed.",
}


def _run(conn) -> dict:
    now = timezone.now()
    R.objects.filter(connection=conn, state=R.RUNNING).update(
        state=R.FAILED, finished_at=now, error=DIED)
    record = R.objects.create(tenant_id=conn.tenant_id, connection=conn, started_at=now)
    calls = CallLog((conn.progress or {}).get("log") if _resumable(conn, now) else None)
    store = Stored(conn, calls, now)
    try:
        read, version = fetch(conn, store, calls)
        with alone(conn.pk) as free:
            if not free:
                raise Waits
            counts = scan(conn, store, calls, read, version, now=now)
            problems = counts.pop("problems_list")
            if conn.sync_mode == "auto":
                applied: dict = {}
                apply_unattended(conn, tally=applied)
                counts["applied"] = applied
                CatalystConnection.objects.filter(pk=conn.pk).update(last_sync_counts=counts)
        _close(record, R.OK, counts=counts, problems=problems)
        store.clear()
        remember(conn, "run", calls, state="ok", resumed=store.resumed)
    except Waits:
        _close(record, R.PAUSED, error=WAITS)
        CatalystConnection.objects.filter(pk=conn.pk).update(retry_at=timezone.now())
        remember(conn, "run", calls, state="paused", code="accepting", resumed=store.resumed)
        return {"skipped": "accepting"}
    except Stopped as exc:
        clear_progress(conn.pk)
        _close(record, R.STOPPED, error=_STOPPED.get(str(exc), str(exc)))
        return {"skipped": str(exc)}
    except CatalystError as exc:
        paused = exc.code in PAUSES and bool(store.state.get("number"))
        keep = paused or exc.code in ("rate_limited", "timeout", "unreachable")
        wait = exc.retry_after or (60 if exc.code == "timeout" else RETRY_SECONDS)
        CatalystConnection.objects.filter(pk=conn.pk).update(
            last_sync_at=timezone.now(), last_sync_status="failed", last_sync_error=str(exc),
            # Never by itself with a refused login: that locks accounts.
            retry_at=timezone.now() + timedelta(seconds=min(wait, 86_400)) if keep else None)
        if not keep:
            clear_progress(conn.pk)
        _close(record, R.PAUSED if paused else R.FAILED, error=str(exc),
               counts={"calls": sum(c["calls"] for c in calls.calls.values())})
        remember(conn, "run", calls, state="paused" if paused else "failed", code=exc.code,
                 resumed=store.resumed)
        log.warning("catalyst sync %s stopped: %s", conn.name, exc.code)
        return {"error": str(exc), "paused": paused}
    except BaseException as exc:
        # Every exit closes the record, as far as the database still answers.
        message = "The import stopped on an error in Danbyte. See the server log."
        try:
            if store.state.get("step", 0) >= len(STEPS):
                clear_progress(conn.pk)  # reading was done: the same again would fail again
            CatalystConnection.objects.filter(pk=conn.pk).update(
                last_sync_at=timezone.now(), last_sync_status="failed", last_sync_error=message,
                retry_at=timezone.now() + timedelta(seconds=RETRY_SECONDS))
            _close(record, R.FAILED, error=message)
            remember(conn, "run", calls, state="failed", code=type(exc).__name__,
                     resumed=store.resumed)
        except Exception:  # noqa: BLE001 - the first error is the one to raise
            log.warning("could not close the Catalyst Center run of %s", conn.name)
        # The type only: the text may quote a record.
        log.error("catalyst sync %s stopped: %s", conn.name, type(exc).__name__)
        raise
    log.info("catalyst sync %s: %s", conn.name, {k: v for k, v in counts.items()
                                                if isinstance(v, int)})
    return counts


def _close(record, state: str, *, counts=None, problems=None, error: str = "") -> None:
    record.finished_at, record.state, record.error = timezone.now(), state, error[:2000]
    record.counts = {**(counts or {}), "waiting": C.objects.filter(
        connection_id=record.connection_id, ignored=False).count()}
    record.problems = problems or []
    record.save()
    old = R.objects.filter(connection_id=record.connection_id).order_by(
        "-started_at").values_list("pk", flat=True)[KEEP_RUNS:]
    R.objects.filter(pk__in=list(old)).delete()


def remember(conn, part: str, calls: CallLog, **about) -> None:
    """Keep the call log for the diagnostics file. Not an edit."""
    with transaction.atomic():
        row = CatalystConnection.objects.select_for_update().filter(pk=conn.pk).first()
        if row is None:
            return
        body = {"at": timezone.now().isoformat(), **about, "log": calls.dump()}
        CatalystConnection.objects.filter(pk=conn.pk).update(
            diagnostics={**(row.diagnostics or {}), part: body})


def waits_for_accept(conn) -> bool:
    """Everything is read and only the comparison is due."""
    return (_resumable(conn, timezone.now())
            and (conn.progress or {}).get("step", 0) >= len(STEPS))


def go_on(conn) -> None:
    """The accept a run waited for is through."""
    if waits_for_accept(conn):
        enqueue(conn.pk, asked=True)


def fetch(conn, store: Stored, calls: CallLog) -> tuple[Inventory, str]:
    """What the controller has, and its version."""
    config = Config.stored(conn)
    with CatalystClient(conn, budget=SYNC_BUDGET, patient=True, log=calls) as client:
        try:
            version = api.read_version(client)
        except CatalystError as exc:
            if exc.code in api.FATAL and exc.code != "api_unauthorized":
                raise
            version = ""
        return Reader(client, config, store).run(), version


def scan(conn, store: Stored, calls: CallLog, read: Inventory, version: str, *, now) -> dict:
    """Compare and queue."""
    first = conn.last_full_at is None
    config = Config.stored(conn)
    planner = Planner(conn, config, read)
    outcomes = planner.outcomes(tick=store.check)
    # Fewer than the controller counts means it held some back.
    total = store.state.get("device_count")
    met = len({d["id"] for d in read.devices})
    got = met + store.state.get("devices_odd", 0)
    complete = bool(met) and total is not None and got >= total
    counts = {
        **{k: planner.counts[k] for k in (
            "read", "new", "link", "update", "ambiguous", "same", "skipped",
            "addresses_skipped", "not_chosen", "left_out")},
        "devices": met, "complete": complete, "hidden": max((total or 0) - got, 0),
        "interfaces": sum(len(p) for p in read.ports.values()),
        "modules": sum(len(p) for p in read.parts.values()),
        "stacks": sum(1 for u in planner.units if u.stack and u.stack["master"]),
        "calls": sum(c["calls"] for c in calls.calls.values()),
        "skipped_by": dict(planner.skipped.most_common(20)),
        "not_read": dict(store.state["problems"]),
    }
    queue_sites(conn, planner, held=first, now=now)
    for rows in batched(outcomes, 200, strict=False):
        store.check()
        store_each(
            lambda some: store_changes(conn, some, held=first, now=now), rows,
            lambda o: planner.unstorable(o.unit))
    for reachable, met_links in planner.seen_links.items():
        CatalystLink.objects.filter(connection=conn, pk__in=met_links).update(
            last_seen_at=now, missing_since=None, reachable=reachable)
    if complete:
        CatalystParts.objects.filter(connection=conn).exclude(
            ext_id__in={d["id"] for d in read.devices}).delete()
        counts["missing"] = flag_missing(conn, now)
        drop_stale(conn, now)
    else:
        drop_stale(conn, now, kinds=(C.SITE,))
    conn.record_skipped(planner.skip_samples)
    fields = {
        "last_sync_status": "ok", "last_sync_error": "", "retry_at": None,
        "last_sync_counts": counts, "last_sync_skipped": conn.last_sync_skipped,
        "last_full_at": now, "unmatched_models": planner.unmatched_models(),
    }
    if version:
        fields["version"] = version
    # Only if the setup is still the one this run worked with.
    CatalystConnection.objects.filter(pk=conn.pk, setup_at=conn.setup_at).update(
        last_sync_at=timezone.now(), **fields)
    problems = [
        {"name": o.unit.name or o.unit.serial or "Unnamed device",
         "reason": o.reason or o.detail.get("reason", "")}
        for o in outcomes
        if o.kind == C.AMBIGUOUS or (o.kind == "skipped" and o.reason not in (
            "Kind not chosen", "Building left out"))
    ][:MAX_PROBLEMS]
    return {**counts, "problems_list": problems}


# ─── The queue ───────────────────────────────────────────────────────────────


def store_changes(conn, outcomes, *, held: bool, now) -> None:
    """Queue, refresh or drop the proposals of some records."""
    keys = [o.unit.key for o in outcomes]
    with transaction.atomic():
        rows = {c.key: c for c in C.objects.select_for_update(of=("self",)).filter(
            connection=conn, key__in=keys).order_by("pk")}
        # Read after the lock: an accept may have linked a record since it was
        # compared. Its proposal is then settled, not due again.
        linked = set(CatalystLink.objects.filter(
            connection=conn, key__in=keys, device__isnull=False).values_list("key", flat=True))
        create, update, drop = [], [], []
        for o in outcomes:
            row = rows.get(o.unit.key)
            if o.kind not in (C.UPDATE, "same", "skipped") and o.unit.key in linked:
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
                row = C(tenant_id=conn.tenant_id, connection=conn, key=o.unit.key, held=held)
                create.append(row)
            else:
                if row.ignored and (o.kind == C.UPDATE or row.fingerprint != o.fingerprint):
                    row.ignored = False
                if row.kind != o.kind or row.detail != o.detail:
                    row.error = ""
                update.append(row)
            row.kind, row.ext_id, row.name = o.kind, o.unit.ext_id, o.unit.name or row.name
            row.device_id, row.site_id = o.device_id, o.site_id
            row.detail, row.fingerprint = o.detail, o.fingerprint
            row.needs_choice, row.held = o.needs_choice, row.held or o.held
            row.last_seen_at, row.updated_at = now, now
        C.objects.bulk_create(create)
        C.objects.bulk_update(update, [
            "kind", "ext_id", "name", "device", "site", "detail", "fingerprint", "needs_choice",
            "held", "ignored", "error", "last_seen_at", "updated_at"])
        C.objects.filter(pk__in=drop).delete()


def queue_sites(conn, planner, *, held: bool, now) -> None:
    """One proposal per place that is to become a site and has none yet."""
    for ext_id, spot in planner.config.places.items():
        if spot.site_id or not spot.create:
            continue
        node = planner.tree.nodes.get(ext_id, {})
        mark = digest([spot.name])
        row, made = C.objects.get_or_create(
            connection=conn, key=f"site:{ext_id}",
            defaults={"tenant_id": conn.tenant_id, "kind": C.SITE, "ext_id": ext_id,
                      "name": spot.name, "held": held, "fingerprint": mark})
        if not made and row.fingerprint != mark:
            row.ignored, row.error = False, ""
        row.name, row.fingerprint, row.last_seen_at = spot.name, mark, now
        row.detail = {"address": node.get("address", ""),
                      "info": {"location": planner.tree.path(ext_id)}}
        row.save()


def flag_missing(conn, now) -> int:
    """After a read that got every device: start or check the clock of every
    linked one it did not meet. Returns how many are missing."""
    from .catalyst_apply import missing_status

    gone = CatalystLink.objects.filter(connection=conn, device__isnull=False).filter(
        Q(last_seen_at__lt=now) | Q(last_seen_at__isnull=True))
    gone.filter(missing_since=None).update(missing_since=now)
    due = gone.filter(missing_since__lte=now - timedelta(days=conn.grace_days))
    status = missing_status(conn.tenant)
    for links in batched(due.order_by("pk").iterator(chunk_size=500), 500, strict=False):
        rows = {c.key: c for c in C.objects.filter(
            connection=conn, key__in=[k.key for k in links])}
        for link in links:
            row = rows.get(link.key) or C(
                tenant_id=conn.tenant_id, connection=conn, key=link.key)
            detail = {"since": link.missing_since.isoformat(), "status": status}
            if row.kind != C.MISSING:
                row.ignored, row.error = False, ""
            row.kind, row.ext_id, row.name = C.MISSING, link.ext_id, link.name or link.key
            row.device_id, row.site_id, row.needs_choice = link.device_id, None, False
            row.detail, row.fingerprint, row.last_seen_at = detail, digest(detail), now
            row.save()
    return gone.count()


def drop_stale(conn, now, kinds=None) -> None:
    """Proposals this run did not make again."""
    rows = C.objects.filter(connection=conn).filter(
        Q(last_seen_at__lt=now) | Q(last_seen_at__isnull=True))
    if kinds:
        rows = rows.filter(kind__in=kinds)
    rows.delete()


def only_guesses(change) -> bool:
    """Nothing in it but modules that are likely and not certain: those wait
    for a person."""
    entries = (change.detail or {}).get("entries") or []
    return change.kind == C.UPDATE and bool(entries) and all(
        e["field"] == "modules" and not e.get("certain") for e in entries)


def apply_unattended(conn, tally: dict) -> None:
    """Automatic mode: accept what needs no person, sites first. ``tally``
    gets the number accepted per kind."""
    for kinds in ((C.SITE,), (C.NEW, C.LINK, C.UPDATE)):
        ids = [(c.pk, c.kind) for c in C.objects.filter(
            connection=conn, kind__in=kinds, ignored=False, needs_choice=False, held=False,
        ).order_by("name").iterator(chunk_size=200) if not only_guesses(c)]
        for n, (pk, kind) in enumerate(ids):
            if n % 50 == 0:
                fresh = _load(conn.pk)
                if skip_reason(fresh) or fresh.sync_mode != "auto":
                    return
            try:
                accept(pk, tenant=conn.tenant)
                tally[kind] = tally.get(kind, 0) + 1
            except NeedsChoice:
                C.objects.filter(pk=pk).update(needs_choice=True)
            except Refused as exc:
                C.objects.filter(pk=pk).update(error=str(exc)[:500])


# ─── Queueing ────────────────────────────────────────────────────────────────


def lane(conn_id) -> str:
    return f"catalyst-{conn_id}"


def enqueue(conn_id, *, asked: bool = False, queue=None) -> bool:
    """Queue a run unless one is queued or going; True when this call did."""
    now = timezone.now()
    took = CatalystConnection.objects.filter(pk=conn_id).filter(
        Q(queued_at=None) | Q(queued_at__lt=now - QUEUED_TTL)).update(queued_at=now)
    if not took:
        # One is there already. If a person asks and it only waits, its place
        # behind the scheduled work is taken by theirs.
        return asked and sync_lanes.submit(
            lane(conn_id), run_sync, str(conn_id), asked, timeout=JOB_TIMEOUT, asked=True,
        ) == sync_lanes.QUEUED
    try:
        sync_lanes.put(lane(conn_id), run_sync, str(conn_id), asked, timeout=JOB_TIMEOUT,
                       asked=asked, queue=queue)
    except Exception:
        CatalystConnection.objects.filter(pk=conn_id).update(queued_at=None)
        raise
    return True


def due(conn, now) -> bool:
    if conn.retry_at and conn.retry_at > now:
        return False
    if _resumable(conn, now):
        return True  # also in Manual: somebody asked for the run it finishes
    if conn.sync_mode == "manual":
        return False
    if conn.last_sync_at is None:
        return True
    return now - conn.last_sync_at >= timedelta(minutes=max(conn.poll_interval_minutes, 15))


def enqueue_due(now=None, queue=None) -> int:
    """Called by the ``external_sync`` beat."""
    now = now or timezone.now()
    return sum(
        enqueue(conn.pk, queue=queue)
        for conn in CatalystConnection.objects.filter(
            enabled=True, tenant__is_active=True, setup_at__isnull=False,
        ).select_related("tenant")
        if not skip_reason(conn) and due(conn, now)
        # Read already, or about to be: it would only wait.
        and not (waits_for_accept(conn) and going(conn.pk))
        and not sync_lanes.resting(lane(conn.pk), now=now)
    )
