"""Per-request audit context (the acting user + a request id).

Uses ``contextvars`` so it's safe under async and never leaks between requests
(the middleware resets it in a ``finally``).
"""
from __future__ import annotations

import contextlib
import contextvars

_user: contextvars.ContextVar = contextvars.ContextVar("audit_user", default=None)
# The live request, when there is one. Read at signal time, not at set time.
_request: contextvars.ContextVar = contextvars.ContextVar("audit_request", default=None)
_request_id: contextvars.ContextVar = contextvars.ContextVar(
    "audit_request_id", default=""
)
# How the change arrived: "ui" (session), "api" (token header), or "" for
# writes outside a request (shell, workers) - recorded as "system".
_via: contextvars.ContextVar = contextvars.ContextVar("audit_via", default="")
_suspended: contextvars.ContextVar = contextvars.ContextVar(
    "audit_suspended", default=False
)
# Why the writes in a block happen, when they derive from another change
# ("Requirement 'WMS to Broker': install added on wms-07"). Read by every
# change-log entry written inside :func:`cause`.
_cause: contextvars.ContextVar = contextvars.ContextVar("audit_cause", default="")


@contextlib.contextmanager
def cause(text: str):
    """Record ``text`` as the cause of every change-log entry written in the
    block. Nested blocks replace it for their duration."""
    token = _cause.set((text or "")[:255])
    try:
        yield
    finally:
        _cause.reset(token)


# The entries written in a block of :func:`listening`, by their ids.
_heard: contextvars.ContextVar = contextvars.ContextVar("audit_heard", default=None)


@contextlib.contextmanager
def listening():
    """Yields the ids of the change-log entries that the block writes, without
    the routine ones. One of a transaction that was rolled back isn't there
    any more when it is looked up."""
    heard: list = []
    token = _heard.set(heard)
    try:
        yield heard
    finally:
        _heard.reset(token)


def heard(entry_id) -> None:
    ids = _heard.get()
    if ids is not None:
        ids.append(entry_id)


@contextlib.contextmanager
def by_the_system(why: str):
    """What happens in the block is nobody's doing: a directory moves somebody
    between groups as they sign in, an upgrade adds a verb to a grant."""
    tokens = [(v, v.set(x)) for v, x in (
        (_user, None), (_request, None), (_via, "system"), (_cause, (why or "")[:255]))]
    try:
        yield
    finally:
        for var, token in reversed(tokens):
            var.reset(token)


@contextlib.contextmanager
def by_the_owner(user, why: str):
    """What happens in the block is the doing of ``user``, who is not signed in
    but proved who they are: with the link that was mailed to them."""
    tokens = [(v, v.set(x)) for v, x in (
        (_user, user), (_request, None), (_cause, (why or "")[:255]))]
    try:
        yield
    finally:
        for var, token in reversed(tokens):
            var.reset(token)


def current_cause() -> str:
    return _cause.get()


@contextlib.contextmanager
def suspended():
    """Stop recording change-log entries for the duration of the block.

    For tearing down a tenant. Its change log is owned by the tenant and goes
    with it, so logging each cascaded delete writes rows pointing at a tenant
    row the same transaction is removing - the deferred foreign key then fails
    at COMMIT and rolls the whole deletion back. There is also nothing to
    record: the log those entries would land in no longer exists.

    Deliberately narrow. Anything that isn't deleting the owning tenant should
    still be audited.
    """
    token = _suspended.set(True)
    try:
        yield
    finally:
        _suspended.reset(token)


def is_suspended() -> bool:
    return _suspended.get()


def set_context(user, request_id: str, via: str = "", request=None) -> None:
    """``request`` is optional and preferred when given.

    The middleware runs before DRF authenticates, so at that point a
    token-authenticated request still carries the anonymous session user.
    Holding the request and reading ``request.user`` when a signal actually
    fires picks up whoever DRF resolved - which is why a write made with an
    API token used to land in the change log with no name at all.
    """
    _user.set(user)
    _request.set(request)
    _request_id.set(request_id)
    _via.set(via)
    from .access import new_book

    new_book()


def clear_context() -> None:
    _user.set(None)
    _request.set(None)
    _request_id.set("")
    _via.set("")
    from .access import close_book

    close_book()


def current_via() -> str:
    return _via.get()


def current_user():
    request = _request.get()
    if request is not None:
        u = getattr(request, "user", None)
        if u is not None and getattr(u, "is_authenticated", False):
            return u
    u = _user.get()
    if u is not None and getattr(u, "is_authenticated", False):
        return u
    return None


def current_request():
    """The request being answered, or None outside one."""
    return _request.get()


def current_request_id() -> str:
    return _request_id.get()
