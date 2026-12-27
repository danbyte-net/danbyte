"""Alerting engine - turn status transitions into stateful alerts.

Called from the worker after each batch with the transitions it produced. A
transition into a *bad* status opens (or updates) a single firing ``Alert`` for
that (IP, check) condition; a recovery (or skip) resolves it.

**Rules (A2).** Which failures alert, and at what severity, is decided by
``AlertRule``s: matchers (kinds / statuses / IP tags / prefix) ANDed, evaluated
in ``weight`` order, first match wins. If a tenant has no enabled rules the
engine falls back to a sensible default so alerting works out of the box.
"""
from __future__ import annotations

import ipaddress
import logging

from core.tags import TAGS, tags_of

from .models import Alert, AlertRule, AlertSeverity, AlertStatus
from .state import goes_on

log = logging.getLogger("monitoring.alerts")

# Default severity per bad status when no rules are configured.
_SEVERITY = {
    "down": AlertSeverity.CRITICAL,
    "stale": AlertSeverity.CRITICAL,
    "degraded": AlertSeverity.WARNING,
}
_BAD = set(_SEVERITY)
_CLEARS = {"up", "skipped"}


def _dedup_key(target_ip_id, template_id) -> str:
    return f"{target_ip_id}:{template_id}"


def _ip_matches(rule: AlertRule, ip) -> bool:
    if rule.match_tag_slugs:
        ip_slugs = {t.slug for t in tags_of(ip)}
        if not set(rule.match_tag_slugs) & ip_slugs:
            return False
    if rule.match_prefix_id:
        net = rule.match_prefix.network
        try:
            if net is None or ipaddress.ip_address(ip.ip_address) not in net:
                return False
        except (ValueError, TypeError):
            return False
    return True


def _match_rule(rules: list[AlertRule], ip, kind: str, to_status: str):
    """First enabled rule (weight order) whose matchers all pass, or None."""
    for r in rules:
        if r.match_kinds and kind not in r.match_kinds:
            continue
        if r.match_statuses and to_status not in r.match_statuses:
            continue
        if ip is not None and not _ip_matches(r, ip):
            continue
        return r
    return None


def _resolve_severity(rules, ip, kind, to_status):
    """Return (severity, rule_id, should_open). With rules configured, only a
    matching rule opens an alert; without rules, fall back to the default map."""
    if rules:
        rule = _match_rule(rules, ip, kind, to_status)
        if rule is None:
            return None, None, False
        return rule.severity, rule.id, True
    return _SEVERITY[to_status], None, True


