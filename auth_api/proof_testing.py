"""For tests: browser sessions that just proved it's them (auth_api.prove)."""
from __future__ import annotations

import time

from rest_framework.test import APIClient

from . import prove


def proved(client, *, ago: float = 0) -> None:
    """Mark ``client``'s signed-in session as proved ``ago`` seconds ago, as
    a right password does. It must hold a session (``force_login``), not
    ``force_authenticate``: only a browser session can prove anything."""
    session = client.session
    session[prove.KEY] = {"user": int(session["_auth_user_id"]), "at": time.time() - ago}
    session.save()


class ProvedClient(APIClient):
    """Signs in with the proof done, for tests about something else."""

    def force_login(self, user, backend=None):
        super().force_login(user, backend)
        proved(self)
