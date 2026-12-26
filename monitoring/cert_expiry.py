"""Certificate expiry alerting (X2) - feed the existing alert engine.

An inventory that only *records* expiry dates is a spreadsheet with extra steps.
This module turns the observed bindings into ordinary :class:`Alert` rows on the
same path :mod:`monitoring.alerts` uses, so certificate expiry inherits ack,
silence/maintenance windows, renotify, escalation, grouping and every configured
notification channel for free. There is no second notification mechanism.

The one idea that makes it work
-------------------------------
**The alert is about the endpoint, not the certificate row.**

A renewal is a *new* :class:`Certificate` (new bytes → new fingerprint → new
row). If the alert were keyed on the certificate, every renewal would strand a
firing alert on a row nobody serves any more, and nothing would ever resolve it
- the expiry inventory would fill with permanent noise within one renewal cycle.

So the dedup key is the **endpoint** - ``(IP, port, SNI)``, which is exactly
what a renewal does *not* change. Evaluation asks "what is this endpoint
serving *now*?", which after a renewal is the new certificate, which is healthy,
which resolves the same alert row that was firing for the old one.

States
------
Four, because "expired" is not just "very urgent":

``expired``
    Past ``not_after``. Anything that validates is already failing. Critical,
    and recorded with ``check_status="down"`` - it is a failure, not a warning.
``expiring_critical``
    Inside ``cert_expiry_critical_days`` (default 7).
``expiring_warning``
    Inside ``cert_expiry_warning_days`` (default 30).
``ok``
    Beyond the warning window - resolves a firing alert.

Silence, not noise
------------------
A binding whose ``last_seen`` is older than ``cert_binding_stale_days`` is
**not** alerted on: nobody is served by a certificate we can no longer see, and
an inventory that pages about decommissioned endpoints gets muted wholesale. An
endpoint that has gone unreachable is already covered by its own check alert,
which is the honest place for "we cannot reach this".

A **watched endpoint** (host name and port, no address) has no binding. It has
an alert of its own from the certificate it last read (:func:`evaluate_watched`),
and one when that could not be read for as long: nothing else watches it.

Only end-entity (leaf, ``chain_depth == 0``) certificates are alerted on. An
intermediate or root in the presented chain is the CA's renewal problem and
would double every alert.
"""
from __future__ import annotations

import logging
from datetime import timedelta

from django.utils import timezone

from .models import (
    Alert,
    AlertSeverity,
    AlertStatus,
    CertificateAssignment,
    CertificateBinding,
    MonitoringSettings,
    WatchedEndpoint,
)

log = logging.getLogger("monitoring.cert_expiry")

# Dedup-key namespace. Ordinary check alerts key on "<ip uuid>:<template uuid>";
# this prefix makes a collision with them impossible.
DEDUP_PREFIX = "cert-expiry:"

EXPIRED = "expired"
EXPIRING_CRITICAL = "expiring_critical"
EXPIRING_WARNING = "expiring_warning"
#: A watched endpoint whose certificate could not be read for long.
UNREAD = "unread"
OK = "ok"

# Used when a tenant has no MonitoringSettings row - alerting works out of the
# box, exactly as the check-alert engine falls back to a default severity map.
DEFAULTS = {
    "enabled": True,
    "warning_days": 30,
    "critical_days": 7,
    "stale_days": 7,
}

_SEVERITY = {
    EXPIRED: AlertSeverity.CRITICAL,
    EXPIRING_CRITICAL: AlertSeverity.CRITICAL,
    EXPIRING_WARNING: AlertSeverity.WARNING,
    UNREAD: AlertSeverity.WARNING,
}
# An expired certificate is a failure, not an impairment; an approaching expiry
# is an impairment. This is what channel `on_statuses` filters see.
_CHECK_STATUS = {
    EXPIRED: "down",
    EXPIRING_CRITICAL: "degraded",
    EXPIRING_WARNING: "degraded",
    UNREAD: "down",
}


def dedup_key(endpoint_key: str) -> str:
    return f"{DEDUP_PREFIX}{endpoint_key}"


