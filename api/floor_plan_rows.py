"""Racks at their real size on a floor plan, through the API: what overlaps
or is drawn at another size, a tile made its real size, and a row lined up.
The geometry is ``api/rack_rows.py``; the sizes come from
``api/real_size.py``.

An object the reader may not view (#453) is neither sized nor named here: it
counts with the cells its tile covers, which the plan shows anyway."""
from __future__ import annotations

import uuid

from django.db import transaction
from rest_framework.exceptions import ValidationError

from . import rack_rows as rows
from .floor_plan_placement import HIDDEN, TileLinks, tile_link
from .mounting import wall_thickness_mm
from .real_size import cells, footprint_mm, reach_sides

#: Most tiles one call lines up or fits.
TILES_MAX = 500


class Floor:
    """A plan's tiles as ``rack_rows`` reads them, for one reader."""

    def __init__(self, plan, tiles, user, tenant):
        self.plan = plan
        self.cell = plan.cell_mm or 600
        self.tiles = {str(t.pk): t for t in tiles}
        self.links = TileLinks(user, tenant)
        self.links.prime(self.tiles.values())
        self.items = {k: self._item(k, t) for k, t in self.tiles.items()}

    def _item(self, key, t):
        kind, _pk = tile_link(t)
        size, reach = None, (0, 0)
        if kind in ("rack", "cabinet", "device") and not self.links.hidden(t):
            size = footprint_mm(kind, t.linked_object)
            reach = reach_sides(kind, t.linked_object) if size else reach
        return rows.Item(key, t.x, t.y, t.width, t.height, t.orientation, size, reach)

    def name(self, key) -> str:
        t = self.tiles[key]
        return t.label or (
            HIDDEN if self.links.hidden(t) else str(t.linked_object or "")
        ) or str(t)

    def ref(self, key) -> dict:
        return {"id": key, "name": self.name(key)}

    def is_rack(self, key) -> bool:
        t = self.tiles[key]
        return bool(t.rack_id or t.cabinet_id)

    def sizable(self, key) -> bool:
        """Racks and cabinets; on a free plan also a device."""
        return self.is_rack(key) or bool(
            self.tiles[key].device_id and self.plan.layout_mode == "free"
        )

    def solid(self, key) -> bool:
        """It takes floor: not a zone, and it does not hang."""
        t = self.tiles[key]
        return t.mount == "floor" and not (t.tile_type_id and t.tile_type.is_zone)

    def fitted(self, key):
        """The tile at its real size about its own middle, inside the plan;
        None when the size is not known."""
        t = self.items[key]
        if not t.size or not self.sizable(key):
            return None
        w, h = (cells(v, self.cell) for v in t.size)
        if rows.quarter(t.deg) % 180:
            w, h = h, w

        def put(at, old, new, most):
            return rows._r3(max(0, min(max(0, most - new), at + old / 2 - new / 2)))

        return rows.Item(
            key, put(t.x, t.w, w, self.plan.grid_width),
            put(t.y, t.h, h, self.plan.grid_height), w, h, t.deg, t.size, t.reach,
        )

    def pick(self, ids, standing=False) -> list[str]:
        """The tiles a call names, checked; ``standing`` on the floor only."""
        if not isinstance(ids, list) or not ids:
            raise ValidationError({"tiles": ["A list of tile ids."]})
        if len(ids) > TILES_MAX:
            raise ValidationError({"tiles": [f"At most {TILES_MAX} tiles."]})
        out = []
        for raw in ids:
            try:
                key = str(uuid.UUID(str(raw)))
            except ValueError:
                key = ""
            if key not in self.tiles:
                raise ValidationError({"tiles": [f"Unknown tile {raw}."]})
            if not self.sizable(key):
                raise ValidationError({"tiles": [
                    f"{self.name(key)} is not a rack or a cabinet."
                ]})
            if standing and not self.solid(key):
                raise ValidationError({"tiles": [
                    f"{self.name(key)} does not stand on the floor."
                ]})
            if key not in out:
                out.append(key)
        return out


