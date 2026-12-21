"""PLC stations (#570): a controller and its modules in slot order.

Membership lives on the Device rows (``station`` + ``station_slot``), as a
stack's does. This module holds the rules the station endpoints and the
device serializer share: the next free slot, renumbering (a drag on the
station page, or "Match rail"), moving the members on their rail into slot
order ("Rearrange rail"), how the slot order and the rail placement agree,
and a module's I/O summary.
"""
from __future__ import annotations

from decimal import Decimal

from django.db.models import F
from rest_framework.exceptions import ValidationError

#: The channel counts an I/O block may name, in the order they print.
IO_KINDS = ("di", "dq", "ai", "aq")
#: A slot number's ceiling - the model's validator.
MAX_SLOT = 999
#: What a renumber parks slots at while it shuffles them, above MAX_SLOT so
#: no parked slot clashes with a real one.
_PARK = 10000


# ── I/O summaries ───────────────────────────────────────────────────────────

def clean_io(value):
    """A device type's ``io`` as stored: ``{di, dq, ai, aq, voltage}`` with
    whole channel counts (0 left out) and a short voltage text; None or an
    all-empty block clears it."""
    if value in (None, "", {}):
        return None
    if not isinstance(value, dict):
        raise ValidationError("Channel counts and a voltage, as an object.")
    unknown = sorted(set(value) - {*IO_KINDS, "voltage"})
    if unknown:
        raise ValidationError(f"Unknown key: {', '.join(unknown)}.")
    out = {}
    for kind in IO_KINDS:
        n = value.get(kind)
        if n in (None, ""):
            continue
        if isinstance(n, bool) or not isinstance(n, int) or not 0 <= n <= 1024:
            raise ValidationError({kind: "A whole number from 0 to 1024."})
        if n:
            out[kind] = n
    voltage = value.get("voltage")
    if voltage not in (None, ""):
        if not isinstance(voltage, str) or len(voltage.strip()) > 32:
            raise ValidationError({"voltage": "At most 32 characters."})
        if voltage.strip():
            out["voltage"] = voltage.strip()
    return out or None


def io_of(device_type) -> dict | None:
    """The type's own I/O block, else the one its model pack's ``meta.io``
    named, else None."""
    if device_type is None:
        return None
    if device_type.io:
        return device_type.io
    state = device_type.pack_state if isinstance(device_type.pack_state, dict) else {}
    meta = state.get("meta") if isinstance(state.get("meta"), dict) else {}
    try:
        return clean_io(meta.get("io"))
    except ValidationError:
        return None


def io_summary(io) -> str:
    """``16 DI 24 V DC``, ``8 DI 8 DQ``; empty without channels or voltage."""
    if not isinstance(io, dict):
        return ""
    parts = [f"{io[k]} {k.upper()}" for k in IO_KINDS if io.get(k)]
    if io.get("voltage"):
        parts.append(str(io["voltage"]))
    return " ".join(parts)


# ── slots ────────────────────────────────────────────────────────────────────

def next_slot(station, *, exclude=None) -> int:
    """The slot after the station's last, or its first slot when empty."""
    qs = station.members.all()
    if exclude is not None:
        qs = qs.exclude(pk=exclude)
    last = max((s for s in qs.values_list("station_slot", flat=True) if s is not None),
               default=None)
    return station.first_slot if last is None else last + 1


def members(station) -> list:
    """The station's members in slot order, with what the station page and
    its rules read joined."""
    return list(
        station.members.select_related(
            "device_type", "role", "status", "din_rail", "cabinet", "site",
        ).order_by("station_slot", "name")
    )


def set_slots(station, slots: dict) -> list:
    """Give members new slot numbers at once: ``{device: slot}``. Swaps are
    fine - the slots are parked above the range first, so no two rows ever
    hold one slot. Each changed member gets its change-log entry. Returns
    the devices that moved."""
    from audit.bulk import log_bulk_update

    from .models import Device

    changed = {d: s for d, s in slots.items() if d.station_slot != s}
    if not changed:
        return []
    ids = [d.pk for d in changed]
    log_bulk_update(list(changed), {}, per_row={d.pk: {"station_slot": s}
                                                for d, s in changed.items()})
    Device.objects.filter(pk__in=ids).update(station_slot=F("station_slot") + _PARK)
    for d, s in changed.items():
        Device.objects.filter(pk=d.pk).update(station_slot=s)
        d.station_slot = s
    return list(changed)


