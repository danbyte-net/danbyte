"""The cables in a cabinet, for its 3D view (``/api/cabinets/<id>/cables/``).

Which way a cable takes through the ducts is not stored: the view works it
out from the ducts, the cable holes and where the ports are."""

from __future__ import annotations

from django.db.models import Prefetch, Q

from auth_api import rbac

from .cable_scope import viewable_cable_ids
from .cable_types import min_bend, outer_diameter
from .model_3d import effective, installed_parts
from .model_ports import effective_model_ports
from .models import Cable, CableTermination, Device

#: The ends a device has; the others hang off a panel or a circuit.
_DEVICE_POINTS = [
    f for f in CableTermination.POINT_FIELDS if f not in ("power_feed", "circuit_termination")
]


def payload(cabinet, user, tenant) -> dict:
    """Every cable the reader may view at a device in ``cabinet``. An end on
    a device they may not view says only that it is ``hidden``, and whether
    it is ``inside``."""
    inside = set(
        Device.objects.filter(tenant=tenant, cabinet=cabinet).values_list("pk", flat=True)
    )
    touches = Q()
    for field in _DEVICE_POINTS:
        touches |= Q(**{f"terminations__{field}__device_id__in": inside})
    found = set(
        Cable.objects.filter(tenant=tenant).filter(touches).values_list("pk", flat=True)
    ) if inside else set()
    shown = viewable_cable_ids(user, tenant, found)
    cables = list(
        Cable.objects.filter(pk__in=shown)
        .select_related("cable_type")
        .order_by("created_at", "pk")
        .prefetch_related(Prefetch(
            "terminations",
            queryset=CableTermination.objects.select_related(*CableTermination.POINT_FIELDS),
        ))
    )
    ends = {
        c.pk: [(t.end, t.point) for t in c.terminations.all() if t.point is not None]
        for c in cables
    }
    wanted = {
        p.device_id for rows in ends.values() for _end, p in rows
        if getattr(p, "device_id", None)
    }
    devices = {
        d.pk: d for d in rbac.restrict_queryset(
            Device.objects.filter(tenant=tenant, pk__in=wanted), user, tenant, "device", "view",
        ).select_related("device_type")
    }

    def end_of(end, point) -> dict:
        device_id = getattr(point, "device_id", None)
        row = {"end": end, "inside": device_id in inside}
        if device_id is None:
            return {**row, "device": None, "device_name": "", "port": ""}
        device = devices.get(device_id)
        if device is None:
            return {**row, "device": None, "device_name": "", "port": "", "hidden": True}
        return {**row, "device": str(device_id), "device_name": device.name or "",
                "port": point.name}

    here = [d for pk, d in devices.items() if pk in inside]
    installed_parts(here, user, tenant)
    model_ports = {
        str(d.pk): doc for d in here
        # As the cabinet's models are drawn: never a generated one.
        if effective(d, type_viewable=False, generate=False)
        and (doc := effective_model_ports(d))
    }
    return {
        "cables": [
            {
                "id": str(c.pk),
                "label": str(c),
                "type": c.type,
                "color": c.color,
                "outer_diameter_mm": outer_diameter(c),
                "min_bend_mm": min_bend(c),
                "ends": [end_of(*e) for e in ends[c.pk]],
            }
            for c in cables
        ],
        "hidden_count": len(found - shown),
        "model_ports": model_ports,
    }
