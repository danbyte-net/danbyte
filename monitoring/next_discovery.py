"""When discovery sweeps a prefix next, or why it doesn't.

It answers from what decides that: :func:`monitoring.discovery.due_at`, and the
rounds that look for due prefixes. The Danbyte server makes one every five
minutes by the clock (``core.schedule``), all prefixes one after the other in
the scheduler's own process, so no worker is needed. An Outpost asks for its
prefixes ten minutes after it last did.
"""
from __future__ import annotations

import re
from datetime import timedelta

from django.utils import timezone

from core.job_switch import job_state
from core.schedule import find

from . import discovery, sweeps
from .engines import engine_for_prefix
from .models import MonitoringEngine, MonitoringSettings, PrefixSweep

JOB = "discover"


def describe(prefix, now=None) -> dict:
    """``state``: ``off``, ``blocked`` (with ``why``), ``running``, ``waiting``
    (it is due, and its turn comes) or ``planned`` (with ``next_at``)."""
    now = now or timezone.now()
    conf = MonitoringSettings.for_tenant(prefix.tenant)
    through = enrolled(prefix, conf)
    row = PrefixSweep.objects.filter(prefix=prefix).defer("answered").first()
    out = {
        "now": now, "on": prefix.auto_discover, "through": through, "state": "off",
        "next_at": None, "why": None, "every_minutes": conf.discovery_interval_minutes,
        "last": _last(prefix, row),
    }
    engine = engine_for_prefix(prefix)
    remote = engine.kind == MonitoringEngine.REMOTE
    if remote:
        out["engine"] = engine.name
    out["by_hand"] = {"why": cannot_by_hand(prefix, conf, engine), "asked": False}
    if sweeps.running(row, now):
        # By hand or by itself: it is being swept.
        return {**out, "state": "running"}
    if remote and sweeps.waiting(row, now):
        out["by_hand"] |= {"asked": True, "contact_at": _contact(engine, now)}
        return {**out, "state": "waiting"}
    if through is None:
        return out
    why = _blocked(prefix, conf, engine, now)
    if why:
        return {**out, "state": "blocked", "why": why}
    at = _next(prefix, conf, engine, now)
    if at is None or at <= now:
        return {**out, "state": "waiting"}
    return {**out, "state": "planned", "next_at": at}


def enrolled(prefix, conf) -> dict | None:
    """What has discovery on for it: itself, a prefix around it, or all."""
    if prefix.auto_discover:
        return {"by": "prefix"}
    if conf.discovery_all_prefixes:
        return {"by": "all"}
    net = prefix.network
    if net is None:
        return None
    from api.models import Prefix

    for parent in Prefix.objects.filter(
            tenant_id=prefix.tenant_id, vrf_id=prefix.vrf_id, auto_discover=True):
        around = parent.network
        if around is not None and around.version == net.version and net.subnet_of(around):
            return {"by": "parent", "id": str(parent.pk), "cidr": parent.cidr}
    return None


def _last(prefix, row) -> dict | None:
    if row is not None and row.finished_at is not None:
        return {"at": row.finished_at, "took": (row.finished_at - row.started_at).total_seconds(),
                "hosts": row.hosts, "responders": row.responders, "new": row.created,
                "gone": row.gone}
    # From before results were kept.
    return {"at": prefix.last_discovered_at} if prefix.last_discovered_at else None


# ── why not ──────────────────────────────────────────────────────────────────


def _blocked(prefix, conf, engine, now) -> dict | None:
    if not conf.discovery_enabled:
        return {"code": "off"}
    remote = engine.kind == MonitoringEngine.REMOTE
    return _not_this_prefix(prefix, conf, remote) or (
        _outpost_down(engine, now) if remote else _scheduler_down(now))


#: The first Outpost release that sweeps, and the first that comes for a sweep
#: when it is told there is one, instead of every ten minutes.
SWEEPS_SINCE, TOLD_SINCE = (0, 3), (0, 5)


def _release(engine) -> tuple[int, ...] | None:
    numbers = re.findall(r"\d+", engine.agent_version or "")[:2]
    return tuple(map(int, numbers)) if len(numbers) == 2 else None


def _cant_sweep(engine) -> dict | None:
    if engine.transport == MonitoringEngine.SSH:
        return {"code": "outpost_ssh"}
    release = _release(engine)
    if release is not None and release < SWEEPS_SINCE:
        return {"code": "outpost_old", "release": engine.agent_version}
    return None