def reorder(station, order) -> list:
    """Put the members in ``order`` (device ids, every member once), keeping
    the station's slot numbers - gaps included - and handing them out left to
    right. The station page's drag."""
    rows = members(station)
    by_id = {str(d.pk): d for d in rows}
    if not isinstance(order, list) or sorted(map(str, order)) != sorted(by_id):
        raise ValidationError({"order": "List every member of the station once."})
    numbers = sorted(d.station_slot for d in rows)
    return set_slots(station, {by_id[str(i)]: n for i, n in zip(order, numbers, strict=True)})


# ── slot order against the rail ─────────────────────────────────────────────

def _rail_key(d):
    return (d.din_rail.y_mm, d.din_rail.x_mm, d.din_offset_mm, d.station_slot)


def layout(rows) -> dict:
    """How the members' placement agrees with their slots: ``placed`` (on
    a rail), ``rails`` and ``cabinets`` they are spread over, ``loose``
    (members off any rail while others are on one) and ``order`` - true when
    left to right on the rail is slot order. One rail and slot order is the
    station drawn as it hangs."""
    placed = [d for d in rows if d.din_rail_id is not None]
    rails = {d.din_rail_id for d in placed}
    cabinets = {d.cabinet_id for d in placed}
    order = True
    if len(rails) == 1 and len(placed) > 1:
        by_rail = sorted(placed, key=_rail_key)
        order = [d.pk for d in by_rail] == [d.pk for d in sorted(placed, key=lambda d: d.station_slot)]
    return {
        "placed": len(placed),
        "rails": len(rails),
        "cabinets": len(cabinets),
        "loose": len(rows) - len(placed) if placed else 0,
        "order": order,
        "rail": (
            {"id": str(placed[0].din_rail_id), "label": placed[0].din_rail.label,
             "cabinet_id": str(placed[0].cabinet_id), "profile": placed[0].din_rail.profile}
            if len(rails) == 1 else None
        ),
    }


def match_rail(station) -> list:
    """Renumber the slots from the members' order on their rail: the
    station's slot numbers, handed out left to right. Needs every member on
    one rail."""
    rows = members(station)
    state = layout(rows)
    if state["rails"] != 1 or state["loose"]:
        raise ValidationError({"detail": "Match rail needs every member on one rail."})
    numbers = sorted(d.station_slot for d in rows)
    return set_slots(station, dict(zip(sorted(rows, key=_rail_key), numbers, strict=True)))


def rail_placements(station) -> tuple:
    """``(cabinet, placements)`` that move the members along their rail into
    slot order, packed side by side from where the leftmost one sits now -
    for ``api.din.arrange``, which checks them against the rest of the rail."""
    rows = members(station)
    state = layout(rows)
    if state["rails"] != 1 or state["loose"]:
        raise ValidationError({"detail": "Rearrange rail needs every member on one rail."})
    at = min(d.din_offset_mm for d in rows)
    placements = []
    for d in rows:
        width = (d.device_type.width_mm if d.device_type else None) or Decimal(0)
        placements.append({"device_id": str(d.pk), "din_rail_id": str(d.din_rail_id),
                           "din_offset_mm": str(at)})
        at += width
    return rows[0].cabinet, placements


def split_by(device_ids) -> list:
    """``[(station, a device of it)]`` for the stations that moving
    ``device_ids`` to another site would take apart: a member or the
    controller stays, or there is no controller to take the station along."""
    from .models import Device, Station

    ids = set(device_ids)
    moving = {d.station_id: d for d in Device.objects.filter(
        pk__in=ids, station__isnull=False)}
    out = []
    for st in Station.objects.filter(pk__in=moving).order_by("name", "pk"):
        if st.controller_id not in ids or st.members.exclude(pk__in=ids).exists():
            out.append((st, moving[st.pk]))
    return out
