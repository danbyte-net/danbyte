"""Compare a deployment with its blueprint (docs/features/blueprints.md#compare).

Read only. The deployment's stored body is rendered again with its stored
values at its site, as a review would, but nothing runs through the create
APIs: each rendered object is matched to the row the deployment recorded at
the same position, and the fields the blueprint sets are compared with the
live object. Each object is unchanged, changed (which fields, what the
blueprint says and what is there), missing, or not visible to the caller.
Rendered objects with no recorded row are listed as not there. Included
blueprints render from the bodies the deployment stored, so a child that
changed or was deleted since reads as it was deployed.
"""
from __future__ import annotations

import ipaddress
from types import SimpleNamespace

from django.apps import apps as django_apps

from . import engine, floor, schema
from . import lookup as existing
from .models import BlueprintDeployment, BlueprintDeploymentObject

#: What a name the caller may not view reads as.
HIDDEN = "something you can't see"

#: Blueprint field → model attribute, where they differ.
_ATTR = {
    "vlan": {"vid": "vlan_id"},
    "prefix": {"prefix": "cidr"},
    "ip": {"address": "ip_address", "interface": "assigned_interface"},
}
_LABEL = {
    "u_height": "Height", "facility_id": "Facility ID", "device_type": "Device type",
    "rack_type": "Rack type", "vid": "VID", "mtu": "MTU", "mgmt_only": "Management only",
    "dns_name": "DNS name", "length_unit": "Length unit", "vrf": "VRF",
    "a": "A end", "b": "B end", "ip": "Address",
    "cell_mm": "Cell size (mm)", "ceiling_mm": "Ceiling height (mm)",
    "elevation_mm": "Height (mm)", "width_mm": "Width (mm)",
    "side_height_mm": "Side height (mm)", "faces": "Front faces",
}


def _label(field: str, kind: str = "") -> str:
    if (kind, field) == ("cable", "type"):
        return "Medium"
    return _LABEL.get(field) or field.replace("_", " ").capitalize()


def _text(v) -> str:
    if v is None or v == "":
        return ""
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _same_net(a, b) -> bool:
    try:
        return ipaddress.ip_network(str(a), strict=False) == ipaddress.ip_network(str(b),
                                                                                  strict=False)
    except ValueError:
        return str(a) == str(b)


def _same_host(a, b) -> bool:
    try:
        return ipaddress.ip_interface(str(a)).ip == ipaddress.ip_interface(str(b)).ip
    except ValueError:
        return str(a) == str(b)


def _ends(cable) -> dict:
    """``{"a": {(device id, port name)}, "b": …}`` of a live cable."""
    out = {"a": set(), "b": set()}
    for t in cable.terminations.all():
        for f in schema.PORT_KINDS:
            if getattr(t, f"{f}_id", None):
                port = getattr(t, f)
                out[t.end.lower()].add((port.device_id, port.name, f))
    return out


def _port_text(dev_name, port) -> str:
    return f"{dev_name} {port}".strip()


def _shown(viewable, obj) -> str:
    """``obj``'s name, or :data:`HIDDEN` when the caller may not view it."""
    if obj is None:
        return ""
    if not viewable.may_view(obj._meta.model_name, obj.pk):
        return HIDDEN
    return engine._display(obj)


def _target(want, of, made, lookup):
    """What a ref names: one this deployment made, or ``{existing: …}``
    found the way the run found it."""
    if isinstance(want, dict):
        return existing.find(lookup, of, want["existing"])[0]
    return made.get(want)


def _compare(step, obj, made, lookup, viewable) -> list[dict]:
    """The fields of ``step`` that differ on ``obj``."""
    kind = step.kind
    changes = []
    catalogs = engine._catalogs()
    for fname, ftype in schema.KINDS[kind].items():
        # `from` (and a prefix's `length`) steer what is picked; they are not
        # fields on the object, so there is nothing to compare.
        if ftype.startswith("from:") or (kind == "prefix" and fname == "length"):
            continue
        want = step.fields.get(fname)
        if want is None:
            continue
        attr = _ATTR.get(kind, {}).get(fname, fname)
        expected, actual, same = _text(want), "", True
        if (kind, fname) == ("cable", "floor_plan"):
            # Not a field of the cable: that it has a route there.
            plan = _target(want, "floor_plan", made, lookup)
            same = plan is not None and floor.routed(plan, obj)
            expected = _shown(viewable, plan) if plan is not None else ""
            actual = expected if same else "No route"
        elif ftype == "points":
            live = obj.points or []
            # Trays are drawn to the half cell.
            same = [[round(v * 2) / 2 for v in p] for p in want] == live
            expected, actual = floor.points_text(want), floor.points_text(live)
        elif (kind, fname) == ("tile", "faces"):
            actual = floor.facing(obj.orientation)
            same = actual == want
        elif ftype.startswith("catalog:"):
            live = getattr(obj, attr, None)
            text_key = catalogs[ftype[8:]][1]
            same = live is not None and (str(live.pk) == str(want)
                                         or str(getattr(live, text_key, "")) == str(want))
            actual = engine._display(live) if live is not None else ""
        elif ftype.startswith("ref:"):
            target = _target(want, ftype[4:], made, lookup)
            live = getattr(obj, attr, None)
            same = target is not None and live is not None and live.pk == target.pk
            expected = (_shown(viewable, target) if target is not None
                        else _text(want.get("existing") if isinstance(want, dict) else want))
            actual = _shown(viewable, live)
        elif ftype == "iface":
            dev = _target({"existing": want["device"]} if want.get("existing")
                          else want["device"], "device", made, lookup)
            live = obj.assigned_interface
            same = (dev is not None and live is not None and live.device_id == dev.pk
                    and live.name == want["name"])
            expected = _port_text(_shown(viewable, dev) if dev else want["device"],
                                  want["name"])
            actual = (_port_text(_shown(viewable, live.device), live.name)
                      if live is not None else "")
        elif ftype == "end":
            dev = _target({"existing": want["device"]} if want.get("existing")
                          else want["device"], "device", made, lookup)
            live = _ends(obj)[fname]
            same = dev is not None and (dev.pk, want["port"], want.get("kind", "interface")) \
                in live and len(live) == 1
            expected = _port_text(_shown(viewable, dev) if dev else want["device"],
                                  want["port"])
            names = {}
            if live:
                from api.models import Device

                ids = {d for d, _, _ in live}
                viewable.prime("device", ids)
                names = {pk: (name if viewable.may_view("device", pk) else HIDDEN)
                         for pk, name in Device.objects.filter(pk__in=ids)
                         .values_list("pk", "name")}
            actual = ", ".join(sorted(
                HIDDEN if names.get(d) == HIDDEN else _port_text(names.get(d, ""), p)
                for d, p, _ in live))
        else:
            live = getattr(obj, attr, None)
            actual = _text(live)
            if kind == "prefix" and fname == "prefix":
                same = _same_net(live, want)
            elif kind == "ip" and fname == "address":
                same = _same_host(live, want)
                actual = _text(getattr(obj, "cidr", None) or live)
            elif ftype in ("int", "num"):
                try:
                    same = live is not None and float(live) == float(want)
                except (TypeError, ValueError):
                    same = False
            else:
                same = (live if live is not None else "") == want or _text(live) == _text(want)
        if not same:
            changes.append({"field": fname, "label": _label(fname, kind),
                            "expected": expected, "actual": actual})
    return changes


