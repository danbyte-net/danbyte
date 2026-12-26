"""When a person last used Danbyte: "Now", "5 min ago", "Yesterday".

One time per person (:class:`auth_api.models.LastSeen`), overwritten, no
history. It is written at most once a minute per person, and only for a
request that says somebody is at the page: the app sends ``X-Danbyte-Active``
while the mouse or the keyboard was used in the last minute, so a page left
open that refreshes by itself does not count. Requests with an API token and
background jobs never do.

**Show when people were last seen** (Settings → Sites & people, superusers only)
turns it off: nothing is written, and what was stored is deleted.
"""
from __future__ import annotations

import logging
import time

from django.db import DatabaseError, transaction

log = logging.getLogger(__name__)

HEADER = "HTTP_X_DANBYTE_ACTIVE"
EVERY = 60

#: What this process wrote lately, so most requests ask nobody.
_told: dict[int, float] = {}


class LastSeenMiddleware:
    """Notes the signed-in person of an active request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if HEADER in request.META and "HTTP_AUTHORIZATION" not in request.META:
            uid = _session_user(request)
            if uid is not None:
                touch(uid)
        return response


def _session_user(request) -> int | None:
    """The account the session is signed in as, however the view answered."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated or not hasattr(request, "session"):
        return None
    return user.pk if str(request.session.get("_auth_user_id", "")) == str(user.pk) else None


def touch(user_id: int) -> None:
    """Now, unless that was written less than a minute ago. Best effort."""
    now = time.monotonic()
    if now - _told.get(user_id, -EVERY) < EVERY:
        return
    if len(_told) > 10_000:
        _told.clear()
    _told[user_id] = now
    try:
        from django.core.cache import cache

        # The other processes serve the same person.
        if not cache.add(f"last-seen:{user_id}", 1, EVERY):
            return
    except Exception:  # noqa: BLE001 - no cache: this process's own memory
        pass
    try:
        _write(user_id)
    except DatabaseError:
        log.warning("Last seen was not written", exc_info=True)


def _write(user_id: int) -> None:
    from django.utils import timezone

    from core.models import DeploymentSettings

    from .models import LastSeen

    with transaction.atomic():
        # Held until the time is in, so switching it off, which deletes every
        # row right after, cannot miss this one.
        row = DeploymentSettings.objects.select_for_update(no_key=True).values(
            "show_last_seen").first()
        if row is not None and not row["show_last_seen"]:
            return
        LastSeen.objects.update_or_create(
            user_id=user_id, defaults={"at": timezone.now()})


def of(user_id: int):
    """``(when, shown)``: the time, or None, and whether times are kept."""
    from core.models import DeploymentSettings

    from .models import LastSeen

    row = DeploymentSettings.objects.values("show_last_seen").first()
    if row is not None and not row["show_last_seen"]:
        return None, False
    return LastSeen.objects.filter(user_id=user_id).values_list("at", flat=True).first(), True


def _settings_saved(sender, instance, **kwargs):
    if not instance.show_last_seen:
        from .models import LastSeen

        LastSeen.objects.all().delete()


def connect_signals() -> None:
    from django.db.models.signals import post_save

    post_save.connect(_settings_saved, sender="core.DeploymentSettings",
                      dispatch_uid="last_seen:settings")
