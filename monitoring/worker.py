"""RQ worker jobs - run a batch of checks and roll up state.

Two entry points, both designed so a single job runs entirely in one asyncio
event loop and all ORM writes happen *after* the loop:

* ``run_icmp_sweep`` - the fast path for large prefixes. Pings every target in
  the shard with **one** ``icmplib.async_multiping`` call, internally bounded by
  ``MONITORING_CONCURRENCY``. This is what lets a `/15` complete in seconds
  rather than minutes.
* ``run_generic`` - TCP/HTTP/SNMP/… checks run concurrently under a semaphore.

Both honour per-tenant ``MonitoringSettings``: IPs whose status is in the skip
list are marked ``skipped`` (never dialed); the hysteresis state machine gets
the tenant's stale thresholds; ``next_run`` respects the tenant's global switch
and default interval.
"""
from __future__ import annotations

import asyncio
import logging
import socket
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from compliance.interfaces import states_changed

from .checkers import CheckOutcome, get_checker
from .engine_drivers import driver_kinds
from danbyte_checks.reverse_dns import resolve_ptrs, split_resolver

from .models import CheckResult, CheckState, StateTransition
from .resolver import ResolvedCheck
from .runner import run_resolved
from .state import apply_outcome

log = logging.getLogger("monitoring.worker")

# Fallback policy for a tenant with no MonitoringSettings row yet.
_DEFAULT_CFG = {
    "stale_after_scans": 10,
    "stale_after_days": 0,
    "skip_ids": frozenset(),
    "global_enabled": True,
    "default_interval": 300,
}


def _concurrency() -> int:
    return max(int(getattr(settings, "MONITORING_CONCURRENCY", 100)), 1)


def _sweep_concurrency() -> int:
    """ICMP sweeps fire many cheap echo probes - far higher concurrency than the
    generic-check limit (which guards heavier TCP/HTTP/SSH connections). At 100
    a 2000-host shard takes ~20s; at 2000 it's ~1s.

    Hard-capped to the process's file-descriptor limit: icmplib opens one socket
    per concurrent probe, so asking for more than the fd ceiling raises EMFILE
    ("Too many open files") on every probe - and icmplib's unretrieved asyncio
    task exceptions then flood stderr→syslog (this once wrote a 400 GB syslog and
    filled the disk). We leave headroom for the DB/Redis/file descriptors the
    process also needs, so discovery degrades to slower-but-safe instead of
    melting down when a unit forgets to raise LimitNOFILE.
    """
    import resource

    configured = max(int(getattr(settings, "MONITORING_SWEEP_CONCURRENCY", 2000)), 1)
    try:
        soft, _hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        if soft and soft > 0:
            return max(min(configured, soft - 128), 1)
    except Exception:  # noqa: BLE001 - getrlimit unavailable → trust the config
        pass
    return configured


def _load_settings(tenant_ids) -> dict:
    """Per-tenant monitoring policy, keyed by tenant id (with prefetch)."""
    from .models import MonitoringSettings

    out: dict = {}
    qs = MonitoringSettings.objects.filter(
        tenant_id__in=list(tenant_ids)
    ).prefetch_related("skip_ip_statuses")
    for s in qs:
        out[s.tenant_id] = {
            "stale_after_scans": s.stale_after_scans,
            "stale_after_days": s.stale_after_days,
            "skip_ids": frozenset(s.skip_ip_statuses.values_list("id", flat=True)),
            "global_enabled": s.global_enabled,
            "default_interval": s.default_interval_seconds,
            "dns_sync": s.dns_sync_enabled,
            "dns_clear_on_missing": s.dns_clear_on_missing,
            "dns_preserve_if_alive": s.dns_preserve_if_alive,
            # A tuple so it can key the resolver groups in _sync_dns.
            "dns_resolvers": tuple(s.dns_resolvers or ()),
        }
    return out


def _cfg(settings_map: dict, tenant_id):
    return settings_map.get(tenant_id, _DEFAULT_CFG)


# ─── scheduling helper ────────────────────────────────────────────────────


