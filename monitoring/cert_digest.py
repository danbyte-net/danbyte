"""Certificate digest - a periodic, certificate-focused summary email.

This is deliberately *separate* from the monitoring digest. Certificate expiry
is the one class of problem where "you find out when it breaks" is a paged
outage, so a certificate summary should never be buried inside a general status
email that an operator has learned to skim. The immediate, per-certificate
alerts already fire in real time through the notification channels
(:mod:`monitoring.cert_expiry` → :mod:`monitoring.notify`); this digest is the
recurring "here is everything approaching expiry, at a glance" companion.

What it reports, per tenant:

* **Expired** and **expiring** leaf certificates actually served on the wire
  (from the newest binding per endpoint - what each endpoint serves *now*).
* **Declared** (uploaded + assigned, not-yet-observed) certificates approaching
  expiry - the source-of-truth certs :mod:`monitoring.cert_expiry` also covers.
* **Recent renewals/changes** - endpoints now serving a different certificate
  than before, inside the window.

:func:`cert_summary` returns just the headline counts so the general monitoring
digest can carry an "overall certificate status" strip without duplicating the
whole report.

Scheduling reuses the digest cadence (:func:`run_scheduled_cert_digests`, run by
the same daily timer as the monitoring digest) but is gated by its own
``cert_digest_enabled`` flag and tracked by its own ``cert_digest_last_run`` so
the two emails are independent - a tenant can run one, both, or neither.
"""
from __future__ import annotations

import logging
from datetime import timedelta

from django.utils import timezone

from core import email as ek

log = logging.getLogger("danbyte.cert_digest")

# Windows this digest looks back over for "recent changes".
DEFAULT_CHANGE_WINDOW_DAYS = 7
_MAX_ROWS = 100  # cap any single list so a large estate can't produce a huge mail


def _classified_bindings(tenant, now):
    """The current leaf binding per endpoint, split by expiry state."""
    from .cert_expiry import (
        EXPIRED,
        EXPIRING_CRITICAL,
        EXPIRING_WARNING,
        Seen,
        classify,
        current_bindings,
        thresholds,
        watch_state,
    )
    from .models import MonitoringSettings

    row = MonitoringSettings.objects.filter(tenant_id=tenant.id).first()
    limits = thresholds(row)
    stale_after = now - timedelta(days=limits["stale_days"])

    buckets = {EXPIRED: [], EXPIRING_CRITICAL: [], EXPIRING_WARNING: []}
    for b in current_bindings(tenant_ids=[tenant.id]):
        if b.last_seen < stale_after:
            continue  # nobody serves this any more - the alert engine ignores it too
        state = classify(b.certificate, limits, now)
        if state in buckets:
            days = round((b.certificate.not_after - now).total_seconds() / 86400, 1)
            buckets[state].append(
                {
                    "endpoint": b.endpoint_label,
                    "subject_cn": b.certificate.subject_cn or "-",
                    "fingerprint": b.certificate.fingerprint_sha256,
                    "not_after": b.certificate.not_after,
                    "days": days,
                }
            )
    seen = Seen([tenant.id], now)
    for ep in seen.endpoints:
        state = watch_state(ep, seen)
        if ep.enabled and state in buckets and not seen.checked_as(ep):
            cert = ep.last_certificate
            buckets[state].append({
                "endpoint": str(ep),
                "subject_cn": cert.subject_cn or "-",
                "fingerprint": cert.fingerprint_sha256,
                "not_after": cert.not_after,
                "days": round((cert.not_after - now).total_seconds() / 86400, 1),
            })
    for rows in buckets.values():
        rows.sort(key=lambda r: r["days"])
    return buckets, limits


