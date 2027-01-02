"""The 3D geometry of racks, their devices and cabinets.

The floor plan's 3D room (``FloorPlanViewSet.scene``) and a rack page's 3D
view (``RackViewSet.scene``, #248) draw a rack from the same dicts, so a rack
looks the same in both. Static structure only: live state keeps coming from
the floor plan's ``state`` action and the rack's ``port-state``.
"""
from __future__ import annotations

from django.db.models import Prefetch

from .face_ports import effective_image_ports
from .real_size import outer_mm, reach_mm

# Every relation of a rack's devices that ``device_geo`` reads.
RACK_DEVICE_LOOKUPS = (
    "devices__device_type", "devices__role",
    "devices__status", "devices__primary_ip",
    "devices__power_ports", "devices__power_outlets",
)


def load_racks(racks, devices=None) -> dict:
    """``{rack id: rack}`` for the ``racks`` queryset, with everything
    ``rack_geo`` reads prefetched. ``devices`` (a Device queryset) narrows
    each rack's devices - to the ones a caller may view; None keeps all."""
    from .models import RackPathway

    lookups: list = list(RACK_DEVICE_LOOKUPS)
    if devices is not None:
        lookups.insert(0, Prefetch("devices", queryset=devices))
    # The pathways ``pathways_geo`` resolves, the rack's and its type's.
    rows = RackPathway.objects.select_related("accessory_type", "device__device_type").order_by(
        "created_at", "id")
    lookups += [Prefetch("pathways", queryset=rows),
                Prefetch("rack_type__pathways", queryset=rows)]
    # The Look reads the rack's type and both kits (api.rack_look).
    racks = racks.select_related("rack_type__kit", "kit")
    return {r.id: r for r in racks.prefetch_related(*lookups)}


def look_context(user, tenant) -> dict:
    """What every rack's ``look`` in one scene shares: whether the reader
    gets the kits' own URLs (api.rack_kits.kit_doc), and the blanking
    panels the fill draws - the tenant's ``blanking`` accessory types with a
    model, for a reader who may view pluggables (else the room draws plain
    panels). ``types``: the tenant whose parts he may view, for
    ``managers_geo``."""
    from .models import AccessoryType
    from .port_plugs import may_view_types
    from .rack_kits import may_view

    blanks = []
    types = may_view_types(user, tenant)
    if types:
        from .model_3d import version_of

        for a in AccessoryType.objects.filter(
                tenant=tenant, kind="blanking", u_height__isnull=False
        ).exclude(model_3d="").exclude(model_3d__isnull=True).order_by("u_height", "name"):
            blanks.append({"u_height": a.u_height, "name": a.name,
                           "model_url": f"/api/accessory-types/{a.pk}/model/"
                                        f"?v={version_of(a.model_3d)}"})
    return {"kit_shared": may_view(user, tenant), "blanks": blanks,
            "types": tenant.pk if types else None}


def rack_look_geo(r, ctx: dict | None) -> dict:
    """The rack's resolved Look (api.rack_look.look_geo) with its kit's
    drawing doc and, when it fills empty units, the blanking panels."""
    from .rack_kits import kit_doc
    from .rack_look import look_geo

    ctx = ctx or {"kit_shared": False, "blanks": []}
    look = look_geo(r, lambda kit: kit_doc(kit, r, ctx["kit_shared"]))
    look["blanks"] = ctx["blanks"] if look["blanking_fill"] else []
    return look


def power_feed_types(racks) -> dict:
    """Power port id → the type of the feed its cable reaches ("primary" /
    "redundant"), for every inlet in ``racks`` that is cabled to a feed.

    Which redundant feed powers each PDU - the data-driven A/B signal the 3D
    room tints vertical strips by (primary vs redundant), instead of guessing
    from a name."""
    from .models import CableTermination

    inlet_ids = [
        p.id
        for r in racks
        for d in r.devices.all()
        for p in d.power_ports.all()
    ]
    feed_type_by_port: dict = {}
    if inlet_ids:
        # Two queries for the whole plan: the inlets' cables, then the
        # feed on the far end of each of those cables - not one query per
        # inlet (a 2,400-device hall paid 600 of them per scene load).
        inlet_terms = list(
            CableTermination.objects.filter(
                power_port_id__in=inlet_ids, cable__isnull=False
            ).values_list("power_port_id", "cable_id")
        )
        feed_by_cable = dict(
            CableTermination.objects.filter(
                cable_id__in={c for _, c in inlet_terms}, power_feed__isnull=False
            ).values_list("cable_id", "power_feed__type")
        )
        for port_id, cable_id in inlet_terms:
            if cable_id in feed_by_cable:
                feed_type_by_port[port_id] = feed_by_cable[cable_id]
    return feed_type_by_port


