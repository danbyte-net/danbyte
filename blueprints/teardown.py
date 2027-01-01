"""Remove what a deployment made (docs/features/blueprints.md#removing-a-deployment).

Review, then remove. The review sorts every object the deployment recorded:

* **delete** - made by it (role ``created``), still there, unchanged;
* **keep** - changed since (edited after the deployment, or it gained
  things the blueprint did not make: a cable to another port, addresses
  added later, a device put in its rack) unless the person ticks it; or
  holding something that is kept; or adopted / existing (any role other
  than ``created``), which is never deleted;
* **gone** - already deleted.

Removing deletes the delete list in dependency order (cables, addresses,
prefixes, interfaces, devices, VLANs, trays, tiles, racks, floor plans), each
through its own viewset:
the type's ``delete`` permission, the row and site scope of its queryset,
and its ``perform_destroy`` (a prefix hands its addresses to the prefix
that still holds them). All or nothing. The deployment stays, marked
removed. A token built from what the review read (each object's
``updated_at``) makes sure what is removed is what was reviewed.

Gate: ``deploy`` on blueprints reaching the deployment's site (removing is
the inverse of deploying, and the same deliberate tool), plus ``delete`` on
every object it deletes.
"""
from __future__ import annotations

import hashlib
import json
from datetime import timedelta

from django.apps import apps as django_apps
from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from . import floor
from .models import Blueprint, BlueprintDeployment, BlueprintDeploymentObject

#: Delete order: what hangs on something goes before it.
ORDER = ["cable", "ip", "prefix", "interface", "device", "vlan", "tray", "tile", "rack",
         "floor_plan"]

#: Deployments recorded before 0.22 have no ``applied_at``: the newest object
#: they made, plus this much for the run's own later touches, stands in.
_LEGACY_SLACK = timedelta(seconds=60)
# How long after a device is made its type's interfaces may still be stamped.
_TYPE_SLACK = timedelta(seconds=5)

_DEVICE_POINTS = ("interface", "front_port", "rear_port", "console_port",
                  "console_server_port", "power_port", "power_outlet", "aux_port")


class Stale(Exception):
    """The objects moved since the review; carries the fresh one."""

    def __init__(self, review: dict):
        super().__init__("Something changed since the review.")
        self.review = review


# ── Gate ─────────────────────────────────────────────────────────────────

def check_gate(request, tenant, deployment: BlueprintDeployment) -> None:
    """Who may remove a deployment: ``deploy`` on blueprints at its site.
    Each object's ``delete`` is checked on its own."""
    from auth_api import rbac

    if deployment.tenant_id != tenant.pk:
        raise PermissionDenied("This deployment is not in the active tenant.")
    user = request.user
    if not rbac.has_action(user, tenant, "blueprint", "deploy"):
        raise PermissionDenied("You don't have permission to remove deployments.")
    # One grant must both fit the blueprint and reach the site, as for
    # deploying. A deleted blueprint matches no row constraint (an unsaved
    # row), so only a grant without constraints reaching the site passes.
    target = deployment.blueprint or Blueprint(tenant=tenant)
    if not rbac.can_act_at_site(user, tenant, "blueprint", "deploy", target,
                                deployment.site_id):
        sites = rbac.granted_site_ids(user, tenant, "blueprint", "deploy")
        if sites is not None and deployment.site_id not in sites:
            raise PermissionDenied(
                f"You may remove deployments only at sites you deploy to; "
                f"{deployment.site.name} is not one of them.")
        raise PermissionDenied("You don't have permission to remove this deployment.")


def _state_problem(deployment) -> str:
    if deployment.state == BlueprintDeployment.PLANNED:
        return "This deployment is planned; nothing was made yet. Cancel its planned change."
    if deployment.state == BlueprintDeployment.REMOVED:
        return "This deployment was already removed."
    return ""


# ── What hangs on an object ──────────────────────────────────────────────

def _ip_name(ip) -> str:
    return str(getattr(ip, "cidr", None) or ip.ip_address)


#: What a row the caller may not view reads as.
HIDDEN = "something you can't see"