def thresholds(settings_row: MonitoringSettings | None) -> dict:
    """Per-tenant thresholds, falling back to :data:`DEFAULTS`.

    ``critical_days`` is clamped to ``warning_days`` so a misconfiguration
    (critical above warning) degrades to "everything is critical" rather than
    silently swallowing the warning state.
    """
    if settings_row is None:
        return dict(DEFAULTS)
    warning = int(settings_row.cert_expiry_warning_days)
    critical = min(int(settings_row.cert_expiry_critical_days), warning)
    return {
        "enabled": bool(settings_row.cert_expiry_alerts_enabled),
        "warning_days": warning,
        "critical_days": critical,
        "stale_days": int(settings_row.cert_binding_stale_days),
    }


def classify(certificate, limits: dict, now) -> str:
    """Which of the four states this certificate is in, right now.

    Derived from ``not_after`` at call time - never from a stored flag, so a row
    that has not been re-observed cannot report itself healthy.
    """
    if certificate.not_after <= now:
        return EXPIRED
    remaining = certificate.not_after - now
    if remaining <= timedelta(days=limits["critical_days"]):
        return EXPIRING_CRITICAL
    if remaining <= timedelta(days=limits["warning_days"]):
        return EXPIRING_WARNING
    return OK


def current_bindings(*, tenant_ids=None, endpoint_keys=None):
    """The newest leaf binding per endpoint - i.e. what each endpoint serves now.

    After a renewal this is the *new* certificate's binding: the old one is
    still on file (history is never deleted) but it is no longer current, so it
    no longer drives the endpoint's alert.
    """
    qs = CertificateBinding.objects.filter(chain_depth=0).select_related(
        "certificate", "target_ip"
    )
    if tenant_ids is not None:
        qs = qs.filter(tenant_id__in=list(tenant_ids))
    if endpoint_keys is not None:
        qs = qs.filter(endpoint_key__in=list(endpoint_keys))

    newest: dict[tuple, CertificateBinding] = {}
    for binding in qs.order_by("tenant_id", "endpoint_key", "-last_seen", "-created_at"):
        newest.setdefault((binding.tenant_id, binding.endpoint_key), binding)
    return list(newest.values())


def _detail(binding, state: str, limits: dict, now) -> dict:
    cert = binding.certificate
    return {
        "cert_state": state,
        "endpoint": binding.endpoint_label,
        "endpoint_key": binding.endpoint_key,
        "port": binding.port,
        "server_name": binding.server_name,
        "certificate_id": str(cert.id),
        "fingerprint_sha256": cert.fingerprint_sha256,
        "subject_cn": cert.subject_cn,
        "issuer_cn": cert.issuer_cn,
        "not_after": cert.not_after.isoformat(),
        "days_until_expiry": round(
            (cert.not_after - now).total_seconds() / 86400, 2
        ),
        "binding_id": str(binding.id),
        "binding_last_seen": binding.last_seen.isoformat(),
        "warning_days": limits["warning_days"],
        "critical_days": limits["critical_days"],
    }


class Announce:
    """The messages of one pass, sent at its end: one alert as usual, several
    of a tenant as one message. A pass over everything can open fifty at once,
    the first one after an upgrade most of all."""

    def __init__(self):
        self.said: dict[tuple, list] = {}

    def add(self, alert, event: str) -> None:
        self.said.setdefault((alert.tenant_id, event), []).append(alert)

    def send(self) -> None:
        from .notify import notify_alert, notify_alert_group

        said, self.said = self.said, {}
        for (tenant_id, event), alerts in said.items():
            try:
                if len(alerts) == 1:
                    notify_alert(alerts[0], event)
                else:
                    notify_alert_group(tenant_id, alerts, event)
            except Exception:  # noqa: BLE001 - notification must not break the engine
                log.exception("certificate alerts of tenant %s: %s not sent", tenant_id, event)


