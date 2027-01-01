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


def cells(mm: float, cell_mm: float) -> float:
    """A side in cells of the plan, as a tile stores it."""
    v = min(MAX_CELLS, max(MIN_CELLS, mm / (cell_mm or 600)))
    return math.floor(v * 1000 + 0.5) / 1000


def stands_anywhere(tile) -> bool:
    """Whether a tile may stand off the cells of a grid plan: a rack or a
    cabinet does, because a real one doesn't follow the floor's tiles."""
    return bool(tile.rack_id or tile.cabinet_id)