def image_url(request):
    """An image field → its URL, or None when it is empty.

    A same-origin path, not an absolute URL: one built from the request
    loses a non-443 port behind nginx, and the page's ``img-src 'self'``
    then refuses it (#557). ``request`` stays for the callers' signature.
    """

    def img(f):
        return f.url if f else None

    return img


def device_geo(d, img, feed_types) -> dict:
    """One racked device: placement, footprint, look and power names.
    ``img`` is ``image_url(request)``; ``feed_types`` is
    ``power_feed_types(...)``."""
    from .rack_mount import mount_of, side_offset_mm

    dt = d.device_type
    return {
        "id": str(d.id),
        "name": d.name,
        "position": d.position,
        # Stack member number: `{position}` in a photo marker's name
        # renders to it, so member 2's ports anchor on their markers.
        "vc_position": d.vc_position,
        "face": d.face or "",
        "rack_side": d.rack_side or "",
        # Zero-U side mounting - position is None for these; the 3D
        # room draws them as vertical strips on the named rail.
        "mount": d.mount or "",
        "mount_offset_mm": side_offset_mm(d),
        "mount_span_u": d.mount_span_u,
        "u_height": dt.u_height if dt else 1,
        "rack_width": (dt.rack_width if dt else "full") or "full",
        "is_full_depth": dt.is_full_depth if dt else True,
        # Ears and the faceplate's offset from the rail (api.rack_mount).
        "rack_mount": mount_of(dt, d.ear_position),
        # Its own measured size, else its type's: earless gear stands in
        # its units at this size, not stretched to the rack face.
        "width_mm": _mm(d.effective_width_mm),
        "height_mm": _mm(d.effective_height_mm),
        "depth_mm": _mm(d.effective_depth_mm),
        # Port labels on this device's quads: inherit / on / off.
        "port_labels": d.port_labels,
        # Effective airflow (device override, else type default) so the
        # 3D room can draw intake/exhaust glyphs. "" = unknown/passive.
        "airflow": d.effective_airflow,
        "role_color": d.role.color if d.role_id else "",
        "role_name": d.role.name if d.role_id else "",
        "device_type": dt.name if dt else "",
        "status": {"name": d.status.name, "color": d.status.color}
        if d.status_id else None,
        "primary_ip": d.primary_ip.ip_address
        if d.primary_ip_id else None,
        "serial_number": d.serial_number or "",
        "front_image": img(dt.front_image if dt else None),
        "rear_image": img(dt.rear_image if dt else None),
        "has_faceplate": bool(dt and dt.faceplate),
        # Photo-anchored port markers (per device type; denormalized
        # here like front_image so the 3D face can overlay them).
        "image_ports": effective_image_ports(d),
        # The device's REAL power component names - the room lays out
        # deterministic clickable quads (and cable anchors) for any of
        # these that no photo marker covers, incl. PDU strip outlets.
        "power_ports": [p.name for p in d.power_ports.all()],
        "power_outlets": [o.name for o in d.power_outlets.all()],
        # Per-outlet/-port phase leg (A/B/C, "" if unset) - the vertical
        # PDU strip colours its cells by this. Keyed by name so the
        # existing name-list consumers are untouched.
        # feed_leg lives on outlets (which leg of the feed each socket
        # carries); inlets have no leg, so only outlets contribute.
        "power_legs": {
            o.name: o.feed_leg for o in d.power_outlets.all()
        },
        # "primary" | "redundant" | "" - which redundant feed powers
        # this PDU (its whole strip tints by it: the A/B story).
        "power_feed_type": next(
            (
                feed_types[p.id]
                for p in d.power_ports.all()
                if p.id in feed_types
            ),
            "",
        ),
    }


def prepare_rack_models(racks, user, tenant) -> set:
    """Ready ``racks``' devices for their 3D models: what each has in its
    module bays (one batch, the reader's scope) and the ids of their types
    the reader may view - pass the result to ``rack_geo``."""
    from .model_3d import installed_parts

    devices = [d for r in racks for d in r.devices.all()]
    installed_parts(devices, user, tenant)
    return viewable_type_ids(user, tenant, devices)