def close_alert(tenant_id, key: str, reason: str, now, out: Announce | None = None,
                *, quiet: bool = False) -> int:
    """Resolve the firing alert with this key, if there is one. ``quiet``: the
    same problem has another alert, so nobody is told that it is over."""
    firing = list(Alert.objects.filter(
        tenant_id=tenant_id, dedup_key=key, status=AlertStatus.FIRING,
    ).select_related("target_ip", "template", "watched_endpoint"))
    for alert in firing:
        alert.status = AlertStatus.RESOLVED
        alert.resolved_at = now
        alert.last_notified_at = now
        alert.detail = {**(alert.detail or {}), "resolution": reason}
        alert.save(
            update_fields=["status", "resolved_at", "last_notified_at", "detail"]
        )
        if not quiet:
            _say(alert, "resolved", out)
    return len(firing)


def _say(alert, event: str, out: Announce | None) -> None:
    own = out is None
    out = out or Announce()
    out.add(alert, event)
    if own:
        out.send()


def open_alert(tenant_id, key: str, state: str, detail: dict, now,
               out: Announce | None = None, **place) -> str:
    """Open the alert with this key, or move it between states. ``place``:
    ``target_ip_id`` or ``watched_endpoint_id``. Returns the action."""
    alert, created = Alert.objects.get_or_create(
        tenant_id=tenant_id, dedup_key=key, status=AlertStatus.FIRING,
        defaults={
            **place,
            "template_id": None,
            "kind": "tls_cert",
            "severity": _SEVERITY[state],
            "check_status": _CHECK_STATUS[state],
            "opened_at": now,
            "last_status_at": now,
            "detail": detail,
            "last_notified_at": now,
            "notify_count": 1,
        },
    )
    if created:
        _say(alert, "firing", out)
        return "opened"

    previous = (alert.detail or {}).get("cert_state")
    # Escalated by its age: still the same state.
    if previous == state:
        # Same state - refresh the payload silently so it points at whatever the
        # endpoint serves now (a renewal *into* the warning window keeps the
        # alert open but must not keep naming the retired certificate), without
        # re-paging anyone.
        if alert.detail != detail:
            alert.detail = detail
            alert.save(update_fields=["detail"])
        return "unchanged"

    alert.severity = _SEVERITY[state]
    alert.check_status = _CHECK_STATUS[state]
    alert.detail = detail
    alert.last_status_at = now
    alert.last_notified_at = now
    alert.notify_count = (alert.notify_count or 0) + 1
    alert.save(
        update_fields=[
            "severity", "check_status", "detail", "last_status_at",
            "last_notified_at", "notify_count",
        ]
    )
    _say(alert, "firing", out)
    return "updated"


def _resolve(tenant_id, endpoint_key: str, reason: str, now, out=None) -> int:
    """The same row that fired for the old certificate resolves once the endpoint
    serves a healthy one - which is the whole point of keying on the endpoint.
    """
    return close_alert(tenant_id, dedup_key(endpoint_key), reason, now, out)


