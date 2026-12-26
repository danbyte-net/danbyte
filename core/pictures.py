"""The small picture of a person or a tenant: what comes in, what is kept.

An upload is verified to be an image, bounded in bytes and pixels, and written
again as a 256px square WebP, so nothing else of the file (EXIF, GPS, trailing
data) survives. A person's is cut to the square (:func:`cropped`), a logo is
fitted into it (:func:`fitted`). :mod:`api.media_views` decides who gets the file.
"""
from __future__ import annotations

import io
import warnings

from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from django.db import transaction

MAX_BYTES = 5 * 1024 * 1024
#: Decoded size bound, checked from the header before any pixel is decoded.
MAX_PIXELS = 40_000_000
SIZE = 256
FORMATS = {"PNG", "JPEG", "GIF", "WEBP"}

#: What a fitted picture stands on, and how light that is (relative luminance):
#: white, and the dark grey ``zinc-800`` of the app's tile.
LIGHT, DARK = "light", "dark"
_GROUNDS = {LIGHT: 1.0, DARK: 0.021}
#: A pixel with less contrast than this to its ground is as good as gone.
_LOST = 1.6
#: A logo with see-through edges keeps this far from the tile's edge.
_INSET = 16


def _open(upload):
    """The upload as an RGB or RGBA image, or a ValidationError."""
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
    see_through = "A" in img.getbands() or img.mode == "P" or "transparency" in img.info
    return img.convert("RGBA" if see_through else "RGB")


def _webp(img) -> ContentFile:
    out = io.BytesIO()
    img.save(out, format="WEBP", quality=85, method=4)
    return ContentFile(out.getvalue(), name="picture.webp")


def cropped(upload) -> ContentFile:
    """The middle of the picture as a square: a face."""
    from PIL import Image

    img = _open(upload)
    w, h = img.size
    side = min(w, h)
    left, top = (w - side) // 2, (h - side) // 2
    return _webp(img.crop((left, top, left + side, top + side)).resize(
        (SIZE, SIZE), Image.Resampling.LANCZOS))


def fitted(upload) -> tuple[ContentFile, str]:
    """The whole picture in a square with see-through edges, and whether it
    reads on a :data:`LIGHT` or a :data:`DARK` ground: a logo."""
    from PIL import Image

    img = _open(upload).convert("RGBA")
    solid = img.getchannel("A").getextrema()[0] == 255
    # Empty edges only make a logo smaller.
    box = img.getchannel("A").getbbox()
    if box is None:
        raise ValidationError("The picture is empty: all of it is see-through.")
    img = img.crop(box)
    room = SIZE if solid else SIZE - 2 * _INSET
    scale = room / max(img.size)
    img = img.resize([max(1, round(n * scale)) for n in img.size], Image.Resampling.LANCZOS)
    square = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    square.paste(img, ((SIZE - img.width) // 2, (SIZE - img.height) // 2))
    return _webp(square), _ground(img, solid)


def _luminance(r, g, b) -> float:
    def line(c):
        c /= 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * line(r) + 0.7152 * line(g) + 0.0722 * line(b)


def _ground(img, solid: bool) -> str:
    """The ground on which less of ``img`` is lost. One without see-through
    parts has its own ground, and the tile goes on with that at its edges."""
    img = img.copy()
    img.thumbnail((64, 64))
    w, h = img.size
    px = img.load()
    if solid:
        edge = [px[x, y] for x in range(w) for y in range(h)
                if x in (0, w - 1) or y in (0, h - 1)]
        mean = sum(_luminance(*p[:3]) for p in edge) / len(edge)
        return LIGHT if mean > 0.2 else DARK
    lost = dict.fromkeys(_GROUNDS, 0)
    for x in range(w):
        for y in range(h):
            r, g, b, a = px[x, y]
            if a < 64:
                continue
            mine = _luminance(r, g, b)
            for name, ground in _GROUNDS.items():
                lighter, darker = max(mine, ground), min(mine, ground)
                if (lighter + 0.05) / (darker + 0.05) < _LOST:
                    lost[name] += a
    return DARK if lost[DARK] < lost[LIGHT] else LIGHT


def replace(row, field: str, content: ContentFile | None, **more) -> None:
    """Put ``content`` in the file field of ``row``, or None to empty it, with
    the columns ``more``. The file that was there is deleted."""
    from .stored_files import delete_unnamed

    model = type(row)
    with transaction.atomic():
        # Locked: of two uploads at once, the first one's file goes too.
        was = model._base_manager.select_for_update().values_list(field, flat=True).get(pk=row.pk)
        if content is None:
            setattr(row, field, "")
        else:
            getattr(row, field).save(content.name, content, save=False)
        for name, value in more.items():
            setattr(row, name, value)
        row.save(update_fields=[field, *more, "updated_at"])
    delete_unnamed([was])
