"""Racks at their real size: which of them overlap, the row a rack stands in,
and a row lined up side by side.

Plain geometry, without Django. ``frontend/src/components/floorplan/
rack-rows.ts`` is its twin, because the editor works on a draft;
``rack-rows.cases.json`` beside it holds the cases both test suites run.
Change both together.

Coordinates are cells of the plan, y down. A tile's ``x, y, w, h`` is its
stored rectangle, at its nearest quarter turn (floorplan/tile-pose.ts); its
front faces up the plan at 0 degrees, clockwise. That rectangle is the rack's
frame; cable managers that stand past it are its ``reach``, which counts for
the floor it takes and never moves the tile."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

#: Racks that share less than this (mm) only touch.
TOUCH_MM = 5.0
#: Fronts this near one line (mm) are in line.
FRONT_MM = 150.0
#: Turns within this (degrees) face the same way.
TURN_DEG = 2.0
#: Neighbours with a gap under this (cells) stand in one row.
GAP_CELLS = 0.5
#: A wall without a thickness of its own.
WALL_MM = 100.0
#: Which end of the row stays where it is.
KEEP = ("start", "middle", "end")
#: The widest gap a row takes between two racks.
GAP_MAX_MM = 2000


@dataclass
class Item:
    """A tile as the row sees it. ``size`` is its real width and depth in mm,
    or None: it then takes what its tile covers. ``reach`` is how far it goes
    past its width on its left and its right, in mm, seen from its front."""

    id: str
    x: float
    y: float
    w: float
    h: float
    deg: float = 0
    size: tuple[float, float] | None = None
    reach: tuple[float, float] = (0, 0)


@dataclass
class Wall:
    id: str
    points: list
    thickness_mm: float | None = None
    openings: list = field(default_factory=list)


def _r3(v: float) -> float:
    return math.floor(v * 1000 + 0.5) / 1000


def quarter(deg: float) -> int:
    """The quarter turn a tile is stored at: 0, 90, 180 or 270."""
    return int(math.floor(deg / 90 + 0.5) * 90) % 360


def _turn(a: float, b: float) -> float:
    return abs((a - b + 180) % 360 - 180)


def _axes(deg: float):
    """Along the row (read left to right, else top to bottom) and the way the
    front faces."""
    a = math.radians(deg % 360)
    ux, uy = math.cos(a), math.sin(a)
    f = (uy, -ux)
    along_x = quarter(deg) % 180 == 0
    if (ux if along_x else uy) < 0:
        ux, uy = -ux, -uy
    return (ux, uy), f


def _centre(t: Item):
    return t.x + t.w / 2, t.y + t.h / 2


def tile_sides(t: Item) -> tuple[float, float]:
    """Width along the front and depth of the tile as drawn, in cells."""
    return (t.h, t.w) if quarter(t.deg) % 180 else (t.w, t.h)


def real_sides(t: Item, cell: float) -> tuple[float, float]:
    """The same of the object itself; the tile's where it is not known."""
    return (t.size[0] / cell, t.size[1] / cell) if t.size else tile_sides(t)


def reach_along(t: Item, cell: float) -> tuple[float, float]:
    """The reach before and after the frame along its row, in cells. Who looks
    at a front that faces up the plan has the rack's left on the plan's
    right."""
    left, right = t.reach[0] / cell, t.reach[1] / cell
    a = math.radians(t.deg % 360)
    along_x = quarter(t.deg) % 180 == 0
    return (left, right) if (math.cos(a) if along_x else math.sin(a)) < 0 else (right, left)


def _box(c, sides, deg, reach=(0, 0)):
    u, f = _axes(deg)
    hw, hd = sides[0] / 2, sides[1] / 2
    lo, hi = -hw - reach[0], hw + reach[1]
    return [
        (c[0] + u[0] * a + f[0] * b, c[1] + u[1] * a + f[1] * b)
        for a, b in ((lo, -hd), (hi, -hd), (hi, hd), (lo, hd))
    ]


def real_box(t: Item, cell: float):
    """The floor the object takes, its reach included."""
    return _box(_centre(t), real_sides(t, cell), t.deg, reach_along(t, cell))


def tile_box(t: Item, cell: float | None = None):
    """The tile as drawn; with ``cell`` and the reach past it."""
    return _box(_centre(t), tile_sides(t), t.deg,
                reach_along(t, cell) if cell else (0, 0))


