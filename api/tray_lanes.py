"""The lanes of cable trays: read, checked and written.

Lanes belong to a run of joined trays (``tray_runs``), kept in one
``TrayLaneSet`` that every tray of the run points at. A tray stores only its
own size, the lanes it has where that is not all of them, and whether it was
drawn against the way the run is followed. ``tray_lay`` works out the places.

A run is written as a whole (:func:`write`): one call, however many trays.
Trays are changed with the rights on trays; cables the reader may not view
keep their place and are answered without a name.
"""
from __future__ import annotations

import hashlib
import math
import uuid
from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.fields import DateTimeField

from . import tray_lay
from .natural import natural_key
from .tray_runs import Member, onward, runs

#: What a tray without a recorded size is drawn as (mm).
WIDTH_MM = 200
SIDE_MM = 80

LAYS = ("side", "round", "loose")
KINDS = ("power", "copper", "fiber", "others")
MAX_LANES = 12
MAX_BUNDLES = 200
MAX_PLACED = 5000
MIN_LANE_MM = 5


# ── the lists as they are stored ────────────────────────────────────────────


def _uuid(value) -> str | None:
    try:
        return str(uuid.UUID(str(value)))
    except (TypeError, ValueError):
        return None


def _number(value, low, high):
    """A whole or part number in range, or None when it is not one."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or not low <= value <= high:
        return None
    return round(float(value), 1)


def clean_lanes(raw, tenant, user=None, had=()) -> list[dict]:
    """A run's lanes from a payload, each with an id. Refuses with one error
    object per lane, in order. A tag ``user`` may not view is unknown, but
    for the ones in the lanes it ``had``."""
    from auth_api import rbac
    from core.models import Tag

    if not isinstance(raw, list) or not all(isinstance(x, dict) for x in raw):
        raise ValidationError({"lanes": "A list of lanes."})
    if len(raw) > MAX_LANES:
        raise ValidationError({"lanes": f"At most {MAX_LANES} lanes."})
    tags = {_uuid(x.get("tag")) or x.get("tag") for x in raw if x.get("tag")}
    known = {}
    if tags:
        from django.db.models import Q

        rows = Tag.objects.filter(Q(tenant=tenant) | Q(tenant__isnull=True))
        seen = rows if user is None else rbac.restrict_queryset(
            rows, user, tenant, "tag", "view")
        kept = {x["tag"] for x in had if x.get("tag")}
        known = {str(pk): str(pk) for pk in seen.values_list("pk", flat=True)}
        known |= {str(pk): str(pk) for pk in rows.filter(pk__in=kept).values_list(
            "pk", flat=True)}
    out, errors = [], []
    ids: set[str] = set()
    names: set[str] = set()
    taken: dict[str, str] = {}
    for n, x in enumerate(raw, 1):
        bad = {}
        lid = _uuid(x.get("id")) if x.get("id") else str(uuid.uuid4())
        if lid is None or lid in ids:
            bad["id"] = "A UUID of its own."
        name = str(x.get("name") or "").strip() or f"Lane {n}"
        if len(name) > 64:
            bad["name"] = "At most 64 characters."
        elif name.casefold() in names:
            bad["name"] = f"Two lanes are called {name}."
        width = x.get("width_mm")
        if width is not None:
            width = _number(width, MIN_LANE_MM, 3000)
            if width is None:
                bad["width_mm"] = f"{MIN_LANE_MM} to 3000, or null for an equal share."
        takes = x.get("takes") or []
        if not isinstance(takes, list) or any(k not in KINDS for k in takes):
            bad["takes"] = f"A list of {', '.join(KINDS)}."
            takes = []
        for k in takes:
            if k in taken:
                bad["takes"] = f"{taken[k]} takes {k} already."
            taken[k] = name
        tag = x.get("tag") or None
        if tag is not None:
            tag = known.get(str(tag))
            if tag is None:
                bad["tag"] = "Unknown tag."
        lay = x.get("lay") or "side"
        if lay not in LAYS:
            bad["lay"] = f"One of {', '.join(LAYS)}."
        size = x.get("bundle_size", 24)
        if isinstance(size, bool) or not isinstance(size, int) or not 2 <= size <= 500:
            bad["bundle_size"] = "2 to 500."
        bundles, why = _clean_bundles(x.get("bundles") or [])
        if why:
            bad["bundles"] = why
        ids.add(lid)
        names.add(name.casefold())
        errors.append(bad)
        out.append({
            "id": lid, "name": name, "width_mm": width,
            "takes": [k for k in KINDS if k in takes], "tag": tag, "lay": lay,
            "bundle_size": size, "divider": bool(x.get("divider")),
            "optional": bool(x.get("optional")), "bundles": bundles,
        })
    if any(errors):
        raise ValidationError({"lanes": errors})
    return out


def _clean_bundles(raw) -> tuple[list[dict], str]:
    if not isinstance(raw, list) or len(raw) > MAX_BUNDLES:
        return [], f"A list of at most {MAX_BUNDLES} bundles."
    out, seen = [], set()
    for b in raw:
        bid = _uuid(b.get("id")) if isinstance(b, dict) and b.get("id") else str(uuid.uuid4())
        if not isinstance(b, dict) or bid is None or bid in seen:
            return [], "Each bundle has an id of its own."
        name = str(b.get("name") or "").strip()
        if len(name) > 64:
            return [], "A bundle's name has at most 64 characters."
        seen.add(bid)
        out.append({"id": bid, "name": name, "fill": bool(b.get("fill"))})
    return out, ""


def clean_listed(raw, lanes: list[dict]) -> list[dict]:
    """The lanes a tray says it has: ``[{"id" or "name", "width_mm"}]``.
    Simply all of the run's, each at its own width, is stored as none."""
    if raw in (None, []):
        return []
    if not isinstance(raw, list) or not all(isinstance(x, dict) for x in raw):
        raise ValidationError({"lanes": "A list of the lanes this tray has."})
    by_id = {x["id"]: x for x in lanes}
    by_name = {x["name"].casefold(): x for x in lanes}
    got: dict[str, float | None] = {}
    for x in raw:
        lane = by_id.get(str(x.get("id"))) if x.get("id") \
            else by_name.get(str(x.get("name") or "").strip().casefold())
        if lane is None:
            raise ValidationError(
                {"lanes": f"The run has no lane {x.get('name') or x.get('id') or 'without a name'}."}
            )
        if lane["id"] in got:
            raise ValidationError({"lanes": f"{lane['name']} is listed twice."})
        width = x.get("width_mm")
        if width is not None:
            width = _number(width, MIN_LANE_MM, 3000)
            if width is None:
                raise ValidationError(
                    {"lanes": f"{lane['name']}: a width of {MIN_LANE_MM} to 3000 mm, or null."}
                )
        got[lane["id"]] = width
    every = {x["id"]: x["width_mm"] for x in lanes if not x["optional"]}
    if got == every:
        return []
    return [{"id": x["id"], "width_mm": got[x["id"]]} for x in lanes if x["id"] in got]


