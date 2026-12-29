"""The parts list and physical checks of a blueprint review
(docs/features/blueprints.md, "Parts and checks").

``parts_of`` counts what a run makes - devices by type, racks by type or
height, cables by type and length - and never an adopted or existing row:
there is nothing to buy for those. ``rack_checks`` reads the figures the
rack pages show (``api.capacity``) for every rack the run fills, inside the
run's transaction, so the review says what the rack page will say after
apply. A check is a warning or an info line, never an error: apply is not
refused for one.
"""
from __future__ import annotations

from decimal import Decimal

EMPTY = {"devices": [], "racks": [], "cables": []}

#: What a rack the caller may not view is called; it gets no figures.
HIDDEN = "a rack you can't see"


def _length(value) -> str:
    if value is None:
        return ""
    d = Decimal(str(value)).normalize()
    return f"{d:f}"


def parts_of(objects) -> dict:
    """``{devices, racks, cables}``, each a list of counted rows, from the
    objects a run made (racks, devices and cables; anything else is
    ignored). Rows are sorted so the list reads the same every time."""
    from api.models import Cable, Device, Rack

    devices: dict = {}
    racks: dict = {}
    cables: dict = {}
    for obj in objects:
        if isinstance(obj, Device):
            dt = obj.device_type
            maker = dt.manufacturer.name if dt and dt.manufacturer_id else ""
            model = dt.model if dt else ""
            u = dt.u_height if dt else 0
            row = devices.setdefault((maker, model), {
                "manufacturer": maker, "model": model, "count": 0,
                "u_each": u, "u_total": 0})
            row["count"] += 1
            row["u_total"] += u
        elif isinstance(obj, Rack):
            rt = obj.rack_type if obj.rack_type_id else None
            maker = rt.manufacturer.name if rt and rt.manufacturer_id else ""
            name = rt.name if rt else ""
            row = racks.setdefault((maker, name, obj.u_height), {
                "manufacturer": maker, "type": name, "u_height": obj.u_height,
                "count": 0})
            row["count"] += 1
        elif isinstance(obj, Cable):
            label = (obj.cable_type.name if obj.cable_type_id
                     else obj.get_type_display() if obj.type else "")
            length = _length(obj.length)
            unit = (obj.length_unit or "") if length else ""
            row = cables.setdefault((label, length, unit), {
                "type": label, "length": length, "length_unit": unit, "count": 0})
            row["count"] += 1

    def ordered(rows, *keys):
        return sorted(rows.values(), key=lambda r: tuple(str(r[k]).lower() for k in keys))

    return {
        "devices": ordered(devices, "manufacturer", "model"),
        "racks": ordered(racks, "manufacturer", "type", "u_height"),
        "cables": ordered(cables, "type", "length_unit", "length"),
    }


def deployment_parts(deployment) -> dict:
    """A deployment's parts: as stored when it was applied (or staged), else
    counted from the objects it made that are still there (older
    deployments). Rows of this tenant only."""
    stored = (deployment.summary or {}).get("parts")
    if isinstance(stored, dict):
        return {k: list(stored.get(k) or []) for k in EMPTY}
    from api.models import Cable, Device, Rack

    from .models import BlueprintDeploymentObject

    items = deployment.items.filter(role=BlueprintDeploymentObject.CREATED,
                                    kind__in=("rack", "device", "cable"))
    ids: dict = {}
    for it in items:
        ids.setdefault(it.kind, []).append(it.object_id)
    tenant = deployment.tenant_id
    objs = [
        *Rack.objects.filter(tenant_id=tenant, pk__in=ids.get("rack", []))
        .select_related("rack_type__manufacturer"),
        *Device.objects.filter(tenant_id=tenant, pk__in=ids.get("device", []))
        .select_related("device_type__manufacturer"),
        *Cable.objects.filter(tenant_id=tenant, pk__in=ids.get("cable", []))
        .select_related("cable_type"),
    ]
    return parts_of(objs)


# ── Physical checks ──────────────────────────────────────────────────────

def _watts(w) -> str:
    w = float(w or 0)
    if abs(w) >= 1000:
        return f"{w / 1000:.1f} kW"
    return f"{round(w)} W"


def _kg(kg) -> str:
    kg = round(float(kg or 0), 1)
    return f"{kg:g} kg"


def _types(n: int) -> str:
    return f"{n} device type{'' if n == 1 else 's'}"


def _check(rack_ref, kind, level, text, used=None, limit=None) -> dict:
    return {"rack": rack_ref, "kind": kind, "level": level, "text": text,
            "used": used, "limit": limit}


