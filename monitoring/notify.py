"""Notification dispatch - alerts and opt-in raw status changes.

Two independent notification paths feed ``NotificationChannel`` rows:

1. **Alerts** (the primary path) - :mod:`monitoring.alerts` opens/resolves
   ``Alert`` rows from an AlertRule and routes them via ``notify_alert`` /
   ``notify_alert_group`` (severity + status gated, silence-aware).

2. **Raw status changes** (opt-in, no alert rules) - a channel with
   ``send_status_changes=True`` receives every status transition for the IPs it
   matches (``on_statuses`` + ``match_prefix`` subnet scope). Either **instant**
   (``dispatch_status_changes``, coalesced per check batch) or **batched**
   (``run_due_status_change_digests``, a periodic mini-digest driven by the
   minute beat). This is for operators who want transition emails without the
   full alert-rule machinery.

All sends are **best-effort**: a failing channel is logged, never raised - a
notification error must not fail the check run.
"""
from __future__ import annotations

import ipaddress
import logging
import time
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import timedelta

from django.conf import settings

from core.ssrf import safe_post  # SSRF-guarded outbound

from . import pagerduty
from .channel_filters import (
    Place,
    ids_of,
    limited,
    place_of_device,
    place_of_prefix,
    share_places,
    takes,
    takes_address,
    with_filters,
)

log = logging.getLogger("monitoring.notify")


class DeliveryError(RuntimeError):
    """A receiver answered with a non-2xx status."""

    def __init__(self, message: str, status: int | None = None,
                 retry_after: int | None = None):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def _retry_after(headers) -> int | None:
    """Seconds a ``Retry-After`` header asks for, from either delta-seconds
    or an HTTP date; None when absent or unreadable."""
    from email.utils import parsedate_to_datetime

    from django.utils import timezone

    raw = str((headers or {}).get("Retry-After") or "").strip()
    if not raw:
        return None
    if raw.isdecimal():
        return int(raw)
    try:
        when = parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        return None
    if when is None or when.tzinfo is None:
        return None
    return max(0, int((when - timezone.now()).total_seconds()))


class ReceiverUnreachable(ConnectionError):
    """No answer from the receiver; the message has the URL masked."""


class NoMailServer(RuntimeError):
    """The mail would only be printed (:func:`core.effective_settings.has_mail_server`)."""

    def __init__(self):
        super().__init__("There is no mail server. Set one up in the email settings.")


def _redact_url(text: str, url: str) -> str:
    """``text`` with the URL, its path and query, and any userinfo masked."""
    from urllib.parse import urlsplit

    parts = urlsplit(url or "")
    tail = parts.path + (f"?{parts.query}" if parts.query else "")
    for piece in (url, tail if tail not in ("", "/") else "",
                  parts.password or "", parts.username or ""):
        if piece:
            text = text.replace(piece, "***")
    return text


class TelegramRefused(RuntimeError):
    """Telegram said no, or the channel misses something. The text has no token."""


def _fault(exc: Exception) -> str:
    """What the channel shows of ``exc``. Only what can't hold an address or a
    token of the receiver: a connection error quotes them."""
    from core.email import SMTP_EXPECTED_ERRORS, describe_smtp_error

    if isinstance(exc, NoMailServer):
        return "There is no mail server."
    if isinstance(exc, ReceiverUnreachable):
        return "The receiver can't be reached."
    if isinstance(exc, (DeliveryError, TelegramRefused)):
        return str(exc)
    if isinstance(exc, SMTP_EXPECTED_ERRORS):
        return describe_smtp_error(exc)
    return "The message couldn't be sent. Send test says why."


def _note(channel, text: str) -> None:
    """Keep why the last message of a channel failed. "" when it went out."""
    from django.utils import timezone

    from .models import NotificationChannel

    rows = NotificationChannel.objects.filter(pk=channel.pk)
    if text:
        rows.update(last_error=text[:300], last_error_at=timezone.now())
    else:
        rows.exclude(last_error="").update(last_error="", last_error_at=None)


@contextmanager
def _noted(channel):
    """Around one send of ``channel``: :func:`_note` what came of it."""
    try:
        yield
    except Exception as exc:
        if channel is not None:
            _note(channel, _fault(exc))
        raise
    if channel is not None:
        _note(channel, "")


def _post(url: str, channel=None, **kwargs):
    """:func:`_post_once`, kept on ``channel`` when it fails."""
    with _noted(channel):
        return _post_once(url, **kwargs)


def _post_once(url: str, **kwargs):
    """``safe_post`` that treats a non-2xx answer as a failure (#358). The
    URL stays out of every message: a Slack, Teams or Discord webhook URL is
    itself the credential, and a connection error quotes the path."""
    try:
        resp = safe_post(url, **kwargs)
    except Exception as exc:  # noqa: BLE001 - redact before the text travels
        raise ReceiverUnreachable(
            f"The receiver could not be reached: {_redact_url(str(exc), url)}"
        ) from None
    if not 200 <= resp.status_code < 300:
        raise DeliveryError(
            f"The receiver answered HTTP {resp.status_code}.",
            status=resp.status_code,
            retry_after=_retry_after(getattr(resp, "headers", None)),
        )
    return resp


# ─── payload building ─────────────────────────────────────────────────────


def _enrich(transitions: list) -> list[dict]:
    """Turn StateTransition rows into serialisable dicts with target/template
    names, in one query (the rows were just bulk-created)."""
    from .models import StateTransition

    ids = [t.id for t in transitions if getattr(t, "id", None)]
    rows = (
        StateTransition.objects.filter(id__in=ids)
        .select_related("target_ip", "template")
        if ids
        else transitions
    )
    out = []
    for t in rows:
        out.append(
            {
                "tenant_id": str(t.tenant_id),
                "target_ip_id": str(t.target_ip_id),
                "target_ip": getattr(getattr(t, "target_ip", None), "ip_address", None),
                "template_id": str(t.template_id) if t.template_id else None,
                "template": getattr(getattr(t, "template", None), "name", None),
                "kind": t.kind,
                "from_status": t.from_status,
                "to_status": t.to_status,
                "at": t.at.isoformat() if t.at else None,
                "detail": t.detail or {},
            }
        )
    return out


def _teams_card(text: str, url: str | None = None, *, mentions=(), acknowledge: str | None = None,
                action: str = "View in Danbyte") -> dict:
    """Wrap ``text`` in an Adaptive Card message envelope for Teams.

    Teams cannot take Slack's bare ``{"text": ...}``: both the Workflows webhook
    and Power Automate's "Post card in a chat or channel" deserialise the body
    as an Adaptive Card and reject anything else with InvalidBotAdaptiveCard -
    after the webhook has already answered 202, so the failure is invisible to
    us. TextBlock renders a markdown subset, so the summary text goes in raw
    like it does for Slack and Discord.

    ``mentions`` (:class:`oncall.teams.Mention`): who is on call. ``acknowledge``:
    where that button goes.
    """
    card = {
        "type": "AdaptiveCard",
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "version": "1.4",
        "body": [{"type": "TextBlock", "text": text, "wrap": True}],
    }
    if mentions:
        # Without an address somebody is named, not mentioned.
        said = ", ".join(f"{f'<at>{m.name}</at>' if m.address else m.name} ({m.teams})"
                         for m in mentions)
        card["body"].append({"type": "TextBlock", "text": f"On call: {said}", "wrap": True})
        entities = [{"type": "mention", "text": f"<at>{m.name}</at>",
                     "mentioned": {"id": m.address, "name": m.name}}
                    for m in mentions if m.address]
        if entities:
            card["msteams"] = {"entities": entities}
    actions = [{"type": "Action.OpenUrl", "title": title, "url": to}
               for title, to in (("Acknowledge", acknowledge), (action, url)) if to]
    if actions:
        card["actions"] = actions
    return {
        "type": "message",
        "attachments": [
            {
                "contentType": "application/vnd.microsoft.card.adaptive",
                "contentUrl": None,
                "content": card,
            }
        ],
    }


def _teams_alert(channel, text: str, url: str | None, alerts, event: str) -> dict:
    """The card about these alerts, with who is on call for the channel. Nobody
    has to come for the end of an alert."""
    if not ids_of(channel, "team_ids"):
        return _teams_card(text, url)
    from oncall import teams

    return _teams_card(text, url, mentions=() if event == "resolved" else teams.mentions(channel),
                       acknowledge=teams.acknowledge_url(alerts, event))


def post_card(channel, text: str, mentions=(), *, path: str, action: str) -> None:
    """A message in Teams that is not about an alert. Raises when it can't."""
    from core.public_url import link

    dep = _deployment()
    url = channel.transport_config().get("url")
    if url:
        _post(url, channel=channel,
              json=_teams_card(text, link(path) or None, mentions=mentions, action=action),
              timeout=_timeout(dep), proxies=_proxies(dep))


_TELEGRAM_API = "https://api.telegram.org"


def _telegram_send(channel, text: str, timeout, proxies) -> None:
    """:func:`_telegram_once`, kept on ``channel`` when it fails."""
    with _noted(channel):
        _telegram_once(channel, text, timeout, proxies)