def effective_interval(state: CheckState, cfg: dict | None = None) -> int | None:
    """Seconds until this check should run again, or ``None`` to stop scheduling
    it (``custom_off``, or ``follow_global`` while the tenant's global switch is
    off)."""
    cfg = cfg or _DEFAULT_CFG
    a = state.assignment
    # Policy-sourced checks (no assignment) follow the two-level frequency model:
    # the per-scope override persisted on the state (from the most-specific
    # MonitoringPolicy that set one), else the tenant's global default.
    if a is None:
        return int(state.interval_seconds or cfg["default_interval"])
    mode = a.schedule_mode
    if mode == "custom_off":
        return None
    if mode == "follow_global":
        if not cfg["global_enabled"]:
            return None
        return int(cfg["default_interval"])
    overrides = (a.overrides if a else {}) or {}
    return int(overrides.get("interval_seconds", state.template.interval_seconds))


def next_turn(state: CheckState, interval: int, started):
    """When a check whose run was handed out at ``started`` runs again.

    Every check has its own place in its interval, given by its id, so ten
    thousand of them are spread over five minutes and stay so, whatever made
    them run at once. It also keeps the interval what it says: counted from the
    end of a run, a check just missed the dispatcher's minute and lost one every
    time. After *Check now* a turn that would come right away is left out.

    What an integration answers for (Zabbix, PRTG) has one place: it asks its
    system about all of them in one go."""
    wait = turn_in(state, interval, started)
    if interval >= 300 and wait < interval / 4:
        wait += interval
    return started + timedelta(seconds=wait)


def turn_in(state: CheckState, interval: int, now) -> float:
    """Seconds until this check's place in the interval comes round."""
    place = 0 if state.kind in driver_kinds() else state.pk.int % interval
    return interval - (now.timestamp() - place) % interval


def _resolved_from_state(state: CheckState) -> ResolvedCheck:
    from .host_key_trust import for_check

    rc = ResolvedCheck(
        template=state.template,
        assignment=state.assignment,
        source="direct" if state.assignment and state.assignment.ip_address_id else "inherited",
        prefix=None,
        _overrides=(state.assignment.overrides if state.assignment else {}) or {},
    )
    for_check(rc, state.target_ip)
    return rc


# ─── ICMP fast path ───────────────────────────────────────────────────────


def _icmp_outcome(host, template) -> CheckOutcome:
    detail = {
        "packets_sent": host.packets_sent,
        "packets_received": host.packets_received,
        "packet_loss": host.packet_loss,
        "avg_rtt": host.avg_rtt,
    }
    if not host.is_alive:
        return CheckOutcome("down", None, detail)
    latency = host.avg_rtt
    threshold = (template.params or {}).get("latency_degraded_ms")
    loss_threshold = (template.params or {}).get("loss_degraded_pct")
    degraded = template.degraded_enabled and (
        (threshold is not None and latency is not None and latency > threshold)
        or (loss_threshold is not None and host.packet_loss * 100 > loss_threshold)
    )
    return CheckOutcome("degraded" if degraded else "up", latency, detail)


async def _multiping(addresses: list[str], count: int, timeout_ms: int):
    from icmplib import async_multiping

    return await async_multiping(
        addresses,
        count=count,
        interval=0.05,
        timeout=max(timeout_ms / 1000, 0.1),
        concurrent_tasks=_sweep_concurrency(),
        privileged=False,
    )


def run_icmp_sweep(state_ids: list[str], timeout_ms: int, count: int = 2) -> dict:
    states = list(
        CheckState.objects.filter(id__in=state_ids)
        .select_related("target_ip", "template", "assignment")
    )
    if not states:
        return {"checked": 0}
    states = _without_excluded(states)
    settings_map = _load_settings({s.tenant_id for s in states})
    runnable, skipped = _partition_skipped(states, settings_map)
    _mark_skipped(skipped, settings_map)

    if runnable:
        addresses = [s.target_ip.ip_address for s in runnable]
        try:
            hosts = asyncio.run(_multiping(addresses, count, timeout_ms))
        except Exception as e:  # noqa: BLE001
            log.warning("icmp sweep failed: %s", e)
            outcomes = [CheckOutcome.unknown(f"icmp sweep error: {e}") for _ in runnable]
        else:
            outcomes = [_icmp_outcome(h, s.template) for h, s in zip(hosts, runnable)]
        _finalise(runnable, outcomes, settings_map)
    return {"checked": len(runnable), "skipped": len(skipped)}


# ─── generic path ─────────────────────────────────────────────────────────


