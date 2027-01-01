"""The cables in a horizontal cable manager: which opening each goes in by,
the way it leaves, and the bundles it lies in
(docs/dcim/racks/cables.md → Arrange the cables in a manager).

Only what somebody chose is kept (``RackPathway.arrangement``); the rest is
automatic. An opening and a bundle are where a cable is drawn. The way out is
part of its route: :func:`hand_ways_out` gives it to the route engine before
the manager's own ``way_out``, and a write records the routes it changes.

Written with the rights on rack pathways. Cables the reader may not view keep
their place and are answered without a name.
"""
from __future__ import annotations

import hashlib
import uuid

from django.db import transaction
from rest_framework.exceptions import ValidationError

from . import cable_way_engine as eng
from . import cable_ways as cw
from .natural import natural_key

WAYS_OUT = ("left", "rear", "right")
#: Chosen for a cable between two ports at the manager: it stays inside.
STAYS = "in"
OUT_LABEL = {"left": "Left", "rear": "Through to the rear", "right": "Right"}
MAX_BUNDLES = 200
#: A brush without a model: as wide as the panel lets it be (mm).
BRUSH_WIDE_MM = 400


class Changed(Exception):
    """The manager or its cables changed since they were read."""


# ── what the route engine and the 3D view read ──────────────────────────────


def hand_ways_out(cable_id, rack_ids) -> dict[str, str]:
    """``{pathway id: way out}`` chosen for this one cable."""
    from .models import RackPathway

    rows = RackPathway.objects.filter(
        rack_id__in=rack_ids, arrangement__ways_out__has_key=str(cable_id))
    return {str(pk): doc["ways_out"][str(cable_id)]
            for pk, doc in rows.values_list("pk", "arrangement")}


def drawn(rack_ids) -> dict[tuple[str, str], dict]:
    """``{(pathway id, cable id): {"openings", "bundle"}}`` of what was
    chosen, for drawing. Only look up cables the reader may view."""
    from .models import RackPathway

    out: dict[tuple[str, str], dict] = {}
    for pk, doc in RackPathway.objects.filter(
            rack_id__in=rack_ids, arrangement__isnull=False).values_list("pk", "arrangement"):
        for cable, ends in (doc.get("openings") or {}).items():
            out.setdefault((str(pk), cable), {})["openings"] = ends
        for b in doc.get("bundles") or []:
            for cable in b["cables"]:
                out.setdefault((str(pk), cable), {})["bundle"] = b["id"]
    return out


# ── one manager ─────────────────────────────────────────────────────────────


def openings_of(item: dict) -> list[dict]:
    """The openings in a manager's top and bottom, left to right as seen from
    its face. The same ones the 3D view leads cables through (way-lay.ts)."""
    acc = item.get("accessory_type")
    pw = getattr(acc, "pathway", None) if acc is not None else None
    passes = pw.get("passes") if isinstance(pw, dict) else None
    limit = max(item["fill_limit_pct"], 1) / 100
    out = []
    for p in passes or []:
        if p.get("kind") != "finger" or abs(p["out"][2]) <= 0.9 or not p["s"][0] or not p["s"][1]:
            continue
        side = "top" if p["out"][2] > 0 else "bottom"
        name = p["name"].removeprefix("pass:")
        out.append({
            "name": name, "side": side, "x_mm": p["at"][0],
            "width_mm": p["s"][0], "depth_mm": p["s"][1],
            "usable_mm2": round(p["s"][0] * p["s"][1] * limit, 1),
        })
    out.sort(key=lambda o: (o["side"] == "bottom", o["x_mm"]))
    count = {"top": 0, "bottom": 0}
    for o in out:
        count[o["side"]] += 1
        o["label"] = f"{o['side'].capitalize()} {count[o['side']]}"
    return out