def children_since(item, obj, baseline):
    """From when a device's interfaces count as added later: the deployment's
    baseline, or for a device an upgrade made after it, just after the device
    was made (its type's interfaces came with it, in the same request)."""
    made = getattr(obj, "created_at", None)
    if made and made > baseline:
        return made + _TYPE_SLACK
    return baseline


def _gained(kind, obj, ours: set, started, baseline, viewable, since=None) -> list[str]:
    """What this object gained that the blueprint did not make, as names;
    a row the caller may not view is never named. ``since``: when a device's
    interfaces count as later (default ``baseline``)."""
    from api.models import Cable, CableTermination, Device, Interface, IPAddress, Prefix

    out: list[str] = []
    hidden = False

    def say(rows, name):
        nonlocal hidden
        rows = list(rows)
        if not rows:
            return
        slug = rows[0]._meta.model_name
        viewable.prime(slug, [r.pk for r in rows])
        for r in rows:
            if viewable.may_view(slug, r.pk):
                out.append(name(r))
            else:
                hidden = True

    if kind in ("device", "interface"):
        if kind == "device":
            point = Q(pk__in=[])
            for f in _DEVICE_POINTS:
                point |= Q(**{f"{f}__device": obj})
            assigned = Q(assigned_device=obj) | Q(assigned_interface__device=obj)
        else:
            point = Q(interface=obj)
            assigned = Q(assigned_interface=obj)
        cables = Cable.objects.filter(
            pk__in=CableTermination.objects.filter(point).values("cable_id")).exclude(pk__in=ours)
        say(cables[:3], _cable_name)
        ips = IPAddress.objects.filter(assigned).exclude(pk__in=ours).distinct()
        say(ips[:3], lambda ip: f"address {_ip_name(ip)}")
    if kind == "device":
        later = Interface.objects.filter(device=obj, created_at__gt=since or baseline
                                         ).exclude(pk__in=ours)
        say(later[:3], lambda i: f"interface {i.name}")
    elif kind == "rack":
        say(Device.objects.filter(rack=obj).exclude(pk__in=ours)[:3],
            lambda d: f"device {d.name}")
    elif kind == "vlan":
        say(Prefix.objects.filter(vlan=obj).exclude(pk__in=ours)[:3],
            lambda p: f"prefix {p.cidr}")
        ifaces = (Interface.objects.filter(Q(vlan=obj) | Q(tagged_vlans=obj))
                  .exclude(pk__in=ours).select_related("device").distinct())
        say(ifaces[:3], lambda i: f"interface {i.device.name} {i.name}")
    elif kind == "prefix":
        # Addresses the run itself made (a gateway) fall with the prefix.
        ips = (IPAddress.objects.filter(prefix=obj).exclude(pk__in=ours)
               .exclude(created_at__gte=started, created_at__lte=baseline))
        say(ips[:3], lambda ip: f"address {_ip_name(ip)}")
    elif kind in ("floor_plan", "tray"):
        out += floor.gained(kind, obj, ours)
    if hidden:
        out.append(HIDDEN)
    return out


def _cable_name(c) -> str:
    return f"cable {c.label}" if c.label else (f"cable #{c.numid}" if c.numid else "a cable")


def _parents(kind, obj) -> list:
    """The objects that must stay when this one stays: deleting them would
    take it along, or leave it pointing nowhere."""
    if kind == "cable":
        out = []
        for t in obj.terminations.all():
            for f in _DEVICE_POINTS:
                if getattr(t, f"{f}_id", None):
                    port = getattr(t, f)
                    out += [port, port.device] if f == "interface" else [port.device]
        return out
    if kind == "ip":
        return [o for o in (obj.prefix, obj.assigned_interface,
                            getattr(obj.assigned_interface, "device", None)) if o is not None]
    if kind == "interface":
        return [obj.device]
    if kind == "device":
        return [obj.rack] if obj.rack_id else []
    if kind == "prefix":
        return [obj.vlan] if obj.vlan_id else []
    if kind == "tile":
        return [obj.floor_plan, *([obj.rack] if obj.rack_id else [])]
    if kind == "tray":
        return [obj.floor_plan]
    return []