def run_generic(state_ids: list[str]) -> dict:
    states = list(
        CheckState.objects.filter(id__in=state_ids)
        .select_related("target_ip", "template", "assignment")
    )
    if not states:
        return {"checked": 0}
    states = _without_excluded(states)
    settings_map = _load_settings({s.tenant_id for s in states})
    runnable, skipped = _partition_skipped(states, settings_map)
    _mark_skipped(skipped, settings_map)

    if runnable:
        # Resolved first: an SSH check asks the database for its host keys.
        outcomes = asyncio.run(_run_generic_batch(
            [(_resolved_from_state(s), s.target_ip.ip_address) for s in runnable]))
        _finalise(runnable, outcomes, settings_map)
    return {"checked": len(runnable), "skipped": len(skipped)}


async def _run_generic_batch(checks: list[tuple[ResolvedCheck, str]]) -> list[CheckOutcome]:
    sem = asyncio.Semaphore(_concurrency())

    async def _one(rc: ResolvedCheck, address: str) -> CheckOutcome:
        async with sem:
            if get_checker(rc.kind) is None:
                return CheckOutcome.unknown(f"no checker for kind '{rc.kind}'")
            return await run_resolved(rc, address)

    return await asyncio.gather(*(_one(rc, address) for rc, address in checks))


# ─── skip handling ────────────────────────────────────────────────────────


def _without_excluded(states):
    """Drop, and park again, the states whose address was excluded after
    they were dispatched - a job that sat in a long queue must not dial an
    address the operator has since switched off. ``target_ip`` is already
    loaded, so this costs nothing when there are none."""
    stray = [s.id for s in states if s.target_ip.monitoring_excluded]
    if not stray:
        return states
    from .exclusion import repark

    repark(stray)
    return [s for s in states if not s.target_ip.monitoring_excluded]


def _heal_excluded(state_ids, now) -> set:
    """After a write: re-park any row whose address was excluded between the
    writer's read and its write. Returns the excluded addresses among the
    rows, whose verdicts the caller must not act on - a stale "down" would
    open an alert that nothing ever clears. One query, usually empty."""
    if not state_ids:
        return set()
    rows = list(
        CheckState.objects.filter(id__in=list(state_ids), target_ip__monitoring_excluded=True)
        .values_list("id", "target_ip_id", "status", "next_run", "in_flight", "fast_owned")
    )
    stray = [
        sid for sid, _ip, status, next_run, in_flight, fast in rows
        if next_run is not None or status != "skipped" or in_flight or fast
    ]
    if stray:
        from .exclusion import repark

        repark(stray, now)
    return {ip for _sid, ip, *_rest in rows}


def _partition_skipped(states, settings_map):
    """Split states into (runnable, skipped) by each tenant's skip-status set,
    and by device statuses that pause checks (equipment on its way)."""
    from .exclusion import paused_ip_ids

    paused = paused_ip_ids({s.target_ip_id for s in states})
    runnable, skipped = [], []
    for s in states:
        skip_ids = _cfg(settings_map, s.tenant_id)["skip_ids"]
        if (skip_ids and s.target_ip.status_id in skip_ids) or s.target_ip_id in paused:
            skipped.append(s)
        else:
            runnable.append(s)
    return runnable, skipped


def _mark_skipped(states, settings_map) -> None:
    """Mark skipped states without running anything; record the transition the
    first time and reschedule (so a later status change re-enables checking)."""
    if not states:
        return
    now = timezone.now()
    transitions: list[StateTransition] = []
    for state in states:
        old = state.status
        if old != "skipped":
            state.status = "skipped"
            state.since = now
            transitions.append(
                StateTransition(
                    tenant_id=state.tenant_id,
                    target_ip_id=state.target_ip_id,
                    template_id=state.template_id,
                    kind=state.kind,
                    from_status=old,
                    to_status="skipped",
                    at=now,
                    detail={"reason": "ip status in skip list"},
                )
            )
        started = state.in_flight_since or now
        state.in_flight = False
        state.in_flight_since = None
        interval = effective_interval(state, _cfg(settings_map, state.tenant_id))
        state.next_run = next_turn(state, interval, started) if interval else None
    if transitions:
        StateTransition.objects.bulk_create(transitions, batch_size=2000)
    CheckState.objects.bulk_update(
        states,
        ["status", "since", "in_flight", "in_flight_since", "next_run"],
        batch_size=2000,
    )
    # A skip-listed address excluded meanwhile must not stay scheduled: this
    # write never passes _persist, which heals everything else.
    _heal_excluded([s.id for s in states], now)
    if transitions:
        # After the states are written: a rule reads them.
        states_changed(transitions)
        from .alerts import process_transitions

        process_transitions(transitions, now)


