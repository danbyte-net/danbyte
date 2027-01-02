"""Wiring ducts on a cabinet's mounting plate.

A duct is placed by its top-left corner (``x_mm``, ``y_mm``), measured from
the plate's top-left corner. ``length_mm`` runs along its ``orientation`` and
``width_mm`` across it; ``depth_mm`` is how far it stands out from the plate.

Like DIN rails (``api.din``) ducts have no endpoint of their own: they are
written as a whole set through their cabinet (``ducts``) or cabinet type
(``duct_templates``), checked here as a set, and recorded on the parent's
change log. A duct lies on the plate and over no rail and no device. Ducts may
cross and meet; two that run the same way may not overlap.
"""
from __future__ import annotations

from decimal import Decimal

from rest_framework.exceptions import ValidationError

from . import din
from .din import mm

DUCT_FIELDS = ("label", "orientation", "x_mm", "y_mm", "length_mm", "width_mm", "depth_mm",
               "slotted", "lid")
#: What an item sent without one of these gets (the model's defaults).
DUCT_DEFAULTS = {"orientation": "horizontal", "width_mm": Decimal(40), "depth_mm": Decimal(60),
                 "slotted": True, "lid": True}


def as_dict(duct) -> dict:
    return {f: getattr(duct, f) for f in DUCT_FIELDS}


def rows(ducts) -> list[dict]:
    return [{"id": d.id, **as_dict(d)} for d in ducts]


def rect(duct: dict) -> tuple:
    """``(left, top, right, bottom)`` of the duct on the plate."""
    across = duct["orientation"] == "horizontal"
    w, h = (duct["length_mm"], duct["width_mm"]) if across \
        else (duct["width_mm"], duct["length_mm"])
    return duct["x_mm"], duct["y_mm"], duct["x_mm"] + w, duct["y_mm"] + h


def _overlap(a: tuple, b: tuple) -> bool:
    """Rectangles that only touch do not overlap."""
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def _rail_rect(rail: dict) -> tuple:
    (left, right), (top, bottom) = din.span(rail), din.band(rail)
    return left, top, right, bottom


def size_of(device_type) -> dict:
    return {f: getattr(device_type, f, None) for f in ("width_mm", "height_mm", "din_rail_mm")}


def body(rail: dict, offset, size: dict) -> tuple | None:
    """The rectangle a device takes on the plate; None without a size."""
    width, height = size["width_mm"], size["height_mm"]
    if offset is None or not width or not height:
        return None
    at = size["din_rail_mm"] if size["din_rail_mm"] is not None else Decimal(height) / 2
    left, top = rail["x_mm"] + offset, rail["y_mm"] - at
    return left, top, left + width, top + height


def bodies(cabinet, rails: list[dict]) -> list[tuple]:
    """``(name, rectangle)`` of the devices on the cabinet's rails, with the
    rails where ``rails`` puts them (a kept rail by its id)."""
    from .models import Device

    by_id = {r["id"]: r for r in rails if r.get("id")}
    out = []
    for d in Device.objects.filter(din_rail__cabinet=cabinet).select_related("device_type"):
        rail = by_id.get(d.din_rail_id)
        box = body(rail, d.din_offset_mm, size_of(d.device_type)) if rail else None
        if box:
            out.append((d.name, box))
    return out


def duct_errors(ducts: list[dict], width, height, depth=None, *, rails=(), bodies=()) -> list[dict]:
    """Field errors per duct (``{}`` for one that is fine), in input order."""
    errors: list[dict] = [{} for _ in ducts]
    seen: set[str] = set()
    for i, d in enumerate(ducts):
        def add(field, message, err=errors[i]):
            err.setdefault(field, []).append(message)

        if d["label"] in seen:
            add("label", "Another duct has this label.")
        seen.add(d["label"])
        across = d["orientation"] == "horizontal"
        box = rect(d)
        if box[2] > width:
            add("length_mm" if across else "x_mm",
                f"Runs past the plate's right edge ({mm(width)} mm).")
        if box[3] > height:
            add("y_mm" if across else "length_mm",
                f"Runs past the plate's bottom edge ({mm(height)} mm).")
        if depth is not None and d["depth_mm"] > depth:
            add("depth_mm", f"Deeper than the cabinet ({mm(depth)} mm).")
        where = "y_mm" if across else "x_mm"
        for o in ducts[:i]:
            if o["orientation"] == d["orientation"] and _overlap(box, rect(o)):
                add(where, f"Overlaps duct {o['label']}.")
                break
        hit = next((r["label"] for r in rails if _overlap(box, _rail_rect(r))), None)
        if hit is not None:
            add(where, f"Lies over rail {hit}.")
            continue
        hit = next((name for name, b in bodies if _overlap(box, b)), None)
        if hit is not None:
            add(where, f"Lies over {hit}.")
    return errors


def _axis(duct: dict, field: str) -> str:
    """Which size of the cabinet an error on ``field`` is about."""
    if field == "depth_mm":
        return "outer_depth_mm"
    if field == "length_mm":
        field = "x_mm" if duct["orientation"] == "horizontal" else "y_mm"
    return "inner_width_mm" if field == "x_mm" else "inner_height_mm"


