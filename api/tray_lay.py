"""Where each cable lies in a cable tray that has lanes: seen from the tray's
end, in millimetres from its left side and up from its floor.

The twin of ``frontend/src/components/floorplan/tray-lanes.ts``, which draws
the editor while lanes are dragged; both are tested with the same cases
(``tray-lanes.cases.json``). Pure: no Django, no memory, and the same input
always gives the same places.

A lane is ``{"id", "name", "width_mm", "takes": ["power", ...], "tag",
"lay": "side"|"round"|"loose", "bundle_size", "optional", "bundles":
[{"id", "name", "fill"}]}``; a cable ``{"id", "kind", "diameter_mm",
"tags"}``, in the order they lie; a placing by hand ``{"cable", "tray",
"lane", "bundle"}``, ``tray`` None for the whole run.
"""
from __future__ import annotations

import math

#: Air between two cables, and around the cables of a bundle and each bundle.
GAP_MM = 0.25
STRAP_MM = 0.4
APART_MM = 2.0
#: A lane that takes its share of the width gets at least this.
MIN_LANE_MM = 20.0
#: How many places a cable of a loose pile tries.
TRIES = 14

#: Usual diameters where neither the cable nor its type has one: a Cat 6A
#: cord, a two-fibre cord, a C13 cord. As the 3D room draws them.
USUAL_MM = {"power": 8.0, "copper": 6.1, "fiber": 4.0}


def kind_of(cable_type: str | None) -> str:
    """``power``, ``copper`` or ``fiber`` of a cable's medium."""
    t = (cable_type or "").lower()
    if "power" in t:
        return "power"
    marks = ("smf", "mmf", "fib", "aoc", "os1", "os2", "om1", "om2", "om3", "om4", "om5")
    return "fiber" if any(m in t for m in marks) else "copper"


# ── which lane, which bundle ────────────────────────────────────────────────


def lanes_on(lanes: list[dict], listed: list[dict] | None) -> list[dict]:
    """The run's lanes one tray has, in the run's order, each with its width
    there: those it lists, or without a list every lane that is on the whole
    run."""
    if not listed:
        return [x for x in lanes if not x.get("optional")]
    own = {x["id"]: x.get("width_mm") for x in listed}
    return [{**x, "width_mm": own[x["id"]]} for x in lanes if x["id"] in own]


def lane_for(cable: dict, lanes: list[dict]) -> dict | None:
    """The lane a cable goes into by itself: the one that takes a tag it has,
    then its kind, then all others, else the last."""
    tags = cable.get("tags") or ()
    for lane in lanes:
        if lane.get("tag") and lane["tag"] in tags:
            return lane
    for want in (cable["kind"], "others"):
        for lane in lanes:
            if want in (lane.get("takes") or ()):
                return lane
    return lanes[-1] if lanes else None


def bundle_up(lane: dict, cables: list[str], hand: dict[str, str]) -> list[dict]:
    """A lane's bundles: the kept ones first (``hand`` says who is in which),
    those with ``fill`` filled up, then new ones of ``bundle_size``."""
    size = lane.get("bundle_size") or 24
    kept = lane.get("bundles") or []
    out = [
        {"number": n, "id": b["id"], "name": b.get("name") or "", "cables": []}
        for n, b in enumerate(kept, 1)
    ]
    by_id = {b["id"]: b for b in out}
    rest = []
    for c in cables:
        if hand.get(c) in by_id:
            by_id[hand[c]]["cables"].append(c)
        else:
            rest.append(c)
    for b, stored in zip(out, kept, strict=True):
        if stored.get("fill") and rest:
            room = max(0, size - len(b["cables"]))
            b["cables"] += rest[:room]
            rest = rest[room:]
    for at in range(0, len(rest), size):
        out.append({"number": len(out) + 1, "id": None, "name": "",
                    "cables": rest[at:at + size]})
    return out