def _stay_with(e, entries) -> list:
    """What stays with a kept object although it could go: the place of a
    rack this deployment made, and the trays a cable runs in."""
    if e["kind"] == "rack" and e["role"] == BlueprintDeploymentObject.CREATED:
        return [t["obj"] for t in entries
                if t["kind"] == "tile" and t["obj"] is not None
                and t["obj"].rack_id == e["obj"].pk]
    return list(e["obj"].trays.all()) if e["kind"] == "cable" else []


# ── Review ───────────────────────────────────────────────────────────────

def _load(rows):
    by_type: dict[str, list] = {}
    for r in rows:
        by_type.setdefault(r.object_type, []).append(r.object_id)
    live = {}
    for label, ids in by_type.items():
        try:
            model = django_apps.get_model(label)
        except (LookupError, ValueError):
            continue
        for obj in model._default_manager.filter(pk__in=ids):
            live[(label, obj.pk)] = obj
    return live


def _baseline(deployment, live):
    if deployment.applied_at:
        return deployment.applied_at
    made = [getattr(o, "created_at", None) for o in live.values()]
    made = [m for m in made if m]
    return (max(made) if made else deployment.created_at) + _LEGACY_SLACK


def review(request, tenant, deployment: BlueprintDeployment, include=()) -> dict:
    """What removing would delete and keep. ``include``: row ids of changed
    objects the person ticked to delete anyway."""
    from auth_api import rbac

    check_gate(request, tenant, deployment)
    include = {str(i) for i in include}
    rows = list(deployment.items.all())
    live = _load(rows)
    baseline = _baseline(deployment, live)
    # When the run began; deployments before 0.22 only have created_at.
    started = deployment.started_at or deployment.created_at
    ours = {r.object_id for r in rows}
    viewable = floor.Viewable(request.user, tenant)
    for label in {r.object_type for r in rows}:
        viewable.prime(label.split(".")[-1], [r.object_id for r in rows
                                              if r.object_type == label])

    entries = {}
    for r in rows:
        obj = live.get((r.object_type, r.object_id))
        visible = viewable.may_view(r.object_type.split(".")[-1], r.object_id)
        e = {"key": str(r.pk), "kind": r.kind, "object_type": r.object_type,
             "id": str(r.object_id) if visible and obj is not None else None,
             "name": r.name if visible else "Not visible to you",
             "role": r.role, "reasons": [], "changed": False, "ticked": False,
             "bucket": "delete", "obj": obj}
        entries[(r.object_type, r.object_id)] = e
        if obj is None:
            e["bucket"] = "gone"
            continue
        if r.role != BlueprintDeploymentObject.CREATED:
            e["bucket"] = "keep"
            e["reasons"].append("Was there before the deployment; never deleted.")
            continue
        stamp = getattr(obj, "updated_at", None)
        mine = max(baseline, r.synced_at) if r.synced_at else baseline
        if stamp and stamp > mine:
            e["reasons"].append("Edited after the deployment.")
        gained = _gained(r.kind, obj, ours, started, baseline, viewable,
                         since=children_since(r, obj, baseline))
        if gained:
            e["reasons"].append(f"Has {', '.join(gained)}, which the blueprint did not make.")
        if e["reasons"]:
            e["changed"] = True
            e["ticked"] = e["key"] in include
            if not e["ticked"]:
                e["bucket"] = "keep"

    # A kept object keeps what it hangs on.
    by_obj = {(o["obj"]._meta.label_lower, o["obj"].pk): o for o in entries.values()
              if o["obj"] is not None}
    moved = True
    while moved:
        moved = False
        for e in list(entries.values()):
            if e["bucket"] != "keep" or e["obj"] is None:
                continue
            for parent in [*_parents(e["kind"], e["obj"]), *_stay_with(e, entries.values())]:
                p = by_obj.get((parent._meta.label_lower, parent.pk))
                if p is None or p["bucket"] != "delete":
                    continue
                p["bucket"] = "keep"
                p["reasons"].append(f"Holds {e['name']}, which is kept.")
                moved = True

    blocked = []
    for e in entries.values():
        if e["bucket"] != "delete":
            continue
        slug = e["object_type"].split(".")[-1]
        if not rbac.can_act_on(request.user, tenant, slug, "delete", e["obj"]):
            blocked.append(e["name"])
            e["reasons"].append("You may not delete it.")

    def out(bucket):
        items = [e for e in entries.values() if e["bucket"] == bucket]
        items.sort(key=lambda e: (ORDER.index(e["kind"]) if e["kind"] in ORDER else 99))
        return [{k: v for k, v in e.items() if k not in ("obj", "bucket")} for e in items]

    problem = _state_problem(deployment)
    if not problem and blocked:
        problem = (f"You may not delete {', '.join(blocked[:3])}"
                   f"{' and more' if len(blocked) > 3 else ''}.")
    delete = out("delete")
    if not problem and not delete:
        problem = "Nothing to delete."
    result = {
        "state": deployment.state,
        "delete": delete,
        "keep": out("keep"),
        "gone": out("gone"),
        "ok": not problem,
        "problem": problem,
    }
    result["token"] = _token(deployment, live, entries) if not problem else ""
    return result