class Manager:
    """A manager row with its rack, its openings and the recorded ways through
    it, as far as ``user`` may see them."""

    def __init__(self, row, user, tenant):
        from auth_api import rbac

        from .cable_scope import viewable_cable_ids
        from .models import CableTermination, CableWay, Device

        self.row, self.rack, self.user, self.tenant = row, row.rack, user, tenant
        self.ctx = cw.RackCtx(row.rack)
        self.item = self.ctx.item(row.pk)
        if row.rack_id is None or self.item is None or self.item["kind"] != "horizontal":
            raise ValidationError({"detail": "Only a horizontal cable manager of a rack has this."})
        self.openings = openings_of(self.item)
        self.ways = {
            str(w.cable_id): w for w in CableWay.objects.filter(
                rack=row.rack, state="recorded", hops__contains=[{"pathway": str(row.pk)}])
            .select_related("cable__cable_type")
        }
        ids = [w.cable_id for w in self.ways.values()]
        seen_ways = set(rbac.restrict_queryset(
            CableWay.objects.filter(cable_id__in=ids, rack=row.rack), user, tenant,
            "cableway", "view").values_list("cable_id", flat=True))
        self.viewable = {str(pk) for pk in viewable_cable_ids(user, tenant, set(ids)) & seen_ways}

        terms = list(CableTermination.objects.filter(cable_id__in=ids).select_related(
            *CableTermination.POINT_FIELDS).order_by("end", "created_at", "pk"))
        devices = {d.pk: d for d in Device.objects.filter(pk__in={
            getattr(t.point, "device_id", None) for t in terms} - {None})
            .select_related("device_type")}
        rows = rbac.ViewableRows(user, tenant)
        rows.prime("device", set(devices))
        self.names = {pk: d.name or "" for pk, d in devices.items()
                      if rows.may_view("device", pk)}
        #: ``{cable: {end: [(engine end, device id)]}}`` in this rack.
        self.ends: dict[str, dict[str, list]] = {}
        #: ``{cable: {end: [device id]}}`` wherever they are.
        self.at: dict[str, dict[str, list]] = {}
        for t in terms:
            dev = devices.get(getattr(t.point, "device_id", None))
            if dev is None:
                continue
            pk = str(t.cable_id)
            self.at.setdefault(pk, {"A": [], "B": []})[t.end].append(dev.pk)
            if dev.rack_id != row.rack_id:
                continue
            e = cw.end_of(t, cw._kind(t), t.point, dev, row.rack, self.ctx.items, self.ctx.geo)
            if e is not None:
                self.ends.setdefault(pk, {"A": [], "B": []})[t.end].append((e, dev.pk))

    # How a cable runs here.

    def here(self, cable: str) -> list[tuple]:
        """The ends of the cable whose port is at this manager."""
        way, ends = self.ways[cable], self.ends.get(cable)
        if not ends:
            return []
        run = [ends[x][0] for x in way.end if ends[x]]
        if not run:
            return []
        at = [i for i, h in enumerate(way.hops) if h.get("pathway") == str(self.row.pk)]
        out = [run[0]] if 0 in at else []
        if len(run) > 1 and len(way.hops) - 1 in at:
            out.append(run[1])
        return out

    def near(self, cable: str) -> list[tuple]:
        """Those, and its other port when that is beside this manager too: the
        cable left by a side and could stay inside."""
        here = self.here(cable)
        if len(here) != 1:
            return here
        own = self.ends[cable]
        both = [own[x][0] for x in "AB" if own[x]]
        return [x for x in both if x is here[0] or (
            len(both) == 2 and eng._beside(self.item, x[0]))]

    def out(self, way) -> str:
        """The way out the cable takes now; blank for one that stays in the
        manager or leaves straight by an opening of the rack."""
        return out_of(way.hops, way.reasons, self.ctx, self.item)

    def side(self, e: eng.End) -> str:
        geo, lo = self.ctx.geo, self.item["u_from"]
        mid = (geo.z(lo) + geo.z(self.item["u_to"] or lo)) / 2
        return "top" if geo.z(e.u) >= mid else "bottom"

    def outs(self, used=()) -> list[dict]:
        """The ways out there are, each with the room it has."""
        u = self.item["u_from"]
        sides = {v["side"] for v in eng._shown(self.ctx.items, "vertical")
                 if eng._faces_meet(v.get("face"), self.item.get("face")) and
                 (v["u_from"] is None or v["u_from"] <= u <= (v["u_to"] or v["u_from"]))}
        if self.item["through"]:
            sides.add("rear")
        high, deep = cw.inner_mm(self.item) or (40, 50)
        limit = max(self.item["fill_limit_pct"], 1) / 100
        brush = next((p for p in ((getattr(self.item["accessory_type"], "pathway", None) or {})
                                  .get("passes") or []) if p.get("kind") == "brush"), None)
        size = {"left": (deep, high), "right": (deep, high),
                "rear": (brush["s"][0], brush["s"][2]) if brush else (BRUSH_WIDE_MM, high)}
        return [{"way_out": o, "label": OUT_LABEL[o], "width_mm": size[o][0],
                 "height_mm": size[o][1],
                 "usable_mm2": round(size[o][0] * size[o][1] * limit, 1)}
                for o in WAYS_OUT if o in sides or o in used]

    def auto_openings(self) -> dict[tuple[str, str], str]:
        """The opening each end goes in by itself: the one nearest to its
        port. Ports with no known place are spread in order."""
        rear = self.item.get("face") == "rear"
        out: dict[tuple[str, str], str] = {}
        for side in ("top", "bottom"):
            slots = [o for o in self.openings if o["side"] == side]
            if not slots:
                continue
            ends = [(c, e) for c in self.ways for e, _d in self.near(c) if self.side(e) == side]
            loose = sorted((x for x in ends if x[1].x_mm is None),
                           key=lambda x: (-x[1].u, natural_key(x[1].port), x[0]))
            for i, (c, e) in enumerate(loose):
                out[c, e.end] = slots[int((i + 0.5) * len(slots) / len(loose))]["name"]
            for c, e in ends:
                if e.x_mm is not None:
                    x = -e.x_mm if rear else e.x_mm
                    out[c, e.end] = min(slots, key=lambda o: abs(o["x_mm"] - x))["name"]
        return out

    def auto_out(self, cable: str) -> str:
        """The way out without the choice made for this cable."""
        own = self.ends.get(cable)
        if not own:
            return ""
        ctx = cw.RackCtx.__new__(cw.RackCtx)
        ctx.rack, ctx.items, ctx.geo = self.rack, self.ctx.items, self.ctx.geo
        ctx.ends = {x: [e for e, _d in own[x]] for x in "AB"}
        prefs = cw.exit_prefs(self.ways[cable].cable, {self.rack.pk: ctx})
        doc = cw.propose_for(ctx, prefs.get(self.rack.pk))
        return out_of(doc["hops"], doc["reasons"], ctx, self.item) if doc else ""

    # Names of cables the reader may not view.

    def tokens(self) -> dict[str, str]:
        hidden = sorted(c for c in self.ways if c not in self.viewable)
        return {c: c for c in self.viewable} | {
            c: f"hidden-{n}" for n, c in enumerate(hidden, 1)}

    def version(self) -> str:
        text = "|".join([self.row.updated_at.isoformat(), *sorted(
            f"{c}{w.updated_at.isoformat()}" for c, w in self.ways.items())])
        return hashlib.sha256(text.encode()).hexdigest()[:32]