def arrange(
    lanes: list[dict], trays: list[dict], cables: list[dict], placed: list[dict]
) -> dict[str, dict[str, list[dict]]]:
    """``{tray: {lane: [bundle, ...]}}`` for a run. A lane that doesn't bundle
    has one entry with all its cables. A bundle holds the same cables along
    the whole run, less those that have turned off."""
    whole = {p["cable"]: p for p in placed if not p.get("tray")}
    here = {(p["tray"], p["cable"]): p for p in placed if p.get("tray")}
    order = {c["id"]: n for n, c in enumerate(cables)}
    by_id = {c["id"]: c for c in cables}
    bundles = {x["id"]: {b["id"] for b in x.get("bundles") or []} for x in lanes}

    put: dict[str, dict[str, list[tuple[str, str | None]]]] = {}
    members: dict[str, set[str]] = {x["id"]: set() for x in lanes}
    for tray in trays:
        there = lanes_on(lanes, tray.get("lanes"))
        ids = {x["id"] for x in there}
        put[tray["id"]] = rows = {x["id"]: [] for x in there}
        if not there:
            continue
        for c in sorted((c for c in tray["cables"] if c in order), key=order.get):
            hand = here.get((tray["id"], c)) or whole.get(c)
            lane = hand["lane"] if hand and hand.get("lane") in ids else None
            only = None
            if lane is None:
                lane = lane_for(by_id[c], there)["id"]
            elif (tray["id"], c) in here and hand.get("bundle") in bundles[lane]:
                only = hand["bundle"]
            rows[lane].append((c, only))
            members[lane].add(c)

    made: dict[str, list[dict]] = {}
    for lane in lanes:
        if lane["lay"] == "round":
            hand = {
                c: p["bundle"] for c, p in whole.items()
                if p.get("lane") == lane["id"] and p.get("bundle")
            }
            made[lane["id"]] = bundle_up(
                lane, sorted(members[lane["id"]], key=order.get), hand)

    out: dict[str, dict[str, list[dict]]] = {}
    for tray, rows in put.items():
        out[tray] = {}
        for lane, got in rows.items():
            if lane not in made:
                out[tray][lane] = [
                    {"number": 0, "id": None, "name": "", "cables": [c for c, _ in got]}
                ] if got else []
                continue
            own = {c: b for c, b in got if b}
            on = {c for c, _ in got}
            out[tray][lane] = [
                b for b in (
                    {**b, "cables": [
                        *(c for c in b["cables"] if c in on and c not in own),
                        *(c for c, only in own.items() if only == b["id"]),
                    ]}
                    for b in made[lane]
                ) if b["cables"]
            ]
    return out


# ── the places ──────────────────────────────────────────────────────────────


def widths(total: float, lanes: list[dict], needs: list[float]) -> list[float]:
    """Each lane's width on a tray ``total`` wide. Widths that add up to it
    stay as they are; else every lane keeps its share, but not less than its
    widest cable or bundle needs while the tray has room."""
    if not lanes:
        return []
    given = [x.get("width_mm") for x in lanes]
    known = [w for w in given if w]
    if not known:
        share = [1.0] * len(given)
    else:
        each = 0.0
        if len(known) < len(given):
            each = (total - sum(known)) / (len(given) - len(known))
            if each < MIN_LANE_MM:
                each = sum(known) / len(known)
        share = [float(w or each) for w in given]
        if len(known) == len(given) and abs(sum(share) - total) < 0.5:
            return share
    held: dict[int, float] = {}
    while True:
        left = total - sum(held.values())
        parts = sum(s for i, s in enumerate(share) if i not in held)
        out = [held[i] if i in held else s * left / parts for i, s in enumerate(share)]
        short = [i for i, w in enumerate(out) if i not in held and w < needs[i] - 1e-9]
        if not short or sum(needs[i] for i in {*held, *short}) >= total \
                or len(held) + len(short) == len(share):
            return out
        held.update({i: needs[i] for i in short})


def _ring(count: int) -> list[tuple[int, int, int]]:
    """The nearest ``count`` places of a round cluster: ``(steps², across,
    up)``, ``across`` in half steps."""
    k = 0
    while 3 * k * (k + 1) + 1 < count:
        k += 1
    # No nearer place has a step further out than this.
    k = k * 116 // 100 + 1
    spots = [
        (a * a + a * b + b * b, 2 * a + b, b)
        for a in range(-k, k + 1) for b in range(-k, k + 1)
    ]
    return sorted(spots)[:count]


def ring_radius(diameters: list[float]) -> float:
    """How big a bundle of these is, its strap included."""
    if not diameters:
        return 0.0
    pitch = max(diameters) + GAP_MM
    return math.sqrt(_ring(len(diameters))[-1][0]) * pitch + max(diameters) / 2 + STRAP_MM


