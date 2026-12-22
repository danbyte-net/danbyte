"""Writes that may still be undone must not reach anything outside the database.

A change set's review and the check before a planned change do the work for
real and roll it back, and a merge may roll back at its last row. The database
forgets; a Windows server, a mailbox or somebody's webhook does not. So all of
them run inside :func:`inside_only`, and whatever talks to the outside asks
:func:`leaving` first. Work put off with ``transaction.on_commit`` is not
affected: it runs after the block, once there is nothing to undo.

This is the net, not the rule. A type that needs the outside is refused with a
reason before it gets here (:mod:`planning.change_set_types`).
"""
from __future__ import annotations

import contextlib
import contextvars

from rest_framework.exceptions import ValidationError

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


__all__ = ["KeptLocal", "inside_only", "leaving"]