def overlaps(floor: Floor) -> dict:
    """The racks and cabinets that overlap at their real size, and the tiles
    drawn at another size than the object they stand for."""
    racks = [floor.items[k] for k in floor.tiles if floor.is_rack(k)]
    sized = []
    for key in floor.tiles:
        to = floor.fitted(key)
        was = floor.items[key]
        if to and (abs(to.w - was.w) > 0.0015 or abs(to.h - was.h) > 0.0015):
            sized.append({
                **floor.ref(key), "width": was.w, "height": was.h,
                "real_width": to.w, "real_height": to.h,
            })
    return {
        "overlaps": [
            {"tiles": [floor.ref(a), floor.ref(b)], "overlap_mm": mm}
            for a, b, mm in rows.overlaps(racks, floor.cell)
        ],
        "other_size": sized,
    }


def _places(floor: Floor, after) -> list[dict]:
    return [
        {**floor.ref(t.id), "x": t.x, "y": t.y, "width": t.w, "height": t.h,
         "orientation": int(t.deg), "moved": rows.moved(floor.items[t.id], t)}
        for t in after
    ]


def _write(floor: Floor, after) -> None:
    for t in after:
        if not rows.moved(floor.items[t.id], t):
            continue
        tile = floor.tiles[t.id]
        tile.x, tile.y, tile.width, tile.height = t.x, t.y, t.w, t.h
        tile.orientation = int(t.deg)
        tile.save(update_fields=[
            "x", "y", "width", "height", "orientation", "updated_at",
        ])


def fit_to_size(floor: Floor, body, dry: bool) -> dict:
    """Each tile named at the real size of its object, about its own middle."""
    after = []
    for key in floor.pick(body.get("tiles")):
        to = floor.fitted(key)
        if to is None:
            raise ValidationError({"tiles": [
                f"The width and depth of {floor.name(key)} are not known."
            ]})
        after.append(to)
    if not dry:
        with transaction.atomic():
            _write(floor, after)
    return {"tiles": _places(floor, after)}


def line_up(floor: Floor, walls, body, dry: bool) -> dict:
    """A row side by side at the real sizes (``rack_rows.line_up``). One tile
    stands for the row it is in, several are the row."""
    keep = body.get("keep", "start")
    if keep not in rows.KEEP:
        raise ValidationError({"keep": [f"One of {', '.join(rows.KEEP)}."]})
    gap = body.get("gap_mm", 0)
    if isinstance(gap, bool) or not isinstance(gap, (int, float)) \
            or not 0 <= gap <= rows.GAP_MAX_MM:
        raise ValidationError({"gap_mm": [f"0 to {rows.GAP_MAX_MM} mm."]})
    picked = floor.pick(body.get("tiles"), standing=True)
    if len(picked) == 1:
        alike = floor.is_rack(picked[0])
        row = rows.row_of(floor.items[picked[0]], [
            floor.items[k] for k in floor.tiles
            if floor.sizable(k) and floor.solid(k) and floor.is_rack(k) == alike
        ], floor.cell)
    else:
        row = [floor.items[k] for k in picked]
        if not rows.same_way(row):
            raise ValidationError({"tiles": ["Pick racks that face the same way."]})
    after = rows.line_up(row, floor.cell, keep, gap)
    mine = {t.id for t in row}
    found = rows.in_the_way(
        row, after,
        [t for k, t in floor.items.items() if k not in mine and floor.solid(k)],
        [rows.Wall(str(w.pk), w.points or [], wall_thickness_mm(w, floor.plan), w.openings or [])
         for w in walls],
        floor.cell, (floor.plan.grid_width, floor.plan.grid_height),
    )
    labels = {str(w.pk): w.label for w in walls}
    out = {
        "tiles": _places(floor, after),
        "in_the_way": [
            {"kind": f["kind"], "id": f["id"], "tile": f["tile"],
             "name": floor.name(f["id"]) if f["kind"] == "tile"
             else labels.get(f["id"], "")}
            for f in found
        ],
    }
    if not dry:
        if any(f["kind"] == "edge" for f in found):
            raise ValidationError({"tiles": ["The row would leave the plan."]})
        # Tiles don't stand on each other on a grid plan (as in the editor).
        met = [f["id"] for f in found if f["kind"] == "tile"]
        if met and floor.plan.layout_mode != "free":
            raise ValidationError({"tiles": [
                f"{floor.name(met[0])} is in the way."
            ]})
        with transaction.atomic():
            _write(floor, after)
    return out