def evaluate_endpoints(*, tenant_ids=None, endpoint_keys=None, now=None,
                       out: Announce | None = None) -> dict:
    """Evaluate expiry for the endpoints in scope and reconcile their alerts.

    Called reactively after every ``tls_cert`` observation (scoped to the
    endpoints just seen, so a renewal resolves immediately) and by the nightly
    sweep with no scope at all (so time passing is enough to open an alert).
    """
    now = now or timezone.now()
    bindings = current_bindings(tenant_ids=tenant_ids, endpoint_keys=endpoint_keys)
    if not bindings:
        return {"opened": 0, "updated": 0, "resolved": 0, "stale": 0, "checked": 0}

    settings_by_tenant = {
        s.tenant_id: s
        for s in MonitoringSettings.objects.filter(
            tenant_id__in={b.tenant_id for b in bindings}
        )
    }

    counts = {"opened": 0, "updated": 0, "resolved": 0, "stale": 0,
              "checked": len(bindings)}
    for binding in bindings:
        limits = thresholds(settings_by_tenant.get(binding.tenant_id))
        if not limits["enabled"]:
            # Turning alerting off leaves no un-resolvable strays behind.
            counts["resolved"] += _resolve(
                binding.tenant_id, binding.endpoint_key,
                "certificate expiry alerting disabled", now, out)
            continue

        stale_after = now - timedelta(days=limits["stale_days"])
        if binding.last_seen < stale_after:
            counts["stale"] += 1
            counts["resolved"] += _resolve(
                binding.tenant_id, binding.endpoint_key,
                "endpoint no longer observed serving this certificate", now, out)
            continue

        state = classify(binding.certificate, limits, now)
        if state == OK:
            counts["resolved"] += _resolve(
                binding.tenant_id, binding.endpoint_key,
                "endpoint now serves a certificate outside the warning window",
                now,
            )
            continue

        action = open_alert(
            binding.tenant_id, dedup_key(binding.endpoint_key), state,
            _detail(binding, state, limits, now), now, out,
            target_ip_id=binding.target_ip_id)
        if action in counts:
            counts[action] += 1

    if counts["opened"] or counts["updated"] or counts["resolved"]:
        log.info(
            "certificate expiry: %s opened, %s updated, %s resolved (%s stale)",
            counts["opened"], counts["updated"], counts["resolved"], counts["stale"],
        )

    # Assignment drift (S1) rides the same endpoint pass - reactive after an
    # observation, and the nightly sweep - so a served-vs-declared mismatch
    # opens/resolves on the same schedule as expiry. Isolated: a drift problem
    # must never lose the expiry reconciliation above.
    try:
        from .cert_drift import evaluate_mismatch

        evaluate_mismatch(
            tenant_ids=tenant_ids, endpoint_keys=endpoint_keys, now=now
        )
    except Exception:  # noqa: BLE001 - mismatch drift must not break expiry
        log.exception("certificate mismatch evaluation failed")

    # A certificate seen here now may have had an alert of another kind: as an
    # assigned one nobody saw, or by the host name of a watched endpoint. The
    # full pass does them itself.
    if endpoint_keys is not None:
        try:
            if Alert.objects.filter(
                    tenant_id__in={b.tenant_id for b in bindings}, status=AlertStatus.FIRING,
                    dedup_key__regex=f"^({SOT_DEDUP_PREFIX}|{WATCH_DEDUP_PREFIX})").exists():
                evaluate_unbound(tenant_ids={b.tenant_id for b in bindings}, now=now)
        except Exception:  # noqa: BLE001
            log.exception("certificate alerts without a binding: evaluation failed")

    return counts


# ─── Source-of-truth expiry: a *declared* cert expiring, even if never served ──
# The endpoint sweep above only sees certificates observed on the wire. A cert an
# operator uploaded and *assigned* to a device/VM/IP is intent - it must warn on
# expiry too, or "email me before my cert expires" silently misses every cert
# Danbyte knows about but hasn't happened to observe. Keyed on the assignment
# (namespaced apart from the endpoint keys) and hung on the assigned object's IP.
# Only certs that nothing sees *now* (:class:`Seen`) are handled here: one that is
# seen has its alert where it is seen, so there are never two.

SOT_DEDUP_PREFIX = "cert-expiry-sot:"


def sot_dedup_key(assignment_id) -> str:
    return f"{SOT_DEDUP_PREFIX}{assignment_id}"


def _assignment_ip_id(assignment):
    """The IP to hang a SoT expiry alert on, from the assignment's target.
    Device/VM → primary (else any assigned) IP; an IP assignment → itself.
    None when nothing resolves (the cert stays list/widget-only)."""
    # object_type is stored as "app.model" but the app label may be omitted for
    # api models ("device" ≡ "api.device") - normalise to the bare model name.
    model_name = assignment.object_type.split(".")[-1].lower()
    oid = assignment.object_id
    if model_name == "ipaddress":
        return oid
    if model_name in ("device", "virtualmachine"):
        from api.models import Device, IPAddress, VirtualMachine

        model = Device if model_name == "device" else VirtualMachine
        obj = model.objects.filter(pk=oid).only("id", "primary_ip_id").first()
        if obj is None:
            return None
        if obj.primary_ip_id:
            return obj.primary_ip_id
        field = "assigned_device_id" if model_name == "device" else "assigned_vm_id"
        return (
            IPAddress.objects.filter(**{field: oid})
            .values_list("id", flat=True)
            .first()
        )
    return None


