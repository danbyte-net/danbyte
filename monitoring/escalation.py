"""Periodic alert maintenance (A5) - renotify, escalate, flap-dampen.

The check engine opens/resolves alerts *reactively* (per scan batch). This
module runs *on a schedule* (the ``alert-maintenance`` job) over the alerts that
are already firing and applies the time-based policies a per-batch pass can't:

* **Flap dampening** - an alert whose condition has opened many times in a short
  window is marked ``flapping`` and excluded from renotify until it settles, so
  a flapping host can't page on a loop.
* **Escalation** - an alert left firing + unacknowledged past the threshold is
  bumped to ``critical`` and re-notified once (``escalated`` event).
* **Renotify** - a still-firing, unacknowledged, un-silenced, non-flapping alert
  whose last notification is older than the renotify interval gets a reminder.

All three respect ack + silence: acknowledging or silencing an alert stops the
reminders. Policy is per-tenant (``MonitoringSettings``); a tenant with the
defaults off is a no-op.
"""
from __future__ import annotations

import logging
from datetime import timedelta

from django.utils import timezone

from core.tenant_lock import leave_out

from .models import Alert, AlertSeverity, AlertStatus, CheckState, MonitoringSettings

log = logging.getLogger("monitoring.escalation")


def advance_recurring_windows(now=None) -> int:
    """Move each recurring event's silence on to its next occurrence once the
    current one has ended (or retire it when the rule has run out). Runs
    every minute; the silence is always the occurrence open now or next, so
    suppression, the Silences page and PRTG's pause all read one window."""
    from .models import MaintenanceEvent

    now = now or timezone.now()
    moved = 0
    for event in (
        leave_out(MaintenanceEvent.objects.exclude(recurrence=""))
        .filter(silence__ends_at__lte=now, status__is_closed=False)
        .select_related("status", "silence", "tenant")
    ):
        event.sync_silence(now)
        moved += 1
    return moved


def run_alert_maintenance(now=None) -> dict:
    """Sweep firing alerts and apply renotify / escalation / flap policy.

    Flapping is decided first, for every check and not only the ones with an
    alert - :func:`monitoring.flapping.sweep_flapping` owns the rule and the
    stickiness - and an alert reads its check's state rather than counting
    for itself."""
    from .flapping import sweep_flapping
    from .notify import notify_alert

    now = now or timezone.now()
    swept = sweep_flapping(now)
    # Root cause (#450): held alerts that are due, incident messages and
    # recoveries - also run after every batch, this is the backstop.
    try:
        from .root_cause import release_due

        release_due(now=now)
    except Exception:  # noqa: BLE001 - never sinks the rest of the sweep
        log.exception("root cause release failed")
    try:
        advance_recurring_windows(now)
    except Exception:  # noqa: BLE001 - never sinks the rest of the sweep
        log.exception("advancing recurring maintenance windows failed")
    firing = list(
        leave_out(Alert.objects.filter(status=AlertStatus.FIRING)).select_related(
            "target_ip", "template", "watched_endpoint"
        )
    )
    if not firing:
        return {"flapping": swept["flagged"], "escalated": 0, "renotified": 0}
    flapping_pairs = set(
        CheckState.objects.filter(
            tenant_id__in={a.tenant_id for a in firing}, flapping_since__isnull=False
        ).values_list("target_ip_id", "template_id")
    )

    settings_by_tenant = {
        s.tenant_id: s
        for s in MonitoringSettings.objects.filter(
            tenant_id__in={a.tenant_id for a in firing}
        )
    }

    flapping = escalated = renotified = 0
    closed = _close_excluded([a for a in firing if a.target_ip is not None
                              and a.target_ip.monitoring_excluded], now)
    for alert in firing:
        if alert.pk in closed:
            continue
        ms = settings_by_tenant.get(alert.tenant_id)
        if ms is None:
            continue

        # ── flapping: the check's state, mirrored ───────────────────────
        is_flapping = (alert.target_ip_id, alert.template_id) in flapping_pairs
        if is_flapping != alert.flapping:
            alert.flapping = is_flapping
            alert.save(update_fields=["flapping"])
            if is_flapping:
                flapping += 1

        # Held, explained and withheld alerts were never announced on their
        # own (#450): no escalation and no reminder for them. A root's
        # incident follows its root's own alert, which is sent.
        if alert.notify_state != "sent":
            continue

        acked = alert.acknowledged_at is not None
        age = now - alert.opened_at

        # ── escalation (once) ───────────────────────────────────────────
        if (
            ms.escalate_enabled
            and not acked
            and not alert.escalated
            and not is_flapping
            and alert.severity != AlertSeverity.CRITICAL
            and age >= timedelta(minutes=ms.escalate_after_minutes)
        ):
            alert.severity = AlertSeverity.CRITICAL
            alert.escalated = True
            alert.last_notified_at = now
            alert.notify_count = (alert.notify_count or 0) + 1
            alert.save(
                update_fields=["severity", "escalated", "last_notified_at", "notify_count"]
            )
            escalated += 1
            try:
                notify_alert(alert, "escalated")
            except Exception:  # noqa: BLE001
                log.exception("escalation notify failed for %s", alert.dedup_key)
            continue  # escalation already re-notified; skip renotify this pass

        # ── renotify ────────────────────────────────────────────────────
        if (
            ms.renotify_enabled
            and not acked
            and not is_flapping
            and (
                alert.last_notified_at is None
                or alert.last_notified_at
                <= now - timedelta(minutes=ms.renotify_interval_minutes)
            )
        ):
            alert.last_notified_at = now
            alert.notify_count = (alert.notify_count or 0) + 1
            alert.save(update_fields=["last_notified_at", "notify_count"])
            renotified += 1
            try:
                notify_alert(alert, "reminder")
            except Exception:  # noqa: BLE001
                log.exception("renotify failed for %s", alert.dedup_key)

    if escalated or renotified or flapping or closed:
        log.info(
            "alert maintenance: %s flapping, %s escalated, %s renotified, "
            "%s closed on excluded addresses",
            flapping,
            escalated,
            renotified,
            len(closed),
        )
    return {"flapping": flapping, "escalated": escalated, "renotified": renotified,
            "closed_excluded": len(closed)}


def _close_excluded(alerts, now) -> set:
    """Close the firing alerts on addresses excluded from monitoring, as
    excluding them does - one that slipped past it (a verdict racing the
    switch) must not escalate and remind for ever, since its parked check
    never sends the clearing change. Returns their ids."""
    from .alerts import _announced
    from .exclusion import REASON
    from .notify import notify_alert

    for a in alerts:
        a.status = AlertStatus.RESOLVED
        a.resolved_at = now
        a.last_notified_at = now
        a.detail = {**(a.detail or {}), "closed_by": {
            "reason": "excluded", "by": a.target_ip.monitoring_excluded_by or "",
        }}
    if alerts:
        Alert.objects.bulk_update(
            alerts, ["status", "resolved_at", "last_notified_at", "detail"], batch_size=500
        )
        log.info("closed %d alert(s) on addresses %s", len(alerts), REASON)
    for a in alerts:
        if a.flapping or not _announced(a):
            continue
        try:
            notify_alert(a, "resolved")
        except Exception:  # noqa: BLE001 - a delivery error is not a write error
            log.exception("closing notice for alert %s failed", a.pk)
    return {a.pk for a in alerts}