def process_transitions(transitions, now) -> dict:
    """Open / update / resolve alerts from a batch of StateTransitions.

    Alerts are the single notification source: each opened/resolved alert is
    routed to the tenant's channels via ``notify_alert``. (The legacy raw
    ``dispatch_transitions`` path is no longer called from the worker.)
    """
    from api.models import IPAddress
    from .notify import flapping_pairs, notify_alert

    bad = [tr for tr in transitions if tr.to_status in _BAD]
    clears = [tr for tr in transitions if tr.to_status in _CLEARS]
    # A flapping check opens and resolves an alert every few minutes; the
    # alerts are kept (the record is real) but not announced one by one -
    # the flapping notice stands in for them until the check settles.
    flapping = {
        tid: flapping_pairs(tid) for tid in {tr.tenant_id for tr in bad + clears}
    }

    def _quiet(tr) -> bool:
        return (tr.target_ip_id, tr.template_id) in flapping.get(tr.tenant_id, ())

    # Per-tenant enabled rules + the IPs we'll need to match against.
    rules_by_tenant: dict = {}
    for tid in {tr.tenant_id for tr in bad}:
        rules_by_tenant[tid] = list(
            AlertRule.objects.filter(tenant_id=tid, enabled=True)
            .select_related("match_prefix")
            .order_by("weight")
        )
    ip_map = {
        ip.id: ip
        for ip in IPAddress.objects.filter(
            id__in={tr.target_ip_id for tr in bad}
        ).prefetch_related(TAGS)
    }
    # Root cause (#450): which of these devices a down upstream explains,
    # and which wait for their upstreams. Empty - today's path - without
    # dependency rows or with the switch off; never raises.
    from .root_cause import HELD, SENT, WITHHELD, after_batch, prepare

    plan = prepare(bad, clears, ip_map, now)
    # A device whose status pauses checks - on its way in a delivery - raises
    # nothing, whatever engine ran the check.
    from .exclusion import paused_ip_ids

    paused = paused_ip_ids(list(ip_map))

    opened = updated = resolved = 0
    # Newly-opened alerts are grouped per tenant (a burst → one digest);
    # updates + resolves stay individual.
    opened_by_tenant: dict = {}
    # Opened while flapping: no channel hears of them, but whoever is on call
    # does once the check settles and is still down (oncall.steps).
    quiet_by_tenant: dict = {}
    # (alert, "firing" | "resolved", what it was when it goes on as stale)
    individual: list[tuple] = []
    for tr in bad:
        rules = rules_by_tenant.get(tr.tenant_id, [])
        ip = ip_map.get(tr.target_ip_id)
        if ip is not None and ip.monitoring_excluded:
            # A verdict that raced the exclusion: the address is not
            # monitored, and nothing would ever clear the alert.
            continue
        if tr.target_ip_id in paused:
            continue
        severity, rule_id, should_open = _resolve_severity(
            rules, ip, tr.kind, tr.to_status
        )
        if not should_open:
            continue

        key = _dedup_key(tr.target_ip_id, tr.template_id)
        defaults = {
            "target_ip_id": tr.target_ip_id,
            "template_id": tr.template_id,
            "rule_id": rule_id,
            "kind": tr.kind,
            "severity": severity,
            "check_status": tr.to_status,
            "opened_at": now,
            "last_status_at": now,
            "detail": tr.detail or {},
            "last_notified_at": now,
            "notify_count": 1,
            "flapping": _quiet(tr),
        }
        decision = plan.get(tr)
        # A flapping check is quiet anyway: holding it would only delay
        # nothing.
        if decision is not None and not (decision.state == HELD and _quiet(tr)):
            defaults.update(decision.fields())
            if decision.also:
                defaults["detail"] = {**defaults["detail"], "also_roots": decision.also}
        alert, created = Alert.objects.get_or_create(
            tenant_id=tr.tenant_id,
            dedup_key=key,
            status=AlertStatus.FIRING,
            defaults=defaults,
        )
        sent = alert.notify_state == SENT
        if created:
            opened += 1
            if not _quiet(tr) and sent:
                opened_by_tenant.setdefault(tr.tenant_id, []).append(alert)
            elif sent:
                quiet_by_tenant.setdefault(tr.tenant_id, []).append(alert)
        elif alert.check_status != tr.to_status or alert.severity != severity:
            # Down that goes on as stale is the same outage: only a channel that
            # asked for stale and not for down hears of it, for the first time.
            was = ((alert.check_status, alert.severity)
                   if goes_on(alert.check_status, tr.to_status) else None)
            alert.check_status = tr.to_status
            alert.severity = severity
            alert.rule_id = rule_id
            alert.last_status_at = now
            if sent and was is None:
                alert.last_notified_at = now
                alert.notify_count = (alert.notify_count or 0) + 1
            alert.save(
                update_fields=[
                    "check_status",
                    "severity",
                    "rule_id",
                    "last_status_at",
                    "last_notified_at",
                    "notify_count",
                ]
            )
            updated += 1
            if not _quiet(tr) and sent:
                individual.append((alert, "firing", was))

    for tr in clears:
        key = _dedup_key(tr.target_ip_id, tr.template_id)
        firing = list(
            Alert.objects.filter(
                tenant_id=tr.tenant_id, dedup_key=key, status=AlertStatus.FIRING
            ).select_related("target_ip", "template")
        )
        for alert in firing:
            alert.status = AlertStatus.RESOLVED
            alert.resolved_at = now
            alert.last_notified_at = now
            fields = ["status", "resolved_at", "last_notified_at"]
            # Cleared while held: nothing was ever sent, nothing follows.
            # Explained: it resolves as silently as it opened.
            was = alert.notify_state
            if was == HELD:
                alert.notify_state = WITHHELD
                alert.notify_after = None
                fields += ["notify_state", "notify_after"]
            alert.save(update_fields=fields)
            resolved += 1
            if not _quiet(tr) and was == SENT:
                individual.append((alert, "resolved", None))

    _dispatch_notifications(opened_by_tenant, individual)
    from .notify import _on_call

    for tid, alerts in quiet_by_tenant.items():
        _on_call(tid, alerts, "firing")
    # Held alerts that are due, incident messages and recoveries.
    after_batch(plan, now)

    # Opt-in raw status-change channels (instant mode) get the whole batch,
    # independent of alert rules. Isolated so a delivery error can't fail the
    # batch or the alert reconciliation above.
    try:
        from .notify import dispatch_status_changes

        dispatch_status_changes(transitions, now)
    except Exception:  # noqa: BLE001 - notification must not break the engine
        log.exception("status-change dispatch failed")

    if opened or resolved:
        log.info("alerts: %s opened, %s updated, %s resolved", opened, updated, resolved)
    return {"opened": opened, "updated": updated, "resolved": resolved}