def _resolve_sot(tenant_id, assignment_id, reason, now, out=None, quiet=False) -> int:
    return close_alert(tenant_id, sot_dedup_key(assignment_id), reason, now, out, quiet=quiet)


def _sot_detail(assignment, cert, state, now) -> dict:
    return {
        "cert_state": state,
        "drift": "cert_expiry_sot",
        "certificate_id": str(cert.id),
        "subject_cn": cert.subject_cn,
        "fingerprint_sha256": cert.fingerprint_sha256,
        "not_after": cert.not_after.isoformat(),
        "days_until_expiry": round((cert.not_after - now).total_seconds() / 86400, 2),
        "object_type": assignment.object_type,
        "object_id": str(assignment.object_id),
    }


def evaluate_sot_expiry(*, tenant_ids=None, now=None, out: Announce | None = None,
                        seen: Seen | None = None) -> dict:
    """Reconcile expiry alerts for *declared* (assigned) certs that nothing sees."""
    now = now or timezone.now()
    qs = CertificateAssignment.objects.select_related("certificate").filter(
        certificate__uploaded=True)
    if tenant_ids is not None:
        qs = qs.filter(tenant_id__in=list(tenant_ids))
    assignments = list(qs)
    seen = seen or Seen({a.tenant_id for a in assignments}, now)
    counts = {"opened": 0, "updated": 0, "resolved": 0, "checked": 0}
    for a in assignments:
        limits = seen.limits(a.tenant_id)
        if not limits["enabled"]:
            counts["resolved"] += _resolve_sot(
                a.tenant_id, a.id, "certificate expiry alerting disabled", now, out)
            continue
        if seen.certificate(a.tenant_id, a.certificate_id):
            # Where it is seen has the alert.
            counts["resolved"] += _resolve_sot(
                a.tenant_id, a.id, "certificate now observed", now, out, quiet=True)
            continue
        counts["checked"] += 1
        state = classify(a.certificate, limits, now)
        if state == OK:
            counts["resolved"] += _resolve_sot(
                a.tenant_id, a.id, "certificate no longer within the warning window", now, out)
            continue
        target_ip_id = _assignment_ip_id(a)
        if target_ip_id is None:
            # Nothing to hang an alert on; visible in the list/widget only.
            continue
        action = open_alert(
            a.tenant_id, sot_dedup_key(a.id), state,
            _sot_detail(a, a.certificate, state, now), now, out, target_ip_id=target_ip_id)
        counts[action] = counts.get(action, 0) + 1
    # Orphan cleanup: a firing SoT alert whose assignment is gone.
    live = {sot_dedup_key(aid) for aid in (a.id for a in assignments)}
    orphans = Alert.objects.filter(
        status=AlertStatus.FIRING, dedup_key__startswith=SOT_DEDUP_PREFIX
    ).exclude(dedup_key__in=live)
    if tenant_ids is not None:
        orphans = orphans.filter(tenant_id__in=list(tenant_ids))
    for alert in orphans:
        counts["resolved"] += _resolve_sot(
            alert.tenant_id, alert.dedup_key[len(SOT_DEDUP_PREFIX):],
            "assignment removed", now, out)
    return counts


# ─── Watched endpoints: a host name and a port, no address ───────────────────

WATCH_DEDUP_PREFIX = "cert-expiry-watch:"


def watch_dedup_key(endpoint_id) -> str:
    return f"{WATCH_DEDUP_PREFIX}{endpoint_id}"