def out_of(hops, reasons, ctx, item) -> str:
    if "manager-rear" in (reasons or []):
        return "rear"
    at = next((i for i, h in enumerate(hops or []) if h.get("key") == item["key"]), None)
    if at is None:
        return ""
    for i in (at + 1, at - 1):
        if 0 <= i < len(hops) and hops[i].get("kind") == "vertical":
            v = ctx.item(hops[i].get("pathway"), hops[i].get("key"))
            return v["side"] if v else ""
    ends = ctx.engine_ends() if ctx.ends["A"] and ctx.ends["B"] else []
    if len(hops) == 1 and len(ends) == 2 and ends[0].face != ends[1].face:
        return "rear"
    return ""


def data(row, user, tenant) -> dict:
    """What ``GET /api/rack-pathways/<id>/cables/`` answers."""
    m = Manager(row, user, tenant)
    kept = row.arrangement or {}
    token = m.tokens()
    auto = m.auto_openings()
    names = {o["name"] for o in m.openings}
    side_of = {o["name"]: o["side"] for o in m.openings}
    groups: dict = {}
    cables = []
    used = set()
    rear = m.item.get("face") == "rear"
    order = sorted(m.ways, key=lambda c: (
        [(-e.u, natural_key(e.port)) for e, _d in m.here(c)], natural_key(str(m.ways[c].cable)), c))
    for pk in order:
        way = m.ways[pk]
        cable, here = way.cable, m.here(pk)
        m.ctx.ends = {x: [e for e, _d in m.ends.get(pk, {}).get(x, [])] for x in "AB"}
        out = m.out(way)
        used.add(out)
        hand = (kept.get("ways_out") or {}).get(pk)
        shown = pk in m.viewable
        ends = []
        for e, dev in m.near(pk):
            side = m.side(e)
            own = ((kept.get("openings") or {}).get(pk) or {}).get(e.end)
            if own not in names or side_of[own] != side:
                own = None
            ends.append({
                "end": e.end, "side": side, "opening": own,
                "auto_opening": auto.get((pk, e.end)),
                # Right of the manager's middle, seen from its face.
                "x_mm": None if e.x_mm is None else -e.x_mm if rear else e.x_mm,
                # Whether it goes through the manager at this end.
                "through": any(e is x for x, _d in here),
                # On the other face of the rack.
                "behind": e.face != (m.item.get("face") or "front"),
                "port": e.port if shown and dev in m.names else "",
                "device": m.names.get(dev, "") if shown else "",
            })
        at = m.at.get(pk, {"A": [], "B": []})
        to = {x: ", ".join(dict.fromkeys(m.names[d] for d in at[x] if d in m.names))
              for x in "AB"}
        near = here[0][1] if here else None
        cables.append({
            "id": token[pk], "hidden": not shown,
            "label": str(cable) if shown else "", "color": cable.color if shown else "",
            "type": cable.type if shown else "", "diameter_mm": cw.way_diameter_mm(cable),
            "from": to["A"] if shown else "", "to": to["B"] if shown else "",
            "ends": ends, "way_out": out, "way_out_by_hand": bool(hand),
            "auto_way_out": m.auto_out(pk) if hand else out,
            "route_by_hand": way.source == "manual",
            "group": groups.setdefault(near, len(groups) + 1),
        })
    out_now = {pk: c["way_out"] for pk, c in zip(order, cables, strict=True)}
    bundles = []
    for b in kept.get("bundles") or []:
        bundles.append({"id": b["id"], "name": b["name"], "way_out": b["way_out"], "cables": [
            token[c] for c in b["cables"] if out_now.get(c) == b["way_out"]]})
    return {
        "id": str(row.pk), "key": row.resolved_key, "label": m.item["label"],
        "u_height": (m.item["u_to"] or m.item["u_from"]) - m.item["u_from"] + 1,
        "rack": {"id": str(row.rack_id), "name": row.rack.name},
        "version": m.version(), "fill_limit_pct": m.item["fill_limit_pct"],
        "openings": m.openings, "ways_out": m.outs(used), "cables": cables, "bundles": bundles,
    }


