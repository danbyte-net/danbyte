"""Adopting what is already there (docs/features/blueprints.md).

When an object a blueprint would make already exists with the same identity
at the site, the deployment can take it over instead of failing: it is
recorded with role ``adopted`` and left exactly as it is. A clash stays an
error unless the entry says ``adopt: true`` or the person adopts that row
in the review.

The identity, per kind, from the create body the engine built:

* rack, device - the name at the site;
* interface - the name on its device;
* VLAN - the VID in its group, else among the site's VLANs without a group;
* prefix - the CIDR in its VRF, at the site or without a site;
* IP address - the address in its prefix's VRF;
* floor plan - the name at the site, in the same location or site-wide;
* tile - the rack on its floor plan;
* cable tray - the name on its floor plan.

Only a row the caller may view is ever adopted or offered.
"""
from __future__ import annotations

import ipaddress

from django.db.models import Q

#: kind → RBAC slug
_SLUGS = {
    "rack": "rack", "device": "device", "interface": "interface", "vlan": "vlan",
    "prefix": "prefix", "ip": "ipaddress", "floor_plan": "floorplan",
    "tile": "floorplantile", "tray": "floorplantray",
}


def _candidates(kind, body, tenant, site):
    from api.models import (
        VLAN,
        Device,
        FloorPlan,
        FloorPlanTile,
        FloorPlanTray,
        Interface,
        IPAddress,
        Prefix,
        Rack,
    )

    if kind == "rack":
        return Rack.objects.filter(site=site, name=body.get("name"))
    if kind == "device":
        return Device.objects.filter(tenant=tenant, site=site, name=body.get("name"))
    if kind == "interface":
        if not body.get("device_id"):
            return None
        return Interface.objects.filter(device_id=body["device_id"], name=body.get("name"))
    if kind == "vlan":
        qs = VLAN.objects.filter(tenant=tenant, vlan_id=body.get("vlan_id"))
        if body.get("group_id"):
            return qs.filter(group_id=body["group_id"])
        return qs.filter(site=site, group__isnull=True)
    if kind == "prefix":
        try:
            cidr = str(ipaddress.ip_network(str(body.get("cidr")), strict=False))
        except ValueError:
            return None
        return Prefix.objects.filter(tenant=tenant, vrf_id=body.get("vrf_id") or None,
                                     cidr=cidr).filter(Q(site=site) | Q(site__isnull=True))
    if kind == "ip":
        prefix = Prefix.objects.filter(pk=body.get("prefix_id"), tenant=tenant).first()
        host = str(body.get("ip_address") or "").split("/")[0]
        if prefix is None or not host:
            return None
        return IPAddress.objects.filter(tenant=tenant, vrf_id=prefix.vrf_id, ip_address=host)
    if kind == "floor_plan":
        return FloorPlan.objects.filter(tenant=tenant, site=site, kind="plan",
                                        location_id=body.get("location_id"),
                                        name=body.get("name"))
    if kind == "tile":
        return FloorPlanTile.objects.filter(floor_plan_id=body.get("floor_plan_id"),
                                            rack_id=body.get("link_id"))
    if kind == "tray":
        return FloorPlanTray.objects.filter(floor_plan_id=body.get("floor_plan_id"),
                                            name=body.get("name"))
    return None


def find(request, tenant, site, kind, body):
    """The existing object with this entry's identity that the caller may
    view, or None."""
    from auth_api import rbac

    qs = _candidates(kind, body, tenant, site)
    if qs is None:
        return None
    qs = rbac.restrict_queryset(qs, request.user, tenant, _SLUGS[kind], "view")
    found = list(qs[:2])
    return found[0] if len(found) == 1 else None


__all__ = ["find"]