class Seen:
    """What is seen on the wire at this moment, so that a certificate at one
    place has one alert: a binding goes before a watched endpoint of the same
    place, and either before an assignment. Something not seen for the tenant's
    ``cert_binding_stale_days`` no longer counts."""

    def __init__(self, tenant_ids, now):
        ids = set(tenant_ids)
        self.now = now
        self._limits = {
            s.tenant_id: thresholds(s)
            for s in MonitoringSettings.objects.filter(tenant_id__in=ids)}
        self.bindings: dict = {}
        self._certificates: set[tuple] = set()
        for b in current_bindings(tenant_ids=ids):
            if b.last_seen >= now - timedelta(days=self.limits(b.tenant_id)["stale_days"]):
                self.bindings.setdefault((b.tenant_id, b.port), []).append(b)
                self._certificates.add((b.tenant_id, b.certificate_id))
        self.endpoints = list(
            WatchedEndpoint.objects.filter(tenant_id__in=ids)
            .select_related("last_certificate"))
        for ep in self.endpoints:
            if ep.enabled and ep.last_certificate_id and not self.unread(ep):
                self._certificates.add((ep.tenant_id, ep.last_certificate_id))

    def limits(self, tenant_id) -> dict:
        return self._limits.get(tenant_id) or thresholds(None)

    def certificate(self, tenant_id, certificate_id) -> bool:
        return (tenant_id, certificate_id) in self._certificates

    def unread(self, ep) -> bool:
        """Whether its certificate could not be read for so long that what is
        known of it says nothing any more."""
        if ep.last_run_at is None:
            return False
        patience = max(timedelta(days=self.limits(ep.tenant_id)["stale_days"]),
                       timedelta(seconds=3 * ep.interval_seconds))
        return ep.last_run_at - (ep.last_read_at or ep.created_at) > patience

    def checked_as(self, ep):
        """The binding of a check that reads the very same place, or None."""
        names = {n.lower() for n in (ep.host, ep.server_name) if n}
        for b in self.bindings.get((ep.tenant_id, ep.port), ()):
            served = {b.target_ip.ip_address, (b.target_ip.dns_name or "").lower(),
                      (b.server_name or "").lower()} - {""}
            # The same port of an address can serve another certificate by name.
            if names & served and (ep.last_certificate_id in (None, b.certificate_id)):
                return b
        return None


def watch_state(ep, seen: Seen) -> str:
    """The state of a watched endpoint. A certificate that is known to expire
    counts until a newer one is read, however long nobody could read it."""
    if ep.last_certificate_id:
        state = classify(ep.last_certificate, seen.limits(ep.tenant_id), seen.now)
        if state != OK:
            return state
    return UNREAD if seen.unread(ep) else OK


def _watch_detail(ep, state: str, limits: dict, now) -> dict:
    cert = ep.last_certificate
    detail = {
        "cert_state": state,
        "endpoint": str(ep),
        "port": ep.port,
        "server_name": ep.server_name,
        "watched_endpoint_id": str(ep.id),
        "last_read_at": ep.last_read_at.isoformat() if ep.last_read_at else None,
        "warning_days": limits["warning_days"],
        "critical_days": limits["critical_days"],
    }
    if state == UNREAD:
        return {**detail, "error": (ep.last_detail or {}).get("error") or ""}
    return {
        **detail,
        "certificate_id": str(cert.id),
        "fingerprint_sha256": cert.fingerprint_sha256,
        "subject_cn": cert.subject_cn,
        "issuer_cn": cert.issuer_cn,
        "not_after": cert.not_after.isoformat(),
        "days_until_expiry": round((cert.not_after - now).total_seconds() / 86400, 2),
    }


