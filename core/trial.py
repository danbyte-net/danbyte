"""Writes that may still be undone must not reach anything outside the database.

A change set's review and the check before a planned change do the work for
real and roll it back, and a merge may roll back at its last row. The database
forgets; a Windows server, a mailbox or somebody's webhook does not. So all of
them run inside :func:`inside_only`, and whatever talks to the outside asks
:func:`leaving` first. Work put off with ``transaction.on_commit`` is not
affected: it runs after the block, once there is nothing to undo.

What is certain to be undone (:func:`undone`) also takes no numbers, and gives
way to whoever waits for a row it holds: it saves nothing, so nobody has to wait
for it.

:func:`leaving` is the net, not the rule. A type that needs the outside is refused with a
reason before it gets here (:mod:`planning.change_set_types`).
"""
from __future__ import annotations

import contextlib
import contextvars
import time

from django.db import OperationalError, connection, transaction
from rest_framework.exceptions import ValidationError

from . import numbers

#: What was asked for outside the database so far; None outside a block.
_inside: contextvars.ContextVar[list | None] = contextvars.ContextVar("inside_only", default=None)


class KeptLocal(ValidationError):
    """This write would reach another system before it is certain."""


@contextlib.contextmanager
def inside_only():
    asked: list[str] = []
    token = _inside.set(asked)
    try:
        yield asked
    finally:
        _inside.reset(token)


def leaving(what: str) -> None:
    """Call before contacting ``what``."""
    asked = _inside.get()
    if asked is not None:
        asked.append(what)
        raise KeptLocal({"detail": f"This would contact {what} at once, so it can't wait in a "
                                   "change set. Leave the change set to do it live."})


# ─── Nobody waits for something that is undone ───────────────────────────────

class GaveWay(Exception):
    """Somebody waited for a row this trial held, or held one it needed. The
    trial was undone so that they go first; :func:`again` runs it anew."""


#: A trial looks this often whether somebody waits for it, and waits this long
#: itself: less than PostgreSQL's deadlock_timeout (1 s), so in a deadlock it is
#: the trial that ends and never the save.
LOOK_SECONDS = 0.15
WAIT_MS = 500
#: After this many times only a person's save, not a background job's, makes a
#: trial start over: polling writes all day, and a review has to end some time.
FOR_ANYBODY = 3
#: How connections are told apart (settings.DATABASES). Trials let each other be.
WEB, TRIAL = "danbyte-web", "danbyte-trial"

_WAITING = """
    SELECT 1 FROM pg_locks w JOIN pg_stat_activity a ON a.pid = w.pid
    WHERE NOT w.granted AND a.application_name <> %s AND (%s OR a.application_name = %s)
      AND pg_backend_pid() = ANY(pg_blocking_pids(w.pid)) LIMIT 1"""


class _Watch:
    """A ``connection.execute_wrapper``: between two statements, is anybody
    waiting? Once it gave way every further statement says so again, whoever
    caught it the first time."""

    def __init__(self, for_anybody: bool):
        self.for_anybody = for_anybody
        self.gave_way = False
        self._next = time.monotonic() + LOOK_SECONDS

    def __call__(self, execute, sql, params, many, context):
        # Its own way out must stay open: PostgreSQL undoes by statements too.
        if str(sql).startswith(("ROLLBACK", "RELEASE", "SAVEPOINT")):
            return execute(sql, params, many, context)
        if self.gave_way:
            raise GaveWay
        if time.monotonic() >= self._next:
            # Beside Django's cursor: that one may take one statement only.
            with connection.connection.cursor() as cur:
                cur.execute(_WAITING, [TRIAL, self.for_anybody, WEB])
                self.gave_way = cur.fetchone() is not None
            if self.gave_way:
                raise GaveWay
            self._next = time.monotonic() + LOOK_SECONDS
        try:
            return execute(sql, params, many, context)
        except OperationalError as exc:
            if getattr(exc.__cause__, "pgcode", None) in ("55P03", "40P01"):
                self.gave_way = True
                raise GaveWay from exc
            raise


class _Undone(Exception):
    pass


_attempt: contextvars.ContextVar[int] = contextvars.ContextVar("trial_attempt", default=0)


@contextlib.contextmanager
def undone(*, gives_way=False, inside=True):
    """A transaction, or a savepoint of the open one, that is always undone.
    Nothing outside is reached (``inside``) and no number is taken. With ``gives_way`` it is
    also undone as soon as somebody waits for it (:class:`GaveWay`): run it
    through :func:`again`."""
    watch = _Watch(_attempt.get() < FOR_ANYBODY) if gives_way else None
    try:
        with (inside_only() if inside else contextlib.nullcontext(),
              numbers.previewed() as taken, transaction.atomic()):
            if watch is None:
                yield taken
            else:
                with connection.cursor() as cur:
                    cur.execute("SELECT set_config('lock_timeout', %s, true), "
                                "set_config('application_name', %s, true)",
                                [f"{WAIT_MS}ms", TRIAL])
                with connection.execute_wrapper(watch):
                    yield taken
                if watch.gave_way:
                    raise GaveWay
            raise _Undone
    except _Undone:
        pass


def again(work, *, seconds: float):
    """``work()``, from the start each time it gave way, for ``seconds``. After
    that the last :class:`GaveWay` stands."""
    until = time.monotonic() + seconds
    n = 0
    while True:
        token = _attempt.set(n)
        try:
            return work()
        except GaveWay:
            pause = min(0.2 * 2 ** n, 3)
            if time.monotonic() + pause >= until:
                raise
        finally:
            _attempt.reset(token)
        time.sleep(pause)
        n += 1


__all__ = ["GaveWay", "KeptLocal", "again", "inside_only", "leaving", "undone"]