# ─── shared finalise ──────────────────────────────────────────────────────


def _finalise(
    states: list[CheckState],
    outcomes: list[CheckOutcome],
    settings_map: dict,
    *,
    engine_id=None,
) -> int:
    """Record what came back, and who it came from. Returns how many were
    written (a reclaimed check, or one whose address was excluded meanwhile,
    is not).

    ``engine_id`` is the engine that *ran* these - the Outpost that phoned
    them in, the Zabbix driver - or None for the core's own workers. It goes
    on the result and on any transition, so history can say who saw it.
    """
    now = timezone.now()
    results: list[CheckResult] = []
    transitions: list[StateTransition] = []

    # Write guard: only the claim this job was handed may write back. If the
    # row has since been reclaimed - the reaper gave up on a slow job and a
    # new one took it - this job's in-memory copy is stale, and writing it
    # would overwrite the newer run's counters and verdict (#220).
    #
    # The same read says whether the address has been excluded since the
    # claim: a result for it is dropped and the row parked again (a parked
    # row has no claim left, so this is mostly the rows that raced it).
    claimed_at = {s.id: s.in_flight_since for s in states}
    current = {
        sid: (since, excluded)
        for sid, since, excluded in CheckState.objects.filter(id__in=list(claimed_at))
        .values_list("id", "in_flight_since", "target_ip__monitoring_excluded")
    }
    keep, stray = [], []
    for s, oc in zip(states, outcomes, strict=True):
        if s.id not in current or current[s.id][0] != claimed_at[s.id]:
            continue
        if current[s.id][1]:
            stray.append(s.id)
            continue
        keep.append((s, oc))
    if len(keep) + len(stray) != len(states):
        log.info(
            "finalise: dropped %d result(s) for checks reclaimed since this "
            "job took them", len(states) - len(keep) - len(stray),
        )
    if stray:
        from .exclusion import repark

        repark(stray, now)
    states = [s for s, _ in keep]
    outcomes = [oc for _, oc in keep]

    for state, oc in zip(states, outcomes):
        results.append(
            CheckResult(
                tenant_id=state.tenant_id,
                target_ip_id=state.target_ip_id,
                template_id=state.template_id,
                assignment_id=state.assignment_id,
                kind=state.kind,
                status=oc.status,
                latency_ms=oc.latency_ms,
                detail=oc.detail or {},
                timestamp=now,
                engine_id=engine_id,
            )
        )
        overrides = (state.assignment.overrides if state.assignment else {}) or {}
        rise = int(overrides.get("rise", state.template.rise))
        fall = int(overrides.get("fall", state.template.fall))
        cfg = _cfg(settings_map, state.tenant_id)
        tr = apply_outcome(
            state,
            rise=rise,
            fall=fall,
            outcome=oc,
            now=now,
            stale_after_scans=cfg["stale_after_scans"],
            stale_after_days=cfg["stale_after_days"],
            engine_id=engine_id,
        )
        if tr is not None:
            transitions.append(tr)

        started = state.in_flight_since or now
        state.in_flight = False
        state.in_flight_since = None
        interval = effective_interval(state, cfg)
        state.next_run = next_turn(state, interval, started) if interval else None

    kept = _persist(results, transitions, states, now, excluded=set())
    # Pairs filtered together: a state dropped on its own would shift every
    # outcome after it onto the wrong address's DNS name.
    pairs = [(s, oc) for s, oc in zip(states, outcomes, strict=True) if s.id in kept]
    _sync_dns([s for s, _ in pairs], settings_map, [oc for _, oc in pairs])
    return len(kept)


#: What a run may change on a state - the columns ``_persist`` writes back.
STATE_FIELDS = [
    "status",
    "since",
    "last_checked",
    "last_latency_ms",
    "last_detail",
    "consecutive_success",
    "consecutive_fail",
    "in_flight",
    "in_flight_since",
    "next_run",
    "last_recorded_at",
    "fast_window",
]


