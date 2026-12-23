"""People's avatars: a colour per person and an optional picture.

The colour is a key of :data:`PALETTE`. A person may pick one; otherwise it
is derived from the user id, so everyone keeps the same colour on every page
and every reload. ``frontend/src/lib/avatar.ts`` holds the same palette and
the same derivation.

A picture is re-encoded on upload (:func:`process_picture`): verified to be an
image, bounded in bytes and pixels, centre-cropped to a square, resized to
256px and written as WebP, so nothing of the original file (EXIF, GPS, other
metadata or trailing data) survives. It lives under ``media/avatars/`` with a
random name and :mod:`api.media_views` serves it to signed-in users only.

Read shapes embed :func:`avatar_for` next to a person's name. Load the
profile with the user (``select_related("profile")`` or
``prefetch_related("…__profile")``) or each row costs a query.
"""
from __future__ import annotations

import io
import warnings

from django.core.exceptions import ObjectDoesNotExist, ValidationError
from django.core.files.base import ContentFile

#: Identity hues; the frontend maps each key to a fill that reads in light
#: and dark. Order is part of the default derivation: append, never reorder.
PALETTE = (
    "red", "orange", "amber", "lime", "green", "teal",
    "cyan", "sky", "blue", "indigo", "violet", "pink",
)

MAX_BYTES = 5 * 1024 * 1024
#: Decoded size bound, checked from the header before any pixel is decoded.
MAX_PIXELS = 40_000_000
SIZE = 256
FORMATS = {"PNG", "JPEG", "GIF", "WEBP"}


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


def process_picture(upload) -> ContentFile:
    """The uploaded file as a 256px square WebP, or a ValidationError."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    size = getattr(upload, "size", None)
    if size is not None and size > MAX_BYTES:
        raise ValidationError("The picture is larger than 5 MB.")
    data = upload.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValidationError("The picture is larger than 5 MB.")
    too_big = ValidationError("The picture has too many pixels.")
    not_image = ValidationError("Not a PNG, JPEG, GIF or WebP picture.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        try:
            probe = Image.open(io.BytesIO(data))
            if probe.format not in FORMATS:
                raise not_image
            w, h = probe.size
            if w < 1 or h < 1:
                raise not_image
            if w * h > MAX_PIXELS:
                raise too_big
            probe.verify()
            # verify() leaves the image unusable; decode a fresh one.
            img = Image.open(io.BytesIO(data))
            img.load()
        except ValidationError:
            raise
        except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
            raise too_big from exc
        except (UnidentifiedImageError, OSError, SyntaxError, ValueError,
                TypeError, EOFError) as exc:
            raise not_image from exc
    try:
        img = ImageOps.exif_transpose(img)
    except Exception:  # noqa: BLE001 - a broken orientation tag is not fatal
        pass
    img = img.convert("RGBA" if "A" in img.getbands() or img.mode == "P" else "RGB")
    w, h = img.size
    side = min(w, h)
    left, top = (w - side) // 2, (h - side) // 2
    img = img.crop((left, top, left + side, top + side)).resize(
        (SIZE, SIZE), Image.Resampling.LANCZOS
    )
    out = io.BytesIO()
    img.save(out, format="WEBP", quality=85, method=4)
    return ContentFile(out.getvalue(), name="avatar.webp")


def set_picture(profile, upload) -> None:
    """Replace ``profile``'s picture with the processed upload."""
    content = process_picture(upload)
    old = profile.avatar.name if profile.avatar else ""
    profile.avatar.save("avatar.webp", content, save=False)
    profile.save(update_fields=["avatar", "updated_at"])
    if old:
        profile.avatar.storage.delete(old)


def clear_picture(profile) -> None:
    if not profile.avatar:
        return
    name = profile.avatar.name
    profile.avatar = ""
    profile.save(update_fields=["avatar", "updated_at"])
    profile.avatar.storage.delete(name)