def clean_placed(raw, lanes: list[dict], cables: set[str], trays: set[str]) -> list[dict]:
    """Cables put in a lane by hand, one per cable and tray."""
    if not isinstance(raw, list) or len(raw) > MAX_PLACED:
        raise ValidationError({"placed": f"A list of at most {MAX_PLACED}."})
    bundles = {x["id"]: {b["id"] for b in x["bundles"]} for x in lanes}
    out = {}
    for p in raw:
        if not isinstance(p, dict):
            raise ValidationError({"placed": "Each names its cable and lane."})
        cable, tray, lane = str(p.get("cable")), p.get("tray") or None, p.get("lane") or None
        if cable not in cables:
            raise ValidationError({"placed": f"Cable {cable} is not in these trays."})
        if tray is not None and str(tray) not in trays:
            raise ValidationError({"placed": f"Tray {tray} is not in this run."})
        if lane is not None and lane not in bundles:
            raise ValidationError({"placed": f"There is no lane {lane}."})
        bundle = p.get("bundle") or None
        if bundle is not None and (lane is None or bundle not in bundles[lane]):
            raise ValidationError({"placed": f"The lane has no bundle {bundle}."})
        if lane is None and tray is None:
            continue  # by itself, as without it
        out[cable, str(tray) if tray else None] = {
            "cable": cable, "tray": str(tray) if tray else None, "lane": lane, "bundle": bundle,
        }
    return list(out.values())


def tidy(lanes: list[dict], placed: list[dict]) -> tuple[list[dict], list[dict]]:
    """Without placings in a lane or bundle that is gone, and without the
    bundles nobody named or put a cable in. One that is only filled up stays
    in front of one that is kept, so that keeps its number."""
    bundles = {x["id"]: {b["id"] for b in x["bundles"]} for x in lanes}
    placed = [
        {**p, "bundle": p["bundle"] if p["bundle"] in bundles.get(p["lane"], ()) else None}
        for p in placed if p["lane"] is None or p["lane"] in bundles
    ]
    held = {p["bundle"] for p in placed if p["bundle"]}
    out = []
    for lane in lanes:
        keep: list[dict] = []
        for b in reversed(lane["bundles"]):
            if b["name"] or b["id"] in held or (b["fill"] and keep):
                keep.append(b)
        out.append({**lane, "bundles": keep[::-1]})
    return out, placed


# ── the trays of a plan, and their runs ─────────────────────────────────────


