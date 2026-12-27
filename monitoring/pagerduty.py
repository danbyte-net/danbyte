"""PagerDuty beyond a message: the region of the account, and later both ways."""
from __future__ import annotations

#: Where an account is kept. The addresses are fixed: nobody types one.
REGIONS = ("us", "eu")
_HOST = {"us": "pagerduty.com", "eu": "eu.pagerduty.com"}


def _host(cfg: dict) -> str:
    region = cfg.get("region")
    return _HOST[region if region in REGIONS else "us"]


def events_url(cfg: dict) -> str:
    return f"https://events.{_host(cfg)}/v2/enqueue"
