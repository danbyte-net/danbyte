"""How many answers one person has running, over all sockets and processes.

Each answer waits for the model in a thread of the WebSocket process, and may
cost money at the provider. A socket has its own limits, but a person can open
as many sockets as they like, so the count is kept in the cache: one key for
each place, which goes away by itself if the process dies. Without a cache
there is no limit, as for the MCP endpoint.
"""
from __future__ import annotations

import contextlib
import logging
import uuid

from django.core.cache import cache

logger = logging.getLogger(__name__)

#: A chat and a form at once, in two tabs.
PLACES = 4
#: Longer than an answer can take.
FREED_AFTER = 30 * 60

FULL_UP = f"You have {PLACES} answers running already. Wait until one is done."


@contextlib.contextmanager
def place_of(user):
    """Hold a place for one more answer; False when all are taken. Used in the
    thread that waits: a socket that closes doesn't end what it started."""
    key, mine = None, uuid.uuid4().hex
    try:
        key = next((k for k in (f"assistant-running:{user.pk}:{n}" for n in range(PLACES))
                    if cache.add(k, mine, FREED_AFTER)), None)
        free = key is not None
    except Exception:  # noqa: BLE001 - cache down: do not lock the assistant out
        logger.warning("can't count running answers", exc_info=True)
        free = True
    try:
        yield free
    finally:
        try:
            if key and cache.get(key) == mine:
                cache.delete(key)
        except Exception:  # noqa: BLE001 - it goes away by itself
            logger.warning("can't free a running answer", exc_info=True)