def _telegram_once(channel, text: str, timeout, proxies) -> None:
    """Send one plain-text message through the Telegram Bot API.

    Plain text, no ``parse_mode``: the summary carries device names and detail
    strings that would otherwise have to be escaped, and Slack/Discord send the
    same raw text today.

    Telegram answers **HTTP 200** with ``{"ok": false, "description": …}`` for
    logical failures (wrong chat id, bot never added to the group, topic gone),
    so the status code alone is not delivery. The body decides, and its
    description is raised so ``send_test`` can show the operator what to fix.

    The bot token is a credential and lives in the URL, so nothing derived from
    it - exception text included - leaves this function unredacted.
    """
    cfg = channel.config or {}
    token = str((channel.secrets or {}).get("bot_token") or "").strip()
    chat_id = str(cfg.get("chat_id") or "").strip()
    if not token or not chat_id:
        raise TelegramRefused("Telegram needs a bot token and a chat ID.")
    payload: dict = {"chat_id": chat_id, "text": text}
    thread = cfg.get("message_thread_id")
    if thread not in (None, ""):
        try:
            payload["message_thread_id"] = int(thread)
        except (TypeError, ValueError) as exc:
            raise TelegramRefused("Telegram topic/thread ID must be a number.") from exc
    try:
        resp = safe_post(
            f"{_TELEGRAM_API}/bot{token}/sendMessage",
            json=payload,
            timeout=timeout,
            proxies=proxies,
        )
        body = resp.json()
    except Exception as exc:  # noqa: BLE001 - redact the token before it travels
        raise RuntimeError(
            f"Telegram request failed: {str(exc).replace(token, '***')}"
        ) from None
    if not isinstance(body, dict) or not body.get("ok"):
        detail = ""
        if isinstance(body, dict):
            detail = str(body.get("description") or "")
        detail = (detail or f"HTTP {resp.status_code}").replace(token, "***")
        raise TelegramRefused(
            f"Telegram rejected the message: {detail}"
        )
    log.info("telegram %s → chat %s", channel.name, chat_id)


# ─── built-in channels ────────────────────────────────────────────────────


def _send_webhook(channel, events: list[dict]) -> None:
    import requests

    url = channel.transport_config().get("url")
    if not url:
        return
    timeout = getattr(settings, "MONITORING_WEBHOOK_TIMEOUT", 5)
    payload = {
        "tenant_id": str(channel.tenant_id),
        "channel": channel.name,
        "count": len(events),
        "transitions": events,
    }
    resp = _post(url, channel=channel, json=payload, timeout=timeout)
    log.info("webhook %s → %s (%s changes)", channel.name, resp.status_code, len(events))


def resolve_recipients(channel) -> list[str]:
    """Every email address a channel delivers to: its free-text
    ``config.recipients`` plus each subscription - a subscribed user's email, and
    every member email of a subscribed group, but for accounts that are turned
    off. Deduped, blanks dropped, order stable (config first). Subscriptions only add *people*, so this is meaningful
    for email channels; other transports ignore it.
    """
    seen: set[str] = set()
    out: list[str] = []

    def _add(addr):
        a = (addr or "").strip()
        if a and a.lower() not in seen:
            seen.add(a.lower())
            out.append(a)

    for addr in (channel.config or {}).get("recipients") or []:
        _add(addr)
    subs = channel.subscriptions.select_related("user", "group")
    for sub in subs:
        if sub.user_id:
            _add(sub.user.email if sub.user.is_active else "")
        elif sub.group_id:
            for email in sub.group.user_set.filter(is_active=True).exclude(email="").values_list(
                "email", flat=True
            ):
                _add(email)
    return out


@dataclass
class About:
    """What a mail to a channel says besides the message's subject and text:
    the facts, and the page it is about. A value may be ``f(clock)``, for a
    time in the tenant's timezone and format. The other transports take the
    plain message."""

    subject: str = ""
    #: The heading, when the subject keeps a form other tools read.
    title: str = ""
    lead: str = ""
    facts: list = field(default_factory=list)
    #: More :class:`core.email.Part` pieces, below the facts.
    parts: list = field(default_factory=list)
    path: str = ""
    action: str = ""
    kicker: str = "Monitoring"


def channel_foot(channel) -> dict:
    from core import email as ek

    return {"why": f"This address is on the notification channel {channel.name}.",
            "off": ek.Off("/notifications?tab=subscriptions", "Turn yours off",
                          "Notifications, Subscriptions")}


def channel_mail(channel, about: About):
    """The mail for a channel's addresses, everybody the same."""
    from auth_api.user_prefs import Clock
    from core import email as ek

    clock = Clock(None, channel.tenant)

    def said(value):
        return value(clock) if callable(value) else value

    return ek.compose(
        about.subject, said(about.lead),
        ek.facts([(r[0], said(r[1]), *r[2:]) for r in about.facts]),
        *(said(p) for p in about.parts), path=about.path, action=about.action,
        kicker=about.kicker, title=about.title, **channel_foot(channel))


def _where(ip) -> tuple[str, str]:
    """``(device, site)`` of an address, as far as they are known."""
    device = getattr(ip, "assigned_device", None)
    site = getattr(device, "site", None) or getattr(ip, "site", None) or getattr(
        getattr(ip, "prefix", None), "site", None)
    return getattr(device, "name", "") or "", getattr(site, "name", "") or ""


def _at(ip) -> str:
    """"kbh-srv1 at Copenhagen", for a subject; "" when neither is known."""
    device, site = _where(ip)
    return f"{device} at {site}" if device and site else device or site


def _changes_subject(rows: list) -> str:
    """"Down: 10.0.0.61, HTTPS, kbh-srv1 at Copenhagen", or for more than one
    "5 status changes: 2 down, 3 up"."""
    if len(rows) == 1:
        t = rows[0]
        bits = [str(getattr(t.target_ip, "ip_address", "")),
                t.template.name if t.template_id else t.kind, _at(t.target_ip)]
        return f"{t.to_status.capitalize()}: {', '.join(b for b in bits if b)}"
    n = Counter(t.to_status for t in rows)
    order = ["down", "stale", "degraded", "up"]
    counted = sorted(n.items(), key=lambda kv: (order.index(kv[0]) if kv[0] in order else 9, kv[0]))
    return f"{len(rows)} status changes: " + ", ".join(f"{c} {st}" for st, c in counted)


def _with_places(rows: list) -> list:
    """The transitions with what a mail names of their addresses."""
    from .models import StateTransition

    ids = [t.id for t in rows if getattr(t, "id", None)]
    return list(StateTransition.objects.filter(id__in=ids).select_related(
        "template", "target_ip__prefix__site", "target_ip__assigned_device__site",
    ).order_by("at")) or rows


def status_changes_about(rows: list) -> About:
    from core import email as ek

    def table(clock):
        def line(t):
            return [str(getattr(t.target_ip, "ip_address", "-")), _where(t.target_ip)[0],
                    t.template.name if t.template_id else t.kind]

        html = ek.data_table(["Target", "Device", "Check", "Change", "When"], [
            [*(ek.escape(c) for c in line(t)),
             f"{ek.pill(t.from_status, t.from_status)} &rarr; {ek.pill(t.to_status, t.to_status)}",
             ek.escape(clock.time(t.at) if t.at else "")] for t in rows])
        text = "\n".join(
            f"- {' · '.join(x for x in line(t) if x)}: {t.from_status} → {t.to_status}"
            + (f", {clock.time(t.at)}" if t.at else "") for t in rows)
        return ek.Part(html + ek.muted(f"Times are in {clock.zone_name}."), text)

    one = rows[0] if len({t.target_ip_id for t in rows}) == 1 else None
    return About(
        subject=_changes_subject(rows),
        lead="One monitored address changed." if len(rows) == 1
        else "These monitored addresses changed.",
        parts=[table], path=f"/ips/{one.target_ip_id}?tab=monitoring" if one else "/monitoring",
        action="Open its monitoring" if one else "Open monitoring")


def _mail(channel, about: About, recipients: list[str], site=None) -> None:
    """One mail to the addresses of a channel. Raises what went wrong."""
    from core import email as ek
    from core.effective_settings import effective_email, has_mail_server

    with _noted(channel):
        if not has_mail_server(effective_email(channel.tenant_id, site)):
            raise NoMailServer
        ek.send_mail(channel_mail(channel, about), recipients, tenant=channel.tenant_id,
                     site=site, fail_silently=False)


def _send_email(channel, rows: list) -> None:
    recipients = resolve_recipients(channel)
    if not recipients:
        return
    # Raises on an SMTP failure so the change is sent again next run (#358).
    _mail(channel, status_changes_about(_with_places(rows)), recipients)
    log.info("email digest %s → %s recipients (%s changes)", channel.name, len(recipients), len(rows))


def _device_ip_ids(channel) -> set[str]:
    """The IP ids a device-scoped channel covers (assigned to the device),
    resolved once per channel instance and cached on it for the batch."""
    cached = getattr(channel, "_device_ip_ids", None)
    if cached is None:
        from api.models import IPAddress

        cached = {
            str(pk)
            for pk in IPAddress.objects.filter(
                assigned_device_id=channel.match_device_id
            ).values_list("id", flat=True)
        }
        channel._device_ip_ids = cached
    return cached


def _scope_allows(channel, ip_addr, ip_id=None) -> bool:
    """Whether a channel's scope admits this IP. A channel may be scoped to a
    single IP (``match_ip``), a device (``match_device`` - any IP assigned to
    it), or a subnet (``match_prefix``); with none it matches everything.
    Sites, device roles and tags (:mod:`monitoring.channel_filters`) must match
    too. Applies to both status changes and alerts, so a scoped channel only
    ever fires for its own target."""
    if not takes_address(channel, ip_id):
        return False
    if channel.match_ip_id:
        if ip_id is not None:
            return str(ip_id) == str(channel.match_ip_id)
        served = getattr(channel.match_ip, "ip_address", None)
        return bool(ip_addr) and str(served) == str(ip_addr)
    if channel.match_device_id:
        return ip_id is not None and str(ip_id) in _device_ip_ids(channel)
    if channel.match_prefix_id:
        net = getattr(channel.match_prefix, "network", None)
        if net is None or not ip_addr:
            return False
        try:
            return ipaddress.ip_address(str(ip_addr)) in net
        except (ValueError, TypeError):
            return False
    return True


