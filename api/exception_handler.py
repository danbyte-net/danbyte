"""Project-wide DRF exception handler.

DRF's default handler only knows `APIException` / `Http404` / `PermissionDenied`
- a raw `django.db.IntegrityError` (e.g. a unique-constraint violation that a
serializer didn't validate) escapes uncaught and becomes a 500. That's a poor
experience (the user just hit a duplicate) and leaks a traceback.

We convert an uncaught IntegrityError into a clean response and log the
original, so a genuine bug is still visible in the logs but the client gets a
sane, *honest* message. The Postgres SQLSTATE tells us which constraint class
actually failed, so we don't call a not-null (or FK, or check) violation a
"duplicate" - that wording actively misleads debugging. Everything else falls
through to DRF's default handler unchanged. Serializers that validate the
conflict up front (see `PrefixSerializer.validate`) still return the nicer
field-level 400 first; this is the safety net for the ones that don't.

Django's own ``ValidationError`` - a value a model field cannot take, such as
an id that is not a UUID reaching a filter - is the caller's input too, so it
answers 400 with the field's message instead of a 500 (#280). So does a value
PostgreSQL cannot take: a NUL character, a number out of range.
"""
from __future__ import annotations

import logging

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import DataError, IntegrityError, OperationalError
from django.db.models import ProtectedError
from rest_framework import status
from rest_framework.response import Response
from rest_framework.serializers import as_serializer_error
from rest_framework.views import exception_handler as drf_default

from core.trial import GaveWay

log = logging.getLogger(__name__)

# Postgres SQLSTATE classes we can word honestly. Anything else falls back to a
# generic constraint message (still without the word "duplicate").
_UNIQUE_VIOLATION = "23505"
_NOT_NULL_VIOLATION = "23502"
_FOREIGN_KEY_VIOLATION = "23503"
_CHECK_VIOLATION = "23514"
#: A row somebody else is saving: waited long enough (settings.DATABASES), or
#: each waited for the other.
_LOCK_WAIT = "55P03"
_DEADLOCK = "40P01"
#: What psycopg says to a text with a NUL character in it.
_NUL = "cannot contain NUL"
NOT_STORABLE = "A value has a character, a length or a size that can't be saved. Nothing was saved."
BUSY = "Somebody else is saving one of these objects right now. Nothing was saved. Try again."


def _sqlstate(exc: BaseException) -> str | None:
    """Best-effort SQLSTATE for a DB error.

    The driver error is wrapped by Django on ``exc.__cause__``; psycopg3
    exposes it as ``sqlstate`` and psycopg2 as ``pgcode``. Returns None when
    it can't be determined - e.g. a Django-level ``ProtectedError`` raised by
    the delete collector, which has no DB cause at all.
    """
    cause = getattr(exc, "__cause__", None)
    return getattr(cause, "sqlstate", None) or getattr(cause, "pgcode", None)


def _column(exc: BaseException) -> str | None:
    """The offending column name from psycopg diagnostics, when available."""
    cause = getattr(exc, "__cause__", None)
    diag = getattr(cause, "diag", None)
    return getattr(diag, "column_name", None)


def _protected_names(exc) -> str | None:
    """A refused delete whose holders can name themselves (a row with a
    ``protected_label``, such as a device profile's section row): "In use by
    device profile RDS-HR." None when any holder cannot, which keeps the
    generic answer below."""
    labels = []
    for obj in exc.protected_objects:
        label = getattr(obj, "protected_label", None)
        if not label:
            return None
        labels.append(label)
    if not labels:
        return None
    names = sorted(set(labels))
    more = f" and {len(names) - 5} more" if len(names) > 5 else ""
    return f"In use by {', '.join(names[:5])}{more}. Nothing was deleted."


def exception_handler(exc, context):
    response = drf_default(exc, context)
    if response is not None:
        return response
    if isinstance(exc, DjangoValidationError):
        return Response(as_serializer_error(exc), status=status.HTTP_400_BAD_REQUEST)
    if isinstance(exc, ProtectedError):
        named = _protected_names(exc)
        if named:
            return Response({"detail": named}, status=status.HTTP_409_CONFLICT)
    if isinstance(exc, GaveWay) or (
            isinstance(exc, OperationalError) and _sqlstate(exc) in (_LOCK_WAIT, _DEADLOCK)):
        return Response({"detail": BUSY, "code": "busy"}, status=status.HTTP_409_CONFLICT)
    if isinstance(exc, DataError) or (isinstance(exc, ValueError) and _NUL in str(exc)):
        view = context.get("view")
        log.warning("Value refused by the database (%s): %s",
                    view.__class__.__name__ if view else "?", exc)
        return Response({"detail": NOT_STORABLE}, status=status.HTTP_400_BAD_REQUEST)
    if isinstance(exc, IntegrityError):
        view = context.get("view")
        log.warning(
            "IntegrityError surfaced to the API (%s): %s",
            view.__class__.__name__ if view else "?",
            exc,
        )
        sqlstate = _sqlstate(exc)

        if sqlstate == _UNIQUE_VIOLATION:
            return Response(
                {"detail": "This conflicts with existing data (a duplicate "
                           "value for a unique field). Nothing was saved."},
                status=status.HTTP_409_CONFLICT,
            )

        if sqlstate == _NOT_NULL_VIOLATION:
            col = _column(exc)
            where = f" ('{col}')" if col else ""
            return Response(
                {"detail": f"A required field was left empty{where}. Nothing "
                           "was saved."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if sqlstate == _FOREIGN_KEY_VIOLATION:
            col = _column(exc)
            where = f" ('{col}')" if col else ""
            return Response(
                {"detail": f"A referenced object doesn't exist or can't be "
                           f"used{where}. Nothing was saved."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if sqlstate == _CHECK_VIOLATION:
            return Response(
                {"detail": "A value violated a database check constraint. "
                           "Nothing was saved."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # SQLSTATE unknown (or a Django-level ProtectedError from a delete of
        # an in-use row): keep the 409, but never call it a "duplicate".
        return Response(
            {"detail": "This conflicts with a database constraint. Nothing "
                       "was saved."},
            status=status.HTTP_409_CONFLICT,
        )
    return None