class PlanTrays:
    """A plan's trays with their runs and directions, and the cables in them
    when something asks for those."""

    def __init__(self, plan, trays=None):
        from .mounting import tray_height_mm

        self.plan = plan
        self.trays = list(
            plan.trays.select_related("lane_set").order_by("created_at", "pk")
            if trays is None else trays
        )
        heights = [tray_height_mm(t, plan) for t in self.trays]
        known = {
            i: -1 if t.lanes_reversed else 1
            for i, t in enumerate(self.trays) if t.lane_set_id
        }
        self.at = {t.pk: i for i, t in enumerate(self.trays)}
        self.runs = runs([t.points or [] for t in self.trays], heights, known)
        self.run_of: dict[int, list[Member]] = {m.index: r for r in self.runs for m in r}
        self.flow = {m.index: m.flow for r in self.runs for m in r}
        # Lanes keep their sides: a set that came into this run by a joint
        # may count from the other end than the rest of it does.
        for run in self.runs:
            turned: dict = {}
            for i in sorted(m.index for m in run):
                key = self.trays[i].lane_set_id
                if key and key not in turned:
                    turned[key] = known[i] != self.flow[i]
            for m in run:
                if turned.get(self.trays[m.index].lane_set_id):
                    self.flow[m.index] = -m.flow

    def run(self, tray) -> list:
        """The trays of this tray's run, from its start."""
        return [self.trays[m.index] for m in self.run_of[self.at[tray.pk]]]

    def onward(self, tray) -> list:
        i = self.at[tray.pk]
        return [self.trays[k] for k in onward(self.run_of[i], i)]


class RunCables:
    """The cables of some trays, in the order they lie: those that go between
    the same two places together."""

    def __init__(self, trays, user, tenant):
        from .cable_scope import viewable_cable_ids
        from .cable_types import outer_diameter
        from .models import Cable, CableTermination, FloorPlanTray

        self.in_tray: dict = {t.pk: [] for t in trays}
        for tray, cable in FloorPlanTray.cables.through.objects.filter(
            floorplantray_id__in=self.in_tray
        ).values_list("floorplantray_id", "cable_id"):
            self.in_tray[tray].append(cable)
        ids = {c for row in self.in_tray.values() for c in row}
        ends: dict = {}
        for term in CableTermination.objects.filter(cable_id__in=ids).select_related(
            *CableTermination.POINT_FIELDS
        ).order_by("end", "pk"):
            ends.setdefault(term.cable_id, []).append(
                (term.end, getattr(term.point, "device_id", None)))
        places = _places({d for row in ends.values() for _e, d in row if d}, user, tenant)
        seen = viewable_cable_ids(user, tenant, ids)

        rows = []
        for cable in Cable.objects.filter(pk__in=ids).select_related(
            "cable_type"
        ).prefetch_related("tags"):
            by_end = {"A": [], "B": []}
            for end, device in ends.get(cable.pk, ()):
                by_end[end].append(places.get(device, ("", "", False)))
            group = sorted(
                (min((natural_key(p[0]) for p in side), default=[""]) for side in by_end.values()),
            )
            rows.append((group, natural_key(str(cable)), str(cable.pk), cable, by_end))
        rows.sort(key=lambda r: r[:3])

        #: What ``tray_lay`` takes, by real id and in order.
        self.cables = []
        #: What an answer says, a hidden cable without what tells it.
        self.shown: dict[str, dict] = {}
        hidden = 0
        for _g, _l, pk, cable, by_end in rows:
            kind = tray_lay.kind_of(cable.type)
            size = outer_diameter(cable) or tray_lay.USUAL_MM[kind]
            self.cables.append({
                "id": pk, "kind": kind, "diameter_mm": size,
                "tags": [str(t.pk) for t in cable.tags.all()],
            })
            if cable.pk not in seen:
                hidden += 1
                self.shown[pk] = {
                    "id": f"hidden-{hidden}", "hidden": True, "kind": kind,
                    "diameter_mm": size, "tags": [], "label": "", "color": "",
                    "type": "", "from": "", "to": "",
                }
                continue
            names = {
                end: ", ".join(dict.fromkeys(p[1] for p in side if p[2]))
                for end, side in by_end.items()
            }
            self.shown[pk] = {
                "id": pk, "hidden": False, "kind": kind, "diameter_mm": size,
                "tags": self.cables[-1]["tags"], "label": str(cable), "color": cable.color,
                "type": cable.type, "from": names["A"], "to": names["B"],
            }

    def key(self, pk: str) -> str:
        return self.shown[pk]["id"]

    @property
    def viewable(self) -> set[str]:
        return {pk for pk, c in self.shown.items() if not c["hidden"]}


def _places(devices: set, user, tenant) -> dict:
    """``{device: (where it stands, its name, may be named)}``."""
    from auth_api import rbac

    from .models import Device

    rows = rbac.ViewableRows(user, tenant)
    rows.prime("device", devices)
    return {
        pk: (rack or cabinet or name or "", name or "", rows.may_view("device", pk))
        for pk, name, rack, cabinet in Device.objects.filter(pk__in=devices).values_list(
            "pk", "name", "rack__name", "cabinet__name")
    }


def size_of(tray) -> tuple[float, float]:
    return float(tray.width_mm or WIDTH_MM), float(tray.side_height_mm or SIDE_MM)


def arranged(trays, lanes: list[dict], placed: list[dict], cables: RunCables) -> dict:
    """``tray_lay.arrange`` of the trays that share one lane set."""
    return tray_lay.arrange(
        lanes,
        [{"id": str(t.pk), "lanes": t.lanes, "cables": [str(c) for c in cables.in_tray[t.pk]]}
         for t in trays],
        cables.cables, placed,
    )