def _status_channels(tenant_id, mode=None):
    from .models import NotificationChannel

    qs = NotificationChannel.objects.filter(
        tenant_id=tenant_id, enabled=True, send_status_changes=True,
    ).select_related("match_prefix", "match_ip")
    if mode:
        qs = qs.filter(status_change_mode=mode)
    return with_filters(qs)


def flapping_pairs(tenant_id) -> set:
    """``{(ip_id, template_id)}`` of the tenant's checks flagged flapping. Their
    changes are not mailed one by one - the flapping notice stands in for them
    - and the check's alerts open and resolve without a message each time."""
    from .models import CheckState

    return set(
        CheckState.objects.filter(tenant_id=tenant_id, flapping_since__isnull=False)
        .values_list("target_ip_id", "template_id")
    )


# An instant channel never sends more often than this. A check on the fast
# lane can change every few seconds; the first change goes out at once, the
# ones that follow inside the window are coalesced into one message when it
# has passed (the beat delivers it). Once the flap sweep has flagged the
# check its changes stop being mailed at all.
INSTANT_SPACING = timedelta(seconds=60)


def _instant_due(ch, now) -> bool:
    return not ch.status_change_last_run or now - ch.status_change_last_run >= INSTANT_SPACING


def _pending_rows(ch, since, now):
    """The channel's status changes since ``since`` that are not on a
    flapping check, in scope, and of a wanted status."""
    from .models import StateTransition

    qs = (
        StateTransition.objects.filter(tenant_id=ch.tenant_id, at__gt=since, at__lte=now)
        .select_related("target_ip", "target_ip__prefix", "template")
        .order_by("at")
    )
    wanted = ch.on_statuses or []
    if wanted:
        qs = qs.filter(to_status__in=wanted)
    # Parking a check on an excluded address is the operator's doing, not
    # the host's; the alert it closes carries the notice instead.
    from .exclusion import REASON
    from .state import goes_on

    qs = qs.exclude(detail__contains={"reason": REASON})
    flapping = flapping_pairs(ch.tenant_id)
    rows = list(qs)
    share_places([ch], {t.target_ip_id for t in rows})
    return [
        t for t in rows
        if (t.target_ip_id, t.template_id) not in flapping
        # Down that goes on as stale was told as down, if that is wanted.
        and not (goes_on(t.from_status, t.to_status)
                 and (not wanted or t.from_status in wanted))
        and _scope_allows(ch, getattr(t.target_ip, "ip_address", None), t.target_ip_id)
    ]


def _claim(ch, now) -> bool:
    """Stamp ``status_change_last_run = now`` only if nobody else has moved it
    since ``ch`` was read: one conditional UPDATE, so of two workers that both
    found the channel due exactly one wins and sends (#359)."""
    from .models import NotificationChannel

    prev = ch.status_change_last_run
    qs = NotificationChannel.objects.filter(pk=ch.pk)
    qs = (qs.filter(status_change_last_run__isnull=True) if prev is None
          else qs.filter(status_change_last_run=prev))
    if not qs.update(status_change_last_run=now):
        return False
    ch.status_change_last_run = now
    return True


def _release(ch, now, since) -> None:
    """A claimed send failed: move the stamp back to the start of the window
    it covered, so the next run is due at once and sends the same changes
    again (#358). Only our own stamp is moved back."""
    from .models import NotificationChannel

    NotificationChannel.objects.filter(pk=ch.pk, status_change_last_run=now).update(
        status_change_last_run=since
    )
    ch.status_change_last_run = since


def _send_claimed(ch, since, now, send) -> bool:
    """Claim the channel's window, run ``send()``, and release the claim if it
    raises. False when another worker holds the window; re-raises a failure.
    Without a mail server the window is gone: the changes of weeks would go out
    in one mail when there is one."""
    if not _claim(ch, now):
        return False
    try:
        send()
    except NoMailServer:
        raise
    except Exception:
        _release(ch, now, since)
        raise
    return True


def _deliver_status_changes(ch, rows: list) -> None:
    """One message for ``rows`` on an instant channel. Raises when the
    receiver did not take it."""
    if ch.kind == "webhook":
        _send_webhook(ch, _enrich(rows))
    elif ch.kind == "email":
        _send_email(ch, rows)


def _send_instant(ch, since, now) -> bool:
    """Send an instant channel's changes since ``since``, at most once across
    workers. True when this call delivered a message."""
    rows = _pending_rows(ch, since, now)
    if not rows:
        return False
    return _send_claimed(ch, since, now, lambda: _deliver_status_changes(ch, rows))


def dispatch_status_changes(transitions: list, now=None) -> None:
    """Instant path: email/post status changes to every ``send_status_changes``
    channel in **instant** mode, at most once per :data:`INSTANT_SPACING` per
    channel. A channel that is due sends everything since its last message
    (this batch and whatever was held); one that is not due sends nothing now
    and the beat catches up. Changes on flapping checks are left out.

    The window is claimed before the send, so concurrent workers never send
    the same change twice, and a failed send gives it back for the next run.

    Called at the end of ``process_transitions`` (every check batch). Best-effort
    per channel - a delivery error can never fail the batch.
    """
    from django.utils import timezone

    if not transitions:
        return
    now = now or timezone.now()
    for tenant_id in {t.tenant_id for t in transitions}:
        for ch in _status_channels(tenant_id, "instant"):
            if not _instant_due(ch, now):
                continue
            since = ch.status_change_last_run or (now - INSTANT_SPACING)
            try:
                _send_instant(ch, since, now)
            except Exception:  # noqa: BLE001 - one channel must not break others
                log.exception("status channel %s (%s) failed", ch.name, ch.kind)


def run_due_status_change_digests(now=None) -> int:
    """Batched path: for each ``send_status_changes`` channel in **batched**
    mode whose interval has elapsed, send a mini-digest of the status changes in
    the window and stamp ``status_change_last_run``. Driven by the minute beat.
    A digest that fails is not stamped and goes out on the next beat.
    """
    from django.utils import timezone

    from .models import NotificationChannel

    now = now or timezone.now()
    sent = 0
    # Instant channels that held changes inside their spacing window, or
    # whose last send failed: the batch that would have sent them is gone,
    # so the beat delivers them.
    for ch in with_filters(NotificationChannel.objects.filter(
        enabled=True, send_status_changes=True, status_change_mode="instant",
        status_change_last_run__isnull=False,
    ).select_related("match_prefix", "match_ip")):
        if not _instant_due(ch, now):
            continue
        try:
            if _send_instant(ch, ch.status_change_last_run, now):
                sent += 1
        except Exception:  # noqa: BLE001 - one channel must not break others
            log.exception("status channel %s (%s) failed", ch.name, ch.kind)

    channels = with_filters(NotificationChannel.objects.filter(
        enabled=True, send_status_changes=True,
        status_change_mode="batched",
    ).select_related("match_prefix", "match_ip"))
    for ch in channels:
        interval = timedelta(minutes=ch.status_change_interval_minutes or 30)
        if ch.status_change_last_run and now - ch.status_change_last_run < interval:
            continue
        since = ch.status_change_last_run or (now - interval)
        rows = _pending_rows(ch, since, now)

        def send(ch=ch, rows=rows, since=since):
            if rows:
                _send_status_digest(ch, rows, since, now)

        try:
            if _send_claimed(ch, since, now, send) and rows:
                sent += 1
        except Exception:  # noqa: BLE001 - one channel must not break others
            log.exception("status digest %s (%s) failed", ch.name, ch.kind)
    return sent


def _send_status_digest(channel, rows: list, since, now) -> None:
    """Deliver a batched mini-digest of status changes for one channel."""
    if channel.kind == "webhook":
        events = _enrich(rows)
        _send_webhook(channel, events)
        return
    if channel.kind != "email":
        return
    recipients = resolve_recipients(channel)
    if not recipients:
        return
    _mail(channel, status_digest_about(_with_places(rows), since, now), recipients)


def status_digest_about(rows: list, since, now) -> About:
    from .digest import status_changes_part

    n = len(rows)
    return About(
        subject=_changes_subject(rows),
        lead=lambda c: f"{n} status change{'s' if n != 1 else ''}, {c.span(since, now)}.",
        parts=[lambda c: status_changes_part(rows, c)], path="/monitoring",
        action="Open monitoring")


# ── flapping ─────────────────────────────────────────────────────────────────

def _recent_chain(state, limit: int = 6) -> list:
    """The last few status changes of one check, oldest first."""
    from .models import StateTransition

    rows = list(
        StateTransition.objects.filter(
            tenant_id=state.tenant_id, target_ip_id=state.target_ip_id,
            template_id=state.template_id,
        ).order_by("-at")[:limit]
    )
    rows.reverse()
    return rows


def _target_url(state) -> str | None:
    from core.public_url import link

    return link(f"/ips/{state.target_ip_id}?tab=monitoring") or None


