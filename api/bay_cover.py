"""Modules that take more than one bay.

``ModuleType.bay_width`` counts the bays a module fills, its own included: the
others are the next ones of the same series, so a card of width 2 in ``SM 1``
covers ``SM 2``. A series is told by the name, never by the position: ``SM 1``,
``NIM 1`` and ``PSU1`` of one router may all have position 1.

:func:`refusal` is asked where a module goes into a bay, and only then. Overlaps
that are recorded already stay, and :func:`covered` points them out.
"""
from __future__ import annotations

import re

from django.db import connection

_LAST = re.compile(r"(\d+)(?=\D*$)")
MAX_WIDTH = 16


def next_names(name: str, width: int) -> list[str]:
    """The names of the bays that a module in ``name`` covers beside its own."""
    m = _LAST.search(name or "")
    if m is None:
        return []
    n, digits = int(m.group(1)), len(m.group(1))
    return [f"{name[:m.start()]}{str(n + i).zfill(digits)}{name[m.end():]}"
            for i in range(1, min(width, MAX_WIDTH))]


def refusal(module) -> str:
    """Why ``module`` can't go in its bay, or "". The device is locked, so that
    two installs at the same time can't both pass."""
    from .models import Device, Module, ModuleBay

    if connection.in_atomic_block:
        Device.objects.select_for_update(of=("self",), no_key=True).filter(
            pk=module.device_id).values_list("pk").first()
    bay, kind = module.module_bay, module.module_type
    others = list(Module.objects.filter(device=module.device_id).exclude(pk=module.pk)
                  .values_list("module_bay__name", "module_type__name", "module_type__bay_width"))
    # Its own bay may hold another one: that is refused elsewhere, or swapped.
    others = [o for o in others if o[0] != bay.name]
    mine = next_names(bay.name, kind.bay_width)
    taken = {name: (name, by) for name, by, _w in others}
    for name, by, width in others:
        for n in next_names(name, width):
            taken.setdefault(n, (name, by))
    if (hit := taken.get(bay.name)) is not None:
        return f"{bay.name} is covered by {hit[1]} in {hit[0]}."
    if kind.bay_width > 1:
        have = set(ModuleBay.objects.filter(
            device=module.device_id, name__in=mine).values_list("name", flat=True))
        if len(mine) < kind.bay_width - 1 or (gone := [n for n in mine if n not in have]):
            what = f"{gone[0]}, which this device doesn't have" if mine else "a bay next to it"
            return f"{kind.name} takes {kind.bay_width} bays. In {bay.name} it also needs {what}."
        for n in mine:
            if (hit := taken.get(n)) is not None:
                where = "holds" if hit[0] == n else "is covered by"
                return (f"{kind.name} takes {kind.bay_width} bays. In {bay.name} it also needs {n}, "
                        f"which {where} {hit[1]}.")
    return ""


def covers_in(rows) -> dict:
    """``{covered bay: the bay its module is in}`` of one device, or of a type
    with its reference modules, from rows with ``name`` and ``type``. The 3D view
    leaves the cover of such a bay off once that module is drawn."""
    out: dict = {}
    for r in rows:
        kind = r["type"]
        if kind is not None and kind.bay_width > 1:
            for n in next_names(r["name"], kind.bay_width):
                out.setdefault(n, r["name"])
    return out


def covered(device_ids) -> dict:
    """``{(device id, bay name): (module id, bay it is in, type name)}``."""
    from .models import Module

    out = {}
    for pk, device, bay, name, width in Module.objects.filter(
            device__in=device_ids, module_type__bay_width__gt=1).order_by("pk").values_list(
            "pk", "device", "module_bay__name", "module_type__name", "module_type__bay_width"):
        for n in next_names(bay, width):
            out.setdefault((device, n), (pk, bay, name))
    return out


def apply_yaml(kind, data: dict) -> list[str]:
    """``bay_width`` of a module type's YAML. A width set here stays."""
    raw = data.get("bay_width")
    if raw is None:
        return []
    if isinstance(raw, bool) or not isinstance(raw, int) or not 1 <= raw <= MAX_WIDTH:
        return [f"bay_width: {raw!r} is not a number from 1 to {MAX_WIDTH} - skipped."]
    if raw == kind.bay_width:
        return []
    if kind.bay_width != 1:
        return [f"bay_width: {raw} - this type has {kind.bay_width}; kept."]
    kind.bay_width = raw
    kind.save(update_fields=["bay_width", "updated_at"])
    return [f"bay_width: {raw} set."]