def _declared_expiring(tenant, now, limits):
    """Uploaded + assigned certs (not seen on the wire now) approaching expiry."""
    from .cert_expiry import EXPIRED, EXPIRING_CRITICAL, EXPIRING_WARNING, Seen, classify
    from .models import CertificateAssignment

    out = []
    seen = set()
    qs = CertificateAssignment.objects.select_related("certificate").filter(
        tenant_id=tenant.id,
        certificate__uploaded=True,
    )
    observed = Seen([tenant.id], now)
    for a in qs:
        cert = a.certificate
        if cert.id in seen or observed.certificate(tenant.id, cert.id):
            continue
        state = classify(cert, limits, now)
        if state in (EXPIRED, EXPIRING_CRITICAL, EXPIRING_WARNING):
            seen.add(cert.id)
            days = round((cert.not_after - now).total_seconds() / 86400, 1)
            out.append(
                {
                    "subject_cn": cert.subject_cn or cert.name or "-",
                    "fingerprint": cert.fingerprint_sha256,
                    "not_after": cert.not_after,
                    "days": days,
                    "object_type": a.object_type,
                }
            )
    out.sort(key=lambda r: r["days"])
    return out


def _recent_changes(tenant, since):
    """Endpoints now serving a *different* certificate than before, in-window.

    A renewal is a new certificate row (new fingerprint). An endpoint whose
    current leaf certificate first appeared inside the window, and which also has
    an older binding on file, has rotated its certificate - worth surfacing.
    """
    from .cert_expiry import current_bindings
    from .models import CertificateBinding

    # endpoint_keys that had a binding predating the window (so a new cert = a
    # change, not a first observation).
    had_before = set(
        CertificateBinding.objects.filter(
            tenant_id=tenant.id, chain_depth=0, first_seen__lt=since
        ).values_list("endpoint_key", flat=True)
    )
    changes = []
    for b in current_bindings(tenant_ids=[tenant.id]):
        if b.first_seen >= since and b.endpoint_key in had_before:
            changes.append(
                {
                    "endpoint": b.endpoint_label,
                    "subject_cn": b.certificate.subject_cn or "-",
                    "fingerprint": b.certificate.fingerprint_sha256,
                    "at": b.first_seen,
                }
            )
    changes.sort(key=lambda c: c["at"], reverse=True)
    return changes


def cert_summary(tenant, now=None, *, window_days=DEFAULT_CHANGE_WINDOW_DAYS) -> dict:
    """Headline certificate counts for a tenant - used by both this digest and
    the general monitoring digest's overall certificate strip."""
    from .cert_expiry import EXPIRED, EXPIRING_CRITICAL, EXPIRING_WARNING

    now = now or timezone.now()
    since = now - timedelta(days=window_days)
    buckets, limits = _classified_bindings(tenant, now)
    declared = _declared_expiring(tenant, now, limits)
    changes = _recent_changes(tenant, since)
    return {
        "expired": len(buckets[EXPIRED]),
        "expiring_critical": len(buckets[EXPIRING_CRITICAL]),
        "expiring_warning": len(buckets[EXPIRING_WARNING]),
        "declared_expiring": len(declared),
        "changes": len(changes),
        "buckets": buckets,
        "declared": declared,
        "recent_changes": changes,
        "since": since,
        "now": now,
    }


def has_content(summary: dict) -> bool:
    """Whether a cert digest has anything worth sending."""
    return any(
        summary[k]
        for k in ("expired", "expiring_critical", "expiring_warning",
                  "declared_expiring", "changes")
    )


# ── rendering ────────────────────────────────────────────────────────────────

def _fmt_days(days: float) -> str:
    if days < 0:
        return f"expired {abs(round(days))}d ago"
    if days < 1:
        return "expires today"
    return f"{round(days)}d left"


def _counts(d: dict) -> str:
    """"1 expired, 3 expiring"."""
    soon = d["expiring_critical"] + d["expiring_warning"] + d["declared_expiring"]
    bits = [f"{d['expired']} expired"] if d["expired"] else []
    if soon:
        bits.append(f"{soon} expiring")
    if not bits and d["changes"]:
        bits.append(f"{d['changes']} changed")
    return ", ".join(bits) or "None expiring"