#: The one lane a tray without lanes is laid out as, for its layout.
ONE_LANE = {
    "id": "", "name": "", "width_mm": None, "takes": ["others"], "tag": None, "lay": "side",
    "bundle_size": 24, "divider": False, "optional": False, "bundles": [],
}


def _sections(trays, cables: RunCables) -> dict:
    """``{tray pk: (its lanes, tray_lay.section)}``."""
    by_set: dict = {}
    for t in trays:
        by_set.setdefault(t.lane_set_id, []).append(t)
    by_id = {c["id"]: c for c in cables.cables}
    out = {}
    for key, some in by_set.items():
        lanes, placed = [ONE_LANE], []
        if key and some[0].lane_set.lanes:
            lanes, placed = some[0].lane_set.lanes, some[0].lane_set.placed
        held = arranged(some, lanes, placed, cables)
        for t in some:
            there = tray_lay.lanes_on(lanes, t.lanes) or [ONE_LANE]
            out[t.pk] = there, tray_lay.section(
                *size_of(t), there, held[str(t.pk)], by_id)
    return out


# ── reading ─────────────────────────────────────────────────────────────────


def version_of(trays) -> str:
    """Changes with every write to the trays or their lanes."""
    text = [f"{t.pk}{t.updated_at.isoformat()}" for t in trays]
    text += sorted({
        f"{t.lane_set_id}{t.lane_set.updated_at.isoformat()}" for t in trays if t.lane_set_id
    })
    return hashlib.sha256("|".join(text).encode()).hexdigest()[:32]


def _visible_trays(trays, user, tenant) -> set:
    from auth_api import rbac

    from .models import FloorPlanTray

    return set(rbac.restrict_queryset(
        FloorPlanTray.objects.filter(pk__in=[t.pk for t in trays]),
        user, tenant, "floorplantray", "view",
    ).values_list("pk", flat=True))


def run_data(tray, user, tenant) -> dict:
    """``GET floor-plan-trays/<id>/run/``: the run a tray belongs to."""
    plan = PlanTrays(tray.floor_plan)
    trays = plan.run(tray)
    seen = _visible_trays(trays, user, tenant)
    cables = RunCables(trays, user, tenant)
    sections = _sections(trays, cables)
    members = {plan.trays[m.index].pk: m for m in plan.run_of[plan.at[tray.pk]]}
    here = plan.trays[plan.at[tray.pk]]

    stamp = DateTimeField().to_representation
    rows = []
    for t in trays:
        if t.pk not in seen:
            continue
        m = members[t.pk]
        parent = plan.trays[m.parent].pk if m.parent is not None else None
        lanes, laid = sections[t.pk]
        rows.append({
            "id": str(t.pk), "name": t.name, "points": t.points, "level": t.level,
            "color": t.color, "width_mm": t.width_mm, "side_height_mm": t.side_height_mm,
            "capacity": t.capacity, "kind": t.kind,
            "reversed": plan.flow[m.index] < 0,
            "from": str(parent) if parent in seen else None,
            "joint": list(m.joint) if m.joint is not None else None,
            "lane_set": str(t.lane_set_id) if t.lane_set_id else None,
            "lanes": t.lanes,
            "cables": [cables.key(str(c)) for c in cables.in_tray[t.pk]],
            "fill": _fill(lanes, laid),
            "updated_at": stamp(t.updated_at),
        })
    sets = {t.lane_set_id: t.lane_set for t in trays if t.lane_set_id}
    return {
        "tray": str(here.pk),
        "floor_plan": str(tray.floor_plan_id),
        "lane_set": str(here.lane_set_id) if here.lane_set_id else None,
        "lane_sets": [
            {
                "id": str(s.pk), "name": s.name, "lanes": s.lanes,
                "placed": [
                    {**p, "cable": cables.key(p["cable"])}
                    for p in s.placed if p["cable"] in cables.shown
                ],
                "tray_count": sum(1 for t in trays if t.lane_set_id == s.pk),
            }
            for s in sets.values()
        ],
        "trays": rows,
        "hidden_tray_count": len(trays) - len(rows),
        "cables": [cables.shown[c["id"]] for c in cables.cables],
        "version": version_of(trays),
    }


def _fill(lanes, laid) -> list[dict]:
    return [
        {"id": x["id"] or None, "name": x["name"], "x_mm": round(s["x"], 1),
         "width_mm": round(s["width"], 1), "cable_count": len(s["cables"]),
         "full_percent": round(s["full"]), "high_mm": round(s["high"], 1),
         "too_full": s["too_full"]}
        for x, s in zip(lanes, laid, strict=True)
    ]