def _token(deployment, live, entries) -> str:
    data = sorted(
        [k[0], str(k[1]), str(getattr(o, "updated_at", "") or ""), entries[k]["bucket"]]
        for k, o in live.items() if k in entries
    )
    raw = json.dumps([str(deployment.pk), deployment.state, data], default=str).encode()
    return hashlib.sha256(raw).hexdigest()[:40]


# ── Remove ───────────────────────────────────────────────────────────────

def _viewset_for(kind):
    from .engine import _viewset_for as of

    return of(kind)


def _destroy(request, kind, obj):
    """Delete through the type's viewset, as ``DELETE /api/<type>/<id>/``."""
    from . import schema

    vs = _viewset_for(kind)()
    vs.request = request
    vs.args = ()
    vs.kwargs = {"pk": str(obj.pk)}
    vs.format_kwarg = None
    vs.action = "destroy"
    vs.headers = {}
    label = schema.KIND_LABELS[kind][1]
    try:
        vs.check_permissions(request)
        target = vs.get_object()
    except (PermissionDenied, Http404):
        raise PermissionDenied(f"You don't have permission to delete these {label}.") from None
    vs.perform_destroy(target)


def remove(request, tenant, deployment: BlueprintDeployment, token: str, include=()) -> dict:
    """Delete what the review said, all or nothing. Raises :class:`Stale`
    with a fresh review when it no longer matches ``token``."""
    from audit.context import cause

    with transaction.atomic():
        locked = BlueprintDeployment.objects.select_for_update().get(pk=deployment.pk)
        fresh = review(request, tenant, locked, include)
        if not fresh["ok"]:
            raise ValidationError({"detail": fresh["problem"]})
        if not token or token != fresh["token"]:
            raise Stale(fresh)
        rows = {str(r.pk): r for r in locked.items.all()}
        live = _load(rows.values())
        name = locked.blueprint_name
        why = (f"Removed deployment #{locked.numid} of blueprint {name}"
               if locked.numid else f"Removed deployment of blueprint {name}")[:255]
        with cause(why):
            for item in fresh["delete"]:
                r = rows[item["key"]]
                obj = live.get((r.object_type, r.object_id))
                if obj is None:
                    continue
                # A cascade from an earlier delete may have taken it already.
                if not type(obj)._default_manager.filter(pk=obj.pk).exists():
                    continue
                _destroy(request, r.kind, obj)
            locked.state = BlueprintDeployment.REMOVED
            locked.removed_at = timezone.now()
            locked.removed_by = request.user if request.user.is_authenticated else None
            locked.save(update_fields=["state", "removed_at", "removed_by", "updated_at"])
    return {"deleted": len(fresh["delete"]), "kept": len(fresh["keep"])}


__all__ = ["ORDER", "Stale", "check_gate", "remove", "review"]
