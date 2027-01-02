"""The real size of a rack, a cabinet or a device on a floor plan: its own
outer size, else its type's. The one place that answers it for the plan's
tiles, the 3D room, the printed sheets and the checks of a save.

A side nobody recorded is None. The 3D room draws an assumed size then; that
is not a fact, so such an object keeps its cell on the plan."""
from __future__ import annotations

import math

#: The smallest and largest side a tile takes at real size, in cells.
MIN_CELLS, MAX_CELLS = 0.05, 512.0

#: The type of a rack and of a cabinet, by link kind.
_TYPE = {"rack": "rack_type", "cabinet": "cabinet_type"}


def outer_mm(obj, field: str) -> int | None:
    """``field`` (``outer_width_mm``, ...) of a rack or cabinet: its own, else
    its type's, else None."""
    own = getattr(obj, field, None)
    if own is not None:
        return own
    for kind in _TYPE.values():
        if getattr(obj, f"{kind}_id", None):
            return getattr(getattr(obj, kind), field, None)
    return None


def size_mm(kind: str, obj) -> dict | None:
    """``{width_mm, height_mm, depth_mm}`` of a device, rack or cabinet, each
    None where unknown, or None when nothing is known. A rack has no height
    here: its units say that."""
    if kind == "device":
        return obj.size_mm
    if kind not in _TYPE:
        return None
    out = {
        "width_mm": outer_mm(obj, "outer_width_mm"),
        "height_mm": outer_mm(obj, "outer_height_mm") if kind == "cabinet" else None,
        "depth_mm": outer_mm(obj, "outer_depth_mm"),
    }
    out = {k: float(v) if v is not None else None for k, v in out.items()}
    return out if any(v is not None for v in out.values()) else None


def footprint_mm(kind: str, obj) -> tuple[float, float] | None:
    """Width along the front and depth, in mm; None unless both are known."""
    size = size_mm(kind, obj) if obj is not None else None
    if not size or not size["width_mm"] or not size["depth_mm"]:
        return None
    return size["width_mm"], size["depth_mm"]


#: Half a 0U strip across its back, in mm (the 3D room's STRIP_W_M).
_STRIP_HALF_MM = 25.0


def reach_lookups(prefix: str = "") -> list:
    """What ``reach_mm`` reads of a rack, for ``prefetch_related``; ``prefix``
    leads to the rack (``"rack__"``). The kits are prefetched, not joined: a
    plan's racks share a few, and each is a large row."""
    from django.db.models import Prefetch

    from .models import Device, RackPathway

    rows = RackPathway.objects.select_related(
        "accessory_type", "device__device_type").order_by("created_at", "id")
    return [
        f"{prefix}kit", f"{prefix}rack_type__kit",
        Prefetch(f"{prefix}pathways", queryset=rows),
        Prefetch(f"{prefix}rack_type__pathways", queryset=rows),
        Prefetch(f"{prefix}devices", to_attr="side_gear",
                 queryset=Device.objects.exclude(mount="").only("rack_id", "mount", "face")),
    ]


def reach_mm(rack, items=None, gear=None) -> dict | None:
    """``{left_mm, right_mm}``: how far a rack goes past its own width on each
    side, seen from its front. None when its width is not known.

    It is read off the places ``rack_pathways`` gives its vertical managers,
    the ones 3D draws them at (``items``: already resolved), and off the 0U
    channels of its kit that hold a device (``gear``): an empty channel takes
    no floor. The other parts of a kit stand inside the width."""
    from .rack_pathways import resolve_rack

    width = outer_mm(rack, "outer_width_mm")
    if width is None:
        return None
    if items is None:
        items = resolve_rack(
            rack, rows=list(rack.pathways.all()),
            type_rows=list(rack.rack_type.pathways.all()) if rack.rack_type_id else None,
        )
    far = {"left": 0.0, "right": 0.0}
    seats = {}
    for it in items:
        geo = it["geo"]
        if geo is None or it["orphan"]:
            continue
        if it["kind"] == "vertical" and not it["hidden"]:
            far["left"] = max(far["left"], -geo["x0"] - width / 2)
            far["right"] = max(far["right"], geo["x1"] - width / 2)
        elif it["kind"] == "channel" and it["source"] == "kit":
            # A channel inside the rack's width keeps its strip inside too.
            if abs(geo["x"]) >= width / 2:
                seats[it["key"]] = abs(geo["x"]) + _STRIP_HALF_MM - width / 2
    if seats:
        if gear is None:
            gear = getattr(rack, "side_gear", None)
        if gear is None:
            gear = rack.devices.exclude(mount="")
        for d in gear:
            side = {"side_left": "left", "side_right": "right"}.get(d.mount)
            # As the 3D room seats it: a strip with no face takes the rear one.
            for face in (d.face,) if d.face else ("rear", "front"):
                at = seats.get(f"channel:0u:{side}:{face}")
                if at is not None:
                    far[side] = max(far[side], at)
                    break
    return {f"{k}_mm": round(v, 1) for k, v in far.items()}


def reach_sides(kind: str, obj) -> tuple[float, float]:
    """``reach_mm`` as the row geometry takes it; nothing but a rack reaches
    past its size."""
    got = reach_mm(obj) if kind == "rack" and obj is not None else None
    return (got["left_mm"], got["right_mm"]) if got else (0, 0)


def cells(mm: float, cell_mm: float) -> float:
    """A side in cells of the plan, as a tile stores it."""
    v = min(MAX_CELLS, max(MIN_CELLS, mm / (cell_mm or 600)))
    return math.floor(v * 1000 + 0.5) / 1000


def stands_anywhere(tile) -> bool:
    """Whether a tile may stand off the cells of a grid plan: a rack or a
    cabinet does, because a real one doesn't follow the floor's tiles."""
    return bool(tile.rack_id or tile.cabinet_id)