def racked_device_geo(d, img, feed_types, viewable_types) -> dict:
    """A racked device and, with ``viewable_types`` (``prepare_rack_models``),
    the 3D model the room draws in its slot (``model_3d.effective``) - or,
    side-mounted 0U gear, on its rack kit's 0U channel."""
    from .model_3d import effective

    geo = device_geo(d, img, feed_types)
    dt = d.device_type
    # A 0U device with no side recorded hangs on a rail too (the room's
    # world.effectiveMount).
    placed = d.position is not None or bool(d.mount) or (
        dt is not None and dt.u_height == 0)
    geo["model"] = None if viewable_types is None or not placed else effective(
        d, type_viewable=bool(dt and dt.id in viewable_types), load_parts=False
    )
    if d.position is None and geo["model"]:
        ports, kinds = strip_ports(d)
        if ports:
            geo["strip_ports"] = ports
        if kinds:
            geo["strip_kinds"] = kinds
    return geo


def strip_ports(d) -> tuple[dict, dict]:
    """``({name: [x, y, z, nx, ny, nz, w, h]}, {name: kind})``: where a
    side-mounted strip's drawn model has its ports (its ``port:`` anchors),
    and the kind of those that are not its outlets or inlets. In metres
    in the model's own frame, ``w`` and ``h`` 0 when it gives no opening. The
    room hangs the model by that frame, so this needs no model file."""
    from .anchor_names import chassis_component
    from .model_3d import drawn_owner

    owner = drawn_owner(d)
    ports = ((owner.model_anchors if owner is not None else None) or {}).get("ports")
    if not isinstance(ports, dict):
        return {}, {}
    names = {p.name for p in d.power_ports.all()} | {o.name for o in d.power_outlets.all()}
    out, kinds = {}, {}
    for name, a in ports.items():
        if not isinstance(a, dict):
            continue
        kind = None
        if name not in names:
            kind, name = chassis_component(d, name) or (None, "")
            if kind is None or name in names or name in out or kind.startswith("power-"):
                continue
        p, n, s = a.get("p"), a.get("n") or (0, 0, 1), a.get("s") or (0, 0)
        if isinstance(p, list) and len(p) == 3 and len(n) == 3 and len(s) == 2:
            out[name] = [round(float(v), 4) for v in (*p, *n, *s)]
            if kind:
                kinds[name] = kind
    return out, kinds


#: A resolved pathway's fields the 3D views read (api.rack_pathways).
PATHWAY_FIELDS = ("key", "source", "kind", "subkind", "side", "face", "surface", "u_from",
                  "u_to", "inner_w_mm", "inner_d_mm", "fill_limit_pct", "label", "addon", "geo",
                  "lid", "has_lid")


def rack_pathways(r) -> list[dict]:
    """The rack's pathways resolved from what ``load_racks`` prefetched."""
    from .rack_pathways import resolve_rack

    type_rows = list(r.rack_type.pathways.all()) if r.rack_type_id else None
    return resolve_rack(r, rows=list(r.pathways.all()), type_rows=type_rows)


def pathways_geo(items) -> list[dict]:
    """The rack's shown pathways as the 3D views draw them: each manager,
    entry and 0U channel with its place in the rack (``geo``, mm:
    api.rack_pathways.Room) - the ones a cable way names by ``key``.
    ``items``: ``rack_pathways``."""
    out = []
    for it in items:
        if it["hidden"] or it["orphan"] or it["geo"] is None:
            continue
        doc = {f: it.get(f) for f in PATHWAY_FIELDS}
        doc["id"] = it["id"]
        if it["kind"] == "horizontal":
            # The part it is (``managers_geo``), or the device that draws it.
            acc, dev = it.get("accessory_type"), it.get("device")
            doc["part"] = str(acc.pk) if acc is not None and dev is None else None
            doc["device"] = str(dev.pk) if dev is not None else None
        out.append(doc)
    return out


