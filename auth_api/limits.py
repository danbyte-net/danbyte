"""Whether the limit (``constraints``) of a permission can be used (#665).

Saving one asks :func:`problems`. Reading asks :func:`readable`, for those
saved before that, or for another version of a model: what can't be read
matches no row, and leaves the other permissions of a user alone.
"""
from __future__ import annotations

from functools import lru_cache

from django.core.exceptions import FieldError, ValidationError
from django.db import DatabaseError, DataError, connection, transaction

#: What ``filter()`` says of a limit that isn't one for its model.
WRONG = (FieldError, ValidationError, ValueError, TypeError)


@lru_cache(maxsize=1024)
def _pattern_ok(pattern: str) -> bool:
    if "\0" in pattern:
        return False
    try:
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SELECT '' ~ %s", [pattern])
    except DataError:
        return False
    return True


def _is_pattern(key) -> bool:
    return str(key).rpartition("__")[2] in ("regex", "iregex")


def readable(limit: dict) -> bool:
    """Whether the database takes every pattern in ``limit``."""
    return all(_pattern_ok(str(v)) for k, v in limit.items() if _is_pattern(k))


def _wrong_keys(model, limit: dict) -> list[str]:
    """What is wrong with ``limit`` for ``model``, one text for each key."""
    name = model._meta.verbose_name
    out = []
    for key, value in limit.items():
        if _is_pattern(key) and not _pattern_ok(str(value)):
            out.append(f"{key}: this pattern isn't valid.")
            continue
        try:
            rows = model._default_manager.filter(**{key: value})
        except FieldError:
            out.append(f"{key}: not a field of a {name}, or not a way to compare it.")
            continue
        except (ValidationError, ValueError, TypeError):
            out.append(f"{key}: this value doesn't fit.")
            continue
        try:
            # Asks the database how it would look, without looking.
            with transaction.atomic():
                rows.explain()
        except (DatabaseError, ValueError):
            out.append(f"{key}: this value doesn't fit.")
    return out


def problems(object_types, limits) -> list[str]:
    """Why ``limits`` (a dict or a list of them) can't be used on
    ``object_types``. One permission may cover several types, and a limit
    that is meant for one of them gives nothing on the others: it is wrong
    only when it fits none."""
    from .object_types import WILDCARD_EXCLUDED, _registry, model_for

    types = [t for t in object_types or [] if t != "*"]
    if "*" in (object_types or []):
        types += [t for t in _registry() if t not in WILDCARD_EXCLUDED and t not in types]
    models = [m for m in map(model_for, types) if m is not None]
    limits = [limits] if isinstance(limits, dict) else limits or []
    out: list[str] = []
    for limit in limits:
        if not limit or not models:
            continue
        least: list[str] | None = None
        for model in models:
            wrong = _wrong_keys(model, limit)
            if least is None or len(wrong) < len(least):
                least = wrong
            if not wrong:
                break
        out += [w for w in least or [] if w not in out]
    return out
