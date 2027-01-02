"""Cable ways through racks: reading a cable's ends, proposing, recording
and measuring (docs/dcim/racks.md → Cable ways).

The engine (``cable_way_engine``) is pure; this module feeds it from the
database and keeps ``CableWay`` rows:

- :func:`rack_ends` - the cable's ends that are in racks, per rack, with
  the unit, face and side of each port (its photo marker when it has one,
  else a guess from the port's kind, noted as such);
- :func:`exit_prefs` - where a stored floor-plan route meets each rack:
  a tray above half the rack's height means out of the roof, below it out
  of the floor;
- :func:`cable_doc` - every rack the cable is in, with its stored way and
  the live proposal and alternatives;
- :func:`record` / :func:`refresh` - write ways (pinning every hop's
  pathway to a real ``RackPathway`` row), idempotently, never over a
  manual way;
- :func:`length_estimate` - the cable's length from its ways and its room
  route, by the tenant's length rules.

A tenant's ``cable_ways_mode`` says whether a proposal waits to be
accepted (``propose``) or is recorded when the cable's ends are set
(``record``).
"""
from __future__ import annotations

import math
import re
import threading

from django.db import transaction

from . import cable_way_engine as eng
from . import rack_pathways as rp

#: The rack face a port is on when its photo does not say: what most
#: devices have there. A guess, noted ``face-guessed``.
DEFAULT_DEVICE_FACE = {
    "interface": "front", "front_port": "front", "console_port": "front",
    "console_server_port": "front", "aux_port": "front",
    "rear_port": "rear", "power_port": "rear", "power_outlet": "rear",
}
POWER_KINDS = ("power_port", "power_outlet")
_FLIP = {"front": "rear", "rear": "front"}


def _kind(term) -> str:
    from .models import CableTermination

    for f in CableTermination.POINT_FIELDS:
        if getattr(term, f"{f}_id") is not None:
            return f
    return ""


def geo_of(rack) -> eng.Geo:
    """The engine's frame of ``rack``, measured as the 3D room draws it
    (``rack_pathways.Room``)."""
    room = rp.Room(rp.Frame.of_rack(rack))
    fr = room.fr
    return eng.Geo(start=fr.start or 1, units=fr.units or 42, width_mm=room.width,
                   depth_mm=room.depth, base_mm=room.base, cap_mm=room.cap,
                   rail_front_mm=room.rail_front, rail_rear_mm=room.rail_rear,
                   desc=fr.desc)


def _marker(device, kind: str, name: str):
    """``(photo side, share across)`` of the middle of the port's photo
    marker (its ``x``), or None."""
    from .face_ports import effective_image_ports, render_marker_name

    layout = effective_image_ports(device)
    if not isinstance(layout, dict):
        return None
    mk = kind.replace("_", "-")
    want = name.strip().lower()
    for side in ("front", "rear"):
        for m in layout.get(side) or []:
            if not isinstance(m, dict) or m.get("kind", "interface") != mk:
                continue
            got = render_marker_name(str(m.get("name") or ""), device.vc_position)
            if got.strip().lower() == want:
                try:
                    return side, float(m.get("x", 0))
                except (TypeError, ValueError):
                    return None
    return None


def _channel_key(device, items) -> tuple[str, bool]:
    """The key of the 0U channel a side-mounted device sits in, and whether
    it is a guess (the device names none; the rack's first on its rail and
    face is taken)."""
    if device.mount_pathway_id:
        it = next((i for i in items if i["id"] == str(device.mount_pathway_id)), None)
        if it is not None:
            return it["key"], False
    side = device.mount.removeprefix("side_")
    for i in items:
        if i["kind"] == "channel" and not i["hidden"] and i["side"] == side and \
                (not device.face or i["face"] == device.face):
            return i["key"], True
    return "", False