def check(ducts: list[dict], width, height, depth, *, rails, bodies=(), key=None,
          rails_key=None) -> None:
    """Refuse ducts that do not fit. With ``key`` the ducts were sent, and
    take their errors by position. Otherwise they are stored ones, not the
    caller's to fix: a clash goes to the sent rail that caused it
    (``rails_key``), the rest to the size that no longer fits."""
    if key is not None:
        errors = duct_errors(ducts, width, height, depth, rails=rails, bodies=bodies)
        if any(errors):
            raise ValidationError({key: din.by_position(errors)})
        return
    if rails_key is not None:
        on_rails = [{} for _ in rails]
        for i, r in enumerate(rails):
            hit = next((d["label"] for d in ducts if _overlap(_rail_rect(r), rect(d))), None)
            if hit is not None:
                on_rails[i]["y_mm"] = [f"Lies over duct {hit}."]
        if any(on_rails):
            raise ValidationError({rails_key: din.by_position(on_rails)})
        over = [f"{name} would lie over duct {d['label']}."
                for d in ducts for name, b in bodies if _overlap(b, rect(d))]
        if over:
            raise ValidationError({rails_key: over[:5]})
    out: dict[str, list[str]] = {}
    for d, err in zip(ducts, duct_errors(ducts, width, height, depth), strict=True):
        for field, messages in err.items():
            out.setdefault(_axis(d, field), []).extend(
                f"Duct {d['label']}: {m}" for m in messages)
    if out:
        raise ValidationError(out)


def summary(d: dict) -> str:
    """One duct as one line of the change log."""
    return (f"{d['label']}: {d['orientation']} at {mm(d['x_mm'])}, {mm(d['y_mm'])} mm, "
            f"{mm(d['length_mm'])} mm long, {mm(d['width_mm'])} x {mm(d['depth_mm'])} mm, "
            f"{'slotted' if d['slotted'] else 'solid'}, {'lid' if d['lid'] else 'no lid'}")


def summaries(ducts) -> list[str]:
    return sorted(summary(as_dict(d)) for d in ducts)


def save(parent, name: str, items: list[dict], *, log: bool = True) -> None:
    """Make the parent's ducts (``name``: ``ducts`` or ``duct_templates``)
    exactly ``items`` and record the change on the parent."""
    from audit.bulk import log_rail_change

    manager = getattr(parent, name)
    old = summaries(manager.all())
    din.save_rails(manager, items, DUCT_FIELDS)
    if log:
        log_rail_change(parent, old, summaries(manager.all()), key="ducts")


# ── a cabinet against its type ───────────────────────────────────────────────

def diff_from_type(cabinet, rails: list[dict]) -> dict:
    """The ducts half of ``din.diff_cabinet_from_type``, with the rails where
    a sync would leave them. A duct that would come to lie over a device is
    *blocked*, with the reason."""
    have = {d.label: d for d in cabinet.ducts.all()}
    want = {t.label: t for t in cabinet.cabinet_type.duct_templates.all()}
    if not have and not want:
        return {}
    devices = bodies(cabinet, rails) if want else []
    add, update, blocked = [], [], []
    for label in sorted(want):
        changes = {} if label not in have else {
            f: {"cabinet": getattr(have[label], f), "type": getattr(want[label], f)}
            for f in DUCT_FIELDS[1:] if getattr(have[label], f) != getattr(want[label], f)
        }
        if label in have and not changes:
            continue
        box = rect(as_dict(want[label]))
        hit = next((name for name, b in devices if _overlap(box, b)), None)
        if hit is not None:
            blocked.append({"label": label, "changes": changes, "reason": f"Lies over {hit}."})
        elif label in have:
            update.append({"label": label, "changes": changes})
        else:
            add.append(label)
    extra = sorted(set(have) - set(want))
    if not (add or update or blocked or extra):
        return {}
    return {"add": add, "update": update, "blocked": blocked, "extra": extra}


# ── devices beside ducts ─────────────────────────────────────────────────────

def beside(rail, size: dict) -> list[tuple]:
    """``(duct, start, end)``: the stretches of a rail that a device of this
    size can't use, because a duct is in the way of its body."""
    r = din.as_dict(rail)
    box = body(r, Decimal(0), size)
    if box is None:
        return []
    out = []
    for d in rail.cabinet.ducts.all():
        left, top, right, bottom = rect(as_dict(d))
        if top < box[3] and box[1] < bottom:
            start = max(left - r["x_mm"], Decimal(0))
            end = min(right - r["x_mm"], r["length_mm"])
            if start < end:
                out.append((d, start, end))
    return out


def over(ducts: list[dict], rail, offset, size: dict) -> str | None:
    """The label of a duct a device at ``offset`` on ``rail`` lies over."""
    box = body(din.as_dict(rail), offset, size)
    if box is None:
        return None
    return next((d["label"] for d in ducts if _overlap(box, rect(d))), None)


def check_type_change(device_type, size: dict) -> None:
    """Refuse a new body size of a device type that puts one of its devices
    over a duct. In a transaction it locks as ``din.check_type_change``."""
    from django.db import connection

    from .models import CabinetDuct, Device, DinRail

    if device_type.pk is None:
        return
    locking = connection.in_atomic_block
    if locking:
        type(device_type).objects.select_for_update().filter(pk=device_type.pk).exists()
    mounted = Device.objects.filter(device_type=device_type, din_rail__isnull=False)
    if locking:
        rails = set(mounted.values_list("din_rail_id", flat=True))
        list(DinRail.objects.select_for_update().filter(pk__in=rails).order_by("pk"))
    ducts: dict = {}
    for d in CabinetDuct.objects.filter(
            cabinet__in=mounted.order_by().values("din_rail__cabinet")):
        ducts.setdefault(d.cabinet_id, []).append(as_dict(d))
    if not ducts:
        return
    for dev in mounted.select_related("din_rail__cabinet"):
        rail = dev.din_rail
        now = ducts.get(rail.cabinet_id, [])
        hit = over(now, rail, dev.din_offset_mm, size)
        if hit is None or over(now, rail, dev.din_offset_mm, size_of(device_type)) == hit:
            continue
        field = "width_mm" if size["width_mm"] != device_type.width_mm else "height_mm"
        raise ValidationError({field: [
            f"{dev.name} would lie over duct {hit} in {rail.cabinet.name}."]})