# ── writing ─────────────────────────────────────────────────────────────────


def _mapping(raw, name) -> dict:
    if not isinstance(raw, dict):
        raise ValidationError({name: "An object with a cable's id as each key."})
    return raw


def write(row, body, user, tenant) -> None:
    """Keep ``{openings, ways_out, bundles}``. A part left out stays as it is;
    what is not in a part given goes back to automatic. Cables the writer may
    not view stay as they are."""
    from .models import RackPathway

    if not isinstance(body, dict):
        raise ValidationError({"detail": "An object."})
    with transaction.atomic():
        row = RackPathway.objects.select_for_update(of=("self",)).select_related(
            "rack", "accessory_type", "device").get(pk=row.pk)
        m = Manager(row, user, tenant)
        if body.get("version") and body["version"] != m.version():
            raise Changed
        kept = row.arrangement or {}
        real = {t: c for c, t in m.tokens().items()}
        hidden = {c for c in m.ways if c not in m.viewable}

        def cable(raw, part):
            pk = real.get(str(raw))
            if pk is None:
                raise ValidationError({part: f"Cable {raw} has no route through this manager."})
            return pk

        old_open = {c: v for c, v in (kept.get("openings") or {}).items() if c in m.ways}
        openings = old_open
        if "openings" in body:
            openings = {c: v for c, v in old_open.items() if c in hidden}
            sides = {o["name"]: o["side"] for o in m.openings}
            for raw, ends in _mapping(body["openings"], "openings").items():
                pk = cable(raw, "openings")
                if pk in hidden:
                    continue
                here = {e.end: m.side(e) for e, _d in m.near(pk)}
                got = {}
                for end, name in _mapping(ends, "openings").items():
                    if name is None:
                        continue
                    if end not in here:
                        raise ValidationError(
                            {"openings": f"{m.ways[pk].cable}: no port at this manager at {end}."})
                    if not isinstance(name, str) or name not in sides:
                        raise ValidationError({"openings": f"There is no opening {name}."})
                    if sides[name] != here[end]:
                        raise ValidationError({"openings": (
                            f"{m.ways[pk].cable}: its port is at the {here[end]} of the manager.")})
                    got[end] = name
                if got:
                    openings[pk] = got

        old_out = {c: v for c, v in (kept.get("ways_out") or {}).items() if c in m.ways}
        ways_out = old_out
        if "ways_out" in body:
            ways_out = {c: v for c, v in old_out.items() if c in hidden}
            there = {o["way_out"] for o in m.outs()} | {STAYS}
            for raw, side in _mapping(body["ways_out"], "ways_out").items():
                pk = cable(raw, "ways_out")
                if pk in hidden or side is None:
                    continue
                if not isinstance(side, str) or side not in there:
                    raise ValidationError({"ways_out": f"There is no way out {side}."})
                ways_out[pk] = side
        bundles = _clean_bundles(body["bundles"], cable) if "bundles" in body else \
            (kept.get("bundles") or [])

        moved = [c for c in {*old_out, *ways_out} if old_out.get(c) != ways_out.get(c)]
        row.arrangement = {"openings": openings, "ways_out": ways_out, "bundles": bundles}
        row.save(update_fields=["arrangement", "updated_at"])
        for pk in sorted(moved):
            _reroute(m, pk, ways_out.get(pk))
        # Only who leaves that way now is in a bundle of it.
        now = Manager(row, user, tenant)
        out = {}
        for c, w in now.ways.items():
            now.ctx.ends = {x: [e for e, _d in now.ends.get(c, {}).get(x, [])] for x in "AB"}
            out[c] = now.out(w)
        bundles = [{**b, "cables": [c for c in b["cables"] if out.get(c) == b["way_out"]]}
                   for b in bundles]
        bundles = [b for b in bundles if b["name"] or b["cables"]]
        doc = {"openings": openings, "ways_out": ways_out, "bundles": bundles}
        if doc != row.arrangement or not any(doc.values()):
            row.arrangement = doc if any(doc.values()) else None
            row.save(update_fields=["arrangement", "updated_at"])