def fill_data(trays, user, tenant) -> list[dict]:
    """``GET floor-plan-trays/fill/``: how full the lanes of some trays are,
    wherever they are drawn. The same number of queries for one as for many."""
    from .models import FloorPlan, FloorPlanTray

    wanted = {t.pk for t in trays}
    plans = {
        p.pk: p for p in FloorPlan.objects.filter(pk__in={t.floor_plan_id for t in trays})
        .prefetch_related("raised_floor_areas")
    }
    drawn: dict = {pk: [] for pk in plans}
    for t in FloorPlanTray.objects.filter(floor_plan_id__in=plans).select_related(
        "lane_set"
    ).order_by("created_at", "pk"):
        drawn[t.floor_plan_id].append(t)
    runs = []
    for pk, plan in plans.items():
        whole = PlanTrays(plan, drawn[pk])
        for members in whole.runs:
            run = [whole.trays[m.index] for m in members]
            # The trays that share the lanes of one that is asked for say
            # which cables lie together in its bundles.
            sets = {t.lane_set_id for t in run if t.pk in wanted and t.lane_set_id}
            runs.append([t for t in run if t.pk in wanted or t.lane_set_id in sets])
    cables = RunCables([t for run in runs for t in run], user, tenant)
    out = []
    for run in runs:
        for pk, (lanes, laid) in _sections(run, cables).items():
            if pk in wanted:
                fill = _fill(lanes, laid)
                out.append({
                    "id": str(pk), "lanes": fill,
                    "full_percent": max(x["full_percent"] for x in fill),
                    "too_full": any(x["too_full"] for x in fill),
                })
    return out


def layout_data(tray, user, tenant) -> dict:
    """``GET floor-plan-trays/<id>/layout/``: where each cable lies in it."""
    plan = PlanTrays(tray.floor_plan)
    trays = plan.run(tray)
    tray = plan.trays[plan.at[tray.pk]]
    cables = RunCables(trays, user, tenant)
    lanes, laid = _sections(trays, cables)[tray.pk]
    by_hand = {
        p["cable"] for p in (tray.lane_set.placed if tray.lane_set_id else [])
        if p["lane"] and p["tray"] in (None, str(tray.pk))
    }
    width, side = size_of(tray)
    rows, rings = [], []
    for lane, s in zip(lanes, laid, strict=True):
        ring_of = _in_rings(s)
        for c, x, y, r in s["cables"]:
            shown = cables.shown[c]
            rows.append({
                "cable": None if shown["hidden"] else c,
                "label": shown["label"], "lane": lane["id"] or None,
                "bundle": ring_of.get(c), "x_mm": round(x, 2), "y_mm": round(y, 2),
                "diameter_mm": round(2 * r, 2),
                "by_hand": not shown["hidden"] and c in by_hand,
            })
        rings += [
            {"lane": lane["id"] or None, "number": b["number"], "id": b["id"],
             "name": b["name"], "x_mm": round(b["x"], 2), "y_mm": round(b["y"], 2),
             "diameter_mm": round(2 * b["r"], 2)}
            for b in s["rings"]
        ]
    return {
        "tray": str(tray.pk), "width_mm": width, "side_height_mm": side,
        "reversed": plan.flow[plan.at[tray.pk]] < 0,
        "lanes": _fill(lanes, laid), "cables": rows, "bundles": rings,
        "hidden_cable_count": sum(1 for r in rows if r["cable"] is None),
    }


def _in_rings(s) -> dict:
    """``{cable: number of the bundle}`` - the ring its middle is in."""
    out = {}
    for c, x, y, _r in s["cables"]:
        for b in s["rings"]:
            if math.hypot(x - b["x"], y - b["y"]) <= b["r"]:
                out[c] = b["number"]
                break
    return out


def room_data(plan, trays, user, tenant) -> dict:
    """``{tray pk: {"reversed", "lanes", "places", "bundles"}}`` for the 3D
    room, for the trays that have lanes. Reads nothing when none has."""
    if not any(t.lane_set_id for t in trays):
        return {}
    whole = PlanTrays(plan)
    laned = [t for t in whole.trays if t.lane_set_id and t.lane_set.lanes]
    if not laned:
        return {}
    cables = RunCables(laned, user, tenant)
    wanted = {t.pk for t in trays}
    out = {}
    for run in whole.runs:
        some = [whole.trays[m.index] for m in run if whole.trays[m.index] in laned]
        if not some:
            continue
        for pk, (lanes, laid) in _sections(some, cables).items():
            if pk not in wanted:
                continue
            out[pk] = {
                "reversed": whole.flow[whole.at[pk]] < 0,
                "lanes": [
                    {"id": x["id"], "name": x["name"], "x_mm": round(s["x"], 1),
                     "width_mm": round(s["width"], 1), "divider": x["divider"],
                     "too_full": s["too_full"]}
                    for x, s in zip(lanes, laid, strict=True)
                ],
                "places": {
                    c: [round(x, 2), round(y, 2)]
                    for s in laid for c, x, y, _r in s["cables"]
                    if not cables.shown[c]["hidden"]
                },
                "bundles": [
                    [round(b["x"], 2), round(b["y"], 2), round(b["r"], 2)]
                    for s in laid for b in s["rings"]
                ],
            }
    return out