def flapping_about(state, event: str, *, count: int = 0, window_minutes: int = 0,
                   user=None, chain: list | None = None) -> About:
    """A flapping notice. ``event`` is ``flapping`` (just flagged), ``settled``
    (auto-cleared after a quiet spell) or ``confirmed`` (an operator pressed
    Confirm not flapping)."""
    from core import email as ek

    ip = getattr(state.target_ip, "ip_address", str(state.target_ip_id))
    dns = getattr(state.target_ip, "dns_name", "") or ""
    device, site = _where(state.target_ip)
    check = getattr(state.template, "name", None) or state.kind
    what = f"{ip} · {check}"
    if event == "flapping":
        title = f"Flapping: {what}"
        lead = (f"This check went bad {count} times in the last {window_minutes} minutes. "
                "Danbyte has stopped mailing each change; the next message about it "
                "comes when it settles, or when someone confirms it is fine.")
        kicker = "Flapping"
    elif event == "confirmed":
        from core.effective_settings import people_visibility

        who = (getattr(user, "get_username", lambda: "")()
               if people_visibility(state.tenant) == "tenant" else "") or "An operator"
        title = f"Not flapping: {what}"
        lead = (f"{who} confirmed this check is fine. Changes are mailed again; the flag "
                "comes back only on new evidence.")
        kicker = "Flapping · confirmed"
    else:
        title = f"Settled: {what}"
        lead = ("This check has been quiet for a while and is no longer flagged. Changes are "
                "mailed again.")
        kicker = "Flapping · settled"
    chain = chain if chain is not None else _recent_chain(state)

    def last(clock):
        if not chain:
            return ek.Part("", "")
        cells = []
        for i, t in enumerate(chain):
            if i:
                cells.append('<td style="padding:0 4px;color:#a1a1aa;">&rarr;</td>')
            cells.append(
                f'<td style="text-align:center;">{ek.pill(t.to_status, t.to_status)}'
                f'<div style="margin-top:3px;font-size:10px;color:#71717a;white-space:nowrap;">'
                f'{ek.escape(clock.time(t.at, seconds=True))}</div></td>')
        return ek.Part(
            ek.section("Last changes")
            + '<table role="presentation" cellpadding="0" cellspacing="0" style="margin:0 0 18px;">'
            + "<tr>" + "".join(cells) + "</tr></table>",
            "Last changes: " + " -> ".join(
                f"{t.to_status} {clock.time(t.at, seconds=True)}" for t in chain))

    return About(
        subject=title, lead=lead, kicker=kicker,
        facts=[("Target", f"{ip} ({dns})" if dns else ip), ("Device", device), ("Site", site),
               ("Check", check), ("Now", state.status, state.status),
               ("Changes", f"{count} in {window_minutes} min" if event == "flapping" else "")],
        parts=[last], path=f"/ips/{state.target_ip_id}?tab=monitoring",
        action="Open its monitoring")


def notify_flapping(state, event: str, *, count: int = 0, window_minutes: int = 0,
                    user=None) -> int:
    """Tell the status-change channels in scope of the check's address that it
    is flapping (or settled / confirmed): one message per episode instead of
    one per change. Instant and batched channels alike, at once - a flap is
    rare and the point is that nothing else about the check will be sent.
    Returns how many channels were told."""
    from .models import CheckState

    if not isinstance(state, CheckState):
        return 0
    try:
        state = CheckState.objects.select_related(
            "target_ip__prefix__site", "target_ip__assigned_device__site", "template", "tenant",
        ).get(pk=state.pk)
    except CheckState.DoesNotExist:
        return 0
    url = _target_url(state)
    ip_addr = getattr(state.target_ip, "ip_address", None)
    told = 0
    about = None
    for ch in _status_channels(state.tenant_id):
        if not _scope_allows(ch, ip_addr, state.target_ip_id):
            continue
        try:
            if ch.kind == "webhook":
                _send_webhook(ch, [{
                    "event": event, "tenant_id": str(state.tenant_id),
                    "target_ip_id": str(state.target_ip_id), "target_ip": ip_addr,
                    "template_id": str(state.template_id) if state.template_id else None,
                    "template": getattr(state.template, "name", None), "kind": state.kind,
                    "status": state.status, "count": count, "window_minutes": window_minutes,
                    "url": url,
                }])
            elif ch.kind == "email":
                recipients = resolve_recipients(ch)
                if not recipients:
                    continue
                if about is None:
                    about = flapping_about(state, event, count=count,
                                           window_minutes=window_minutes, user=user)
                _mail(ch, about, recipients)
            else:
                continue
            told += 1
        except Exception:  # noqa: BLE001 - one channel must not break others
            log.exception("flapping notice via %s (%s) failed", ch.name, ch.kind)
    return told


def notify_event(
    tenant_id, subject: str, body: str, payload: dict, site_id=None, about: About | None = None,
    target=None,
) -> None:
    """Send a one-off alert (not a status transition) to a tenant's enabled
    channels - e.g. a prefix-utilization warning. Best-effort per channel.

    ``site_id``: when the event concerns a single site-bound object, pass its
    site so the email transport resolves the SITE's SMTP override
    (site → tenant → deployment). Channels and recipients stay tenant-level.
    ``about``: the facts and the page the mail shows, instead of ``body``.
    ``target``: the device or prefix it is about. A channel limited to sites,
    roles or tags gets the event only when that, or else ``site_id``, matches.
    """
    from .models import NotificationChannel

    channels = with_filters(NotificationChannel.objects.filter(
        tenant_id=tenant_id, enabled=True).select_related("tenant"))
    place = None
    for ch in channels:
        if limited(ch):
            if place is None:
                place = _event_place(target, site_id)
            if not takes(ch, place):
                continue
        try:
            if ch.kind == "webhook":
                url = ch.transport_config().get("url")
                if url:
                    import requests

                    _post(
                        url,
                        channel=ch,
                        json={"channel": ch.name, "event": payload},
                        timeout=getattr(settings, "MONITORING_WEBHOOK_TIMEOUT", 5),
                    )
            elif ch.kind == "email":
                recipients = resolve_recipients(ch)
                if recipients:
                    _mail(ch, _filled(about, subject, body), recipients, site_id)
        except Exception:  # noqa: BLE001 - one channel must not break others
            log.exception("notify_event channel %s (%s) failed", ch.name, ch.kind)


def _event_place(target, site_id):
    from uuid import UUID

    if target is None:
        return Place(UUID(str(site_id)) if site_id else None)
    return (place_of_prefix if target._meta.model_name == "prefix" else place_of_device)(target)


def _filled(about: About | None, subject: str, text: str) -> About:
    """``about`` with the message's own words where it has none."""
    about = about or About()
    return replace(about, subject=about.subject or subject,
                   lead=about.lead or text.strip() or subject)


def notify_plain(channel, subject: str, text: str = "", payload: dict | None = None,
                 about: About | None = None) -> None:
    """One message to one channel of any kind, outside the alert pipeline -
    backups and restores use it. ``payload`` rides along on webhooks and sets
    ``severity`` / ``dedup_key`` for PagerDuty. ``about``: the facts and the
    page a mail shows. Best-effort: never raises."""
    dep = _deployment()
    cfg = channel.transport_config()
    kind = channel.kind
    timeout = _timeout(dep)
    proxies = _proxies(dep)
    payload = dict(payload or {})
    body = f"{subject}\n{text}" if text else subject
    try:
        if kind == "email":
            recipients = resolve_recipients(channel)
            if recipients:
                mail = _filled(about, subject, text)
                if about is None:
                    mail.kicker = str(payload.get("kicker") or "Danbyte")
                _mail(channel, mail, recipients)
        elif kind == "slack":
            if cfg.get("url"):
                _post(cfg["url"], channel=channel, json={"text": body}, timeout=timeout, proxies=proxies)
        elif kind == "teams":
            if cfg.get("url"):
                _post(cfg["url"], channel=channel, json=_teams_card(body), timeout=timeout, proxies=proxies)
        elif kind == "discord":
            if cfg.get("url"):
                _post(cfg["url"], channel=channel, json={"content": body}, timeout=timeout, proxies=proxies)
        elif kind == "telegram":
            _telegram_send(channel, body, timeout, proxies)
        elif kind == "pagerduty":
            key = cfg.get("routing_key")
            if key:
                _post(
                    pagerduty.events_url(cfg),
                    channel=channel,
                    json={
                        "routing_key": key,
                        "event_action": "resolve" if payload.get("resolved") else "trigger",
                        "dedup_key": str(payload.get("dedup_key") or subject)[:255],
                        "payload": {
                            "summary": subject,
                            "severity": _PD_SEV.get(str(payload.get("severity")), "warning"),
                            "source": _deployment_name(),
                            "component": str(payload.get("kind") or "danbyte"),
                        },
                    },
                    timeout=timeout,
                    proxies=proxies,
                )
        elif kind == "webhook":
            if cfg.get("url"):
                _post(
                    cfg["url"],
                    channel=channel,
                    json={"channel": channel.name, "event": {"subject": subject, "text": text, **payload}},
                    timeout=timeout,
                    proxies=proxies,
                )
    except Exception:  # noqa: BLE001 - one channel must not break the caller
        log.exception("notify_plain channel %s (%s) failed", channel.name, kind)


# ─── alert routing (A3) ────────────────────────────────────────────────────
# Alerts (not raw transitions) are the notification source. Each firing/resolved
# alert is routed to the tenant's channels that pass the severity + status gate,
# and rendered for the channel's transport (Slack/Teams/Discord/PagerDuty/
# webhook/email/Telegram).

_SEV_RANK = {"info": 0, "warning": 1, "critical": 2}
_PD_SEV = {"critical": "critical", "warning": "warning", "info": "info"}


_EVENT_VERB = {
    "resolved": "RESOLVED",
    "reminder": "STILL FIRING",
    "escalated": "ESCALATED",
}