def _stamp_seen(ids, now) -> None:
    """Around a row somebody is saving, not after it: one long save would hold up
    the checks of everything else. The next round stamps that one."""
    from api.models import IPAddress

    with transaction.atomic():
        free = (IPAddress.objects.filter(id__in=ids).order_by()
                .select_for_update(skip_locked=True, no_key=True, of=("self",)).values("id"))
        IPAddress.objects.filter(id__in=free).update(last_seen=now)


def _persist(
    results: list[CheckResult],
    transitions: list[StateTransition],
    states: list[CheckState],
    now,
    *,
    excluded: set | None = None,
) -> set:
    """Write what a run produced - results, transitions, the states - and
    fire what hangs off it (certificates, SSH keys, last_seen, alerts).

    Shared by the minute-beat workers and the fast lane, which folds probes
    in memory and hands over only the rows worth keeping. The two must not
    diverge on what a status change sets off, so there is one of these.

    It is also the choke point for excluded addresses: whatever arrives for
    one - a fast-lane flush, an Outpost's samples - is dropped and its row
    parked again. ``excluded`` is the set of excluded address ids when the
    caller already read it (``_finalise`` does, in its write guard); None
    reads it here. Returns the ids of the states written.
    """
    if excluded is None:
        excluded = _excluded_among(results, transitions, states)
    if excluded:
        dropped = [s.id for s in states if s.target_ip_id in excluded]
        results = [r for r in results if r.target_ip_id not in excluded]
        transitions = [t for t in transitions if t.target_ip_id not in excluded]
        states = [s for s in states if s.target_ip_id not in excluded]
        if dropped:
            from .exclusion import repark

            repark(dropped, now)
    if results:
        CheckResult.objects.bulk_create(results, batch_size=2000)
        from .certificates import record_check_results
        from .ssh_host_keys import record_ssh_results

        record_check_results(results)
        record_ssh_results(results)
    if transitions:
        StateTransition.objects.bulk_create(transitions, batch_size=2000)
    if states:
        CheckState.objects.bulk_update(states, STATE_FIELDS, batch_size=2000)

    # Stamp last_seen on every IP that was reachable this run.
    seen_ids = {s.target_ip_id for s in states if s.status in ("up", "degraded")}
    if seen_ids:
        _stamp_seen(seen_ids, now)

    # Excluded between the read above and the write: park it again, and
    # leave what it said out of alerts and the live push (the re-park
    # announces the parked state).
    gone = _heal_excluded([s.id for s in states], now)
    if gone:
        transitions = [t for t in transitions if t.target_ip_id not in gone]
        states = [s for s in states if s.target_ip_id not in gone]

    if transitions:
        # After the states are written: a rule reads them.
        states_changed(transitions)
        from .alerts import process_transitions

        process_transitions(transitions, now)
    # Whoever has the address open hears about it now, not on reload.
    from .live import publish

    publish(states, transitions)
    return {s.id for s in states}


def _excluded_among(results, transitions, states) -> set:
    from .exclusion import excluded_ids

    return excluded_ids(
        {r.target_ip_id for r in results}
        | {t.target_ip_id for t in transitions}
        | {s.target_ip_id for s in states}
    )


def ingest_results(outcome_by_id: dict, *, engine_id=None, tenant_id=None) -> int:
    """Fold externally-run check outcomes into state - the single seam a remote
    **Outpost** reports through, reusing the exact local finalise path
    (hysteresis, CheckResult/StateTransition, alerts, DNS, last_seen).

    ``outcome_by_id`` maps ``CheckState`` id (str) → ``CheckOutcome``. Only
    **claimed** (``in_flight``) states are accepted - a report for a state the
    engine wasn't handed is ignored - optionally scoped to ``engine_id`` /
    ``tenant_id``. Returns the number ingested.
    """
    if not outcome_by_id:
        return 0
    qs = CheckState.objects.filter(
        id__in=list(outcome_by_id), in_flight=True
    ).select_related("target_ip", "template", "assignment")
    if engine_id is not None:
        qs = qs.filter(engine_id=engine_id)
    if tenant_id is not None:
        qs = qs.filter(tenant_id=tenant_id)
    states = list(qs)
    if not states:
        return 0
    outcomes = [outcome_by_id[str(s.id)] for s in states]
    settings_map = _load_settings({s.tenant_id for s in states})
    return _finalise(states, outcomes, settings_map, engine_id=engine_id)


