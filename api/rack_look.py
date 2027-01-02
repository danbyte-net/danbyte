"""What a rack looks like in 3D (docs/dcim/racks.md → Look, the export spec
§14).

A rack type carries the Look fields: frame, rail depth, doors, hinge side,
side panels, roof, base, colour, the rack kit to build it from and whether
empty units draw blanking panels. A rack carries the same fields as
overrides: null takes its type's value, and a rack with no type takes the
defaults below. ``resolve(rack)`` is what the 3D room draws from.

The blanking fill is draw-only: the panels it draws are never devices and
never count toward utilisation.
"""
from __future__ import annotations

import math
import re

FRAME_CHOICES = [("2-post", "2-post"), ("4-post", "4-post"),
                 ("cabinet", "Cabinet"), ("wall-cabinet", "Wall cabinet")]
DOOR_CHOICES = [("none", "None"), ("perforated", "Perforated"), ("glass", "Glass"),
                ("solid", "Solid"), ("split-perforated", "Split perforated"),
                ("split-solid", "Split solid")]
HINGE_CHOICES = [("left", "Left"), ("right", "Right")]
TOP_CHOICES = [("vented", "Vented"), ("solid", "Solid"), ("fans", "Fans"),
               ("brush", "Brush"), ("none", "None")]
#: ``plate`` is a 2-post frame's floor plate; ``none`` stands on the frame alone.
BASE_CHOICES = [("plinth", "Plinth"), ("casters", "Casters"), ("feet", "Feet"),
                ("plate", "Base plate"), ("none", "None")]

#: The named colours, as the drawn rack paints them.
COLOURS = {"black": "#1b1c1e", "grey": "#c9ccce", "white": "#f2f2f0"}
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")

#: Every Look field, in the order forms and the API list them.
LOOK_FIELDS = ("frame", "rail_front_mm", "rail_depth_mm", "front_door", "rear_door", "hinge",
               "side_panels", "top", "base", "colour", "kit", "blanking_fill")
#: A rack with no type and no override of its own draws these.
DEFAULTS = {"frame": "cabinet", "rail_front_mm": None, "rail_depth_mm": None, "front_door": "perforated",
            "rear_door": "split-perforated", "hinge": "left", "side_panels": True,
            "top": "vented", "base": "plinth", "colour": "black", "kit": None,
            "blanking_fill": False}
#: Frames with doors and side panels.
ENCLOSED = ("cabinet", "wall-cabinet")
RAIL_DEPTH_RANGE = (100, 2000)
RAIL_FRONT_RANGE = (0, 1000)
#: What ``RackType.rail_limits`` holds: how far its posts can be moved, mm.
RAIL_LIMITS = {"front_min": RAIL_FRONT_RANGE, "front_max": RAIL_FRONT_RANGE,
               "depth_min": RAIL_DEPTH_RANGE, "depth_max": RAIL_DEPTH_RANGE}
#: The front posts of a rack whose kit does not say (rack_pathways.RAIL_FRAC).
RAIL_FRONT_SHARE = 0.05


def clean_rail_limits(raw) -> dict:
    """``RackType.rail_limits`` as stored: only the limits that are given.
    Raises ValueError otherwise."""
    if raw in (None, ""):
        return {}
    if not isinstance(raw, dict):
        raise ValueError("A mapping of front_min, front_max, depth_min and depth_max.")
    unknown = sorted(set(map(str, raw)) - set(RAIL_LIMITS))
    if unknown:
        raise ValueError(f"Not a limit Danbyte reads: {', '.join(unknown)}.")
    out = {}
    for key, (low, high) in RAIL_LIMITS.items():
        v = raw.get(key)
        if v in (None, ""):
            continue
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not low <= v <= high:
            raise ValueError(f"{key} is a number from {low} to {high}.")
        out[key] = int(v) if v == int(v) else round(float(v), 1)
    for end in ("front", "depth"):
        if out.get(f"{end}_min", 0) > out.get(f"{end}_max", math.inf):
            raise ValueError(f"{end}_min is more than {end}_max.")
    return out