def _missing_line(no_limit: str | None, no_figures: int, what: str) -> str | None:
    parts = []
    if no_limit:
        parts.append(no_limit)
    if no_figures:
        parts.append(f"no {what} figures for {_types(no_figures)}")
    if not parts:
        return None
    text = "; ".join(parts)
    return text[:1].upper() + text[1:]


def _checks_for(rack, ref) -> list[dict]:
    from api.capacity import (
        _is_distributor,
        bay_children,
        rack_cooling,
        rack_power,
        rack_space,
    )
    from api.models import weight_kg

    out = []
    devices = list(rack.devices.all())

    space = rack_space(rack)
    if space["u_height"] and space["u_free"] <= 0:
        out.append(_check(ref, "space", "warning",
                          f"Full: {space['u_used']} of {space['u_height']} U used",
                          space["u_used"], space["u_height"]))

    # Power: demand is the allocated draw, the nameplate where none is
    # allocated. A device with power ports but no draw on any is a gap.
    power = rack_power(rack)
    demand = power["allocated_w"] or power["maximum_w"]
    no_power = {d.device_type_id for d in devices
                if not _is_distributor(d) and (ports := list(d.power_ports.all()))
                and not any(p.allocated_draw or p.maximum_draw for p in ports)}
    if power["supply"] and demand > power["available_w"]:
        out.append(_check(ref, "power", "warning",
                          f"Power {_watts(demand)} of {_watts(power['available_w'])}",
                          demand, power["available_w"]))
    line = _missing_line(None if power["supply"] else "no power budget or supply",
                         len(no_power), "power")
    if line:
        out.append(_check(ref, "power", "info", line))

    cooling = rack_cooling(rack)
    heat = cooling["heat_allocated_w"] or cooling["heat_maximum_w"]
    no_heat = set()
    for d in devices:
        for one in (d, *bay_children(d)):
            dt = one.device_type
            if _is_distributor(one) or (dt is not None and dt.heat_output_w is not None):
                continue
            ports = list(one.power_ports.all())
            if ports and not any(p.allocated_draw or p.maximum_draw for p in ports):
                no_heat.add(one.device_type_id)
    if cooling["supply"] and heat > cooling["available_w"]:
        out.append(_check(ref, "cooling", "warning",
                          f"Heat {_watts(heat)} of {_watts(cooling['available_w'])} cooling",
                          heat, cooling["available_w"]))
    line = _missing_line(None if cooling["supply"] else "no cooling capacity",
                         len(no_heat), "heat")
    if line:
        out.append(_check(ref, "cooling", "info", line))

    total = 0.0
    no_weight = set()
    for d in devices:
        dt = d.device_type
        kg = weight_kg(dt.weight, dt.weight_unit) if dt else None
        if kg is None:
            no_weight.add(d.device_type_id)
        else:
            total += kg
    limit = weight_kg(rack.max_weight, rack.max_weight_unit)
    if limit and total > limit:
        out.append(_check(ref, "weight", "warning",
                          f"Weight {_kg(total)} of {_kg(limit)}",
                          round(total, 2), round(limit, 2)))
    line = _missing_line(None if limit else "no max weight", len(no_weight), "weight")
    if line:
        out.append(_check(ref, "weight", "info", line))
    return out


def rack_checks(request, tenant, made, *, show_new_ids=False) -> list[dict]:
    """The checks of every rack a run fills: the racks it made, and the
    existing racks it put a device it made into. A rack the caller may not
    view gets no figures, only one line that says so. ``show_new_ids``
    names the ids of racks the run made (apply; a review's are rolled
    back)."""
    from api.capacity import racked_devices_prefetch
    from api.models import Device, Rack
    from auth_api import rbac

    created = {o.pk for o in made if isinstance(o, Rack)}
    used = {o.rack_id for o in made if isinstance(o, Device) and o.rack_id}
    ids = created | used
    if not ids:
        return []
    others = ids - created
    visible = set(rbac.restrict_queryset(
        Rack.objects.filter(tenant=tenant, pk__in=others), request.user, tenant,
        "rack", "view").values_list("pk", flat=True)) if others else set()
    racks = (Rack.objects.filter(tenant=tenant, pk__in=created | visible)
             .prefetch_related(racked_devices_prefetch(), "power_feeds", "cooling_feeds"))
    out = []
    for rack in sorted(racks, key=lambda r: (r.name or "").lower()):
        new = rack.pk in created
        ref = {"id": str(rack.pk) if (show_new_ids or not new) else None,
               "name": rack.name}
        out += _checks_for(rack, ref)
    hidden = len(others - visible)
    if hidden:
        name = HIDDEN if hidden == 1 else f"{hidden} racks you can't see"
        out.append(_check({"id": None, "name": name}, None, "info", "No figures"))
    return out