# Detail keys worth forwarding verbatim on cert/SSH alert payloads, so a webhook
# or PagerDuty event carries the specifics (CN, fingerprint, expiry) rather than
# just "tls_cert is down".
_RICH_DETAIL_KEYS = (
    "subject_cn", "issuer_cn", "fingerprint_sha256", "not_after",
    "days_until_expiry", "cert_state", "certificate_id", "endpoint",
    "drift", "key_type", "served", "expected", "object_type", "object_id",
    "watched_endpoint_id", "last_read_at",
)


def _cert_summary(detail: dict) -> str | None:
    """A human line for a TLS-certificate alert, or None if this isn't one."""
    cn = detail.get("subject_cn") or detail.get("endpoint") or "certificate"
    fp = (detail.get("fingerprint_sha256") or "")[:12]
    tail = f" [{fp}…]" if fp else ""
    state = detail.get("cert_state")
    days = detail.get("days_until_expiry")
    when = (detail.get("not_after") or "")[:10]
    date = f" ({when})" if when else ""
    if state == "expired":
        ago = f"expired {abs(round(days))}d ago" if isinstance(days, (int, float)) else "expired"
        return f'TLS cert "{cn}" {ago}{date}{tail}'
    if state in ("expiring_critical", "expiring_warning"):
        left = f"{round(days)}d" if isinstance(days, (int, float)) else "soon"
        return f'TLS cert "{cn}" expires in {left}{date}{tail}'
    if state == "unread":
        last = (detail.get("last_read_at") or "")[:10]
        return f"certificate could not be read since {last}" if last else "no certificate could be read"
    if detail.get("drift") == "cert_mismatch":
        return f'TLS cert served differs from the declared one ("{cn}"){tail}'
    return None


def _ssh_summary(detail: dict) -> str | None:
    if detail.get("drift") != "ssh_host_key_mismatch":
        return None
    kt = detail.get("key_type") or "host key"
    served = detail.get("served") or "unknown"
    return f"SSH host-key mismatch ({kt}) - served {served}"


def _alert_specific(alert) -> str | None:
    """The cert/SSH-specific line for an alert, if it is one; else None."""
    detail = getattr(alert, "detail", None) or {}
    drift = detail.get("drift") or ""
    if alert.kind == "tls_cert" or drift.startswith("cert_"):
        return _cert_summary(detail)
    if alert.kind == "ssh" or drift == "ssh_host_key_mismatch":
        return _ssh_summary(detail)
    return None


def _closed_by(alert, event: str) -> str | None:
    """"excluded from monitoring by alice" when a person closed the alert by
    excluding the address - so a resolve notice cannot read as a recovery."""
    closed = ((getattr(alert, "detail", None) or {}).get("closed_by") or {})
    if event != "resolved" or closed.get("reason") != "excluded":
        return None
    # One message for everyone on the channel: no name in it when people don't
    # see everyone's (auth_api.people_scope).
    from core.effective_settings import people_visibility

    who = closed.get("by") if people_visibility(alert.tenant_id) == "tenant" else None
    return f"excluded from monitoring by {who}" if who else "excluded from monitoring"


def _alert_summary(alert, event: str, ip: str) -> str:
    verb = _EVENT_VERB.get(event, "FIRING")
    closed = _closed_by(alert, event)
    if closed:
        verb = "CLOSED"
    specific = _alert_specific(alert)
    tail = f" - {closed}" if closed else ""
    still = (getattr(alert, "detail", None) or {}).get("still_down_after")
    if still and event == "firing":
        tail += f" - still down after {still} recovered"
    if specific:
        return f"[{verb}] {alert.severity.upper()}: {ip} - {specific}{tail}"
    name = alert.template.name if alert.template_id else alert.kind
    return f"[{verb}] {alert.severity.upper()}: {ip} - {name} is {alert.check_status}{tail}"


def _alert_payload(alert, event: str, ip: str) -> dict:
    payload = {
        "event": event,
        "alert_id": str(alert.id),
        "severity": alert.severity,
        "status": alert.check_status,
        "kind": alert.kind,
        # Null for an endpoint watched by its host name; "target" is always there.
        "ip": alert.address or None,
        "target": ip,
        "template": alert.template.name if alert.template_id else None,
        "opened_at": alert.opened_at.isoformat() if alert.opened_at else None,
    }
    detail = getattr(alert, "detail", None) or {}
    for key in _RICH_DETAIL_KEYS:
        if key in detail:
            payload[key] = detail[key]
    if _closed_by(alert, event):
        payload["closed_by"] = detail["closed_by"]
    payload["notify_state"] = getattr(alert, "notify_state", "sent")
    rc = getattr(alert, "root_cause_id", None)
    payload["root_cause"] = str(rc) if rc else None
    return payload


def _deployment():
    """The deployment-wide Email & Delivery settings singleton."""
    from core.models import DeploymentSettings

    return DeploymentSettings.load()


def _timeout(dep=None) -> int:
    dep = dep or _deployment()
    return dep.webhook_timeout or getattr(settings, "MONITORING_WEBHOOK_TIMEOUT", 5)


def _proxies(dep=None) -> dict | None:
    dep = dep or _deployment()
    if dep.outbound_proxy:
        return {"http": dep.outbound_proxy, "https": dep.outbound_proxy}
    return None


def _alert_url() -> str | None:
    from core.public_url import link

    return link("/alerts") or None


def build_email_connection(dep):
    """Build an SMTP connection from a settings object - the deployment
    singleton or a TenantSettings override (same field names) - falling back to
    Django's configured backend when SMTP host is unset.

    A bounded socket timeout is essential: without it a wrong/unreachable
    ``smtp_host`` makes ``send()`` block until the OS TCP timeout (minutes),
    which outlives the gunicorn worker timeout and surfaces to the user as an
    nginx **502** on the "send test email" button. With the timeout the send
    fails fast and the caller can report the SMTP error instead.
    """
    from django.core.mail import get_connection

    if not dep.smtp_host:
        return get_connection()  # console/env backend - dev default
    timeout = getattr(settings, "EMAIL_SMTP_TIMEOUT", 10)
    # TENANT and SITE admins (untrusted customers / local IT) control their
    # smtp_host/port via overrides - SSRF-guard those so the connect can't
    # scan internal services or reach cloud metadata. A DEPLOYMENT admin is a
    # trusted operator who may legitimately use an internal relay
    # (self-hosted), so their singleton is not guarded here (use
    # DANBYTE_SSRF_ALLOWLIST if you want it).
    from core.models import SiteSettings, TenantSettings

    if isinstance(dep, (TenantSettings, SiteSettings)):
        from core.ssrf import assert_public_host

        assert_public_host(dep.smtp_host, dep.smtp_port or 587)
    password = (dep.secrets or {}).get("password", "")
    use_tls = dep.smtp_security == "starttls"
    use_ssl = dep.smtp_security == "ssl"
    return get_connection(
        backend="django.core.mail.backends.smtp.EmailBackend",
        host=dep.smtp_host,
        port=dep.smtp_port,
        username=dep.smtp_username or None,
        password=password or None,
        use_tls=use_tls,
        use_ssl=use_ssl,
        timeout=timeout,
    )


def _severity_kind(severity: str) -> str:
    return {"critical": "critical", "warning": "warning"}.get(severity, "info")


def _deployment_name() -> str:
    return _deployment().deployment_name or "Danbyte"


def _alert_facts(alert, ip: str) -> list[tuple]:
    detail = getattr(alert, "detail", None) or {}
    dns = getattr(alert.target_ip, "dns_name", "") if getattr(alert, "target_ip", None) else ""
    device, site = _where(getattr(alert, "target_ip", None))

    def ends(clock):
        return clock.at(_moment(detail.get("not_after"))) or str(detail.get("not_after") or "")

    return [
        ("Target", f"{ip} ({dns})" if dns else ip), ("Device", device), ("Site", site),
        ("Check", _check(alert)),
        ("Severity", alert.severity, _severity_kind(alert.severity)),
        ("Status", alert.check_status, alert.check_status),
        ("Since", lambda c: c.at(alert.opened_at)),
        ("Certificate", detail.get("subject_cn")),
        ("Expires", ends if detail.get("not_after") else ""),
        ("Fingerprint", f"{detail['fingerprint_sha256'][:24]}…"
         if detail.get("fingerprint_sha256") else ""),
    ]


def _check(row) -> str:
    """The check by its name, else its kind as the pages write it."""
    from .models import CheckKind

    if getattr(row, "template_id", None):
        return row.template.name
    return CheckKind(row.kind).label if row.kind in CheckKind.values else row.kind


_TITLE_VERB = {"resolved": "Resolved", "reminder": "Still firing", "escalated": "Escalated"}


def _moment(value):
    from django.utils.dateparse import parse_datetime

    try:
        when = parse_datetime(str(value or ""))
    except ValueError:
        return None
    return when if when is not None and when.tzinfo is not None else None


def _alert_lead(alert, event: str) -> str:
    """One plain sentence describing the alert - no severity/verb prefix (the
    title and the Severity pill already carry those)."""
    specific = _alert_specific(alert)
    name = alert.template.name if getattr(alert, "template_id", None) else alert.kind
    desc = specific or f"{name} is {alert.check_status}"
    closed = _closed_by(alert, event)
    if closed:
        return f"Closed - {closed}. It was: {desc}."
    if event == "resolved":
        return f"This alert has resolved - {desc}."
    if event in ("reminder", "escalated"):
        return f"{_EVENT_VERB[event].title().replace('_', ' ')} - {desc}."
    return f"{desc}."


