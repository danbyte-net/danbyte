"""Keeping PagerDuty and Danbyte the same after an alert was sent (#245).

Every alert a PagerDuty channel sends gets a :class:`~monitoring.models.PagerDutyIncident`,
and the row goes when PagerDuty has heard that it is over. So the row says what
this channel reported, whatever its filters are now.

**Danbyte to PagerDuty.** Acknowledging an alert queues :func:`push`, which
tells PagerDuty with an event. A row whose ``acked_at`` is empty while its alert
is acknowledged has still to be told, so the job of every minute sends what
failed or got lost. PagerDuty has no event that takes an acknowledgement back.

An event that is sent twice changes nothing in PagerDuty, so nothing is locked
while it answers.

docs/architecture/on-call.md
"""
from __future__ import annotations

import datetime as dt
import logging
import random
import time
from contextlib import contextmanager

from django.core.cache import cache
from django.db import DatabaseError, transaction
from django.db.models import Q
from django.utils import timezone

from core.tenant_lock import leave_out

from .pagerduty import events_url

log = logging.getLogger("monitoring.pagerduty")

#: The name PagerDuty has as the source of an acknowledgement.
SYSTEM = "pagerduty"
#: Events for one channel in one round. PagerDuty takes about 120 a minute.
EVENTS = 100
#: How long one round may take, in seconds. Less than the minute between two.
BUDGET = 45
#: The end of an alert is sent again by the job after this, and until this.
AGAIN, GIVE_UP = dt.timedelta(minutes=1), dt.timedelta(days=1)
#: How long a channel is left alone, in seconds: first and at most when
#: PagerDuty is asked too often, and when it refuses the key.
WAIT, LONGEST = 60, 900


def _rows(channel):
    from .models import PagerDutyIncident

    return PagerDutyIncident.objects.filter(channel=channel)


def channels(tenant_id=None) -> list:
    from .models import NotificationChannel

    rows = leave_out(NotificationChannel.objects.filter(
        kind="pagerduty", enabled=True, tenant__is_active=True))
    if tenant_id is not None:
        rows = rows.filter(tenant=tenant_id)
    return list(rows.select_related("tenant"))


# ─── what a channel reported ─────────────────────────────────────────────────

@contextmanager
def reported(channel, alert, event: str):
    """Round the sending of an alert. Never keeps it from going out."""
    row = _keep(channel, alert, event)
    yield
    if row is None:
        return
    try:
        if event == "resolved":
            _rows(channel).filter(pk=row.pk).delete()
        else:
            _meanwhile(channel, row)
    except Exception:  # noqa: BLE001 - the alert went out; the job does the rest
        log.exception("PagerDuty channel %s after an alert", channel.pk)


def _keep(channel, alert, event):
    if getattr(alert, "pk", None) is None or alert.tenant_id != channel.tenant_id:
        return None
    now = timezone.now()
    try:
        with transaction.atomic():
            if event == "resolved":
                row = _rows(channel).filter(alert=alert).first()
                if row is not None:
                    # Until PagerDuty took it. When it doesn't, the job sends it.
                    row.over_at = now
                    row.save(update_fields=["over_at"])
                return row
            return _rows(channel).get_or_create(channel=channel, alert=alert, defaults={
                "tenant_id": channel.tenant_id, "dedup_key": alert.dedup_key, "sent_at": now})[0]
    except DatabaseError:
        log.exception("PagerDuty channel %s: the alert is not kept", channel.pk)
        return None


def _meanwhile(channel, row) -> None:
    """The alert may have been acknowledged, or be over, before PagerDuty had it:
    then PagerDuty didn't know the alert when it heard so."""
    from .models import Alert

    alert = Alert.objects.filter(pk=row.alert_id).only("status", "acknowledged_at").first()
    if alert is None:
        return
    if alert.status != "firing":
        _rows(channel).filter(pk=row.pk).update(over_at=timezone.now())
        send(channel, "resolve", row.dedup_key)
        _rows(channel).filter(pk=row.pk).delete()
    elif alert.acknowledged_at is not None and row.acked_at is None:
        push_soon(channel.tenant_id)


# ─── Danbyte to PagerDuty ────────────────────────────────────────────────────

def send(channel, action: str, key: str, **more) -> None:
    """One event. Raises when PagerDuty doesn't take it."""
    from . import notify

    cfg = channel.transport_config()
    notify._post(events_url(cfg), json={
        "routing_key": cfg.get("routing_key", ""), "event_action": action, "dedup_key": key, **more,
    }, timeout=notify._timeout(), proxies=notify._proxies())


