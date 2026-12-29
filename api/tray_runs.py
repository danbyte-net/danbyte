"""Which trays of a floor plan make one run, and which way each is followed.

A run is every tray that joins another, with all branches; a tray that joins
none is a run by itself. Left and right are counted from the start of the run
and carried through each joint, so a tray that was drawn the other way has
``flow`` -1: its left is the right of the way it was drawn.

Pure geometry like ``pathfinding``: points in cells, heights in mm, no Django.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .pathfinding import (
    LEVEL_JOIN_MM,
    SNAP_CELLS,
    Pt,
    _dist,
    _project_polyline,
    _segment_intersect,
)

#: Two trays side by side do not join by their ends: closer to parallel than
#: this (the sine of the angle), and further apart than this (cells).
_PARALLEL = 0.26
_BESIDE_CELLS = 0.1


@dataclass(frozen=True)
class Member:
    """A tray in its run. ``parent`` is the tray it is reached from (None at
    the start) and ``joint`` where."""

    index: int
    flow: int = 1
    parent: int | None = None
    joint: Pt | None = None


@dataclass(frozen=True)
class _Joint:
    other: int
    at: float  # along this tray, cells
    there: float  # along the other
    point: Pt


def _arcs(poly: list[Pt]) -> list[float]:
    out = [0.0]
    for a, b in zip(poly, poly[1:], strict=False):
        out.append(out[-1] + _dist(a, b))
    return out


def _beside(a: list[Pt], seg_a: int, b: list[Pt], seg_b: int, t: float, d: float) -> bool:
    """An end that comes near the middle of a tray lying alongside its own."""
    if d <= _BESIDE_CELLS or t <= 1e-6 or t >= 1 - 1e-6:
        return False
    ax, ay = a[seg_a + 1][0] - a[seg_a][0], a[seg_a + 1][1] - a[seg_a][1]
    bx, by = b[seg_b + 1][0] - b[seg_b][0], b[seg_b + 1][1] - b[seg_b][1]
    size = math.hypot(ax, ay) * math.hypot(bx, by)
    return size > 0 and abs(ax * by - ay * bx) / size < _PARALLEL


def _joints(polys: list[list[Pt]], heights: list[float] | None) -> list[list[_Joint]]:
    out: list[list[_Joint]] = [[] for _ in polys]
    arcs = [_arcs(p) for p in polys]

    def join(i: int, si: float, j: int, sj: float, p: Pt) -> None:
        out[i].append(_Joint(j, si, sj, p))
        out[j].append(_Joint(i, sj, si, p))

    for i, a in enumerate(polys):
        for j, b in enumerate(polys):
            if i == j or len(a) < 2 or len(b) < 2:
                continue
            # An end placed on another tray joins it, whatever the heights.
            for end, seg_a, s in ((a[0], 0, 0.0), (a[-1], len(a) - 2, arcs[i][-1])):
                pt, d, seg, t = _project_polyline(end, b)
                if d > SNAP_CELLS or _beside(a, seg_a, b, seg, t, d):
                    continue
                join(i, s, j, arcs[j][seg] + t * _dist(b[seg], b[seg + 1]), pt)
            if j < i or (
                heights is not None and abs(heights[i] - heights[j]) > LEVEL_JOIN_MM
            ):
                continue
            for si in range(len(a) - 1):
                for sj in range(len(b) - 1):
                    hit = _segment_intersect(a[si], a[si + 1], b[sj], b[sj + 1])
                    if hit is None:
                        continue
                    p, t, u = hit
                    join(i, arcs[i][si] + t * _dist(a[si], a[si + 1]),
                         j, arcs[j][sj] + u * _dist(b[sj], b[sj + 1]), p)
    return out


def runs(
    polys: list[list[Pt]],
    heights: list[float] | None = None,
    known: dict[int, int] | None = None,
) -> list[list[Member]]:
    """The runs of a plan's trays, each from its start outwards, nearest
    joints first. ``known`` holds the flows already recorded ({tray: 1 or
    -1}): a run starts at its first known tray and keeps that flow, else at
    its first tray as drawn. The order of ``polys`` decides what is first."""
    polys = [[(float(p[0]), float(p[1])) for p in poly] for poly in polys]
    known = known or {}
    joints = _joints(polys, heights)
    length = [_arcs(p)[-1] if p else 0.0 for p in polys]
    group = _groups(joints)
    out = []
    for members in group:
        start = next((i for i in members if i in known), members[0])
        way = [Member(start, known.get(start, 1))]
        seen = {start}
        for m in way:  # grows while it is read
            whole = length[m.index]
            back = m.flow < 0
            for x in sorted(
                joints[m.index],
                key=lambda x, w=whole, b=back: (w - x.at if b else x.at, x.other),
            ):
                if x.other in seen:
                    continue
                seen.add(x.other)
                # Away from the joint: towards the longer part of it.
                on = 1 if x.there <= length[x.other] / 2 + 1e-9 else -1
                way.append(Member(x.other, on, m.index, x.point))
        out.append(way)
    return out


def _groups(joints: list[list[_Joint]]) -> list[list[int]]:
    seen: set[int] = set()
    out = []
    for i in range(len(joints)):
        if i in seen:
            continue
        seen.add(i)
        todo, found = [i], [i]
        while todo:
            for x in joints[todo.pop()]:
                if x.other not in seen:
                    seen.add(x.other)
                    todo.append(x.other)
                    found.append(x.other)
        out.append(sorted(found))
    return out


def onward(run: list[Member], index: int) -> list[int]:
    """The tray and every tray reached through it, away from the start."""
    out = [index]
    for m in run:
        if m.parent in out and m.index not in out:
            out.append(m.index)
    return out
