"""Reading a JSON body outside REST framework (whose views go through
``api.parsers``), and single values out of a body that has no serializer."""
from __future__ import annotations

import json
import uuid

from rest_framework.exceptions import ValidationError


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


def text_of(data, name: str) -> str:
    """The text ``name`` of a request's object, without spaces around it:
    ``""`` when left out. Anything but a text is a 400 for that field (#643)."""
    value = data.get(name)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise ValidationError({name: "Expected text."})
    return value.strip()


def _list_of(data, name: str, one) -> list:
    value = data.get(name)
    if value in (None, ""):
        return []
    if not isinstance(value, list):
        raise ValidationError({name: "Expected a list of ids."})
    out = []
    for v in value:
        try:
            out.append(one(v))
        except (TypeError, ValueError, AttributeError):
            raise ValidationError({name: f"«{v}» is not an id."}) from None
    return out


def uuids_of(data, name: str) -> list[str]:
    """The ids ``name`` of a request's object: ``[]`` when left out, and a 400
    for that field when it isn't a list of ids (#643)."""
    return _list_of(data, name, lambda v: str(uuid.UUID(v)))


def _int_id(v) -> int:
    if isinstance(v, bool) or not isinstance(v, (int, str)):
        raise TypeError
    return int(v)


def ints_of(data, name: str) -> list[int]:
    """:func:`uuids_of` for users and groups, whose ids are numbers."""
    return _list_of(data, name, _int_id)