def _announced(alert) -> bool:
    """Whether a closing notice may follow ``alert``: it went out on its
    own. Held, explained and withheld alerts never did."""
    from .root_cause import announced

    return announced(alert)


def set_acknowledged(alert, acknowledged: bool, *, actor=None, note: str = "", source=None,
                     contact=None, other: str = ""):
    """Acknowledge or clear the acknowledgement on one alert, and announce it.

    The one place an acknowledgement is written, whoever makes it: an
    operator through the API (``source`` None), or an external monitor
    reporting that somebody acknowledged the problem on its side (``source``
    names that system, ``actor`` is usually None). ``source`` travels on the
    ``alert_acknowledged`` signal so the write-back to that same system is
    skipped - an acknowledgement read from a remote system must never be
    echoed back to it. ``contact`` did it from an on-call mail, without an
    account (:mod:`oncall.links`); ``other`` names somebody in that system.
    """
    from django.utils import timezone

    from .signals import alert_acknowledged

    alert.acknowledged_by_contact = contact if acknowledged else None
    alert.acknowledged_by_other = other[:160] if acknowledged else ""
    if not acknowledged:
        alert.acknowledged_at = None
        alert.acknowledged_by = None
        alert.ack_note = ""
    else:
        alert.acknowledged_at = timezone.now()
        alert.acknowledged_by = actor
        alert.ack_note = (note or "")[:255]
    alert.save(update_fields=["acknowledged_at", "acknowledged_by", "acknowledged_by_contact",
                              "acknowledged_by_other", "ack_note"])
    alert_acknowledged.send(
        sender=type(alert), alert=alert, acknowledged=acknowledged, actor=actor,
        source=source,
    )
    return alert


def acknowledged_by(alert, people) -> str | None:
    """The name of who acknowledged, as :class:`auth_api.people_scope.People`
    may read it."""
    from auth_api.people_scope import ANOTHER

    contact = alert.acknowledged_by_contact if alert.acknowledged_by_contact_id else None
    if contact is not None:
        return ANOTHER if people.hides(contact) else contact.name
    if alert.acknowledged_by_other:
        return alert.acknowledged_by_other if people.everyone else ANOTHER
    return people.name(alert.acknowledged_by)


def _dispatch_notifications(opened_by_tenant: dict, individual: list) -> None:
    """Route freshly-opened alerts (grouped per tenant when a burst exceeds the
    tenant's threshold) and the individual update/resolve notifications."""
    from oncall import steps

    from .notify import _on_call

    # Once for all of them, before the channels: 200 alerts are one look at the
    # teams, and the other recipients are known without who is on call.
    changed: dict = {tid: list(alerts) for tid, alerts in opened_by_tenant.items()}
    for alert, event, _was in individual:
        rows = changed.setdefault(alert.tenant_id, [])
        if event != "resolved":
            rows.append(alert)
    for tid, alerts in changed.items():
        _on_call(tid, alerts, "firing")
    with steps.told_already():
        _dispatch_each(opened_by_tenant, individual)


def _dispatch_each(opened_by_tenant: dict, individual: list) -> None:
    from .models import MonitoringSettings
    from .notify import notify_alert, notify_alert_group

    settings_by_tenant = {
        s.tenant_id: s
        for s in MonitoringSettings.objects.filter(
            tenant_id__in=list(opened_by_tenant)
        )
    }
    for tid, alerts in opened_by_tenant.items():
        ms = settings_by_tenant.get(tid)
        group = ms and ms.group_notifications and len(alerts) >= ms.group_threshold
        if group:
            try:
                notify_alert_group(tid, alerts, "firing")
            except Exception:  # noqa: BLE001
                log.exception("grouped notify failed for tenant %s", tid)
        else:
            individual = [(a, "firing", None) for a in alerts] + individual

    for alert, event, was in individual:
        try:
            notify_alert(alert, event, was)
        except Exception:  # noqa: BLE001 - notification must not break the engine
            log.exception("notify_alert failed for %s", alert.dedup_key)