def depth(a, b) -> float:
    """How far two convex shapes reach into each other: the shortest way out.
    0 when they don't."""
    best = math.inf
    for shape in (a, b):
        n = len(shape)
        for i in range(n):
            (x1, y1), (x2, y2) = shape[i], shape[(i + 1) % n]
            nx, ny = y1 - y2, x2 - x1
            size = math.hypot(nx, ny)
            if size < 1e-9:
                continue
            nx, ny = nx / size, ny / size
            pa = [p[0] * nx + p[1] * ny for p in a]
            pb = [p[0] * nx + p[1] * ny for p in b]
            best = min(best, max(pa) - min(pb), max(pb) - min(pa))
            if best <= 0:
                return 0.0
    return 0.0 if best == math.inf else best


def _touch(cell: float) -> float:
    """The slack of a comparison, in cells: places are kept to 0.001 cell."""
    return max(TOUCH_MM / cell, 0.002)


def _bounds(shape):
    xs = [p[0] for p in shape]
    ys = [p[1] for p in shape]
    return min(xs), min(ys), max(xs), max(ys)


def _apart(a, b) -> bool:
    return a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]


def overlaps(items: list[Item], cell: float) -> list[tuple[str, str, int]]:
    """``(id, id, mm)`` for every two objects that reach into each other at
    their real size. One whose size is not known is left out."""
    slack = _touch(cell)
    rows = []
    for i, t in enumerate(items):
        if t.size:
            box = real_box(t, cell)
            rows.append((_bounds(box), i, box))
    rows.sort(key=lambda r: (r[0][0], r[1]))
    out, near = [], []
    for row in rows:
        near = [o for o in near if o[0][2] > row[0][0]]
        for o in near:
            if _apart(o[0], row[0]):
                continue
            d = depth(o[2], row[2])
            if d > slack:
                a, b = sorted((o[1], row[1]))
                out.append((a, b, math.floor(d * cell + 0.5)))
        near.append(row)
    return [(items[a].id, items[b].id, mm) for a, b, mm in sorted(out)]


def row_of(anchor: Item, items: list[Item], cell: float) -> list[Item]:
    """The row ``anchor`` stands in, in order along it: the same direction,
    fronts in line, a gap under half a cell. At the tile's size or at the real
    one, because a plan drawn in cells has its fronts in line only there."""
    along, face = _axes(anchor.deg)

    def fronts(t):
        c = _centre(t)
        at = c[0] * face[0] + c[1] * face[1]
        return at + tile_sides(t)[1] / 2, at + real_sides(t, cell)[1] / 2

    def spans(t):
        c = _centre(t)
        at = c[0] * along[0] + c[1] * along[1]
        tile, real = tile_sides(t)[0] / 2, real_sides(t, cell)[0] / 2
        lo, hi = reach_along(t, cell)
        return at - max(tile, real + lo), at + max(tile, real + hi), at

    mine = fronts(anchor)
    line = []
    for i, t in enumerate(items):
        if t.id == anchor.id:
            line.append((spans(t), i, t))
        elif _turn(t.deg, anchor.deg) <= TURN_DEG and any(
            abs(a - b) * cell <= FRONT_MM for a, b in zip(fronts(t), mine, strict=True)
        ):
            line.append((spans(t), i, t))
    line.sort(key=lambda r: (r[0][2], r[1]))
    at = next(k for k, r in enumerate(line) if r[2].id == anchor.id)
    lo = hi = at
    edge = line[at][0][1]
    while hi + 1 < len(line) and line[hi + 1][0][0] - edge < GAP_CELLS:
        hi += 1
        edge = max(edge, line[hi][0][1])
    edge = line[at][0][0]
    while lo > 0 and edge - line[lo - 1][0][1] < GAP_CELLS:
        lo -= 1
        edge = min(edge, line[lo][0][0])
    return [r[2] for r in line[lo:hi + 1]]


def same_way(items: list[Item]) -> bool:
    """Whether all of them face the same way: only then are they a row."""
    return all(_turn(t.deg, items[0].deg) <= TURN_DEG for t in items)


