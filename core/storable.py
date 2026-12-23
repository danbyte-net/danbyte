"""What another system sent, as text PostgreSQL can keep (#609).

A zero character and half of a surrogate pair pass through JSON and are refused
by the database, in text and in JSON columns alike, and one of them in one
record used to end an import. The clients read their answers with :func:`loads`
or :func:`storable`, so that nothing behind them has to think of it.
"""
from __future__ import annotations

import json
import re

#: Said of a record that is left out for it.
UNSTORABLE = "holds a value Danbyte can't store, so it was left out."

_BAD = re.compile("[\x00\ud800-\udfff]")
#: The same as it may stand in JSON text: escaped, or as it is. A whole pair
#: looks like this too, and comes through unchanged.
_MAYBE = re.compile(r"\\u(?:0000|[dD][89a-fA-F])" + "|[\x00\ud800-\udfff]")
_MAYBE_BYTES = re.compile(rb"\\u(?:0000|[dD][89a-fA-F])|\x00|\xed[\xa0-\xbf]")


def loads(raw: str | bytes, **kw):
    """``json.loads`` without the characters no column can hold."""
    data = json.loads(raw, **kw)
    # UTF-16 and the like, where a zero is half of any letter: read it all.
    maybe = _MAYBE_BYTES if isinstance(raw, (bytes, bytearray)) else _MAYBE
    return storable(data) if maybe.search(raw) else data


def storable(value):
    """``value``, parsed from JSON or XML, without them: keys and everything
    inside included."""
    if isinstance(value, str):
        return _BAD.sub("", value) if _BAD.search(value) else value
    if isinstance(value, dict):
        return {storable(k): storable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [storable(v) for v in value]
    if isinstance(value, tuple):
        return tuple(storable(v) for v in value)
    return value


def store_each(store, rows, refused) -> None:
    """``store(rows)``; if the database can't hold something in them, one at a
    time, and ``refused(row)`` for the one it is. ``store`` takes a list and
    saves in a transaction of its own."""
    from django.db import DataError, transaction

    rows = list(rows)
    try:
        with transaction.atomic():
            store(rows)
        return
    except (DataError, ValueError) as exc:
        # psycopg says a zero character itself, as a ValueError or DataError.
        if len(rows) == 1:
            import logging

            logging.getLogger(__name__).warning("a record can't be stored: %s", exc)
            refused(rows[0])
            return
    for row in rows:
        store_each(store, [row], refused)
