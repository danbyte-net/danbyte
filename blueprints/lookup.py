"""Existing objects a blueprint uses (docs/features/blueprints.md).

A blueprint names an object that is already there with ``{existing: ...}``
or an ``object`` parameter: a core switch to cable to, a VLAN for a prefix,
a parent prefix to allocate from. Every lookup is confined to the rows the
caller may view, in the tenant, at the target site (prefixes and VLANs
without a site count too: shared space). An id from the wizard is looked
up the same way, so it is never trusted on its own.

Changing such an object - cabling its port, adding an interface, giving
its interface an address - needs ``change`` on that row, checked through
its own viewset: :func:`check_change`.
"""
from __future__ import annotations

import ipaddress
import uuid

from django.db.models import Q
from rest_framework.exceptions import PermissionDenied

#: kind → (model label, RBAC slug, label)
_KINDS = {
    "device": ("api.Device", "device", "device"),
    "rack": ("api.Rack", "rack", "rack"),
    "vlan": ("api.VLAN", "vlan", "VLAN"),
    "prefix": ("api.Prefix", "prefix", "prefix"),
    "floor_plan": ("api.FloorPlan", "floorplan", "floor plan"),
}
# An object parameter goes by the RBAC slug.
_KINDS["floorplan"] = _KINDS["floor_plan"]


def _model(kind):
    from django.apps import apps

    return apps.get_model(_KINDS[kind][0])


def viewable(lookup, kind):
    """The rows of ``kind`` the caller may view in the tenant at the site
    (or, for VLANs and prefixes, with no site)."""
    from auth_api import rbac

    model = _model(kind)
    qs = model._default_manager.filter(tenant=lookup.tenant)
    if kind in ("device", "rack"):
        qs = qs.filter(site=lookup.site)
    elif kind in ("floor_plan", "floorplan"):
        # A live view shows another plan; nothing is placed on it here.
        qs = qs.filter(site=lookup.site, kind="plan")
    else:
        qs = qs.filter(Q(site=lookup.site) | Q(site__isnull=True))
    return rbac.restrict_queryset(qs, lookup.request.user, lookup.tenant,
                                  _KINDS[kind][1], "view")


def find(lookup, kind, value):
    """``(obj, error)``: the one ``kind`` at the site that ``value`` names -
    an id (an object parameter), else a name; a VID or name for a VLAN, a
    CIDR for a prefix. Remembered for the conflict token."""
    key = ("existing", kind, str(value))
    if key in lookup._cache:
        return lookup._cache[key]
    label = _KINDS[kind][2]
    where = lookup.site.name
    qs = viewable(lookup, kind)
    text = str(value).strip()
    try:
        found = list(qs.filter(pk=uuid.UUID(text))[:2])
    except ValueError:
        if kind == "vlan":
            found = list(qs.filter(vlan_id=int(text))[:2] if text.isdecimal()
                         else qs.filter(name=text)[:2])
        elif kind == "prefix":
            try:
                net = ipaddress.ip_network(text, strict=False)
            except ValueError:
                net = None
            found = list(qs.filter(cidr=str(net))[:2]) if net else []
        else:
            found = list(qs.filter(name=text)[:2])
    if len(found) == 1:
        lookup.note(found[0])
        out = (found[0], None)
    elif not found:
        out = (None, f"No {label} {text} at {where} that you can see.")
    else:
        out = (None, f"{text} names more than one {label} at {where}; "
                     "use a parameter to pick one.")
    lookup._cache[key] = out
    return out


def parents(lookup, spec: dict):
    """``(prefixes, error)``: the prefixes at the site a ``from: {status: …}``
    or ``from: {tag: …}`` names, lowest first."""
    key = ("parents", tuple(sorted(spec.items())))
    if key in lookup._cache:
        return lookup._cache[key]
    qs = viewable(lookup, "prefix").filter(site=lookup.site).select_related("status")
    if "status" in spec:
        qs = qs.filter(status__slug=spec["status"])
        said = f"status {spec['status']}"
    else:
        qs = qs.filter(tags__slug=spec["tag"])
        said = f"tag {spec['tag']}"
    rows = sorted(qs.distinct(), key=lambda p: (p.network is None, p.network.version
                                                if p.network else 0,
                                                p.network.network_address
                                                if p.network else 0))
    for p in rows:
        lookup.note(p)
    out = (rows, None) if rows else (
        None, f"No prefix with {said} at {lookup.site.name} that you can see.")
    lookup._cache[key] = out
    return out


def _viewset(kind):
    from api.viewsets import DeviceViewSet, PrefixViewSet, RackViewSet, VLANViewSet

    return {"device": DeviceViewSet, "rack": RackViewSet, "vlan": VLANViewSet,
            "prefix": PrefixViewSet}[kind]


def check_change(request, kind, obj) -> None:
    """``change`` on this row, as ``PATCH /api/<type>/<id>/`` would check it:
    the viewset's permission and its change-restricted queryset."""
    vs = _viewset(kind)()
    vs.request = request
    vs.args = ()
    vs.kwargs = {"pk": str(obj.pk)}
    vs.format_kwarg = None
    vs.action = "partial_update"
    vs.headers = {}
    name = getattr(obj, "name", None) or str(obj)
    try:
        vs.check_permissions(request)
    except PermissionDenied:
        raise PermissionDenied(f"You don't have permission to change {name}.") from None
    if not vs.get_queryset().filter(pk=obj.pk).exists():
        raise PermissionDenied(f"You don't have permission to change {name}.")


__all__ = ["check_change", "find", "parents", "viewable"]
