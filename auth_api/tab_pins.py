"""Tabs a person keeps on the bar of a detail page (#586).

The ``tab_pins`` preference in :mod:`auth_api.user_prefs`: an object of page
pattern (``/devices/$id``) → tab ids in the order they were pinned. It lives on
``UserProfile.prefs``, so it follows the person across browsers and tenants.

Page patterns and tab ids are frontend concepts and are not checked against a
catalog here; the client ignores ids it does not know.
"""
from __future__ import annotations

_MAX_PAGES = 200
_MAX_TABS = 50
_MAX_LEN = 200


def clean_tab_pins(data) -> dict[str, list[str]]:
    """The pins, validated: no duplicates and no pages without any. Raises
    ``ValueError`` with a readable message."""
    if not isinstance(data, dict):
        raise ValueError("tab_pins must be an object of page → tab ids")
    if len(data) > _MAX_PAGES:
        raise ValueError(f"tab_pins holds at most {_MAX_PAGES} pages")
    out: dict[str, list[str]] = {}
    for page, tabs in data.items():
        if not page or len(page) > _MAX_LEN:
            raise ValueError("tab_pins keys must be page patterns")
        if not isinstance(tabs, list) or len(tabs) > _MAX_TABS:
            raise ValueError(f"tab_pins.{page} must be a list of at most {_MAX_TABS} tab ids")
        if any(not isinstance(t, str) or not t or len(t) > _MAX_LEN for t in tabs):
            raise ValueError(f"tab_pins.{page} must hold tab ids")
        if tabs:
            out[page] = list(dict.fromkeys(tabs))
    return out