def line_up(items: list[Item], cell: float, keep="start", gap_mm: float = 0) -> list[Item]:
    """``items`` side by side at their real size, in the order they stand,
    fronts in line with the one that stays, and the floor each reaches over
    left free. Returns them in that order."""
    if not items:
        return []
    along, face = _axes(items[0].deg)

    def at(t):
        c = _centre(t)
        return c[0] * along[0] + c[1] * along[1]

    row = sorted(items, key=at)
    ref = {"start": row[0], "end": row[-1]}.get(keep, row[(len(row) - 1) // 2])
    along, face = _axes(ref.deg)
    c = _centre(ref)
    front = c[0] * face[0] + c[1] * face[1] + tile_sides(ref)[1] / 2
    sides = [real_sides(t, cell) for t in row]
    reach = [reach_along(t, cell) for t in row]
    # What lies between a frame and the next one.
    gaps = [a[1] + gap_mm / cell + b[0] for a, b in zip(reach, reach[1:], strict=False)]
    total = sum(s[0] for s in sides) + sum(gaps)
    first = at(row[0]) - tile_sides(row[0])[0] / 2
    last = at(row[-1]) + tile_sides(row[-1])[0] / 2
    pos = {"start": first, "end": last - total}.get(keep, (first + last - total) / 2)
    flat = quarter(ref.deg) % 180 == 0
    out = []
    for t, (w, d), gap in zip(row, sides, [*gaps, 0], strict=True):
        s, f = pos + w / 2, front - d / 2
        cx, cy = along[0] * s + face[0] * f, along[1] * s + face[1] * f
        bw, bh = (w, d) if flat else (d, w)
        out.append(Item(
            t.id, _r3(cx - bw / 2), _r3(cy - bh / 2), _r3(bw), _r3(bh), ref.deg, t.size, t.reach,
        ))
        pos += w + gap
    return out


def moved(before: Item, after: Item) -> bool:
    """Whether a tile's place, size or turn changes, past rounding."""
    return before.deg != after.deg or any(
        abs(getattr(before, k) - getattr(after, k)) > 0.0015 for k in ("x", "y", "w", "h")
    )


def _wall_parts(wall: Wall, cell: float):
    """``(kind, shape)`` of a wall: its solid stretches, its doorways, and the
    floor a door's leaf sweeps."""
    half = (wall.thickness_mm or WALL_MM) / cell / 2
    for seg in range(len(wall.points) - 1):
        (ax, ay), (bx, by) = wall.points[seg][:2], wall.points[seg + 1][:2]
        size = math.hypot(bx - ax, by - ay)
        if size < 1e-9:
            continue
        ux, uy = (bx - ax) / size, (by - ay) / size

        def strip(a, b, ax=ax, ay=ay, ux=ux, uy=uy):
            return [
                (ax + ux * s - uy * n, ay + uy * s + ux * n)
                for s, n in ((a, -half), (b, -half), (b, half), (a, half))
            ]

        at = 0.0
        spans = sorted(
            (o for o in wall.openings if o.get("seg") == seg), key=lambda o: o["from"]
        )
        for o in spans:
            a, b = o["from"], o["to"]
            if a > at:
                yield "wall", strip(at, a)
            yield "door", strip(a, b)
            if o.get("hinge") and o.get("side"):
                hinge, jamb = (a, b) if o["hinge"] == "start" else (b, a)
                w = b - a
                # Left of the wall's direction, on a plan with y down.
                n = -w if o["side"] == "left" else w
                # A quarter circle, as a shape with straight sides.
                leaf = [(hinge, 0.0), (jamb, 0.0)]
                for deg in (30, 60, 90):
                    r = math.radians(deg)
                    leaf.append((hinge + (jamb - hinge) * math.cos(r), n * math.sin(r)))
                yield "door", [(ax + ux * s - uy * m, ay + uy * s + ux * m) for s, m in leaf]
            at = max(at, b)
        if at < size:
            yield "wall", strip(at, size)


def in_the_way(before: list[Item], after: list[Item], others: list[Item], walls: list[Wall],
               cell: float, grid: tuple[float, float]) -> list[dict]:
    """What the new places ``after`` of ``before`` would run into, as
    ``{"kind", "id", "tile"}``: another ``tile``, a ``wall``, a ``door`` or the
    plan's ``edge`` (no id). Each once, with the first of the row that meets
    it. What a tile already stood in as far is left out. The edge is where a
    tile can be stored, so only the frame counts for it."""
    slack = _touch(cell)
    was = {t.id: (tile_box(t, cell), real_box(t, cell)) for t in before}
    solid = []
    for t in others:
        box = real_box(t, cell)
        solid.append(("tile", t.id, box, _bounds(box)))
    for wall in walls:
        for kind, shape in _wall_parts(wall, cell):
            solid.append((kind, wall.id, shape, _bounds(shape)))
    out, seen = [], set()

    def add(kind, oid, tile):
        if (kind, oid) not in seen:
            seen.add((kind, oid))
            out.append({"kind": kind, "id": oid, "tile": tile})

    for t in after:
        b = _bounds(tile_box(t))
        box = tile_box(t, cell)
        stored = (t.x, t.y, t.x + t.w, t.y + t.h)
        if min(b[0], b[1], stored[0], stored[1]) < -slack \
                or max(b[2], stored[2]) > grid[0] + slack \
                or max(b[3], stored[3]) > grid[1] + slack:
            add("edge", None, t.id)
        b = _bounds(box)
        for kind, oid, shape, sb in solid:
            if (kind, oid) in seen or _apart(b, sb):
                continue
            d = depth(box, shape)
            if d <= slack:
                continue
            if t.id in was and d <= max(depth(s, shape) for s in was[t.id]) + slack:
                continue
            add(kind, oid, t.id)
    return out
