"""Reading a JSON body outside REST framework (whose views go through
``api.parsers``)."""
from __future__ import annotations

import json


def loads(raw):
    """``json.loads`` that has one kind of answer to a body it can't read:
    ``JSONDecodeError``, also for bytes that aren't text and for JSON nested
    deeper than Python reads (#639)."""
    try:
        return json.loads(raw)
    except UnicodeDecodeError:
        raise json.JSONDecodeError("Not UTF-8", "", 0) from None
    except RecursionError:
        raise json.JSONDecodeError("Nested too deep", "", 0) from None


def text_or_empty(value) -> str:
    """``value`` when it is text that can be looked up and hashed, else ``""``.
    A NUL character can't be asked of PostgreSQL, and half a surrogate pair
    can't be written as UTF-8 (#639)."""
    if not isinstance(value, str) or "\0" in value:
        return ""
    try:
        value.encode()
    except UnicodeEncodeError:
        return ""
    return value
