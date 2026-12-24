"""Switches in ``.env`` that forbid something. No Django here: settings.py reads them."""
from __future__ import annotations

_TRUE = ("true", "1", "yes", "on")
_FALSE = ("false", "0", "no", "off")


def allowed(raw: str | None) -> tuple[bool, bool]:
    """``(allowed, understood)``. Only a variable that isn't there and a clear
    yes allow; anything else forbids, a typing mistake and an empty value too."""
    if raw is None:
        return True, True
    value = raw.strip().lower()
    return value in _TRUE, value in _TRUE + _FALSE