# ── writing ─────────────────────────────────────────────────────────────────


def may_change(trays, user, tenant) -> None:
    from auth_api import rbac

    from .models import FloorPlanTray

    pks = {t.pk for t in trays}
    may = set(rbac.restrict_queryset(
        FloorPlanTray.objects.filter(pk__in=pks), user, tenant, "floorplantray", "change",
    ).values_list("pk", flat=True))
    if pks - may:
        n = len(pks - may)
        raise PermissionDenied(
            f"You may not change {n} of the trays this would change."
            if len(pks) > 1 else "You may not change this tray."
        )


def _locked(tray) -> PlanTrays:
    """The plan's trays, held for the rest of the transaction."""
    from .models import FloorPlanTray, TrayLaneSet

    trays = list(
        FloorPlanTray.objects.select_for_update(no_key=True, of=("self",))
        .filter(floor_plan_id=tray.floor_plan_id).order_by("created_at", "pk")
    )
    sets = {
        s.pk: s for s in TrayLaneSet.objects.select_for_update(no_key=True)
        .filter(pk__in={t.lane_set_id for t in trays if t.lane_set_id}).order_by("pk")
    }
    for t in trays:
        t.lane_set = sets.get(t.lane_set_id)
    return PlanTrays(tray.floor_plan, trays)


class Changed(Exception):
    """The run was changed since it was read."""


def write(tray, data: dict, user, tenant, *, known=(), own=()) -> dict:
    """``PUT floor-plan-trays/<id>/run/``. Answers ``{"changed": n}``, the
    number of trays that become different; with ``dry_run`` nothing is kept.

    ``lanes`` are the run's lanes (empty: take them off), ``trays`` the trays
    that get them, each with ``lanes`` (the ones it has), ``width_mm`` and
    ``side_height_mm`` where those change, and ``placed`` the cables put in a
    lane by hand; without it they stay as they are. ``known`` are lanes whose
    tags need no right to view, ``own`` trays that need no right to change."""
    from .models import TrayLaneSet

    if not isinstance(data, dict):
        raise ValidationError("An object.")
    with transaction.atomic():
        plan = _locked(tray)
        run = plan.run(tray)
        here = plan.trays[plan.at[tray.pk]]
        if data.get("version") and data["version"] != version_of(run):
            raise Changed
        by_id = {str(t.pk): t for t in run}
        had = {t.lane_set_id: t.lane_set for t in run if t.lane_set_id}
        lanes = clean_lanes(data.get("lanes"), tenant, user,
                            [*known, *(x for s in had.values() for x in s.lanes)])
        rows = data.get("trays")
        if rows is None:
            rows = [{"id": pk} for pk in by_id]
        if not isinstance(rows, list) or not all(
            isinstance(r, dict) and str(r.get("id")) in by_id for r in rows
        ):
            raise ValidationError({"trays": "Trays of this run, each with its id."})

        # The set these lanes go to: the one asked for, the tray's own, or
        # the only one of the run. One that also serves trays elsewhere (a
        # run that was cut in two) stays theirs; this run gets a new one.
        sets = {str(t.lane_set_id): t.lane_set for t in run if t.lane_set_id}
        wanted = data.get("lane_set")
        if wanted is not None and str(wanted) not in sets:
            raise ValidationError({"lane_set": "This run has no such lanes."})
        old = sets.get(str(wanted)) if wanted is not None else here.lane_set
        if old is None and len(sets) == 1:
            old = next(iter(sets.values()))
        elsewhere = old is not None and old.trays.exclude(pk__in=[t.pk for t in run]).exists()

        listed = {str(r["id"]): r for r in rows}
        keepers = [t for t in run if old is not None and t.lane_set_id == old.pk
                   and str(t.pk) not in listed]
        placed = old.placed if old is not None else []
        if data.get("placed") is not None:
            # The cables the writer can't see, or that are in no tray here
            # just now, keep their place.
            cables = RunCables(run, user, tenant)
            mine = cables.viewable
            raw = data["placed"]
            if isinstance(raw, list):
                raw = [p for p in raw
                       if not (isinstance(p, dict) and str(p.get("cable")).startswith("hidden-"))]
            placed = clean_placed(raw, lanes, mine, set(by_id)) + [
                p for p in placed if p["cable"] not in mine
            ]
        lanes, placed = tidy(lanes, placed)

        changed = {}
        for pk, r in listed.items():
            t = by_id[pk]
            was = (t.lane_set_id, t.lanes, t.width_mm, t.side_height_mm)
            for field, low, high in (("width_mm", 20, 3000), ("side_height_mm", 10, 1000)):
                if field in r:
                    v = r[field]
                    if v is not None and (_number(v, low, high) is None or v != int(v)):
                        raise ValidationError({"trays": f"{t}: {field} is {low} to {high}, "
                                                        "or null."})
                    setattr(t, field, int(v) if v is not None else None)
            mine = old is not None and t.lane_set_id == old.pk
            ask = r["lanes"] if "lanes" in r else t.lanes if mine else []
            t.lanes = clean_listed(ask, lanes) if lanes else []
            if was != (t.lane_set_id, t.lanes, t.width_mm, t.side_height_mm):
                changed[pk] = t
        for t in keepers:
            ids = {x["id"] for x in lanes}
            kept = clean_listed([x for x in t.lanes if x["id"] in ids], lanes) if t.lanes else []
            if kept != t.lanes:
                t.lanes = kept
                changed[str(t.pk)] = t
        used = {x["id"] for t in [*(by_id[pk] for pk in listed), *keepers] for x in t.lanes}
        lanes = [x for x in lanes if not x["optional"] or x["id"] in used]

        same = old is not None and not elsewhere \
            and (old.lanes, old.placed) == (lanes, placed) \
            and (not data.get("name") or data["name"] == old.name)
        lane_set = old
        if lanes and not same:
            if old is None or elsewhere:
                lane_set = TrayLaneSet(tenant=tenant, site_id=tray.floor_plan.site_id,
                                       name=(old.name if old else run[0].name)[:128])
            if data.get("name"):
                lane_set.name = str(data["name"]).strip()[:128] or lane_set.name
            lane_set.lanes, lane_set.placed = lanes, placed
            lane_set.save()
        users = [t for t in run if lane_set is not None and t.lane_set_id == lane_set.pk]
        if not same:
            # Whoever changes the lanes changes every tray that has them.
            may_change([t for t in (*users, *keepers, *changed.values())
                        if t.pk not in own], user, tenant)
            for t in (*users, *keepers):
                changed.setdefault(str(t.pk), t)
        for pk in [*listed, *(str(t.pk) for t in keepers)]:
            t = by_id[pk]
            goes = lane_set if lanes else None
            flip = plan.flow[plan.at[t.pk]] < 0
            if t.lane_set_id != (goes.pk if goes else None) \
                    or (goes is not None and t.lanes_reversed != flip):
                changed[pk] = t
            t.lane_set, t.lanes_reversed = goes, flip and goes is not None
        may_change([t for t in changed.values() if t.pk not in own], user, tenant)
        for t in changed.values():
            t.save()
        if not lanes and old is not None and not old.trays.exists():
            old.delete()
        if data.get("dry_run"):
            transaction.set_rollback(True)
    return {"changed": len(changed)}