def alert_about(alert, event: str, ip: str) -> About:
    """The mail for one alert. The subject keeps the words and the order of the
    other transports, as filters and ticket systems read them, and ends with
    the device and its site."""
    at = _at(getattr(alert, "target_ip", None))
    pk = getattr(alert, "target_ip_id", None)
    return About(
        subject=_alert_summary(alert, event, ip) + (f", {at}" if at else ""),
        title=("Closed" if _closed_by(alert, event) else _TITLE_VERB.get(
            event, alert.severity.capitalize())) + f": {ip}" + (f", {at}" if at else ""),
        lead=_alert_lead(alert, event), facts=_alert_facts(alert, ip),
        path=f"/ips/{pk}?tab=monitoring" if pk else (
            "/watched-endpoints" if getattr(alert, "watched_endpoint_id", None) else "/alerts"),
        action="Open its monitoring" if pk else (
            "Open the watched endpoints" if getattr(alert, "watched_endpoint_id", None)
            else "Open the alerts"), kicker="Monitoring alert")


def alert_group_about(alerts: list, event: str) -> About:
    from core import email as ek

    worst = max((a.severity for a in alerts), key=lambda s: _SEV_RANK.get(s, 0))
    verb = {"resolved": "resolved", "reminder": "still firing",
            "escalated": "escalated"}.get(event, "firing")
    rows = [[a.where, _at(a.target_ip),
             (a.severity, _severity_kind(a.severity)),
             _alert_specific(a) or f"{a.kind} {a.check_status}"] for a in alerts]
    named = any(r[1] for r in rows)
    if not named:
        rows = [[r[0], *r[2:]] for r in rows]
    return About(
        subject=_group_summary(alerts, event),
        title=f"{len(alerts)} alert{'s' if len(alerts) != 1 else ''} {verb}",
        lead=f"{len(alerts)} alert{'s' if len(alerts) != 1 else ''} {verb} at once. "
             f"Worst severity: {worst}.",
        parts=[ek.listing(["Target", *(["Where"] if named else []), "Severity", "Detail"], rows)],
        path="/alerts", action="Open the alerts", kicker="Monitoring alerts")


def _on_call(tenant_id, alerts: list, event: str) -> None:
    """Tell :mod:`oncall.steps`, for the channels with on-call teams. A silence
    counts there, not here: the steps begin when it ends. Never raises."""
    from oncall import steps

    try:
        if event in ("firing", "escalated"):
            steps.begin(tenant_id, alerts)
        elif event == "resolved":
            steps.settle(tenant_id)
    except Exception:  # noqa: BLE001 - the other channels must not wait for this
        log.exception("on-call steps for tenant %s failed", tenant_id)


def _alert_recipients(channel, alerts: list, event: str) -> list[str]:
    """The channel's addresses, without the people who get these alerts as the
    person on call: theirs is a mail of its own, and one is enough. Reminders
    are for whoever subscribed, also when that person is on call."""
    recipients = resolve_recipients(channel)
    if not recipients or event == "reminder" or not ids_of(channel, "team_ids"):
        return recipients
    from oncall.steps import told

    already = told(alerts)
    return [r for r in recipients if r.lower() not in already]


def _dispatch_to_channel(channel, alert, event: str, ip: str) -> None:
    import requests

    dep = _deployment()
    cfg = channel.transport_config()
    text = _alert_summary(alert, event, ip)
    kind = channel.kind
    timeout = _timeout(dep)
    proxies = _proxies(dep)
    url = _alert_url()
    linked = f"{text}\n{url}" if url else text

    if kind == "email":
        from core.effective_settings import effective_email

        eff = effective_email(channel.tenant_id)  # tenant SMTP override or dep
        recipients = _alert_recipients(channel, [alert], event) if eff.email_enabled else []
        if recipients:
            _mail(channel, alert_about(alert, event, ip), recipients)
    elif kind == "slack":
        if cfg.get("url"):
            _post(
                cfg["url"],
                channel=channel,
                json={"text": linked}, timeout=timeout, proxies=proxies
            )
    elif kind == "teams":
        if cfg.get("url"):
            _post(
                cfg["url"],
                channel=channel,
                json=_teams_alert(channel, text, url, [alert], event),
                timeout=timeout,
                proxies=proxies,
            )
    elif kind == "discord":
        if cfg.get("url"):
            _post(
                cfg["url"],
                channel=channel,
                json={"content": linked}, timeout=timeout, proxies=proxies
            )
    elif kind == "telegram":
        _telegram_send(channel, linked, timeout, proxies)
    elif kind == "pagerduty":
        key = cfg.get("routing_key")
        if key:
            from .pagerduty_sync import reported

            with reported(channel, alert, event):
                _post(
                    pagerduty.events_url(cfg),
                    channel=channel,
                    json={
                        "routing_key": key,
                        "event_action": "resolve" if event == "resolved" else "trigger",
                        "dedup_key": alert.dedup_key,
                        "payload": {
                            "summary": text,
                            "severity": _PD_SEV.get(alert.severity, "warning"),
                            "source": ip,
                            "component": alert.kind,
                        },
                        **({"links": [{"href": url, "text": "View in Danbyte"}]} if url else {}),
                    },
                    timeout=timeout,
                    proxies=proxies,
                )
    elif kind == "webhook":
        if cfg.get("url"):
            payload = _alert_payload(alert, event, ip)
            if url:
                payload["url"] = url
            _post(
                cfg["url"],
                channel=channel,
                json={"channel": channel.name, "alert": payload},
                timeout=timeout,
                proxies=proxies,
            )


def silence_covers(silence, alert) -> bool:
    """Whether one silence's matchers cover this alert. The one test, shared
    by delivery and the alert list's "silenced" flag so they cannot disagree.
    ``match_devices`` should be prefetched when checking many alerts."""
    s = silence
    if s.match_kinds and alert.kind not in s.match_kinds:
        return False
    if s.match_statuses and alert.check_status not in s.match_statuses:
        return False
    if alert.target_ip_id is None:
        # Watched by its host name: only what names no address, device or tag
        # covers it, or a prefix around a host that is an address.
        if s.match_ip_id or s.match_tag_slugs or s.match_devices.all():
            return False
        return not s.match_prefix_id or _in_prefix(s.match_prefix, alert.address)
    return silence_covers_ip(s, alert.target_ip, alert.target_ip_id)


def _in_prefix(prefix, address: str) -> bool:
    net = prefix.network
    try:
        return net is not None and ipaddress.ip_address(address) in net
    except ValueError:
        return False


def silence_covers_ip(silence, ip, ip_id=None) -> bool:
    """The address half of :func:`silence_covers`: the IP, device, tag and
    prefix matchers. A root-cause incident asks it for its root's
    addresses, so a silence on the root mutes what the root explains."""
    from .alerts import _ip_matches

    s = silence
    if ip_id is None:
        ip_id = getattr(ip, "pk", None)
    if s.match_ip_id and s.match_ip_id != ip_id:
        return False
    device_ids = [d.id for d in s.match_devices.all()]
    if device_ids and (
        ip is None or getattr(ip, "assigned_device_id", None) not in device_ids
    ):
        return False
    return _ip_matches(s, ip)


def open_silences(tenant_id, now=None) -> list:
    """The tenant's silences whose window is open."""
    from django.utils import timezone

    from .models import Silence

    now = now or timezone.now()
    return list(Silence.objects.filter(
        tenant_id=tenant_id, starts_at__lte=now, ends_at__gt=now
    ).select_related("match_prefix", "match_ip").prefetch_related("match_devices"))


def active_silence(alert, now=None):
    """The active Silence covering this alert, or None. A silence mutes
    notifications while its window is open and its matchers cover the alert."""
    return next((s for s in open_silences(alert.tenant_id, now)
                 if silence_covers(s, alert)), None)


def _wants(ch, status: str, severity: str, event: str = "firing") -> bool:
    """Whether a channel takes an alert of this status and severity. The end of
    an outage goes to whoever may have heard of its beginning: stale began as
    down."""
    from .state import OUTAGE

    if _SEV_RANK.get(severity, 0) < _SEV_RANK.get(ch.min_severity, 0):
        return False
    if not ch.on_statuses:
        return True
    heard = OUTAGE if event == "resolved" and status == "stale" else {status}
    return bool(heard & set(ch.on_statuses))


def notify_alert(alert, event: str, was: tuple | None = None) -> None:
    """Route one alert (event = 'firing' | 'resolved') to matching channels.

    ``was``: the ``(status, severity)`` this same outage had before. A channel
    that took it as that has been told and gets nothing now.

    Suppressed entirely when an active Silence / maintenance window covers the
    alert - the alert is still tracked, just not delivered.
    """
    from .models import NotificationChannel

    _on_call(alert.tenant_id, [alert], event)
    if active_silence(alert) is not None:
        log.info("alert %s suppressed by active silence", alert.dedup_key)
        return

    ip = alert.where
    channels = with_filters(NotificationChannel.objects.filter(
        tenant_id=alert.tenant_id, enabled=True
    ).select_related("match_prefix", "match_ip"))
    for ch in channels:
        if not _wants(ch, alert.check_status, alert.severity, event) or (
                was is not None and _wants(ch, *was)):
            continue
        if not _scope_allows(ch, alert.address, alert.target_ip_id):
            continue
        try:
            _dispatch_to_channel(ch, alert, event, ip)
        except Exception:  # noqa: BLE001 - one channel must not break others
            log.exception("alert channel %s (%s) failed", ch.name, ch.kind)


def _group_summary(alerts: list, event: str) -> str:
    verb = _EVENT_VERB.get(event, "FIRING")
    worst = max((a.severity for a in alerts), key=lambda s: _SEV_RANK.get(s, 0))
    ips = [a.where for a in alerts]
    head = ", ".join(ips[:5])
    more = f" +{len(ips) - 5} more" if len(ips) > 5 else ""
    return f"[{verb}] {worst.upper()}: {len(alerts)} alerts - {head}{more}"


