"""Cable holes in the sides of a cabinet.

A hole is placed by its middle on the outside of the cabinet. ``along_mm``
runs from the left on the top, the bottom and the rear, and from the top on
the left and the right; ``across_mm`` runs from the back of the cabinet, and
on the rear from the top. Left and right are as seen from the front. A cabinet
without an outer size has the plate's.

``width_mm`` goes along the side and ``height_mm`` across it; a round hole
has its diameter in ``width_mm`` and no height.

Holes are written as a whole set through their cabinet (``holes``) or cabinet
type (``hole_templates``), as DIN rails are (``api.din``).
"""
from __future__ import annotations

from decimal import Decimal

from rest_framework.exceptions import ValidationError

from . import din
from .din import mm

HOLE_FIELDS = ("label", "side", "shape", "along_mm", "across_mm", "width_mm", "height_mm")
HOLE_DEFAULTS = {"side": "top", "shape": "round", "width_mm": Decimal(25), "height_mm": None}


def as_dict(hole) -> dict:
    return {f: getattr(hole, f) for f in HOLE_FIELDS}


def rows(holes) -> list[dict]:
    return [{"id": h.id, **as_dict(h)} for h in holes]


def _size_field(sizes: dict, axis: str) -> str:
    """The cabinet's size that holds ``axis``: the box, else the plate."""
    outer = f"outer_{axis}_mm"
    return outer if axis == "depth" or sizes.get(outer) is not None else f"inner_{axis}_mm"


def axes(side: str) -> tuple[str, str]:
    """What ``along_mm`` and ``across_mm`` run over on a side."""
    if side == "rear":
        return "width", "height"
    return ("width" if side in ("top", "bottom") else "height"), "depth"


def half(hole: dict) -> tuple[Decimal, Decimal]:
    w = hole["width_mm"]
    return w / 2, (w if hole["shape"] == "round" else hole["height_mm"] or w) / 2


def overlap(a: dict, b: dict) -> bool:
    """Whether two holes in one side run into each other; they may touch."""
    dx, dy = abs(a["along_mm"] - b["along_mm"]), abs(a["across_mm"] - b["across_mm"])
    (aw, ah), (bw, bh) = half(a), half(b)
    round_a, round_b = a["shape"] == "round", b["shape"] == "round"
    if round_a and round_b:
        return dx * dx + dy * dy < (aw + bw) ** 2
    if not round_a and not round_b:
        return dx < aw + bw and dy < ah + bh
    # From the circle's middle to the nearest point of the rectangle.
    radius, (w, h) = (aw, (bw, bh)) if round_a else (bw, (aw, ah))
    gap_x, gap_y = max(dx - w, Decimal(0)), max(dy - h, Decimal(0))
    return gap_x * gap_x + gap_y * gap_y < radius * radius


def hole_errors(holes: list[dict], sizes: dict) -> list[dict]:
    """Field errors per hole (``{}`` for one that is fine), in input order."""
    errors: list[dict] = [{} for _ in holes]
    seen: set[str] = set()
    for i, h in enumerate(holes):
        def add(field, message, err=errors[i]):
            err.setdefault(field, []).append(message)

        if h["label"] in seen:
            add("label", "Another hole has this label.")
        seen.add(h["label"])
        if h["shape"] == "rectangular" and h["height_mm"] is None:
            add("height_mm", "A rectangular hole needs a height.")
            continue
        for field, axis, reach in zip(("along_mm", "across_mm"), axes(h["side"]), half(h),
                                      strict=True):
            size = sizes.get(_size_field(sizes, axis))
            if h[field] - reach < 0:
                add(field, "Runs past the edge of the side.")
            elif size is not None and h[field] + reach > size:
                add(field, f"Runs past the edge of the side ({mm(size)} mm).")
        for o in holes[:i]:
            if o["side"] == h["side"] and overlap(h, o):
                add("along_mm", f"Overlaps hole {o['label']}.")
                break
    return errors


def check(holes: list[dict], sizes: dict, *, key=None) -> None:
    """Refuse holes that do not fit: by position under ``key`` when they were
    sent, else on the size of the cabinet that no longer holds them."""
    if key is not None:
        for h in holes:
            if h["shape"] == "round":
                h["height_mm"] = None
    errors = hole_errors(holes, sizes)
    if not any(errors):
        return
    if key is not None:
        raise ValidationError({key: din.by_position(errors)})
    out: dict[str, list[str]] = {}
    for h, err in zip(holes, errors, strict=True):
        along, across = axes(h["side"])
        for field, messages in err.items():
            size = _size_field(sizes, across if field == "across_mm" else along)
            out.setdefault(size, []).extend(f"Hole {h['label']}: {m}" for m in messages)
    raise ValidationError(out)


def summary(h: dict) -> str:
    """One hole as one line of the change log."""
    size = f"round {mm(h['width_mm'])} mm" if h["shape"] == "round" \
        else f"{mm(h['width_mm'])} x {mm(h['height_mm'])} mm"
    return f"{h['label']}: {h['side']} at {mm(h['along_mm'])}, {mm(h['across_mm'])} mm, {size}"


def summaries(holes) -> list[str]:
    return sorted(summary(as_dict(h)) for h in holes)


def save(parent, name: str, items: list[dict], *, log: bool = True) -> None:
    """Make the parent's holes (``name``: ``holes`` or ``hole_templates``)
    exactly ``items`` and record the change on the parent."""
    from audit.bulk import log_rail_change

    manager = getattr(parent, name)
    old = summaries(manager.all())
    din.save_rails(manager, items, HOLE_FIELDS)
    if log:
        log_rail_change(parent, old, summaries(manager.all()), key="holes")


def diff_from_type(cabinet) -> dict:
    """The holes half of ``din.diff_cabinet_from_type``. Nothing stands in a
    hole's way, so none is ever blocked."""
    have = {h.label: h for h in cabinet.holes.all()}
    want = {t.label: t for t in cabinet.cabinet_type.hole_templates.all()}
    update = []
    for label in sorted(set(want) & set(have)):
        changes = {
            f: {"cabinet": getattr(have[label], f), "type": getattr(want[label], f)}
            for f in HOLE_FIELDS[1:] if getattr(have[label], f) != getattr(want[label], f)
        }
        if changes:
            update.append({"label": label, "changes": changes})
    add, extra = sorted(set(want) - set(have)), sorted(set(have) - set(want))
    if not (add or update or extra):
        return {}
    return {"add": add, "update": update, "blocked": [], "extra": extra}