def managers_geo(racks, ctx: dict | None) -> dict:
    """The parts the horizontal managers of ``racks`` are, each once by its
    id: its name, height and 3D model, with its channel (``run``) and
    openings (``passes``) where the model has them (api.rack_pathways.
    manager_pathway). Empty for a reader who may not view pluggables: the 3D
    views draw plain plates then."""
    from .model_3d import version_of

    tenant_id = (ctx or {}).get("types")
    out: dict = {}
    if tenant_id is None:
        return out
    for r in racks:
        rows = [*r.pathways.all(), *(r.rack_type.pathways.all() if r.rack_type_id else [])]
        for row in rows:
            a = row.accessory_type
            # A row over a rack type's says no kind; the part's units do.
            if (a is None or a.u_height is None or a.tenant_id != tenant_id
                    or str(a.pk) in out):
                continue
            pw = a.pathway if isinstance(a.pathway, dict) else {}
            out[str(a.pk)] = {
                "name": a.name,
                "u_height": a.u_height,
                "model_url": (f"/api/accessory-types/{a.pk}/model/?v={version_of(a.model_3d)}"
                              if a.model_3d else None),
                "run": pw.get("run"),
                "passes": pw.get("passes") or [],
            }
    return out


def _cable_ends(cable_ids) -> dict:
    """``{cable id: [{end, device, port, kind}]}``: each cable's ends on a
    device, oldest first."""
    from .models import CableTermination

    fields = [f for f in CableTermination.POINT_FIELDS
              if f not in ("power_feed", "circuit_termination")]
    values = ["cable_id", "end"]
    for f in fields:
        values += [f"{f}__device_id", f"{f}__name"]
    terms: dict = {}
    for t in CableTermination.objects.filter(cable_id__in=cable_ids).values(*values).order_by(
            "cable_id", "end", "created_at", "pk"):
        for f in fields:
            dev = t[f"{f}__device_id"]
            if dev is not None:
                terms.setdefault(t["cable_id"], []).append(
                    {"end": t["end"], "device": str(dev), "port": t[f"{f}__name"] or "",
                     "kind": f})
                break
    return terms


def cords_geo(devices, user, tenant) -> list[dict]:
    """The cables between two ports of ``devices`` (one rack's, already
    narrowed to what ``user`` may view) that ``user`` may view, with what a 3D
    view draws a patch cord by. A cable with more than one port at an end is
    left out. Whether it is drawn, and how, is the view's choice; nothing here
    is a route."""
    from .cable_scope import viewable_cable_ids
    from .models import CableTermination

    ids = {d.pk for d in devices}
    if not ids:
        return []
    by_cable: dict = {}
    for cable_id, end in CableTermination.objects.filter(_on_devices(ids)).values_list(
            "cable_id", "end"):
        by_cable.setdefault(cable_id, set()).add(end)
    both = {c for c, ends in by_cable.items() if ends == {"A", "B"}}
    shown = viewable_cable_ids(user, tenant, both) if both else set()
    if not shown:
        return []
    terms = _cable_ends(shown)
    names = {str(i) for i in ids}
    out = []
    for c in _cables(shown):
        ends = terms.get(c.pk, [])
        if [e["end"] for e in ends] != ["A", "B"] or any(e["device"] not in names for e in ends):
            continue
        out.append(_cord_doc(c, ends))
    return out


def _on_devices(ids):
    """The cable ends on a port of the devices ``ids``, as a ``Q``."""
    from django.db.models import Q

    from .models import CableTermination

    here = Q()
    for f in CableTermination.POINT_FIELDS:
        if f not in ("power_feed", "circuit_termination"):
            here |= Q(**{f"{f}__device_id__in": ids})
    return here


def _cables(ids):
    from .models import Cable

    return Cable.objects.filter(pk__in=ids).select_related("cable_type").order_by("numid", "pk")


def _cord_doc(c, ends: list[dict]) -> dict:
    """What a 3D view draws the cable ``c`` by, between ``ends``."""
    from .cable_types import min_bend, outer_diameter

    return {
        "cable_id": str(c.pk), "numid": c.numid, "label": c.label or "",
        "color": c.color or "", "type": c.type or "",
        "outer_diameter_mm": outer_diameter(c), "min_bend_mm": min_bend(c),
        "ends": ends,
    }


#: The connected racks a rack's 3D view asks for at first, and at most.
CONNECTED_RACKS = 4
CONNECTED_RACKS_MAX = 24