# A grouped PagerDuty burst sends one event per alert. Events the receiver
# refused for a transient reason are sent again in place, at most this many
# attempts in all, waiting at most GROUP_RETRY_BUDGET seconds overall (#369).
GROUP_SEND_ATTEMPTS = 3
GROUP_RETRY_BUDGET = 30
_GROUP_BACKOFF = (2, 5)


def _wait(seconds: int) -> None:
    time.sleep(seconds)


def _retryable(exc: Exception) -> bool:
    """A refusal worth sending again: rate limiting, a timeout status, a
    server error, or no answer at all. Any other 4xx means the event itself
    was rejected and would be rejected again."""
    if isinstance(exc, DeliveryError):
        return exc.status in (408, 429) or (exc.status or 0) >= 500
    return True


def _send_each_with_retry(channel, alerts: list, event: str) -> None:
    """One PagerDuty event per alert. Every alert is attempted; a refused one
    does not stop the rest, and only the refused ones are sent again, so an
    accepted event is never sent twice. A ``Retry-After`` is honoured: when it
    asks for longer than the remaining budget the events are not sent early.
    Raises ``DeliveryError`` naming how many events never got through."""
    pending = list(alerts)
    waited = 0
    attempt = 0
    while True:
        attempt += 1
        failed: list[tuple] = []
        for a in pending:
            try:
                _dispatch_to_channel(channel, a, event, a.where)
            except Exception as exc:  # noqa: BLE001 - collected, the rest still go
                failed.append((a, exc))
        if not failed:
            return
        retry = [(a, exc) for a, exc in failed if _retryable(exc)]
        wait = max(
            (exc.retry_after for _, exc in retry
             if isinstance(exc, DeliveryError) and exc.retry_after is not None),
            default=_GROUP_BACKOFF[min(attempt, len(_GROUP_BACKOFF)) - 1],
        )
        if not retry or attempt >= GROUP_SEND_ATTEMPTS or waited + wait > GROUP_RETRY_BUDGET:
            break
        log.warning(
            "channel %s (%s): %s of %s events refused, sending again in %ss",
            channel.name, channel.kind, len(retry), len(alerts), wait,
        )
        _wait(wait)
        waited += wait
        pending = [a for a, _ in retry]
    _note(channel, _fault(failed[0][1]))
    reasons = sorted({str(exc) for _, exc in failed})
    raise DeliveryError(
        f"{len(failed)} of {len(alerts)} events were not delivered "
        f"after {attempt} attempt(s): {' '.join(reasons)}"
    )


def _dispatch_group_to_channel(channel, alerts: list, event: str, dep) -> None:
    """Send one summary message for a batch of alerts. PagerDuty has its own
    dedup, so it still gets one event per alert, each attempted on its own."""
    import requests

    if channel.kind == "pagerduty":
        _send_each_with_retry(channel, alerts, event)
        return

    cfg = channel.transport_config()
    text = _group_summary(alerts, event)
    url = _alert_url()
    linked = f"{text}\n{url}" if url else text
    timeout, proxies = _timeout(dep), _proxies(dep)

    if channel.kind == "email":
        from core.effective_settings import effective_email

        eff = effective_email(channel.tenant_id)  # tenant SMTP override or dep
        recipients = _alert_recipients(channel, alerts, event) if eff.email_enabled else []
        if recipients:
            _mail(channel, alert_group_about(alerts, event), recipients)
    elif channel.kind == "slack":
        if cfg.get("url"):
            _post(cfg["url"], channel=channel, json={"text": linked}, timeout=timeout, proxies=proxies)
    elif channel.kind == "teams":
        if cfg.get("url"):
            _post(
                cfg["url"],
                channel=channel,
                json=_teams_alert(channel, text, url, alerts, event),
                timeout=timeout,
                proxies=proxies,
            )
    elif channel.kind == "discord":
        if cfg.get("url"):
            _post(cfg["url"], channel=channel, json={"content": linked}, timeout=timeout, proxies=proxies)
    elif channel.kind == "telegram":
        _telegram_send(channel, linked, timeout, proxies)
    elif channel.kind == "webhook":
        if cfg.get("url"):
            _post(
                cfg["url"],
                channel=channel,
                json={
                    "channel": channel.name,
                    "event": event,
                    "count": len(alerts),
                    "alerts": [
                        _alert_payload(a, event, a.where) for a in alerts
                    ],
                },
                timeout=timeout,
                proxies=proxies,
            )


def notify_alert_group(tenant_id, alerts: list, event: str) -> None:
    """Send ONE grouped notification per channel for a burst of alerts. Silenced
    alerts are dropped; each channel only sees alerts that pass its gates."""
    from .models import NotificationChannel

    _on_call(tenant_id, alerts, event)
    silences = open_silences(tenant_id)
    live = [a for a in alerts if not any(silence_covers(s, a) for s in silences)]
    if not live:
        return
    dep = _deployment()
    channels = list(with_filters(NotificationChannel.objects.filter(
        tenant_id=tenant_id, enabled=True
    ).select_related("match_prefix", "match_ip")))
    share_places(channels, {a.target_ip_id for a in live})
    for ch in channels:
        matched = [
            a
            for a in live
            if _SEV_RANK.get(a.severity, 0) >= _SEV_RANK.get(ch.min_severity, 0)
            and (not ch.on_statuses or a.check_status in ch.on_statuses)
            and _scope_allows(ch, a.address, a.target_ip_id)
        ]
        if not matched:
            continue
        try:
            _dispatch_group_to_channel(ch, matched, event, dep)
        except Exception:  # noqa: BLE001 - one channel must not break others
            log.exception("grouped channel %s (%s) failed", ch.name, ch.kind)


# ─── root causes (#450) ───────────────────────────────────────────────────
# One message when an incident's burst has been counted, one when its root
# has recovered. A channel gets it when the root or any alert it explains
# passes the channel's gates (union targeting), so a channel scoped to the
# dependents still hears why they went quiet.

def _root_ips(device):
    """The root's deciding addresses: its primary IP, else every IP
    assigned to it."""
    from api.models import IPAddress

    if device.primary_ip_id:
        return list(IPAddress.objects.filter(pk=device.primary_ip_id))
    return list(IPAddress.objects.filter(assigned_device_id=device.pk))


def _root_alerts(incident):
    """The root's own alerts during the incident."""
    from django.db.models import Q

    from .models import Alert

    return list(
        Alert.objects.filter(
            tenant_id=incident.tenant_id,
            target_ip__assigned_device_id=incident.device_id,
        ).filter(Q(status="firing") | Q(resolved_at__gte=incident.opened_at))
        .select_related("target_ip", "template")
    )


def root_silenced(incident, now=None) -> bool:
    """Whether an active silence covers the root: one of its own firing
    alerts, or - when it has none - one of its addresses, with a silence
    that names no check kind or status."""
    from django.utils import timezone

    from .models import Silence

    now = now or timezone.now()
    silences = list(
        Silence.objects.filter(
            tenant_id=incident.tenant_id, starts_at__lte=now, ends_at__gt=now
        ).select_related("match_prefix", "match_ip").prefetch_related("match_devices")
    )
    if not silences:
        return False
    firing = [a for a in _root_alerts(incident) if a.status == "firing"]
    if firing:
        return any(silence_covers(s, a) for s in silences for a in firing)
    return any(
        not s.match_kinds and not s.match_statuses and silence_covers_ip(s, ip)
        for s in silences for ip in _root_ips(incident.device)
    )


def _passes(ch, severity, check_status, ip_addr, ip_id) -> bool:
    return (
        _SEV_RANK.get(severity, 0) >= _SEV_RANK.get(ch.min_severity, 0)
        and (not ch.on_statuses or check_status in ch.on_statuses)
        and _scope_allows(ch, ip_addr, ip_id)
    )


def _scoped(ch) -> bool:
    return bool(ch.match_ip_id or ch.match_device_id or ch.match_prefix_id or limited(ch))


def _ago(delta) -> str:
    s = int(max(delta.total_seconds(), 0))
    if s < 60:
        return f"{s}s"
    m = s // 60
    if m < 60:
        return f"{m}m"
    h = m // 60
    if h < 24:
        return f"{h}h {m % 60}m"
    return f"{h // 24}d {h % 24}h"


def _root_cause_text(incident, event, worst, in_scope=None) -> str:
    name = incident.device.name
    n = incident.explained_count + incident.already_alerted_count
    if event == "resolved":
        d = incident.detail or {}
        total = d.get("total", n)
        rec = d.get("recovered", total)
        still = d.get("still_down", 0)
        end = incident.resolved_at or incident.recovering_since or incident.opened_at
        tail = f", {still} still down" if still else ""
        return (f"[RECOVERED] {name} up after {_ago(end - incident.opened_at)} - "
                f"{rec} of {total} recovered{tail}")
    plural = "s" if n != 1 else ""
    text = f"[ROOT CAUSE] {worst.upper()}: {name} down - explains {n} device{plural}"
    extra = []
    if incident.reduced_count:
        extra.append(f"{incident.reduced_count} with reduced redundancy")
    if incident.already_alerted_count:
        extra.append(f"{incident.already_alerted_count} already alerted")
    if extra:
        text += f" ({', '.join(extra)})"
    if in_scope is not None and in_scope != n:
        text += f" - {in_scope} in this channel's scope"
    return text


def _root_cause_url(incident) -> str | None:
    from core.public_url import link

    return link(f"/root-causes/{incident.pk}") or None


