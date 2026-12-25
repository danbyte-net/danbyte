"""People's avatars: a colour per person and an optional picture.

The colour is a key of :data:`PALETTE`. A person may pick one; otherwise it
is derived from the user id, so everyone keeps the same colour on every page
and every reload. ``frontend/src/lib/avatar.ts`` holds the same palette and
the same derivation.

A picture is written again as a 256px square WebP (:mod:`core.pictures`). It
lives under ``media/avatars/`` with a random name and :mod:`api.media_views`
serves it to signed-in users only.

Read shapes embed :func:`avatar_for` next to a person's name. Load the
profile with the user (``select_related("profile")`` or
``prefetch_related("…__profile")``) or each row costs a query.
"""
from __future__ import annotations

from django.core.exceptions import ObjectDoesNotExist

from core import pictures

#: Identity hues; the frontend maps each key to a fill that reads in light
#: and dark. Order is part of the default derivation: append, never reorder.
PALETTE = (
    "red", "orange", "amber", "lime", "green", "teal",
    "cyan", "sky", "blue", "indigo", "violet", "pink",
)

#: Coprime with the palette length: any twelve consecutive ids get twelve
#: different colours, and neighbours land far apart on the colour wheel.
STRIDE = 7


def default_color(user_id) -> str:
    """The palette key for ``user_id``. Same as the frontend's."""
    return PALETTE[(int(user_id or 0) * STRIDE) % len(PALETTE)]


def _profile(user):
    try:
        return user.profile
    except (ObjectDoesNotExist, AttributeError):
        return None


def color_for(user) -> str:
    p = _profile(user)
    chosen = getattr(p, "avatar_color", "") if p is not None else ""
    return chosen if chosen in PALETTE else default_color(user.pk)


def avatar_for(user) -> dict | None:
    """``{"id", "color", "url"}`` for a person; ``url`` is null without a
    picture. The id is what their name links to (auth_api.people_pages)."""
    if user is None:
        return None
    p = _profile(user)
    url = p.avatar.url if p is not None and p.avatar else None
    return {"id": user.pk, "color": color_for(user), "url": url}


def set_picture(profile, upload) -> None:
    """Replace ``profile``'s picture with the uploaded one."""
    pictures.replace(profile, "avatar", pictures.cropped(upload))


def clear_picture(profile) -> None:
    if profile.avatar:
        pictures.replace(profile, "avatar", None)