def kit_inset_mm(kit) -> float | None:
    """How far a kit's own front rail stands behind its front, or None."""
    parts = getattr(kit, "parts", None)
    seg = parts.get("post:segment") if isinstance(parts, dict) else None
    fit = seg.get("fit") if isinstance(seg, dict) else None
    v = fit.get("rail_inset_mm") if isinstance(fit, dict) else None
    return float(v) if isinstance(v, (int, float)) else None


def _outside(value, limits: dict, end: str) -> str | None:
    """Why ``value`` is no place for these posts, or None."""
    low, high = limits.get(f"{end}_min"), limits.get(f"{end}_max")
    if (low is None or value >= low) and (high is None or value <= high):
        return None
    low = None if low is None else math.ceil(low)
    high = None if high is None else math.floor(high)
    if low is None:
        return f"At most {high:,} mm in this rack type."
    if high is None:
        return f"At least {low:,} mm in this rack type."
    return f"From {low:,} to {high:,} mm in this rack type."


def check_posts(*, front, depth, limits, outer_mm, inset_mm=None) -> dict:
    """What is wrong with where the posts stand, by field. ``front`` is how
    far the front posts are behind the rack's front, ``depth`` how far the
    rear posts are behind them; None is the kit's or Danbyte's own place."""
    errors = {}
    limits = limits or {}
    if front is not None and (bad := _outside(front, limits, "front")):
        errors["rail_front_mm"] = bad
    if depth is not None and (bad := _outside(depth, limits, "depth")):
        errors["rail_depth_mm"] = bad
    if errors or not outer_mm:
        return errors
    at = front if front is not None else (
        inset_mm if inset_mm is not None else outer_mm * RAIL_FRONT_SHARE)
    if at + (depth or 0) > outer_mm:
        field = "rail_depth_mm" if depth is not None else "rail_front_mm"
        errors[field] = (f"The rack is {outer_mm:,} mm deep: the posts would stand "
                         f"{math.ceil(at + (depth or 0) - outer_mm):,} mm outside it.")
    return errors


def clean_colour(value) -> str:
    """A colour as stored: a named one, or ``#rrggbb`` in lower case. Raises
    ValueError otherwise."""
    v = str(value or "").strip().lower()
    if v in COLOURS:
        return v
    if _HEX.match(v):
        return v
    raise ValueError(f"One of {', '.join(COLOURS)}, or a hex color like #1b1c1e.")


def colour_hex(value: str) -> str:
    return COLOURS.get(value, value) if value else COLOURS["black"]


def resolve(rack) -> dict:
    """``{field: value}`` for every Look field of ``rack``: its own value,
    else its type's, else the default - plus ``inherited`` (the fields that
    came from the type or the defaults). ``kit`` is the RackKit row or None."""
    rt = rack.rack_type if rack.rack_type_id else None
    out: dict = {}
    inherited: list[str] = []
    for f in LOOK_FIELDS:
        own = getattr(rack, f)
        if own is not None and own != "":
            out[f] = own
            continue
        inherited.append(f)
        typed = getattr(rt, f) if rt is not None else None
        out[f] = typed if typed is not None and typed != "" else DEFAULTS[f]
    out["inherited"] = inherited
    return out


def look_geo(rack, kit_url=None) -> dict:
    """The resolved Look as the 3D room reads it (api.scene_geo.rack_geo):
    the colour as hex, the kit as its drawing doc (``kit_url(kit)``)."""
    look = resolve(rack)
    kit = look.pop("kit")
    look.pop("inherited")
    look["colour"] = colour_hex(look["colour"])
    look["kit"] = kit_url(kit) if (kit is not None and kit_url is not None) else None
    return look


def validate_rack_colour(value):
    """Model validator for ``colour``: blank (a rack inheriting) or
    ``clean_colour``'s."""
    from django.core.exceptions import ValidationError

    if value in (None, ""):
        return
    try:
        clean_colour(value)
    except ValueError as exc:
        raise ValidationError(str(exc)) from exc