def move(tray, data: dict, user, tenant) -> int:
    """``POST floor-plan-trays/<id>/move-cables/``: put cables in a lane by
    hand (``lane`` an id or a name), in one of its bundles (``bundle`` its
    number, its id, or ``"new"``), or back to automatic (``lane`` null).
    ``apply``: ``run`` (default), ``onward`` or ``tray``."""
    with transaction.atomic():
        plan = _locked(tray)
        run = plan.run(tray)
        here = plan.trays[plan.at[tray.pk]]
        lane_set = here.lane_set
        if lane_set is None or not lane_set.lanes:
            raise ValidationError({"detail": "This tray has no lanes."})
        apply = data.get("apply") or "run"
        if apply not in ("run", "onward", "tray"):
            raise ValidationError({"apply": "run, onward or tray."})
        some = [t for t in run if t.lane_set_id == lane_set.pk]
        cables = RunCables(some, user, tenant)
        ids = data.get("cables")
        if not isinstance(ids, list) or not ids:
            raise ValidationError({"cables": "A list of cable ids."})
        ids = [str(c) for c in ids]
        on = {str(c) for c in cables.in_tray[here.pk]} & cables.viewable
        gone = [c for c in ids if c not in on]
        if gone:
            raise ValidationError({"cables": f"Cable {gone[0]} is not in this tray."})
        lanes = [{**x, "bundles": list(x["bundles"])} for x in lane_set.lanes]
        lane = None
        if data.get("lane") is not None:
            ask = str(data["lane"]).strip()
            lane = next((x for x in lanes if ask in (x["id"], x["name"])), None)
            if lane is None:
                raise ValidationError({"lane": f"There is no lane {ask}."})
        held = arranged(some, lane_set.lanes, lane_set.placed, cables)
        bundle = _bundle(lane, data.get("bundle"), held)
        where = [here] if apply == "tray" else [
            t for t in plan.onward(here) if t.lane_set_id == lane_set.pk]
        if len(where) == len(some):
            apply = "run"
        placed = put_by_hand(
            lane_set.placed, ids, lane["id"] if lane else None, bundle,
            None if apply == "run" else [str(t.pk) for t in where])
        lanes, placed = tidy(lanes, placed)
        if (lanes, placed) == (lane_set.lanes, lane_set.placed):
            return 0
        may_change(some, user, tenant)
        lane_set.lanes, lane_set.placed = lanes, placed
        lane_set.save()
    return len(set(ids))