def connected_geo(rack, devices, user, tenant, limit: int = CONNECTED_RACKS) -> dict:
    """The racks with a cable to a port of ``devices`` (``rack``'s, already
    narrowed to what ``user`` may view), the one with the most cables first:
    ``total`` counts them, ``racks`` has the first ``limit`` with their cables
    (as ``cords_geo``, each end with its ``rack``).

    A cable counts when ``user`` may view it, and the device and the rack at
    its other end. Nothing tells of the others: not a name, not a number."""
    from auth_api import rbac

    from .cable_scope import viewable_cable_ids
    from .models import CableTermination, Device, Rack
    from .natural import natural

    here = {str(d.pk) for d in devices}
    if not here:
        return {"total": 0, "racks": []}
    terms = _cable_ends(set(
        CableTermination.objects.filter(_on_devices(here), cable__tenant=tenant).values_list(
            "cable_id", flat=True)))
    # {cable: (the ends in this rack, the ends across from them)}
    links: dict = {}
    for cable_id, ends in terms.items():
        for side in ("A", "B"):
            near = [e for e in ends if e["end"] == side and e["device"] in here]
            far = [e for e in ends if e["end"] != side and e["device"] not in here]
            if near and far:
                links[cable_id] = (near, far)
                break
    shown = viewable_cable_ids(user, tenant, set(links))
    beyond = {e["device"] for c in shown for e in links[c][1]}
    if not beyond:
        return {"total": 0, "racks": []}
    rack_of = {str(pk): rack_id for pk, rack_id in rbac.restrict_queryset(
        Device.objects.filter(tenant=tenant, pk__in=beyond, rack__isnull=False).exclude(
            rack_id=rack.pk),
        user, tenant, "device", "view").values_list("pk", "rack_id")}
    names = dict(rbac.restrict_queryset(
        Rack.objects.filter(tenant=tenant, pk__in=set(rack_of.values())),
        user, tenant, "rack", "view").order_by(natural("name"), "pk").values_list("pk", "name"))
    by_rack: dict = {pk: {} for pk in names}
    for cable_id in shown:
        near, far = links[cable_id]
        for e in far:
            at = rack_of.get(e["device"])
            if at in by_rack:
                by_rack[at].setdefault(cable_id, [
                    {**n, "rack": str(rack.pk)} for n in near]).append({**e, "rack": str(at)})
    # Stable: equal ones stay in the order of their names.
    order = sorted(by_rack, key=lambda pk: -len(by_rack[pk]))
    first = order[:limit]
    cables = {c.pk: c for c in _cables({c for pk in first for c in by_rack[pk]})} if first else {}
    return {"total": len(order), "racks": [{
        "id": str(pk), "name": names[pk], "cable_count": len(by_rack[pk]),
        "cables": [_cord_doc(c, sorted(by_rack[pk][c.pk], key=lambda e: e["end"]))
                   for c in cables.values() if c.pk in by_rack[pk]],
    } for pk in first]}


def ways_geo(racks, user, tenant) -> dict:
    """``{rack id: [way]}``: the stored cable ways (recorded and proposed;
    dismissed ones draw nothing) of the cables ``user`` may view, with what
    the 3D views draw them by - the cable's colour, type, label and outer
    diameter, and its ends in that rack (device, port name and kind)."""
    from .cable_scope import viewable_cable_ids
    from .cable_types import outer_diameter
    from .models import CableWay

    rack_ids = [r.pk for r in racks]
    if not rack_ids:
        return {}
    rows = list(CableWay.objects.filter(rack_id__in=rack_ids).exclude(state="dismissed")
                .select_related("cable__cable_type").order_by("rack_id", "cable_id"))
    shown = viewable_cable_ids(user, tenant, {w.cable_id for w in rows})
    rows = [w for w in rows if w.cable_id in shown]
    if not rows:
        return {}
    terms = _cable_ends(shown)
    from .manager_cables import drawn

    chosen = drawn(rack_ids)
    out: dict = {}
    for w in rows:
        c = w.cable
        ends = [e for e in terms.get(w.cable_id, []) if e["end"] in w.end]
        out.setdefault(w.rack_id, []).append({
            "id": str(w.pk), "cable_id": str(c.pk), "numid": c.numid, "label": c.label or "",
            "color": c.color or "", "type": c.type or "",
            "outer_diameter_mm": outer_diameter(c),
            "end": w.end, "state": w.state, "source": w.source, "exit": w.exit,
            "hops": [{"key": h.get("key"), "kind": h.get("kind"), "enter_u": h.get("enter_u"),
                      "leave_u": h.get("leave_u"),
                      **chosen.get((h.get("pathway"), str(c.pk)), {})} for h in w.hops or []],
            "length_mm": w.length_mm, "ends": ends,
        })
    return out