def end_of(term, kind, port, device, rack, items, geo) -> eng.End | None:
    """The engine's view of one termination on a racked device, or None
    when its device has no place in the rack."""
    power = kind in POWER_KINDS
    name = str(getattr(port, "name", "") or "")
    if device.mount in ("side_left", "side_right"):
        key, guessed = _channel_key(device, items)
        ch = next((i for i in items if i["key"] == key), None)
        u = ((ch["u_from"] + ch["u_to"]) // 2) if ch and ch["u_from"] else \
            geo.start + geo.units // 2
        side = device.mount.removeprefix("side_")
        return eng.End(end=term.end, port=name, u=u, face=device.face or "rear", side=side,
                       power=power, channel=key,
                       guesses=["side-" + side] + (["face-guessed"] if guessed else []))
    if device.position is None:
        return None
    h = (device.device_type.u_height if device.device_type_id else 1) or 1
    u = int(device.position + max(0, int(float(h)) - 1) // 2)
    front = device.face or "front"
    guesses: list[str] = []
    m = _marker(device, kind, name)
    if m is not None:
        photo_side, share = m
        face = front if photo_side == "front" else _FLIP[front]
        seen = share if face == "front" else 1 - share
        if device.rack_side in ("left", "right"):
            seen = seen / 2 + (0 if device.rack_side == "left" else 0.5)
        x = (seen - 0.5) * eng.FACEPLATE_MM
        side = "left" if x < 0 else "right"
    else:
        dev_face = DEFAULT_DEVICE_FACE.get(kind, "front")
        face = front if dev_face == "front" else _FLIP[front]
        guesses.append("face-guessed")
        x = None
        side = device.rack_side if device.rack_side in ("left", "right") else ""
    return eng.End(end=term.end, port=name, u=u, face=face, side=side, x_mm=x, power=power,
                   guesses=guesses)


class RackCtx:
    """One rack a cable is in: its resolved pathways, frame and the ends."""

    def __init__(self, rack):
        self.rack = rack
        self.items = rp.resolve_rack(rack)
        self.geo = geo_of(rack)
        self.ends: dict[str, list[eng.End]] = {"A": [], "B": []}

    @property
    def end(self) -> str:
        if self.ends["A"] and self.ends["B"]:
            return "AB"
        return "A" if self.ends["A"] else "B"

    def engine_ends(self) -> list[eng.End]:
        if self.end == "AB":
            return [self.ends["A"][0], self.ends["B"][0]]
        return [self.ends[self.end][0]]

    def item(self, pathway_id=None, key=None):
        for i in self.items:
            if pathway_id and i["id"] == str(pathway_id):
                return i
        for i in self.items:
            if key and i["key"] == key:
                return i
        return None


def rack_ends(cable) -> dict:
    """``{rack_id: RackCtx}`` for every rack the cable has an end in."""
    from .models import CableTermination

    terms = CableTermination.objects.filter(cable=cable).select_related(
        *CableTermination.POINT_FIELDS)
    out: dict = {}
    racks: dict = {}
    pending = []
    for t in terms.order_by("end", "created_at", "pk"):
        kind = _kind(t)
        port = t.point
        dev_id = getattr(port, "device_id", None)
        if dev_id is None:
            continue
        pending.append((t, kind, port, dev_id))
    if not pending:
        return out
    from .models import Device, Rack

    devices = {d.pk: d for d in Device.objects.filter(
        pk__in={p[3] for p in pending}, rack__isnull=False).select_related("device_type")}
    for r in Rack.objects.filter(pk__in={d.rack_id for d in devices.values()}).select_related(
            "rack_type__kit", "kit"):
        racks[r.pk] = r
    for t, kind, port, dev_id in pending:
        d = devices.get(dev_id)
        if d is None or d.rack_id not in racks:
            continue
        ctx = out.get(d.rack_id)
        if ctx is None:
            ctx = out[d.rack_id] = RackCtx(racks[d.rack_id])
        e = end_of(t, kind, port, d, ctx.rack, ctx.items, ctx.geo)
        if e is not None:
            ctx.ends[t.end].append(e)
    # A way out chosen for this cable goes before the manager's own.
    from .manager_cables import hand_ways_out

    hand = hand_ways_out(cable.pk, list(out))
    for ctx in out.values() if hand else ():
        for it in ctx.items:
            if it["id"] in hand:
                it["way_out"], it["by_hand"] = hand[it["id"]], True
    return {k: v for k, v in out.items() if v.ends["A"] or v.ends["B"]}


def exit_prefs(cable, ctxs: dict) -> dict:
    """``{rack_id: (exit, tray elevation mm, tray id, (x, y))}`` from the
    cable's stored floor-plan routes: where its first or last tray is, above
    or below half the rack's height, and where the route meets it in the
    rack's own millimetres (None without a tray)."""
    from .models import FloorPlanCablePath, FloorPlanTile

    paths = list(FloorPlanCablePath.objects.filter(cable=cable).order_by("created_at"))
    if not paths:
        return {}
    tile_ids = set()
    for p in paths:
        for leg in p.legs or []:
            for s in ("from", "to"):
                tid = (leg.get(s) or {}).get("tile")
                if tid:
                    tile_ids.add(tid)
    tiles = {str(t.pk): t for t in FloorPlanTile.objects.filter(
        pk__in=tile_ids, rack__isnull=False).select_related("floor_plan")}
    out: dict = {}
    for p in paths:
        for leg in p.legs or []:
            trays = leg.get("trays") or []
            for s, idx in (("from", 0), ("to", -1)):
                tile = tiles.get(str((leg.get(s) or {}).get("tile")))
                rack_id = tile.rack_id if tile else None
                if rack_id is None or rack_id not in ctxs or rack_id in out:
                    continue
                elev = trays[idx].get("elevation_mm") if trays else leg.get("elevation_mm")
                if elev is None:
                    continue
                top = ctxs[rack_id].geo.top_z
                out[rack_id] = ("top" if float(elev) >= top / 2 else "bottom", float(elev),
                                trays[idx].get("id") if trays else None,
                                _in_rack(tile, ctxs[rack_id].geo,
                                         trays[idx].get("exit" if idx else "entry"))
                                if trays else None)
    return out


def _in_rack(tile, geo, at) -> tuple[float, float] | None:
    """A point of the plan (cells) right of the rack's centre and behind its
    front (mm), as the rack stands on its tile."""
    if not isinstance(at, (list, tuple)) or len(at) != 2:
        return None
    cell = tile.floor_plan.cell_mm
    dx = (float(at[0]) - tile.x - tile.width / 2) * cell
    dy = (float(at[1]) - tile.y - tile.height / 2) * cell
    a = math.radians(tile.orientation or 0)
    # Its front looks up the plan at 0 degrees, so its right is the plan's left.
    return (-dx * math.cos(a) - dy * math.sin(a),
            dy * math.cos(a) - dx * math.sin(a) + geo.depth_mm / 2)


def _is_uuid(v) -> bool:
    import uuid

    try:
        uuid.UUID(str(v))
    except (TypeError, ValueError):
        return False
    return bool(v)


def propose_for(ctx: RackCtx, pref: tuple | None = None, *, entry: str = "") -> dict | None:
    """The proposal in one rack, for its ``exit_prefs`` entry; with ``entry``
    out of that one only."""
    exit_, toward = (pref[0], pref[3]) if pref else ("", None)
    return eng.propose(ctx.items, ctx.geo, ctx.engine_ends(), exit_pref=exit_,
                       toward=toward, entry=entry)


def _kept(way, ctx: RackCtx, pref) -> dict | None:
    """The proposal again, out of the opening ``way`` leaves by, when that is
    still the way itself: neither the port nor a pathway of it moved."""
    if not way.hops or way.hops[-1].get("kind") != "entry":
        return None
    held = propose_for(ctx, pref, entry=way.hops[-1]["key"])
    return held if held and _same(way, held) else None


# ── stored ways ─────────────────────────────────────────────────────────────

def _hop_docs(ctx: RackCtx | None, hops) -> tuple[list[dict], bool]:
    """The stored hops with their labels now; and whether one no longer
    resolves (its pathway gone or hidden)."""
    out, stale = [], False
    for h in hops or []:
        it = ctx.item(h.get("pathway"), h.get("key")) if ctx else None
        if ctx is not None and (it is None or it["hidden"]):
            stale = True
        label = it["label"] if it else rp.label({**rp._blank_item(), **_key_item(h)})
        out.append({**h, "label": label, "missing": ctx is not None and it is None,
                    "hidden": bool(it and it["hidden"])})
    return out, stale


def _key_item(h) -> dict:
    """What a hop's key says of its pathway, for a label without the rack."""
    key = str(h.get("key") or "")
    parts = key.split(":")
    item = {"key": key, "kind": h.get("kind") or ""}
    if key.startswith("path:vertical:") and len(parts) == 4:
        item.update(side=parts[2], face=parts[3])
    elif key.startswith("channel:0u:") and len(parts) == 4:
        item.update(side=parts[2], face=parts[3])
    elif key.startswith("entry:") and len(parts) == 3:
        item.update(surface=parts[1])
    return item


#: How far a way's port may be from where its port is now before the way
#: is out of date (mm): a unit's height, across the faceplate, the depth.
MOVED_MM = (60.0, 200.0, 20.0)


def moved(way, ctx: RackCtx) -> bool:
    """Whether the port the way starts at is no longer where the way says:
    its device moved (another unit, face or side) since it was recorded."""
    pts = way.points or []
    if not pts or way.state == "dismissed":
        return False
    p = eng._Place(ctx.geo).port(ctx.engine_ends()[0])
    return any(abs(float(a) - b) > lim for a, b, lim in zip(pts[0], p, MOVED_MM, strict=False))


def way_doc(way, ctx: RackCtx | None, *, gone: bool = False) -> dict:
    """A stored way as the API gives it. ``stale``: a hop no longer
    resolves, or the cable's ends in the rack changed (``gone``: it has
    none there now); None when ``ctx`` was not read (a list)."""
    hops, stale = _hop_docs(ctx, way.hops)
    if gone:
        stale = True
    elif ctx is None:
        stale = None
    elif ctx.end != way.end or moved(way, ctx):
        stale = True
    return {"id": str(way.pk), "cable_id": str(way.cable_id),
            "rack": {"id": str(way.rack_id), "name": way.rack.name}, "end": way.end,
            "state": way.state, "source": way.source, "exit": way.exit, "hops": hops,
            "points": way.points, "length_mm": way.length_mm, "reasons": way.reasons,
            "stale": stale, "updated_at": way.updated_at}


def cable_doc(cable, *, ctxs=None) -> dict:
    """Every rack ``cable`` is in: the stored way (if any), the proposal and
    its alternatives, with the cable's length estimate."""
    from core.effective_settings import cable_ways_mode

    from .models import CableWay

    ctxs = rack_ends(cable) if ctxs is None else ctxs
    prefs = exit_prefs(cable, ctxs)
    stored = {w.rack_id: w for w in CableWay.objects.filter(cable=cable).select_related("rack")}
    from .models import FloorPlanTray

    tray_ids = [p[2] for p in prefs.values() if _is_uuid(p[2])]
    trays = {str(k): v for k, v in FloorPlanTray.objects.filter(
        pk__in=tray_ids, floor_plan__tenant_id=cable.tenant_id).values_list("pk", "name")} \
        if tray_ids else {}
    racks = []
    for rack_id, ctx in sorted(ctxs.items(), key=lambda kv: (kv[1].end, kv[1].rack.name)):
        pref = prefs.get(rack_id, ("", None, None, None))
        prop = propose_for(ctx, pref)
        w = stored.get(rack_id)
        racks.append({
            "rack": {"id": str(rack_id), "name": ctx.rack.name}, "end": ctx.end,
            "ports": [e.port for e in ctx.engine_ends()],
            "route": {"exit": pref[0], "elevation_mm": pref[1],
                      "tray": trays.get(str(pref[2])) if pref[2] else None}
            if pref[0] else None,
            "proposal": prop, "way": way_doc(w, ctx) if w else None,
        })
    others = [way_doc(w, None, gone=True) for rid, w in stored.items() if rid not in ctxs]
    return {"cable_id": str(cable.pk), "mode": cable_ways_mode(cable.tenant_id),
            "racks": racks, "orphans": others, "length": length_estimate(cable)}


def _pin_hops(ctx: RackCtx, hops, tenant) -> list[dict]:
    out = []
    for h in hops:
        row = rp.pin(ctx.rack, h["key"], tenant=tenant)
        if row is None:
            raise ValueError(f"{h.get('label') or h['key']}: not a pathway of this rack.")
        out.append({"pathway": str(row.pk), "key": h["key"], "kind": h["kind"],
                    "enter_u": h.get("enter_u"), "leave_u": h.get("leave_u")})
    return out


def save_way(cable, ctx: RackCtx, doc: dict, *, state: str, source: str, way=None):
    """Write ``doc`` (a proposal or a measured way) as the cable's way in
    the rack. Returns ``(way, changed)``; nothing is written when the row
    already says exactly this."""
    from .models import CableWay

    hops = _pin_hops(ctx, doc.get("hops") or [], cable.tenant) if state != "dismissed" else []
    shown = state != "dismissed"
    values = {
        "end": ctx.end, "state": state, "source": source,
        "exit": doc.get("exit", "") if shown else "",
        "hops": hops, "points": (doc.get("points") or []) if shown else [],
        "length_mm": doc.get("length_mm") if shown else None,
        "reasons": doc.get("reasons") or [],
    }
    if way is None:
        way = CableWay.objects.filter(cable=cable, rack=ctx.rack).first()
    if way is None:
        way = CableWay.objects.create(tenant=cable.tenant, cable=cable, rack=ctx.rack, **values)
        return way, True
    if all(getattr(way, k) == v for k, v in values.items()):
        return way, False
    for k, v in values.items():
        setattr(way, k, v)
    way.save()
    return way, True


def refresh(cable, *, state: str | None = None) -> list[tuple[str, str, str]]:
    """Bring the cable's automatic ways up to date with its ends.

    ``state`` None: by the tenant's mode - *record* records a way in every
    rack with a proposal; *propose* only updates the proposed (and
    accepted-automatic) rows already stored, as an accepted way whose
    proposal changed goes back to proposed. ``state`` ``recorded`` or
    ``proposed``: write that for every rack with a proposal (the
    management command). Manual and dismissed ways are never touched while
    their rack still has the cable; an automatic way of a rack the cable
    left is removed. Returns ``[(rack name, what, chain)]``."""
    from core.effective_settings import cable_ways_mode

    from .models import CableWay

    mode = cable_ways_mode(cable.tenant_id)
    ctxs = rack_ends(cable)
    prefs = exit_prefs(cable, ctxs)
    stored = {w.rack_id: w for w in CableWay.objects.filter(cable=cable).select_related("rack")}
    log = []
    for rack_id, w in stored.items():
        if rack_id not in ctxs and w.source == "auto":
            log.append((w.rack.name, "removed", ""))
            w.delete()
    for rack_id, ctx in ctxs.items():
        w = stored.get(rack_id)
        if w is not None and (w.source == "manual" or w.state == "dismissed"):
            log.append((ctx.rack.name, "kept", w.source))
            continue
        pref = prefs.get(rack_id)
        if w is not None and w.state == "recorded":
            # Another opening being nearer to the tray now is no reason to
            # touch what was accepted.
            held = _kept(w, ctx, pref)
            if held is not None:
                _, changed = save_way(cable, ctx, held, state=w.state, source="auto", way=w)
                if changed:
                    log.append((ctx.rack.name, w.state, chain_text(held)))
                continue
        prop = propose_for(ctx, pref)
        if prop is None:
            if w is not None:
                log.append((ctx.rack.name, "removed", ""))
                w.delete()
            continue
        target = state
        if target is None:
            if mode == "record":
                target = "recorded"
            elif w is not None:
                # An accepted automatic way whose proposal changed waits to
                # be accepted again.
                target = w.state if _same(w, prop) else "proposed"
            else:
                continue
        _, changed = save_way(cable, ctx, prop, state=target, source="auto", way=w)
        if changed:
            log.append((ctx.rack.name, target, chain_text(prop)))
    if log:
        remeasure_paths(cable)
    return log


def _same(way, prop) -> bool:
    return [(h["key"], h.get("enter_u"), h.get("leave_u")) for h in way.hops] == \
        [(h["key"], h.get("enter_u"), h.get("leave_u")) for h in prop["hops"]] and \
        way.exit == prop["exit"]


def chain_text(doc, port: str = "") -> str:
    parts = [port] if port else []
    parts += [h.get("label") or h["key"] for h in doc.get("hops") or []]
    if doc.get("exit") == "port":
        parts.append("far port")
    return " → ".join(parts)


# ── after a cable's ends change ─────────────────────────────────────────────

_pending = threading.local()


def _queue() -> set:
    ids = getattr(_pending, "ids", None)
    if ids is None:
        ids = _pending.ids = set()
    return ids


def schedule(cable_id) -> None:
    """Refresh the cable's automatic ways once the transaction commits
    (once per cable, however many terminations changed). Every writer of
    cable ends gets here - the API, a switch stack's auto cables, imports,
    a device moving - through the signals below; a rolled-back block's
    cables are refreshed with the next commit's (a refresh re-reads)."""
    if cable_id is None:
        return
    _queue().add(cable_id)
    transaction.on_commit(_flush)


def _flush() -> None:
    ids = _queue()
    todo = sorted(ids, key=str)
    ids.clear()
    for cable_id in todo:
        _run_refresh(cable_id)


def _run_refresh(cable_id) -> None:
    from core.effective_settings import cable_ways_mode

    from .models import Cable, CableWay

    cable = Cable.objects.filter(pk=cable_id).select_related("tenant").first()
    if cable is None:
        return
    if cable_ways_mode(cable.tenant_id) != "record" and not CableWay.objects.filter(
            cable=cable, source="auto").exists():
        return
    with transaction.atomic():
        refresh(cable)


def _term_changed(sender, instance, **kwargs):
    schedule(instance.cable_id)


#: A device's fields that move its ports in the rack: a change refreshes
#: the ways of its cables (Propose: back to proposed when the proposal
#: moved; Record: recorded again; a manual way is kept and shows stale).
PLACE_FIELDS = ("rack_id", "position", "face", "rack_side", "mount", "mount_pathway_id",
                "mount_offset_mm")


def _device_place(sender, instance, **kwargs):
    if instance.pk is None or kwargs.get("raw"):
        instance._way_place = None
        return
    from .models import Device

    instance._way_place = Device.objects.filter(pk=instance.pk).values_list(
        *PLACE_FIELDS).first()


def _device_moved(sender, instance, created=False, **kwargs):
    old = getattr(instance, "_way_place", None)
    instance._way_place = None
    if created or old is None or kwargs.get("raw"):
        return
    if tuple(getattr(instance, f) for f in PLACE_FIELDS) == tuple(old):
        return
    from django.db.models import Q

    from .models import CableTermination

    q = Q()
    for f in CableTermination.POINT_FIELDS:
        if f in ("power_feed", "circuit_termination"):
            continue
        q |= Q(**{f"{f}__device_id": instance.pk})
    for cable_id in set(CableTermination.objects.filter(q).values_list("cable_id", flat=True)):
        schedule(cable_id)


def _manager_way(sender, instance, **kwargs):
    instance._way_out_was = ""
    if instance.pk is None or kwargs.get("raw") or not instance.rack_id:
        return
    from .models import RackPathway

    instance._way_out_was = RackPathway.objects.filter(pk=instance.pk).values_list(
        "way_out", flat=True).first() or ""


def _manager_way_changed(sender, instance, **kwargs):
    """Another way out of a rack's manager: the automatic ways through it
    follow, as they do when a device moves."""
    old = getattr(instance, "_way_out_was", "")
    instance._way_out_was = instance.way_out
    if kwargs.get("raw") or not instance.rack_id or old == instance.way_out:
        return
    _schedule_through(instance)


def _manager_way_gone(sender, instance, **kwargs):
    if instance.rack_id and instance.way_out:
        _schedule_through(instance)


def _schedule_through(pathway) -> None:
    from .models import CableWay

    keys = {pathway.key, f"manual:{pathway.pk}"} - {""}
    ways = CableWay.objects.filter(rack_id=pathway.rack_id, source="auto")
    for cable_id, hops in ways.values_list("cable_id", "hops"):
        if any(h.get("key") in keys for h in hops or []):
            schedule(cable_id)


def connect_signals() -> None:
    from django.db.models.signals import post_delete, post_save, pre_save

    from .models import CableTermination, Device, RackPathway

    pre_save.connect(_manager_way, sender=RackPathway, dispatch_uid="cable_ways_manager_way")
    post_save.connect(_manager_way_changed, sender=RackPathway,
                      dispatch_uid="cable_ways_manager_way_changed")
    post_delete.connect(_manager_way_gone, sender=RackPathway,
                        dispatch_uid="cable_ways_manager_way_gone")

    post_save.connect(_term_changed, sender=CableTermination,
                      dispatch_uid="cable_ways_term_saved")
    post_delete.connect(_term_changed, sender=CableTermination,
                        dispatch_uid="cable_ways_term_deleted")
    pre_save.connect(_device_place, sender=Device, dispatch_uid="cable_ways_device_place")
    post_save.connect(_device_moved, sender=Device, dispatch_uid="cable_ways_device_moved")


# ── lengths ────────────────────────────────────────────────────────────────

def length_estimate(cable) -> dict | None:
    """The cable's length from its recorded ways and its room route:
    ``{length_mm, ways: [{rack, end, length_mm}], route, run_mm,
    drop_a_mm, drop_b_mm, extra_mm, slack_mm}`` - the route's drops are
    from each rack's entry when that end has a way, else from the port
    (the floor plan's own). None when there is nothing to go on."""
    from core.effective_settings import cable_length_rules

    from .cable_routing import PlanRouter, length_total
    from .models import CableWay, FloorPlanCablePath

    ways = list(CableWay.objects.filter(cable=cable, state="recorded").select_related("rack"))
    way_docs = [{"rack": {"id": str(w.rack_id), "name": w.rack.name}, "end": w.end,
                 "length_mm": w.length_mm or 0} for w in ways]
    path = FloorPlanCablePath.objects.filter(cable=cable, riser__isnull=True).select_related(
        "floor_plan").order_by("created_at").first()
    if path is not None:
        m = PlanRouter(path.floor_plan).remeasure(cable, path)
        if m is not None:
            return {**m, "ways": way_docs, "route": path.floor_plan.name}
    same = next((w for w in ways if w.end == "AB" and w.length_mm), None)
    if same is not None:
        rules = cable_length_rules(cable.tenant_id)
        loops, slack, total = length_total(same.length_mm, rules)
        return {"length_mm": total, "ways": way_docs, "route": None, "run_mm": 0,
                "drop_a_mm": 0, "drop_b_mm": 0, "extra_mm": loops, "slack_mm": slack}
    if ways:
        return {"length_mm": None, "ways": way_docs, "route": None}
    return None


def remeasure_paths(cable) -> None:
    """Re-measure the cable's stored floor-plan routes (their drops now
    start at the racks' entries), and its length when a route computed it."""
    from .cable_routing import PlanRouter, write_length
    from .models import FloorPlanCablePath

    for path in FloorPlanCablePath.objects.filter(cable=cable, riser__isnull=True).select_related(
            "floor_plan"):
        m = PlanRouter(path.floor_plan).remeasure(cable, path)
        if m is None:
            continue
        fields = ["run_mm", "drop_a_mm", "drop_b_mm", "extra_mm", "slack_mm", "length_mm"]
        if all(getattr(path, f) == m[f] for f in fields):
            continue
        for f in fields:
            setattr(path, f, m[f])
        path.save(update_fields=[*fields, "updated_at"])
        if cable.length_source == "computed":
            write_length(cable, m["length_mm"])


def way_diameter_mm(cable) -> float:
    """A cable's outer diameter, else what its medium's usually is - the
    drawing's numbers (way-geometry.ts ``wayDiameterMm``)."""
    from .cable_types import outer_diameter

    size = outer_diameter(cable)
    if size:
        return float(size)
    t = (cable.type or "").lower()
    if "power" in t:
        return 8.0
    if re.search(r"smf|mmf|fib|os[12]|om[1-5]|aoc", t):
        return 3.0
    if "dac" in t or "twinax" in t:
        return 4.5
    if "cat6a" in t or "cat7" in t or "cat8" in t:
        return 7.5
    if "cat5" in t:
        return 5.5
    if "stack" in t:
        return 6.0
    return 6.1


def _usable_mm2(item: dict) -> float | None:
    """What a manager or an entry holds at its fill limit; None for one with
    no place in the rack (its kit no longer has it)."""
    size = inner_mm(item)
    return max(size[0] * size[1], 1) * max(item["fill_limit_pct"], 1) / 100 if size else None


def inner_mm(item: dict) -> tuple[float, float] | None:
    """The inside of a manager or an entry: across and deep."""
    g = item["geo"]
    if not g:
        return None
    if item["kind"] == "entry":
        w, d = g.get("w") or 0, g.get("d") or 0
    else:
        wall = 2 * g["wall"]
        across = g["z1"] - g["z0"] if item["kind"] == "horizontal" else g["x1"] - g["x0"]
        w = item["inner_w_mm"] if item["inner_w_mm"] is not None else max(1, across - wall)
        d = (item["inner_d_mm"] if item["inner_d_mm"] is not None
             else max(1, g["y1"] - g["y0"] - wall))
    return w, d


def load_by_pathway(rack, items, cable_ids) -> dict[str, dict]:
    """``{pathway id: {cables, full_pct}}`` in ``rack`` for its resolved
    ``items``: the recorded ways through each, of the cables ``cable_ids``
    (the ones the reader may view), and how full they make it, in percent of
    its fill limit."""
    from .models import CableWay

    return loads_of(items, CableWay.objects.filter(
        rack=rack, state="recorded", cable_id__in=cable_ids).select_related("cable__cable_type"))


def loads_of(items, ways) -> dict[str, dict]:
    """``load_by_pathway`` of the recorded ``ways`` given."""
    through: dict[str, list[float]] = {}
    for way in ways:
        size = way_diameter_mm(way.cable)
        for pid in {h.get("pathway") for h in way.hops or [] if h.get("pathway")}:
            through.setdefault(pid, []).append(size)
    out = {}
    for it in items:
        if not it["id"] or it["kind"] == "channel":
            continue
        sizes = through.get(it["id"], [])
        used = sum(math.pi * s * s / 4 for s in sizes)
        usable = _usable_mm2(it)
        out[it["id"]] = {"cables": len(sizes),
                         "full_pct": round(100 * used / usable) if usable else None}
    return out