def _bundle(lane, ask, held) -> str | None:
    """The id of the bundle asked for. One that Danbyte made by itself is
    kept from here on, with those before it, so they keep their numbers."""
    if ask in (None, ""):
        return None
    if lane is None or lane["lay"] != "round":
        raise ValidationError({"bundle": "Only a lane with round bundles has them."})
    if isinstance(ask, str) and not ask.isdecimal() and ask != "new":
        if ask not in {b["id"] for b in lane["bundles"]}:
            raise ValidationError({"bundle": f"The lane has no bundle {ask}."})
        return ask
    count = max(
        (b["number"] for rows in held.values() for b in rows.get(lane["id"], ())),
        default=0,
    )
    count = max(count, len(lane["bundles"]))
    number = count if ask == "new" else int(ask)
    if not 0 <= number <= count or (number == 0 and ask != "new"):
        raise ValidationError({"bundle": f"The lane has {count} bundles."})
    while len(lane["bundles"]) < number:
        lane["bundles"].append({"id": str(uuid.uuid4()), "name": "", "fill": True})
    if ask == "new":
        lane["bundles"].append({"id": str(uuid.uuid4()), "name": "", "fill": False})
        return lane["bundles"][-1]["id"]
    return lane["bundles"][number - 1]["id"]


def put_by_hand(placed, cables, lane, bundle, trays) -> list[dict]:
    """``placed`` with these cables in ``lane`` (None: by themselves): along
    the whole run, or only in ``trays``."""
    ids = set(cables)
    if trays is None:
        out = [p for p in placed if p["cable"] not in ids]
        if lane is not None:
            out += [{"cable": c, "tray": None, "lane": lane, "bundle": bundle}
                    for c in dict.fromkeys(cables)]
        return out
    out = [p for p in placed if not (p["cable"] in ids and p["tray"] in trays)]
    whole = {p["cable"] for p in out if p["tray"] is None}
    out += [
        {"cable": c, "tray": t, "lane": lane, "bundle": bundle}
        for t in trays for c in dict.fromkeys(cables)
        if lane is not None or c in whole
    ]
    return out


# ── trays that come and go ──────────────────────────────────────────────────


def adopt(tray) -> None:
    """After a tray was drawn or reshaped: one that now joins a run with
    lanes gets them. Where two sets of lanes meet nothing is decided here."""
    from .models import FloorPlanTray, TrayLaneSet

    own = tray.lane_set_id
    if not own and not TrayLaneSet.objects.filter(
        trays__floor_plan_id=tray.floor_plan_id
    ).exists():
        return
    trays = list(
        FloorPlanTray.objects.filter(floor_plan_id=tray.floor_plan_id)
        .select_related("lane_set").order_by("created_at", "pk")
    )
    me = next(t for t in trays if t.pk == tray.pk)
    # Its own direction is what is asked for.
    me.lane_set = None
    plan = PlanTrays(tray.floor_plan, trays)
    sets = {t.lane_set_id for t in plan.run(me) if t.lane_set_id}
    if own and sets != {own}:
        return
    if not own and len(sets) != 1:
        return
    tray.lane_set_id = own or sets.pop()
    tray.lanes_reversed = plan.flow[plan.at[me.pk]] < 0
    tray.save(update_fields=["lane_set", "lanes_reversed", "updated_at"])


#: A set of lanes no tray uses is kept this long, for an undo to find.
UNUSED_DAYS = 1


def _let_go(sender, instance, **kwargs) -> None:
    """A tray that is deleted: its lanes count as unused from now."""
    from .models import TrayLaneSet

    if instance.lane_set_id:
        TrayLaneSet.objects.filter(pk=instance.lane_set_id).update(updated_at=timezone.now())


def connect_signals() -> None:
    from django.db.models.signals import post_delete

    from .models import FloorPlanTray

    post_delete.connect(_let_go, sender=FloorPlanTray, dispatch_uid="tray_lanes_let_go")


def drop_unused() -> int:
    """Delete the lanes no tray has had for a day (the nightly
    ``housekeeping``)."""
    from .models import TrayLaneSet

    old = timezone.now() - timedelta(days=UNUSED_DAYS)
    gone = 0
    for s in TrayLaneSet.objects.filter(trays=None, updated_at__lt=old):
        s.delete()
        gone += 1
    return gone


def copy_sets(plan) -> None:
    """After trays were copied onto ``plan``: they get lanes of their own,
    without the cables put in one by hand (a copied tray has no cables). A
    type that is local to another site stays behind."""
    from . import local_use
    from .models import TrayLaneSet

    if local_use.applies(plan.tenant):
        plan.trays.filter(tray_type__owning_site__isnull=False).exclude(
            tray_type__owning_site=plan.site_id).update(tray_type=None, type_values=None)

    copies: dict = {}
    for tray in plan.trays.filter(lane_set__isnull=False).select_related("lane_set"):
        old = tray.lane_set
        if old.pk not in copies:
            lanes, placed = tidy(old.lanes, [])
            copies[old.pk] = TrayLaneSet.objects.create(
                tenant_id=old.tenant_id, site_id=plan.site_id, name=old.name,
                lanes=lanes, placed=placed,
            )
        tray.lane_set = copies[old.pk]
        tray.save(update_fields=["lane_set", "updated_at"])