def evaluate_watched(*, tenant_ids, now=None, out: Announce | None = None,
                     seen: Seen | None = None) -> dict:
    """Reconcile the alerts of the watched endpoints of these tenants."""
    now = now or timezone.now()
    seen = seen or Seen(tenant_ids, now)
    counts = {"opened": 0, "updated": 0, "resolved": 0, "checked": 0}
    firing = set(Alert.objects.filter(
        tenant_id__in=list(tenant_ids), status=AlertStatus.FIRING,
        dedup_key__startswith=WATCH_DEDUP_PREFIX).values_list("dedup_key", flat=True))
    for ep in seen.endpoints:
        key, limits = watch_dedup_key(ep.id), seen.limits(ep.tenant_id)
        quiet, reason = False, ""
        state = watch_state(ep, seen)
        if not limits["enabled"]:
            reason = "certificate expiry alerting disabled"
        elif not ep.enabled:
            reason = "endpoint no longer watched"
        elif state == OK:
            reason = "certificate read, and outside the warning window"
        elif seen.checked_as(ep):
            quiet, reason = True, "the check on its address has the alert"
        if reason:
            if key in firing:
                counts["resolved"] += close_alert(
                    ep.tenant_id, key, reason, now, out, quiet=quiet)
            continue
        counts["checked"] += 1
        action = open_alert(ep.tenant_id, key, state, _watch_detail(ep, state, limits, now),
                            now, out, watched_endpoint_id=ep.id)
        counts[action] = counts.get(action, 0) + 1
    return counts


def evaluate_unbound(*, tenant_ids, now=None, out: Announce | None = None) -> dict:
    """The alerts that hang on no binding: watched endpoints and assigned
    certificates. Together, as what one sees takes the alert from the other,
    and so that they go out as one message."""
    tenant_ids, now = set(tenant_ids), now or timezone.now()
    own = out is None
    out = out or Announce()
    seen = Seen(tenant_ids, now)
    counts = evaluate_watched(tenant_ids=tenant_ids, now=now, out=out, seen=seen)
    for k, n in evaluate_sot_expiry(tenant_ids=tenant_ids, now=now, out=out, seen=seen).items():
        counts[k] = counts.get(k, 0) + n
    if own:
        out.send()
    return counts


def sweep(now=None) -> dict:
    """Full pass over every endpoint - the timer entry point.

    Also resolves any firing expiry alert whose endpoint has no leaf binding
    left at all (the certificate row was deleted out from under it), so the
    alert list can never accumulate rows nothing can ever clear.
    """
    now = now or timezone.now()
    out = Announce()
    counts = evaluate_endpoints(now=now, out=out)

    live = {
        f"{DEDUP_PREFIX}{key}"
        for key in CertificateBinding.objects.filter(chain_depth=0)
        .values_list("endpoint_key", flat=True)
        .distinct()
    }
    orphans = Alert.objects.filter(
        status=AlertStatus.FIRING, dedup_key__startswith=DEDUP_PREFIX
    ).exclude(dedup_key__in=live)
    for alert in orphans.select_related("target_ip", "template"):
        counts["resolved"] += _resolve(
            alert.tenant_id, alert.dedup_key[len(DEDUP_PREFIX):],
            "no binding remains for this endpoint", now, out,
        )

    # Same orphan cleanup for mismatch drift alerts (endpoint's leaf binding
    # gone). Isolated so an issue here can't lose the expiry sweep above.
    try:
        from .cert_drift import sweep_orphans

        counts["resolved"] += sweep_orphans(now)
    except Exception:  # noqa: BLE001 - mismatch sweep must not break expiry
        log.exception("certificate mismatch orphan sweep failed")

    # Watched endpoints and declared certificates. Isolated so it can't take the
    # endpoint sweep down with it.
    try:
        tenants = {
            *WatchedEndpoint.objects.values_list("tenant_id", flat=True),
            *CertificateAssignment.objects.values_list("tenant_id", flat=True),
            *Alert.objects.filter(
                status=AlertStatus.FIRING, dedup_key__startswith=SOT_DEDUP_PREFIX,
            ).values_list("tenant_id", flat=True)}
        rest = evaluate_unbound(tenant_ids=tenants, now=now, out=out)
        for k in ("opened", "updated", "resolved"):
            counts[k] = counts.get(k, 0) + rest.get(k, 0)
        counts["unbound_checked"] = rest.get("checked", 0)
    except Exception:  # noqa: BLE001 - must not break endpoint expiry
        log.exception("certificate expiry sweep without bindings failed")

    out.send()
    return counts