def compare(request, tenant, deployment: BlueprintDeployment) -> dict:
    base = {"state": deployment.state, "deployed_version": deployment.blueprint_version,
            "blueprint_version": deployment.blueprint.version if deployment.blueprint else None,
            "objects": [], "not_made": [], "counts": {}, "differs": False}
    if deployment.state == BlueprintDeployment.PLANNED:
        return {**base, "ok": False, "error": "Nothing was made yet: the deployment is planned."}
    if deployment.state == BlueprintDeployment.REMOVED:
        return {**base, "ok": False, "error": "This deployment was removed."}
    steps, _values, errors, value_errors, lookup = engine._prepare(
        request, tenant, SimpleNamespace(body=deployment.body), deployment.site,
        deployment.location, deployment.values, includes=deployment.includes or {})
    if errors or value_errors:
        first = errors[0]["message"] if errors else next(iter(value_errors.values()))
        return {**base, "ok": False, "error": f"The blueprint no longer renders: {first}"}

    rows = {r.position: r for r in deployment.items.all()}
    by_type: dict[str, list] = {}
    for r in rows.values():
        by_type.setdefault(r.object_type, []).append(r.object_id)
    live = {}
    for label, ids in by_type.items():
        try:
            model = django_apps.get_model(label)
        except (LookupError, ValueError):
            continue
        for obj in model._default_manager.filter(pk__in=ids):
            live[obj.pk] = obj
    viewable = floor.Viewable(request.user, tenant)
    for label, ids in by_type.items():
        viewable.prime(label.split(".")[-1], ids)

    made = {}
    for r in rows.values():
        if r.ref and r.object_id in live:
            made[r.ref] = live[r.object_id]

    counts = {"unchanged": 0, "changed": 0, "missing": 0, "hidden": 0, "not_made": 0}
    out, not_made = [], []
    for pos, step in enumerate(steps):
        r = rows.get(pos)
        if r is None or r.kind != step.kind:
            name = str(step.fields.get("name") or engine._tile_name(step)
                       or step.fields.get("address") or step.fields.get("prefix")
                       or schema.KIND_LABELS[step.kind][0])
            not_made.append({"kind": step.kind, "name": name})
            counts["not_made"] += 1
            continue
        obj = live.get(r.object_id)
        visible = viewable.may_view(r.object_type.split(".")[-1], r.object_id)
        row = {"key": str(r.pk), "kind": r.kind, "object_type": r.object_type, "role": r.role,
               "id": str(r.object_id) if visible and obj is not None else None,
               "name": r.name if visible else "Not visible to you", "changes": []}
        if not visible:
            row["state"] = "hidden"
        elif obj is None:
            row["state"] = "missing"
        elif r.role != BlueprintDeploymentObject.CREATED:
            # Adopted as it was: the blueprint never set its fields, so only
            # that it is still there counts.
            row["state"] = "unchanged"
        else:
            row["changes"] = _compare(step, obj, made, lookup, viewable)
            row["state"] = "changed" if row["changes"] else "unchanged"
        counts[row["state"]] += 1
        out.append(row)
    return {**base, "ok": True, "error": "", "objects": out, "not_made": not_made,
            "counts": counts,
            "differs": bool(counts["changed"] or counts["missing"] or counts["not_made"])}


def differing(request, tenant, deployments) -> list[str]:
    """Ids of the applied deployments that differ from their blueprint."""
    out = []
    for d in deployments:
        if d.state != BlueprintDeployment.APPLIED:
            continue
        result = compare(request, tenant, d)
        if result["ok"] and result["differs"]:
            out.append(str(d.pk))
    return out


__all__ = ["compare", "differing"]