def write_back(alert, acknowledged, **kwargs) -> None:
    """An alert was acknowledged, or that was taken back. Not called when it
    came from PagerDuty."""
    from .models import PagerDutyIncident

    rows = PagerDutyIncident.objects.filter(alert=alert)
    if not acknowledged:
        # So that acknowledging it again is sent again.
        rows.update(acked_at=None, cleared_at=timezone.now())
    elif rows.filter(acked_at__isnull=True).exists():
        push_soon(alert.tenant_id)


def push_soon(tenant_id) -> None:
    """:func:`push` in a job, once this is saved. One job for many alerts."""
    def go():
        from planning.notifications import enqueue

        try:
            if cache.add(f"pagerduty:push:{tenant_id}", 1, WAIT):
                enqueue(push, str(tenant_id), queue="high")
        except Exception:  # noqa: BLE001 - the job of every minute does it
            log.exception("PagerDuty is told later for tenant %s", tenant_id)

    transaction.on_commit(go)


def push(tenant_id: str) -> int:
    """Send what PagerDuty has not been told yet."""
    # First: what is saved from now on gets a job of its own.
    cache.delete(f"pagerduty:push:{tenant_id}")
    until = time.monotonic() + BUDGET
    return sum(_tell(c, until)[0] for c in channels(tenant_id))


def run_all() -> dict:
    """Every minute. Returns what it did, for the page of jobs."""
    until = time.monotonic() + BUDGET
    done = {"channels": 0, "sent": 0, "failed": 0}
    for channel in _shuffled(channels()):
        sent, failed = _tell(channel, until)
        done["channels"] += 1
        done["sent"] += sent
        done["failed"] += failed
    return done


def _shuffled(rows: list) -> list:
    """So that a slow one isn't always before the same others."""
    return random.sample(rows, len(rows))


def _tell(channel, until: float) -> tuple[int, bool]:
    """``(events sent, whether that failed)``. Never raises: one channel must not
    stop the others."""
    n = 0
    try:
        if _waits(channel, "events"):
            return 0, True
        for _event in _alert_events(channel):
            n += 1
            if n >= EVENTS or time.monotonic() > until:
                break
    except Exception as exc:  # noqa: BLE001 - said above
        _failed(channel, "events", exc)
        return n, True
    return n, False


def _alert_events(channel):
    """Send them one by one."""
    from .models import Alert

    now = timezone.now()
    todo = Q(over_at__lt=now - AGAIN) | Q(
        over_at__isnull=True, acked_at__isnull=True, alert__status="firing",
        alert__acknowledged_at__isnull=False)
    for row in list(_rows(channel).filter(todo, alert__isnull=False).order_by("sent_at")[:EVENTS]):
        if row.over_at is None:
            send(channel, "acknowledge", row.dedup_key)
            # Not when it was taken back in the meantime.
            _rows(channel).filter(pk=row.pk, cleared_at=row.cleared_at).update(
                acked_at=timezone.now())
            yield row
            continue
        # The next outage of the same check has the same key: it must stay open.
        if row.over_at > now - GIVE_UP and not Alert.objects.filter(
                tenant=channel.tenant_id, dedup_key=row.dedup_key, status="firing").exists():
            send(channel, "resolve", row.dedup_key)
        row.delete()
        yield row


# ─── when it doesn't work ────────────────────────────────────────────────────

def _waits(channel, what: str) -> bool:
    return cache.get(f"pagerduty:wait:{what}:{channel.pk}") is not None


def _failed(channel, what: str, exc) -> None:
    """Write it down, without what PagerDuty or the exception said, and leave the
    channel alone when PagerDuty asks for that."""
    from .notify import DeliveryError, ReceiverUnreachable

    status = getattr(exc, "status", None)
    if isinstance(exc, (DeliveryError, ReceiverUnreachable)):
        log.warning("PagerDuty channel %s, %s: %s", channel.pk, what, status or "no answer")
    else:
        log.exception("PagerDuty channel %s, %s", channel.pk, what)
    if status == 429:
        tries_key = f"pagerduty:tries:{what}:{channel.pk}"
        tries = cache.get(tries_key) or 0
        cache.set(tries_key, tries + 1, 2 * LONGEST)
        seconds = max(WAIT * 2 ** min(tries, 4), getattr(exc, "retry_after", None) or 0)
    elif status is not None and 400 <= status < 500:
        seconds = LONGEST
    else:
        return
    cache.set(f"pagerduty:wait:{what}:{channel.pk}", 1, min(seconds, LONGEST))