def digest_mail(summary: dict, tenant_name: str, *, tenant=None,
                name: str = "") -> ek.Composed:
    from auth_api.user_prefs import Clock

    from .digest import on_the_list

    d, clock = summary, Clock(None, tenant)
    if d["expired"]:
        lead = ("Expired certificates are still being served: whoever opens these addresses gets "
                "a warning or no connection. Renew them first.")
    elif has_content(d):
        lead = "These certificates end soon or changed. Renew them before their date."
    else:
        lead = "No certificate is expired, ends soon or changed. There is nothing to do."
    return ek.compose(
        f"{_counts(d)}: certificate summary for {tenant_name}", lead,
        ek.Part(_body_html(d, clock), render_text(d, tenant_name, clock)),
        path="/certificates", action="Open the certificates", kicker="Certificates",
        name=name, title=f"Certificate summary for {tenant_name}",
        **on_the_list(tenant_name))


def render_text(summary: dict, tenant_name: str, clock=None) -> str:
    from auth_api.user_prefs import Clock

    from .cert_expiry import EXPIRED, EXPIRING_CRITICAL, EXPIRING_WARNING

    d, clock = summary, clock or Clock()
    lines = [
        f"As of {clock.at(d['now'])}",
        f"Expired: {d['expired']}   Critical: {d['expiring_critical']}   "
        f"Warning: {d['expiring_warning']}   Declared: {d['declared_expiring']}   "
        f"Changed: {d['changes']}",
    ]
    labels = [
        (EXPIRED, "Expired (served)"),
        (EXPIRING_CRITICAL, "Expiring - critical"),
        (EXPIRING_WARNING, "Expiring - warning"),
    ]
    for state, heading in labels:
        rows = d["buckets"][state][:_MAX_ROWS]
        if not rows:
            continue
        lines += ["", f"{heading}:"]
        for r in rows:
            lines.append(
                f"  {r['endpoint']} - {r['subject_cn']} "
                f"({_fmt_days(r['days'])}, {clock.day(r['not_after'])})"
            )
    if d["declared"]:
        lines += ["", "Declared certificates (assigned, not observed):"]
        for r in d["declared"][:_MAX_ROWS]:
            lines.append(
                f"  {r['subject_cn']} ({_fmt_days(r['days'])}, "
                f"{clock.day(r['not_after'])})"
            )
    if d["recent_changes"]:
        lines += ["", "Recent certificate changes:"]
        for r in d["recent_changes"][:_MAX_ROWS]:
            lines.append(f"  {r['endpoint']} - now {r['subject_cn']} ({clock.day(r['at'])})")
    return "\n".join(lines)


def _type(label: str) -> str:
    """"Device", of "api.device"."""
    from django.apps import apps

    try:
        return str(apps.get_model(label)._meta.verbose_name).capitalize()
    except (LookupError, ValueError):
        return label


def _fp_short(fp: str) -> str:
    return (fp or "")[:12]


def _rows_table(rows, state, clock):
    cells = []
    for r in rows[:_MAX_ROWS]:
        cells.append([
            ek.escape(r["endpoint"]),
            ek.escape(r["subject_cn"]),
            ek.pill(_fmt_days(r["days"]), state),
            ek.escape(clock.day(r["not_after"])),
        ])
    return ek.data_table(["Endpoint", "Subject", "Expiry", "Not after"], cells)


def render_html(summary: dict, tenant_name: str, deployment_name: str) -> str:
    return digest_mail(summary, tenant_name, name=deployment_name).html