# ─── reverse-DNS enrichment ───────────────────────────────────────────────


def _split_resolver(entry: str) -> tuple[str, int]:
    """Re-exported so the serializer validates exactly what the resolver parses."""
    return split_resolver(entry)


async def _resolve_ptrs(addresses: list[str], resolvers=()) -> dict:
    """Reverse-resolve to hostnames (or None where there is no PTR).

    Thin wrapper over the shared implementation so the core and the Outpost
    agent cannot drift on what a PTR lookup means.
    """
    return await resolve_ptrs(addresses, resolvers, concurrency=_concurrency())


async def _resolve_batches(groups: dict) -> dict:
    """``{resolvers: [addr]}`` -> ``{resolvers: {addr: host}}``.

    Grouped rather than flattened because the answer for an address depends on
    *who was asked*. Two tenants can hold the same address string and point at
    different servers; collapsing them into one batch would leak one tenant's
    answer into the other.
    """
    keys = list(groups)
    results = await asyncio.gather(*(
        _resolve_ptrs(groups[k], k) for k in keys
    ))
    return dict(zip(keys, results))


def _sync_dns(
    states: list[CheckState], settings_map: dict, outcomes: list | None = None
) -> None:
    """For tenants with DNS sync on, resolve each checked IP's PTR and update
    ``IPAddress.dns_name`` per the preserve/clear policy.

    An Outpost that resolved the PTR itself reports it in the result detail, and
    that answer wins - it was taken from where the target actually lives, which
    is the whole reason to run it there. The core only looks up what nobody
    reported.

    The contract is **key presence, not value**: ``detail["ptr"]`` present means
    "I looked", and its value may be empty meaning "there is no PTR". An agent
    that never looked omits the key entirely, so an older Outpost keeps getting
    central lookups instead of having its silence read as "no name".
    """
    targets: dict = {}  # ip_id -> (ip, cfg)
    reachable: dict = {}  # ip_id -> bool (any check up/degraded this run)
    for s in states:
        cfg = _cfg(settings_map, s.tenant_id)
        if not cfg.get("dns_sync"):
            continue
        targets.setdefault(s.target_ip_id, (s.target_ip, cfg))
        if s.status in ("up", "degraded"):
            reachable[s.target_ip_id] = True
    if not targets:
        return

    # Grouped by resolver, not flattened: the answer depends on who was asked,
    # so two tenants with the same address and different servers must not share
    # a lookup. An empty tuple is the host's own resolver, i.e. old behaviour.
    # What an Outpost already answered. Keyed on presence: see the docstring.
    reported: dict = {}
    for state, oc in zip(states, outcomes or []):
        detail = getattr(oc, "detail", None) or {}
        if "ptr" in detail and state.target_ip_id in targets:
            reported[state.target_ip_id] = detail["ptr"] or None

    groups: dict = {}
    for ip_id, (ip, cfg) in targets.items():
        if ip_id in reported:
            continue  # already answered, and by the better-placed resolver
        groups.setdefault(cfg.get("dns_resolvers", ()), []).append(ip.ip_address)
    resolved_by: dict = {}
    if groups:  # nothing to look up when every answer was reported
        try:
            resolved_by = asyncio.run(_resolve_batches(groups))
        except Exception as e:  # noqa: BLE001 - DNS must never fail a check run
            log.warning("dns sync failed: %s", e)
            return

    to_update = []
    for ip_id, (ip, cfg) in targets.items():
        if ip_id in reported:
            host = reported[ip_id]
        else:
            resolved = resolved_by.get(cfg.get("dns_resolvers", ()), {})
            host = resolved.get(ip.ip_address)
        current = ip.dns_name or ""
        if host:
            target = host
        elif cfg["dns_preserve_if_alive"] and reachable.get(ip_id):
            continue  # transient lookup failure on a live host - keep the name
        else:
            target = "" if cfg["dns_clear_on_missing"] else current
        if target != current:
            ip.dns_name = target
            to_update.append(ip)

    if to_update:
        from api.models import IPAddress

        IPAddress.objects.bulk_update(to_update, ["dns_name"], batch_size=1000)