def _seed(text: str) -> int:
    h = 0x811C9DC5
    for ch in text:
        h = ((h ^ ord(ch)) * 0x01000193) & 0xFFFFFFFF
    return h % 2147483646 + 1


def place(width: float, lay: str, groups: list[list[tuple[str, float]]]):
    """``(cables, rings)`` of one lane: ``(id, x, y, r)`` each and ``(group,
    x, y, r)``, from the lane's left side and floor."""
    put: list[tuple[str, float, float, float]] = []
    rings: list[tuple[int, float, float, float]] = []
    if lay == "round":
        at = base = row = 0.0
        for n, group in enumerate(groups):
            if not group:
                continue
            sizes = [d for _c, d in group]
            pitch = max(sizes) + GAP_MM
            r = ring_radius(sizes)
            if at + 2 * r > width and at > 0:
                at, base, row = 0.0, base + row, 0.0
            for (c, d), (_n2, across, up) in zip(group, _ring(len(group)), strict=True):
                put.append((c, at + r + across * pitch / 2,
                            base + r + up * pitch * math.sqrt(3) / 2, d / 2))
            rings.append((n, at + r, base + r, r))
            at += 2 * r + APART_MM
            row = max(row, 2 * r)
        return put, rings
    cables = [c for g in groups for c in g]
    if lay == "loose":
        step = max((d for _c, d in cables), default=1.0)
        columns: dict[int, list[tuple[float, float, float]]] = {}
        for c, d in cables:
            r = d / 2
            seed = _seed(c)
            best = None
            for _ in range(TRIES):
                seed = seed * 16807 % 2147483647
                x = r + seed / 2147483647 * max(0.0, width - d)
                y = r
                col = math.floor(x / step)
                for k in (col - 1, col, col + 1):
                    for px, py, pr in columns.get(k, ()):
                        dx, s = abs(px - x), pr + r
                        if dx < s - 0.001:
                            y = max(y, py + math.sqrt(s * s - dx * dx))
                if best is None or y < best[1]:
                    best = (x, y)
            put.append((c, best[0], best[1], r))
            columns.setdefault(math.floor(best[0] / step), []).append((best[0], best[1], r))
        return put, rings
    x = base = top = 0.0
    for c, d in cables:
        if x + d > width and x > 0:
            x, base = 0.0, top
        put.append((c, x + d / 2, base + d / 2, d / 2))
        x += d + GAP_MM
        top = max(top, base + d + GAP_MM)
    return put, rings


def section(
    width: float, height: float, lanes: list[dict],
    held: dict[str, list[dict]], cables: dict[str, dict],
) -> list[dict]:
    """A tray from its end: per lane its ``x`` and ``width``, how ``full`` it
    is (percent of its area), ``high`` the cables lie, ``too_full`` when that
    is over the sides, the ``cables`` ``(id, x, y, r)`` and the bundles'
    ``rings`` with ``number``, ``id`` and ``name``."""
    groups = {
        x["id"]: [[(c, cables[c]["diameter_mm"]) for c in b["cables"]]
                  for b in held.get(x["id"], [])]
        for x in lanes
    }
    needs = []
    for x in lanes:
        if x["lay"] == "round":
            needs.append(max(
                (2 * ring_radius([d for _c, d in g]) for g in groups[x["id"]]), default=0.0))
        else:
            needs.append(max((d for g in groups[x["id"]] for _c, d in g), default=0.0))
    out = []
    left = 0.0
    for lane, w in zip(lanes, widths(width, lanes, needs), strict=True):
        put, rings = place(w, lane["lay"], groups[lane["id"]])
        area = sum(math.pi * r * r for _c, _x, _y, r in put)
        high = max((y + r for _c, _x, y, r in put), default=0.0)
        out.append({
            "lane": lane["id"], "x": left, "width": w,
            "full": 100 * area / (w * height) if w * height else 0.0,
            "high": high, "too_full": high > height + 0.01,
            "cables": [(c, left + x, y, r) for c, x, y, r in put],
            "rings": [
                {**{k: held[lane["id"]][n][k] for k in ("number", "id", "name")},
                 "x": left + x, "y": y, "r": r}
                for n, x, y, r in rings
            ],
        })
        left += w
    return out