def rack_geo(r, img, feed_types, viewable_types=None, look_ctx=None, ways=None) -> dict:
    """One rack and the devices it holds, as the 3D views draw it. With
    ``viewable_types`` each positioned or side-mounted device carries its 3D model; its
    ``look`` the kit URLs and blanks of ``look_ctx`` (``look_context``). Its
    shown pathways with their places (``pathways_geo``), how far they reach
    past its width (``reach_mm``) and, given ``ways`` (``ways_geo``), the
    cable ways through it."""
    items = rack_pathways(r)
    return {
        "id": str(r.id),
        "name": r.name,
        "u_height": r.u_height,
        "starting_unit": r.starting_unit,
        "desc_units": r.desc_units,
        "width": r.width,
        "outer_width_mm": outer_mm(r, "outer_width_mm"),
        "outer_depth_mm": outer_mm(r, "outer_depth_mm"),
        "reach_mm": reach_mm(r, items, [d for d in r.devices.all() if d.mount]),
        "look": rack_look_geo(r, look_ctx),
        "devices": [
            racked_device_geo(d, img, feed_types, viewable_types)
            for d in r.devices.all()
            # Positioned gear AND side-mounted 0U strips - a mounted
            # PDU has no U position but very much exists in the room.
            if d.position is not None or d.mount
        ],
        "pathways": pathways_geo(items),
        "ways": (ways or {}).get(r.pk, []),
    }


def cabinet_geo(c, device_count: int) -> dict:
    """A cabinet as a closed box with its cable holes: the room shows the
    enclosure, not its plate. A size neither it nor its type records is the plate plus 50 mm,
    200 mm deep."""
    return {
        "id": str(c.id),
        "name": c.name,
        "outer_width_mm": outer_mm(c, "outer_width_mm") or c.inner_width_mm + 50,
        "outer_height_mm": outer_mm(c, "outer_height_mm") or c.inner_height_mm + 50,
        "outer_depth_mm": outer_mm(c, "outer_depth_mm") or 200,
        "device_count": device_count,
        "holes": [hole_geo(h) for h in c.holes.all()],
    }


def hole_geo(h) -> dict:
    """A cable hole of a cabinet: its middle on the outside of the box."""
    return {
        "id": str(h.pk),
        "label": h.label,
        "side": h.side,
        "along_mm": _mm(h.along_mm),
        "across_mm": _mm(h.across_mm),
        "shape": h.shape,
        "width_mm": _mm(h.width_mm),
        "height_mm": _mm(h.height_mm),
    }


#: Every relation of a floor-placed device that ``placed_device_geo`` reads.
PLACED_DEVICE_LOOKUPS = ("power_ports", "power_outlets")


def load_placed_devices(devices) -> dict:
    """``{device id: device}`` for devices placed straight on a floor plan,
    with what ``placed_device_geo`` reads joined or prefetched."""
    qs = devices.select_related(
        "device_type", "role", "status", "primary_ip"
    ).prefetch_related(*PLACED_DEVICE_LOOKUPS)
    return {d.id: d for d in qs}


def viewable_type_ids(user, tenant, devices) -> set:
    """The ids of these devices' types the reader may view: an inherited 3D
    model is fetched from the type's URL then, shared by every device of it."""
    from auth_api import rbac

    from .models import DeviceType

    ids = {d.device_type_id for d in devices if d.device_type_id}
    if not ids:
        return set()
    qs = DeviceType.objects.filter(tenant=tenant, id__in=ids)
    return set(
        rbac.restrict_queryset(qs, user, tenant, "devicetype", "view").values_list(
            "id", flat=True
        )
    )


def _mm(v):
    return float(v) if v is not None else None


def placed_device_geo(d, img, viewable_types) -> dict:
    """A device standing on the floor: the racked shape (``device_geo``),
    the type's body size, and the 3D model the room draws for it."""
    from .cameras import camera_of
    from .model_3d import effective
    from .model_ports import effective_model_ports

    dt = d.device_type
    geo = device_geo(d, img, {})
    geo["position"] = None
    # Its own measured size, else its type's, comes with device_geo.
    geo.update({
        "model": effective(d, type_viewable=bool(dt and dt.id in viewable_types)),
        # The ports mapped onto that model: its bounds fit the model before
        # the file loads, so a cable ends at its port from the first frame.
        "model_ports": effective_model_ports(d),
        # Its lenses and joints (api.cameras), null when it has none.
        "camera": camera_of(d),
    })
    return geo
