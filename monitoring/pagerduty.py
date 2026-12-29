"""PagerDuty: the addresses of its two regions, asking it, and what its answers
mean in words.

Events go out with the integration key of the channel (:mod:`monitoring.notify`).
Asking goes through its REST API with the API key of the channel, which needs no
more than the right to read. What is done with the answers is in
:mod:`monitoring.pagerduty_sync`.

No error here has a key in it, nor what an exception said: ``requests`` repeats a
header it refuses.
"""
from __future__ import annotations

import datetime as dt
from email.utils import parsedate_to_datetime

from django.utils import timezone

from core.ssrf import safe_get

#: Where an account is kept. The addresses are fixed: nobody types one.
REGIONS = ("us", "eu")
_HOST = {"us": "pagerduty.com", "eu": "eu.pagerduty.com"}
#: Clocks this close count as the same.
SLACK = dt.timedelta(seconds=5)
NAMES = {"us": "the United States", "eu": "Europe"}


class PagerDutyError(RuntimeError):
    """No answer that can be used. The text is for people."""

    def __init__(self, text: str, status: int | None = None, retry_after: int | None = None):
        super().__init__(text)
        self.status, self.retry_after = status, retry_after


def region_of(cfg: dict) -> str:
    region = cfg.get("region")
    return region if region in REGIONS else "us"


def _host(cfg: dict) -> str:
    return _HOST[region_of(cfg)]


def _elsewhere(cfg: dict) -> dict:
    """The same keys in the other region."""
    return {**cfg, "region": "us" if region_of(cfg) == "eu" else "eu"}


def events_url(cfg: dict) -> str:
    return f"https://events.{_host(cfg)}/v2/enqueue"


# ─── asking ──────────────────────────────────────────────────────────────────

UNREADABLE = "PagerDuty gave an answer that can't be read."
_REFUSED = {
    401: "PagerDuty doesn't accept the API key.",
    403: "The API key has no right to read incidents in PagerDuty.",
    429: "PagerDuty is asked too often. Danbyte waits a while and tries again.",
}


def _seconds(headers) -> int | None:
    """How long PagerDuty wants to be left alone."""
    for name in ("ratelimit-reset", "Retry-After"):
        raw = str((headers or {}).get(name) or "").strip()
        if raw.isdecimal() and len(raw) < 6:
            return int(raw)
    return None


def _ahead(headers) -> dt.timedelta:
    """How far the clock here is ahead of PagerDuty's. Less than :data:`SLACK`
    is the time the answer took."""
    try:
        ahead = timezone.now() - parsedate_to_datetime(headers["Date"])
    except (KeyError, TypeError, ValueError):
        return dt.timedelta(0)
    return ahead if abs(ahead) > SLACK else dt.timedelta(0)


def ask(cfg: dict, path: str, params: dict) -> tuple[dict, dt.timedelta]:
    """One answer, and how far our clock is ahead. Raises :class:`PagerDutyError`."""
    from .notify import _proxies, _timeout

    try:
        r = safe_get(
            f"https://api.{_host(cfg)}{path}", params=params,
            headers={"Authorization": f"Token token={cfg.get('api_key', '')}",
                     "Accept": "application/vnd.pagerduty+json;version=2"},
            timeout=_timeout(), proxies=_proxies())
    except Exception:  # noqa: BLE001 - whatever it is, there is no answer
        raise PagerDutyError("PagerDuty could not be reached.") from None
    if r.status_code != 200:
        raise PagerDutyError(
            _REFUSED.get(r.status_code, f"PagerDuty answered HTTP {r.status_code}."),
            r.status_code, _seconds(r.headers))
    try:
        data = r.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise PagerDutyError(UNREADABLE)
    return data, _ahead(r.headers)


# ─── the test button ─────────────────────────────────────────────────────────

SENT = "The test alert was sent, but acknowledgements can't be read. "


def test(channel, trigger) -> None:
    """Send with ``trigger`` and read once, or raise an error that
    says what to change."""
    cfg = channel.transport_config()
    if not cfg.get("routing_key"):
        raise PagerDutyError("This channel has no integration key.")
    _test_events(channel, cfg, trigger)
    if not cfg.get("api_key"):
        return
    try:
        _try(cfg)
    except PagerDutyError as exc:
        if exc.status == 401 and _reads(_elsewhere(cfg)):
            raise PagerDutyError(SENT + _other_region("API key", cfg)) from None
        raise PagerDutyError(SENT + str(exc)) from None


def _test_events(channel, cfg: dict, trigger) -> None:
    from .notify import DeliveryError, ReceiverUnreachable

    try:
        trigger()
    except ReceiverUnreachable:
        raise PagerDutyError("PagerDuty could not be reached.") from None
    except DeliveryError as exc:
        if exc.status == 429:
            said = "PagerDuty is asked too often. Try again in a minute."
        elif exc.status not in (400, 401, 403, 404):
            said = f"PagerDuty answered HTTP {exc.status}."
        elif _takes(_elsewhere(cfg)):
            said = _other_region("integration key", cfg)
        else:
            said = ("PagerDuty doesn't accept the integration key. Copy it from an Events API v2 "
                    "integration of the service.")
        raise DeliveryError(said, exc.status) from None


def _other_region(key: str, cfg: dict) -> str:
    return (f"The {key} is of an account in {NAMES[_elsewhere(cfg)['region']]}. "
            "Change the region of the channel.")


def _takes(cfg: dict) -> bool:
    """Whether the integration key works in this region. Closing an alert that
    isn't there changes nothing."""
    from .notify import _post, _proxies, _timeout

    try:
        _post(events_url(cfg), json={
            "routing_key": cfg["routing_key"], "event_action": "resolve",
            "dedup_key": "danbyte-test"}, timeout=_timeout(), proxies=_proxies())
    except RuntimeError:
        return False
    return True


def _try(cfg: dict) -> None:
    ask(cfg, "/incidents", {"limit": 1})


def _reads(cfg: dict) -> bool:
    try:
        _try(cfg)
    except PagerDutyError as exc:
        return exc.status == 403  # the key is known there
    return True
