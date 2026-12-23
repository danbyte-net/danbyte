"""Whether an open WebSocket is still its person's.

A socket is authenticated when it opens and then lives for hours, with the user
as they were at that moment. Whoever keeps one open asks here again: signed out,
a changed password, a deactivated or deleted account all end it.
"""
from __future__ import annotations

import hmac
import time

#: A socket that sends something about others asks again at most this often.
RECHECK_SECONDS = 5

#: Close codes the pages know: never come back by yourself.
CLOSE_SIGNED_OUT = 4401
CLOSE_NO_RIGHT = 4403


def key_of(scope) -> str:
    """The browser session the socket was opened in, or "" without one."""
    return getattr(scope.get("session"), "session_key", None) or ""


def signed_in_user(user_id, session_key):
    """The person as they are now, or None when that browser session is not
    theirs any more. Read only: Django's own ``get_user`` may give the session a
    new key, and the browser would be signed out by it."""
    from importlib import import_module

    from django.conf import settings
    from django.contrib.auth import (
        BACKEND_SESSION_KEY,
        HASH_SESSION_KEY,
        SESSION_KEY,
        get_user_model,
    )

    if not session_key:
        return None
    user = get_user_model().objects.filter(pk=user_id, is_active=True).first()
    if user is None:
        return None
    data = import_module(settings.SESSION_ENGINE).SessionStore(session_key).load()
    if data.get(SESSION_KEY) != str(user.pk):
        return None
    if data.get(BACKEND_SESSION_KEY) not in settings.AUTHENTICATION_BACKENDS:
        return None
    given = data.get(HASH_SESSION_KEY) or ""
    right = (user.get_session_auth_hash(), *user.get_session_auth_fallback_hash())
    return user if any(hmac.compare_digest(given.encode(), r.encode()) for r in right) else None


class StillAllowed:
    """For a consumer in the database thread. It sets ``self.user`` and
    ``self.tenant`` when it opens and calls :meth:`still_allowed` before it sends
    anything and on the page's ping."""

    _asked = None

    def opened(self) -> None:
        self._asked = time.monotonic()

    def may(self) -> bool:
        """The consumer's own rule, for ``self.user`` as they are now."""
        raise NotImplementedError

    def still_allowed(self, *, now: bool = False) -> bool:
        """False when it is over; the socket is closed then."""
        if not now and time.monotonic() - self._asked < RECHECK_SECONDS:
            return True
        from .permissions import user_tenants

        self._asked = time.monotonic()
        user = signed_in_user(self.user.pk, key_of(self.scope))
        if user is None:
            self.close(code=CLOSE_SIGNED_OUT)
            return False
        self.user = user
        if not user_tenants(user).filter(pk=self.tenant.pk).exists() or not self.may():
            self.close(code=CLOSE_NO_RIGHT)
            return False
        return True
