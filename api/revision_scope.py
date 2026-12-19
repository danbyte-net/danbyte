"""One read of each shared-cache revision per request (#571).

Generated models (api.model_generated) and port parts (api.port_parts) are
memoised under revision tokens in the shared cache. A room's scene asks for
the same few types' layouts once or twice per racked device, so without a
scope each of those asks reads both tokens from Redis again. Inside
``scope()`` a token is read once and remembered until the scope ends; when
the shared cache fails, the scope remembers it is unavailable and every
later read takes the no-cache fallback at once. The scope also keeps the
layouts and catalogues built in it, so a request lays each one out once even
without the shared cache.

Outside a scope every read goes to the shared cache, as before.
"""
from __future__ import annotations

import functools
from contextlib import contextmanager
from contextvars import ContextVar

_SCOPE: ContextVar[dict | None] = ContextVar("revision_scope", default=None)


@contextmanager
def scope():
    """A request's memo of revisions and what was built under them. A scope
    inside another shares the outer one."""
    if _SCOPE.get() is not None:
        yield
        return
    token = _SCOPE.set({"revs": {}, "down": False, "built": {}})
    try:
        yield
    finally:
        _SCOPE.reset(token)


def scoped(view):
    """Run ``view`` (a viewset action) inside a ``scope``."""
    @functools.wraps(view)
    def wrapper(*args, **kwargs):
        with scope():
            return view(*args, **kwargs)
    return wrapper


def revision(name: str, read):
    """The revision under cache key ``name``: ``read()`` outside a scope;
    inside one, ``read()`` the first time and the remembered token after.
    ``read`` returns None when the shared cache fails, which the scope
    remembers for every name."""
    s = _SCOPE.get()
    if s is None:
        return read()
    if s["down"]:
        return None
    if name in s["revs"]:
        return s["revs"][name]
    rev = read()
    if rev is None:
        s["down"] = True
    else:
        s["revs"][name] = rev
    return rev


def built(key):
    """What the scope built under ``key``, or None (also outside a scope)."""
    s = _SCOPE.get()
    return s["built"].get(key) if s is not None else None


def keep(key, value) -> None:
    """Remember ``value`` under ``key`` for the rest of the scope."""
    s = _SCOPE.get()
    if s is not None:
        s["built"][key] = value
