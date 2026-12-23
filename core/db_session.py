"""What a web process sets on each database connection it opens: a limit on
waiting for a row somebody else is saving (``settings.DB_LOCK_TIMEOUT``).

Set here and not in the connection's options, which a pooler may refuse. Code
that knows better sets its own limit for a transaction.

A wait that ran out ends the whole transaction, whoever caught the error. Much
of what goes along with a save - the search index, a webhook, the history -
catches everything, so that its own trouble never stops the save. It would catch
this too, and the save would go through with that part missing.
"""
from __future__ import annotations

import time

from django.conf import settings
from django.db import OperationalError
from django.db.backends.signals import connection_created

_LOCK_WAIT = "55P03"
#: How a transaction is steered; its way out stays open.
_STEERING = ("ROLLBACK", "RELEASE", "SAVEPOINT")


class _Final:
    """On one connection, as a ``connection.execute_wrapper``."""

    def __init__(self, connection, seconds: float):
        self.connection, self.seconds = connection, seconds
        self.ran_out: OperationalError | None = None

    def __call__(self, execute, sql, params, many, context):
        if self.ran_out is not None and not str(sql).startswith(_STEERING):
            raise self.ran_out
        start = time.monotonic()
        try:
            return execute(sql, params, many, context)
        except OperationalError as exc:
            # A shorter limit that code set itself is that code's to handle.
            if (getattr(exc.__cause__, "pgcode", None) == _LOCK_WAIT
                    and time.monotonic() - start >= 0.9 * self.seconds
                    and self.connection.in_atomic_block):
                self._refuse(exc)
            raise

    def _refuse(self, exc) -> None:
        self.ran_out = exc
        conn = self.connection

        def commit():
            # Django rolls back and raises when a commit fails.
            raise exc

        def rollback():
            self.ran_out = None
            del conn.commit, conn.rollback
            conn.rollback()

        conn.commit, conn.rollback = commit, rollback


def limit_waiting(connection, seconds: float) -> None:
    with connection.cursor() as cur:
        cur.execute("SELECT set_config('lock_timeout', %s, false)", [f"{int(seconds * 1000)}ms"])
    connection.execute_wrappers[:] = [
        w for w in connection.execute_wrappers if not isinstance(w, _Final)]
    if seconds:
        connection.execute_wrappers.append(_Final(connection, seconds))


def _on_connect(sender, connection, **kwargs):
    if settings.WSGI_SERVER and settings.DB_LOCK_TIMEOUT and connection.vendor == "postgresql":
        limit_waiting(connection, settings.DB_LOCK_TIMEOUT)


def connect() -> None:
    connection_created.connect(_on_connect, dispatch_uid="core.db_session")