def _body_html(d: dict, clock) -> str:
    from .cert_expiry import EXPIRED, EXPIRING_CRITICAL, EXPIRING_WARNING

    def red(n, state):
        return ek.STATUS_BG[state] if n else ek.PALETTE["ink"]

    parts = [
        ek.stat_grid([
            (d["expired"], "expired", red(d["expired"], "expired")),
            (d["expiring_critical"], "critical", red(d["expiring_critical"], "critical")),
            (d["expiring_warning"], "warning", ek.STATUS_BG["warning"]),
            (d["changes"], "changed", ek.PALETTE["brand"]),
        ]),
    ]

    blocks = [
        (EXPIRED, "Expired - still served", d["buckets"][EXPIRED]),
        (EXPIRING_CRITICAL, "Expiring - critical", d["buckets"][EXPIRING_CRITICAL]),
        (EXPIRING_WARNING, "Expiring - warning", d["buckets"][EXPIRING_WARNING]),
    ]
    for state, heading, rows in blocks:
        if rows:
            parts.append(ek.section(heading))
            parts.append(_rows_table(rows, state, clock))

    if d["declared"]:
        parts.append(ek.section("Declared - assigned, not observed"))
        cells = [
            [
                ek.escape(r["subject_cn"]),
                ek.escape(_type(r["object_type"])),
                ek.pill(_fmt_days(r["days"]), "critical" if r["days"] < 0 else "warning"),
                ek.escape(clock.day(r["not_after"])),
            ]
            for r in d["declared"][:_MAX_ROWS]
        ]
        parts.append(ek.data_table(
            ["Subject", "Assigned to", "Expiry", "Not after"], cells))

    if d["recent_changes"]:
        parts.append(ek.section("Recent changes"))
        cells = [
            [
                ek.escape(r["endpoint"]),
                ek.escape(r["subject_cn"]),
                ek.escape(clock.at(r["at"])),
            ]
            for r in d["recent_changes"][:_MAX_ROWS]
        ]
        parts.append(ek.data_table(["Endpoint", "Now serving", "Seen"], cells))

    return "".join(parts)


# ── send + schedule ──────────────────────────────────────────────────────────

def send_cert_digest(tenant, *, force: bool = False, recipients=None) -> bool:
    """Build + email one tenant's certificate digest.

    ``force`` ignores the enabled/empty gates (the test/send-now path). Without
    ``force`` an empty digest is skipped - no point mailing "nothing to report"
    on a schedule.
    """
    from core.effective_settings import effective_digest
    from core.email import parse_recipients

    cfg = effective_digest(tenant)
    if not force and not getattr(cfg, "cert_digest_enabled", False):
        return False
    to = recipients or parse_recipients(
        getattr(cfg, "cert_digest_recipients", "") or cfg.digest_recipients
    )
    if not to:
        return False

    summary = cert_summary(tenant)
    if not force and not has_content(summary):
        return False

    return ek.send_mail(digest_mail(summary, tenant.name, tenant=tenant), to, tenant=tenant)


def run_scheduled_cert_digests(now=None) -> int:
    """Send the certificate digest for every active tenant that is due.

    Due = ``cert_digest_enabled`` on the effective config, frequency matches
    today (weekly → the configured weekday), and not already sent today
    (per-tenant ``cert_digest_last_run``). Independent of the monitoring digest.
    """
    from core.effective_settings import effective_digest
    from core.models import Tenant, TenantSettings

    now = now or timezone.now()
    sent = 0
    for tenant in Tenant.objects.filter(is_active=True):
        cfg = effective_digest(tenant)
        if not getattr(cfg, "cert_digest_enabled", False):
            continue
        if cfg.digest_frequency == "weekly" and now.weekday() != cfg.digest_weekday:
            continue
        row = TenantSettings.objects.filter(tenant=tenant).first()
        if row and row.cert_digest_last_run and \
                row.cert_digest_last_run.date() == now.date():
            continue
        if send_cert_digest(tenant):
            row, _ = TenantSettings.objects.get_or_create(tenant=tenant)
            row.cert_digest_last_run = now
            row.save(update_fields=["cert_digest_last_run", "updated_at"])
            sent += 1
    return sent