def cannot_by_hand(prefix, conf, engine) -> dict | None:
    """Why *Discover now* can't work on this prefix. An Outpost that is not
    connected is no reason: it gets the job when it is back."""
    remote = engine.kind == MonitoringEngine.REMOTE
    return _not_this_prefix(prefix, conf, remote) or (_cant_sweep(engine) if remote else None)


def _contact(engine, now):
    """When the Outpost comes for the job, as far as that is known."""
    if _outpost_down(engine, now):
        return None
    release = _release(engine)
    if release is not None and release < TOLD_SINCE:
        from .outpost_views import SWEEP_INTERVAL_SECONDS

        last, every = engine.sweep_polled_at, SWEEP_INTERVAL_SECONDS
    else:
        last, every = engine.last_seen_at, engine.poll_interval_seconds
    if last is None:
        return None
    return max(now, last + timedelta(seconds=every))


def _not_this_prefix(prefix, conf, remote) -> dict | None:
    from api.models import is_enumerable, usable_host_count

    net = prefix.network
    if net is None or not usable_host_count(net):
        return {"code": "no_addresses"}
    smallest = conf.discovery_min_prefix_length
    if net.prefixlen < smallest or (net.version == 6 and not is_enumerable(net)):
        return {"code": "too_large", "length": net.prefixlen,
                "limit": smallest if net.version == 4 else 116, "limit_is_set": net.version == 4}
    denies = [d for d in discovery._deny_networks(prefix.tenant, prefix.vrf_id)
              if d.version == net.version]
    # An Outpost leaves out the whole prefix, the server only the addresses.
    if any(net.overlaps(d) if remote else net.subnet_of(d) for d in denies):
        return {"code": "denied"}
    return None


def _outpost_down(engine, now) -> dict | None:
    if why := _cant_sweep(engine):
        return why
    silent = max(timedelta(minutes=3), 3 * timedelta(seconds=engine.poll_interval_seconds))
    if engine.last_seen_at is None or engine.last_seen_at < now - silent:
        return {"code": "outpost_down", "at": engine.last_seen_at}
    return None


def _scheduler_down(now) -> dict | None:
    from core.models import ScheduledRun

    job = job_state(JOB)
    if not job.on:
        # On the server's list, or by the switch on the Jobs page.
        return {"code": "job_off" if job.off_by == "server" else "job_switched"}
    # Any job says that the scheduler lives: this one may be in a long round.
    latest = ScheduledRun.objects.order_by("-started_at").first()
    two_rounds = 2 * timedelta(seconds=find(JOB).every) + timedelta(minutes=1)
    if latest is None or latest.started_at < now - two_rounds:
        return {"code": "scheduler_down", "at": latest and latest.started_at}
    mine = ScheduledRun.objects.filter(name=JOB).order_by("-started_at").first()
    if mine is not None and mine.status == ScheduledRun.FAILED:
        return {"code": "failing", "at": mine.started_at}
    return None


def for_reader(why: dict | None, user) -> dict | None:
    """The reason as this reader gets it: what is mended on the server comes
    with the command, but only to an administrator of the installation."""
    if why is None or why["code"] not in ("job_off", "scheduler_down") or not user.is_superuser:
        return why
    import sys

    from core.version import deployment_method

    if deployment_method() == "docker":
        # Also takes a changed .env.
        return why | {"services": False, "restart": (
            "docker compose -f docker-compose.prod.yml --env-file .env up -d")}
    # The web service reads .env too: until it restarts it says the job is off.
    web = "danbyte-backend" if "runserver" in sys.argv else "danbyte-web"
    units = f"danbyte-scheduler {web}" if why["code"] == "job_off" else "danbyte-scheduler"
    return why | {"services": True, "restart": f"systemctl --user restart {units}"}


# ── when ─────────────────────────────────────────────────────────────────────


def _next(prefix, conf, engine, now):
    """The start of the round that takes it; None when that can't be known."""
    due = discovery.due_at(prefix, conf)
    if engine.kind == MonitoringEngine.REMOTE:
        from .outpost_views import SWEEP_INTERVAL_SECONDS

        polled = engine.sweep_polled_at
        if due is None or polled is None or engine.sweep_requested_at is not None:
            return None
        every = timedelta(seconds=SWEEP_INTERVAL_SECONDS)
        rounds = max(1, -(-(due - polled) // every))
        return polled + rounds * every
    return None if due is None else _round(due)


def _round(at):
    """The first round at or after ``at``: every N minutes by the server's own
    clock, half-hour time zones included (``ScheduledTask.slot``)."""
    every = find(JOB).every
    local = at.astimezone()
    seconds = local.timestamp() + local.utcoffset().total_seconds()
    return at + timedelta(seconds=-seconds % every)