def root_cause_about(incident, event: str, text: str, explained: list) -> About:
    from core import email as ek

    device = incident.device
    down = event != "resolved"
    rows = [[str(a.target_ip.ip_address), _where(a.target_ip)[0],
             (a.check_status, a.check_status),
             _check(a)] for a in explained[:50]]
    return About(
        subject=text,
        title=f"Root cause: {device.name} is down" if down else f"Recovered: {device.name}",
        lead=(f"{device.name} is down, and the addresses below are down because of it. Start with "
              f"{device.name}." if down else f"{device.name} is up again."),
        facts=[("Device", device.name), ("Site", getattr(device.site, "name", "")),
               ("Down since" if down else "Went down", lambda c: c.at(incident.opened_at)),
               ("Back up", "" if down else lambda c: c.at(incident.resolved_at))],
        parts=[ek.listing(["Target", "Device", "Status", "Check"], rows,
                          heading="Explained by it" if down else "Was explained by it",
                          more=max(0, len(explained) - 50))],
        path=f"/root-causes/{incident.pk}", action="Open the root cause", kicker="Root cause")


def _root_cause_payload(incident, event, explained) -> dict:
    root = incident.device
    detail = incident.detail or {}
    return {
        "event": f"root_cause_{event}",
        "incident": {
            "id": str(incident.pk),
            "status": incident.status,
            "opened_at": incident.opened_at.isoformat() if incident.opened_at else None,
            "resolved_at": incident.resolved_at.isoformat() if incident.resolved_at else None,
            "explained_count": incident.explained_count,
            "already_alerted_count": incident.already_alerted_count,
            "reduced_count": incident.reduced_count,
            **{k: detail[k] for k in ("recovered", "total", "still_down") if k in detail},
        },
        "root": {"id": str(root.pk), "name": root.name},
        "explained": sorted({str(a.target_ip.assigned_device_id) for a in explained
                             if a.target_ip.assigned_device_id})[:500],
        "count": incident.explained_count + incident.already_alerted_count,
    }


def notify_root_cause(incident, event: str) -> None:
    """Send an incident's "opened" or "resolved" message to every channel
    the root or one of its explained alerts passes. PagerDuty folds into
    the root's own alert (its dedup key) when that alert went out, so the
    page stays one incident; otherwise it pages ``rootcause:<id>``."""
    from .models import Alert, NotificationChannel

    dep = _deployment()
    root_alerts = _root_alerts(incident)
    explained = list(
        Alert.objects.filter(root_cause=incident)
        .exclude(target_ip__assigned_device_id=incident.device_id)
        .select_related("target_ip", "template")
    )
    gates = [(a.severity, a.check_status, a.target_ip.ip_address, a.target_ip_id)
             for a in root_alerts]
    if not gates:
        gates = [("critical", "down", ip.ip_address, ip.pk) for ip in _root_ips(incident.device)]
    worst = max((g[0] for g in gates), key=lambda sv: _SEV_RANK.get(sv, 0), default="critical")
    detail = dict(incident.detail or {})
    if event == "opened":
        sent = [a for a in root_alerts if a.status == "firing" and a.notify_state == "sent"
                and a.last_notified_at is not None]
        detail["pd_dedup_key"] = sent[0].dedup_key if sent else f"rootcause:{incident.pk}"
        type(incident).objects.filter(pk=incident.pk).update(detail=detail)
        incident.detail = detail
    pd_key = detail.get("pd_dedup_key") or f"rootcause:{incident.pk}"
    url = _root_cause_url(incident)
    payload = _root_cause_payload(incident, event, explained)
    channels = list(with_filters(NotificationChannel.objects.filter(
        tenant_id=incident.tenant_id, enabled=True
    ).select_related("match_prefix", "match_ip")))
    share_places(channels, {g[3] for g in gates} | {a.target_ip_id for a in explained})
    matched = []
    for ch in channels:
        root_ok = any(_passes(ch, *g) for g in gates)
        in_scope = sum(
            1 for a in explained
            if _passes(ch, a.severity, a.check_status, a.target_ip.ip_address, a.target_ip_id)
        )
        if root_ok or in_scope:
            matched.append((ch, in_scope))
    teams = {t for ch, _n in matched if ch.kind == "email" for t in ids_of(ch, "team_ids")}
    if teams:
        from oncall import steps

        try:
            steps.root_cause(incident, event, teams)
        except Exception:  # noqa: BLE001 - the other channels must not wait for this
            log.exception("on-call root cause %s failed", incident.pk)
    for ch, in_scope in matched:
        text = _root_cause_text(incident, event, worst, in_scope if _scoped(ch) else None)
        try:
            _dispatch_root_cause(ch, incident, event, text, url, payload, explained,
                                 worst, pd_key, dep)
        except Exception:  # noqa: BLE001 - one channel must not break others
            log.exception("root cause channel %s (%s) failed", ch.name, ch.kind)


def _dispatch_root_cause(ch, incident, event, text, url, payload, explained, worst,
                         pd_key, dep) -> None:
    cfg = ch.transport_config()
    timeout, proxies = _timeout(dep), _proxies(dep)
    linked = f"{text}\n{url}" if url else text
    kind = ch.kind
    if kind == "email":
        from core.effective_settings import effective_email

        eff = effective_email(ch.tenant_id)
        recipients = resolve_recipients(ch)
        if ids_of(ch, "team_ids"):
            from oncall.steps import told

            already = told(incident=incident)
            recipients = [r for r in recipients if r.lower() not in already]
        if not (recipients and eff.email_enabled):
            return
        _mail(ch, root_cause_about(incident, event, text, explained), recipients)
    elif kind == "slack":
        if cfg.get("url"):
            _post(cfg["url"], channel=ch, json={"text": linked}, timeout=timeout, proxies=proxies)
    elif kind == "teams":
        if cfg.get("url"):
            _post(cfg["url"], channel=ch, json=_teams_alert(ch, text, url, (), event),
                  timeout=timeout, proxies=proxies)
    elif kind == "discord":
        if cfg.get("url"):
            _post(cfg["url"], channel=ch, json={"content": linked}, timeout=timeout, proxies=proxies)
    elif kind == "telegram":
        _telegram_send(ch, linked, timeout, proxies)
    elif kind == "pagerduty":
        key = cfg.get("routing_key")
        folded = not pd_key.startswith("rootcause:")
        if not key or (event == "resolved" and folded):
            # A folded page resolves with the root's own alert.
            return
        _post(
            pagerduty.events_url(cfg),
            channel=ch,
            json={
                "routing_key": key,
                "event_action": "resolve" if event == "resolved" else "trigger",
                "dedup_key": pd_key,
                "payload": {
                    "summary": text,
                    "severity": _PD_SEV.get(worst, "critical"),
                    "source": incident.device.name,
                    "component": "root_cause",
                },
                **({"links": [{"href": url, "text": "View in Danbyte"}]} if url else {}),
            },
            timeout=timeout,
            proxies=proxies,
        )
    elif kind == "webhook":
        if cfg.get("url"):
            body = {**payload, "summary": text}
            if url:
                body["url"] = url
            _post(cfg["url"], channel=ch, json={"channel": ch.name, **body}, timeout=timeout,
                  proxies=proxies)


def channel_test_about(alert) -> About:
    """The test of a channel: an alert that says it is none, and whether links
    work."""
    from core.public_url import MISSING, WHERE, public_url

    ip = "203.0.113.1 (test)"
    about = alert_about(alert, "firing", ip)
    about.subject = f"[Test] {_alert_summary(alert, 'firing', ip)}"
    about.title = "Test: this channel works"
    about.lead = "This is a test: nothing is down. An alert to this channel looks like this."
    if not public_url():
        about.facts = [*about.facts, ("Links", f"{MISSING} Set it under {WHERE}.")]
    return about


def _on_call_now(channel) -> list[str]:
    """Who gets the alerts of a channel that only has on-call teams."""
    from oncall import steps

    teams = list(channel.oncall_teams.select_related("tenant"))
    if not teams:
        return []
    found = steps.reached_now(teams)
    if not found:
        raise RuntimeError("Nobody is on call in the teams of this channel now.")
    return [c.email for c in found]


def send_test(channel) -> None:
    """Send a synthetic test alert through a channel (for the 'Send test'
    button). Raises on failure so the UI can show WHY a channel is silent -
    for email that means surfacing the actual SMTP error instead of the
    best-effort swallow the production paths use."""

    class _Fake:
        id = "00000000-0000-0000-0000-000000000000"
        dedup_key = "danbyte-test"
        severity = "warning"
        check_status = "down"
        kind = "icmp"
        template_id = None
        template = None
        opened_at = None
        detail = {}
        target_ip_id = None
        where = address = "203.0.113.1 (test)"

    if channel.kind == "email":
        from core.effective_settings import effective_email

        eff = effective_email(channel.tenant_id)
        if not eff.email_enabled:
            raise RuntimeError(
                "Email delivery is disabled (Settings → Email & Delivery)."
            )
        recipients = resolve_recipients(channel) or _on_call_now(channel)
        if not recipients:
            raise RuntimeError(
                "No recipients: add addresses or subscriptions to this channel."
            )
        # Not silent - a bad SMTP host/credential must surface.
        _mail(channel, channel_test_about(_Fake()), recipients)
        log.info("test email for channel %s → %s", channel.name, recipients)
        return

    def send():
        _dispatch_to_channel(channel, _Fake(), "firing", "203.0.113.1 (test)")

    if channel.kind == "pagerduty":
        pagerduty.test(channel, send)
    else:
        send()