def _clean_bundles(raw, cable) -> list[dict]:
    if not isinstance(raw, list) or len(raw) > MAX_BUNDLES:
        raise ValidationError({"bundles": f"A list of at most {MAX_BUNDLES} bundles."})
    out, ids, taken = [], set(), set()
    for b in raw:
        if not isinstance(b, dict) or not isinstance(b.get("cables") or [], list):
            raise ValidationError({"bundles": "Each has its way_out, name and cables."})
        try:
            bid = str(uuid.UUID(str(b["id"]))) if b.get("id") else str(uuid.uuid4())
        except ValueError as exc:
            raise ValidationError({"bundles": "Each bundle has an id of its own."}) from exc
        name = str(b.get("name") or "").strip()
        if bid in ids:
            raise ValidationError({"bundles": "Each bundle has an id of its own."})
        if len(name) > 64:
            raise ValidationError({"bundles": "A bundle's name has at most 64 characters."})
        if b.get("way_out") not in WAYS_OUT:
            raise ValidationError({"bundles": f"way_out is one of {', '.join(WAYS_OUT)}."})
        inside = list(dict.fromkeys(cable(c, "bundles") for c in b.get("cables") or []))
        if taken & set(inside):
            raise ValidationError({"bundles": "A cable is in one bundle only."})
        ids.add(bid)
        taken |= set(inside)
        out.append({"id": bid, "name": name, "way_out": b["way_out"], "cables": inside})
    return out


def _reroute(m: Manager, pk: str, want: str | None) -> None:
    """Record the cable's route again with the way out chosen for it, or
    without one. A route set by hand stays until another way out is chosen."""
    way = m.ways[pk]
    if way.source == "manual" and not want:
        return
    cable = way.cable
    ctx = cw.rack_ends(cable).get(m.rack.pk)
    if ctx is None:
        return
    if way.source == "manual" and out_of(way.hops, way.reasons, ctx, m.item) == (
            "" if want == STAYS else want):
        return
    doc = cw.propose_for(ctx, cw.exit_prefs(cable, {m.rack.pk: ctx}).get(m.rack.pk))
    got = out_of(doc["hops"], doc["reasons"], ctx, m.item) if doc else ""
    if want == STAYS and (got or not doc or len(doc["hops"]) != 1):
        raise ValidationError({"ways_out": f"{cable} can't stay in the manager."})
    if want and want != STAYS and got != want:
        raise ValidationError({"ways_out": f"{cable} can't leave by: {OUT_LABEL[want].lower()}."})
    if doc:
        cw.save_way(cable, ctx, doc, state="recorded", source="auto", way=way)
        cw.remeasure_paths(cable)
