"""Interface speed as a number.

``Interface.speed`` is free text and legitimately arrives in several shapes -
the form suggests "1G"/"25G", SNMP sync writes "1 Gbps", operators type
"100 Mbps". Anything that compares or sums speeds goes through here so "1G"
and "1 Gbps" agree.
"""
from __future__ import annotations

import re

# Anchored at both ends and matched against stripped text: one number, one
# unit, nothing else. The length cap below keeps any input cheap.
_SPEED_RE = re.compile(
    r"^(\d+(?:\.\d+)?)\s*(g|gbps|gbit/?s?|m|mbps|mbit/?s?)$", re.IGNORECASE
)
_MAX_SPEED_LEN = 32


def speed_mbps(value) -> int | None:
    """Parse a human speed string to Mbps, or None when it isn't one.

    A bare integer is **kbps** - the convention switch scrapers and other
    IPAM/DCIM tools use for a numeric speed field (``1000000`` = 1 Gbps).
    """
    text = str(value or "").strip()
    if len(text) > _MAX_SPEED_LEN:
        return None
    if text.isdecimal():
        return int(text) // 1000
    m = _SPEED_RE.fullmatch(text)
    if not m:
        return None
    n = float(m.group(1))
    if m.group(2).lower().startswith("g"):
        n *= 1000
    return int(n)


def fmt_speed(mbps) -> str:
    """Mbps → a human string ("10 Gbps" / "100 Mbps"). Blank when unknown."""
    try:
        n = int(mbps)
    except (ValueError, TypeError):
        return ""
    if n <= 0:
        return ""
    if n >= 1000 and n % 1000 == 0:
        return f"{n // 1000} Gbps"
    return f"{n} Mbps"


def normalize_speed(value: str) -> str:
    """Rewrite a bare-kbps speed ("1000000") to the dropdown's human form
    ("1G"); anything else is left exactly as typed. Called on save so the
    API, the form, bulk edit and imports all land in one shape.
    """
    text = (value or "").strip()
    if not text.isdecimal():
        return value
    mbps = int(text) / 1000
    if mbps <= 0:
        return value
    if mbps >= 1000:
        n = mbps / 1000
        return f"{n:g}G"
    return f"{mbps:g}M"

