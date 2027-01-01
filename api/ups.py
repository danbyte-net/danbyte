"""UPS units and their batteries (docs/dcim/ups.md).

What a maker says about a type is kept on the type, as ``ups``::

    device type     {"kind": "ups", "kw": 30, "kva": 30, "phases_in": 3,
                     "phases_out": 3, "voltage_in": "400 V", "voltage_out": "400 V",
                     "efficiency_pct": 97, "battery": {...},
                     "runtime": [{"strings": 1, "points": [[10, 30], [30, 7]]}]}
                    {"kind": "battery", "battery": {...}}
    module type     {"kind": "power", "kw": 10, "kva": 10}
                    {"kind": "battery", "wh": 1100, "chemistry": "vrla", "life_years": 5}

``battery`` on a device type is one that is not in a module bay. A runtime
point is ``[load in kW, minutes]``, from the maker's own table.

:func:`summary` works out the rest for one device. **A string** is what counts
as one battery: the modules of the bays with the same ``group``, all of them
fitted; a module in a bay without a group; a built-in battery. Battery
cabinets join the UPS by a DC cable between two ``dc-terminal`` power ports,
one behind the other as well.

**Load** follows the cables from the UPS's outlets, and from the feeds of the
panels it supplies (``PowerPanel.ups``), to every power port they reach,
through PDUs. It is the sum of the allocated draws.

**Runtime** is only given from the maker's table, for exactly the strings there
are. Between two points the curve is read as a power law, as batteries give
less at a higher load: a straight line would promise too much.
"""
from __future__ import annotations

import math

from django.core.exceptions import ValidationError

from .bay_cover import next_names

CHEMISTRIES = [("vrla", "Lead-acid (VRLA)"), ("li-ion", "Lithium-ion"),
               ("nimh", "NiMH"), ("nizn", "Nickel-zinc"), ("supercap", "Supercapacitor")]
DC_TERMINAL = "dc-terminal"
MAX_DEPTH = 8
MAX_ROWS = 32
MAX_POINTS = 32

_KINDS = {"device": ("ups", "battery"), "module": ("power", "battery")}
_BATTERY = {"wh": (1, 10_000_000), "life_years": (1, 30)}
_NUMBERS = {"kw": (0.01, 10_000), "kva": (0.01, 10_000), "efficiency_pct": (1, 100)}


def _number(v, low, high):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    if not low <= v <= high:
        return None
    r = round(float(v), 2)
    return int(r) if r == int(r) else r


class _Reader:
    """Reads one mapping, and keeps what was wrong with it."""

    def __init__(self, raw, keys, bad, where=""):
        self.raw, self.bad, self.where, self.out = raw, bad, where, {}
        unknown = sorted(set(map(str, raw)) - set(keys))
        if unknown:
            bad.append(f"{where}Not a key Danbyte reads: {', '.join(unknown)}.")

    def _get(self, key):
        v = self.raw.get(key)
        return None if v in (None, "") else v

    def numbers(self, limits):
        for key, (low, high) in limits.items():
            v = self._get(key)
            if v is None:
                continue
            n = _number(v, low, high)
            if n is None:
                self.bad.append(f"{self.where}{key}: a number from {low} to {high}.")
            else:
                self.out[key] = n

    def choice(self, key, options):
        v = self._get(key)
        if v is None:
            return
        if v not in options:
            self.bad.append(f"{self.where}{key}: one of {', '.join(map(str, options))}.")
        else:
            self.out[key] = v

    def text(self, key, longest=32):
        v = self._get(key)
        if v is None:
            return
        v = str(v).strip()
        if len(v) > longest:
            self.bad.append(f"{self.where}{key}: at most {longest} characters.")
        elif v:
            self.out[key] = v


def _battery(raw, bad, where="battery: ", extra=()) -> dict:
    r = _Reader(raw, ("wh", "chemistry", "life_years", *extra), bad, where)
    r.numbers(_BATTERY)
    r.choice("chemistry", [k for k, _ in CHEMISTRIES])
    return r.out


def _runtime(raw, bad) -> list[dict]:
    if not isinstance(raw, list) or len(raw) > MAX_ROWS:
        bad.append(f"runtime: a list of at most {MAX_ROWS}.")
        return []
    out: dict[int, dict] = {}
    for n, row in enumerate(raw, 1):
        where = f"Runtime {n}: "
        if not isinstance(row, dict):
            bad.append(f"{where}a mapping with strings and points.")
            continue
        unknown = sorted(set(map(str, row)) - {"strings", "points"})
        if unknown:
            bad.append(f"{where}Not a key Danbyte reads: {', '.join(unknown)}.")
        strings = row.get("strings", 1)
        if isinstance(strings, bool) or not isinstance(strings, int) or not 1 <= strings <= 100:
            bad.append(f"{where}strings is a whole number from 1 to 100.")
            continue
        if strings in out:
            bad.append(f"{where}strings {strings} is there twice.")
            continue
        points = row.get("points")
        if not isinstance(points, list) or not 1 <= len(points) <= MAX_POINTS:
            bad.append(f"{where}points: 1 to {MAX_POINTS} of [kW, minutes].")
            continue
        clean = []
        for p in points:
            kw = _number(p[0], 0.01, 10_000) if isinstance(p, list) and len(p) == 2 else None
            minutes = _number(p[1], 0.1, 100_000) if kw is not None else None
            if minutes is None:
                bad.append(f"{where}a point is [kW, minutes], both above 0.")
                break
            clean.append([kw, minutes])
        else:
            clean.sort()
            if any(a[0] == b[0] for a, b in zip(clean, clean[1:], strict=False)):
                bad.append(f"{where}the same load is there twice.")
            elif any(a[1] < b[1] for a, b in zip(clean, clean[1:], strict=False)):
                bad.append(f"{where}more load can't give more minutes.")
            else:
                out[strings] = {"strings": strings, "points": clean}
    return [out[k] for k in sorted(out)]


def normalise(raw, owner: str) -> dict | None:
    """The stored shape of a type's ``ups`` block (``owner`` is ``device`` or
    ``module``), or None for none. Raises ValidationError naming what can't be
    used."""
    if raw in (None, "", {}):
        return None
    if not isinstance(raw, dict):
        raise ValidationError("A mapping with kind.")
    bad: list[str] = []
    kind = raw.get("kind")
    if kind not in _KINDS[owner]:
        raise ValidationError(f"kind: {' or '.join(_KINDS[owner])}.")
    if owner == "module" and kind == "battery":
        out = {"kind": kind, **_battery(raw, bad, "", ("kind",))}
    elif owner == "module":
        r = _Reader(raw, ("kind", "kw", "kva"), bad)
        r.numbers({k: _NUMBERS[k] for k in ("kw", "kva")})
        out = {"kind": kind, **r.out}
    else:
        keys = ("kind", "battery")
        if kind == "ups":
            keys += ("kw", "kva", "phases_in", "phases_out", "voltage_in", "voltage_out",
                     "efficiency_pct", "runtime")
        r = _Reader(raw, keys, bad)
        if kind == "ups":
            r.numbers(_NUMBERS)
            for key in ("phases_in", "phases_out"):
                r.choice(key, (1, 3))
            for key in ("voltage_in", "voltage_out"):
                r.text(key)
            if raw.get("runtime") not in (None, "", []):
                rows = _runtime(raw["runtime"], bad)
                if rows:
                    r.out["runtime"] = rows
        battery = raw.get("battery")
        if battery not in (None, "", {}):
            if isinstance(battery, dict):
                got = _battery(battery, bad)
                if got:
                    r.out["battery"] = got
            else:
                bad.append("battery: a mapping with wh, chemistry and life_years.")
        out = {"kind": kind, **r.out}
    if bad:
        raise ValidationError(bad)
    return out


def read_yaml(raw, owner: str, notes: list[str]) -> dict | None:
    """A type YAML's ``ups:`` block for an import: the stored shape, or None
    (noted) when it can't be used."""
    try:
        return normalise(raw, owner)
    except ValidationError as exc:
        notes.append(f"ups: {' '.join(exc.messages)} Not imported.")
        return None


def life_years(module_type) -> float | None:
    """How long the maker says a battery module lasts."""
    block = getattr(module_type, "ups", None) or {}
    return block.get("life_years") if block.get("kind") == "battery" else None


def replace_by(module_type, installed_on):
    """The day a module fitted on ``installed_on`` is due, or None."""
    from datetime import timedelta

    years = life_years(module_type)
    if not years or installed_on is None:
        return None
    whole = int(years)
    try:
        day = installed_on.replace(year=installed_on.year + whole)
    except ValueError:  # 29 February
        day = installed_on.replace(year=installed_on.year + whole, day=28)
    return day + timedelta(days=round((years - whole) * 365.25))


def runtime_at(points, kw: float) -> dict | None:
    """``{"minutes", "at_least"}`` at a load of ``kw``, or None above the
    highest load of the table. Below the lowest one the figure of that load
    is the least it gives."""
    if not points or kw <= 0 or kw > points[-1][0]:
        return None
    if kw <= points[0][0]:
        return {"minutes": points[0][1], "at_least": kw < points[0][0]}
    for (a, ta), (b, tb) in zip(points, points[1:], strict=False):
        if kw <= b:
            share = math.log(kw / a) / math.log(b / a)
            return {"minutes": round(ta * (tb / ta) ** share, 1), "at_least": False}
    return None


# ── one device ──────────────────────────────────────────────────────────────

def _far_ends(field: str, ids, tenant) -> set:
    """The power ports cabled to these ``field`` endpoints."""
    from .models import CableTermination

    mine = CableTermination.objects.filter(
        cable__tenant=tenant, **{f"{field}__in": ids}).values_list("cable_id", "end")
    sides = dict(mine)
    if not sides:
        return set()
    return {
        port for cable, end, port in CableTermination.objects.filter(
            cable_id__in=sides, power_port__device__tenant=tenant,
        ).values_list("cable_id", "end", "power_port_id") if end != sides[cable]
    }


def load_of(device, tenant) -> dict:
    """What hangs on ``device``: ``{"allocated_w", "maximum_w", "devices",
    "no_draw", "open_feeds"}`` - the allocated and the nameplate draw,
    how many devices, how many of their ports have no allocated draw, and how
    many feeds of its panels have no cable."""
    from .models import CableTermination, PowerFeed, PowerOutlet, PowerPort

    outlets = set(PowerOutlet.objects.filter(device=device).values_list("pk", flat=True))
    feeds = set(PowerFeed.objects.filter(
        tenant=tenant, power_panel__ups=device).values_list("pk", flat=True))
    cabled = set(CableTermination.objects.filter(power_feed__in=feeds).values_list(
        "power_feed_id", flat=True)) if feeds else set()
    ports = _far_ends("power_outlet", outlets, tenant) | _far_ends("power_feed", feeds, tenant)
    seen: set = set()
    loads: dict = {}
    for _ in range(MAX_DEPTH):
        ports -= seen
        if not ports:
            break
        seen |= ports
        rows = list(PowerPort.objects.filter(pk__in=ports).exclude(device=device).values_list(
            "pk", "device_id", "allocated_draw", "maximum_draw"))
        behind: dict = {}
        for pk, dev, inlet in PowerOutlet.objects.filter(
                device__in={r[1] for r in rows}).values_list("pk", "device_id", "power_port_id"):
            behind.setdefault(dev, []).append((pk, inlet))
        passing = set()
        for pk, dev, allocated, maximum in rows:
            # A device with outlets passes on what it gets: its own inlet
            # restates the draw of what it feeds.
            if dev in behind:
                passing |= {o for o, inlet in behind[dev] if inlet in (None, pk)}
            else:
                loads[pk] = (dev, allocated, maximum)
        ports = _far_ends("power_outlet", passing, tenant) if passing else set()
    return {
        "allocated_w": sum(a or 0 for _, a, _ in loads.values()),
        "maximum_w": sum(m or a or 0 for _, a, m in loads.values()),
        "devices": len({d for d, _, _ in loads.values()}),
        "no_draw": sum(1 for _, a, _ in loads.values() if a is None),
        "open_feeds": len(feeds - cabled),
    }


def battery_cabinets(device, tenant) -> list:
    """The battery cabinets on ``device``'s DC cables, also those behind
    another cabinet, in name order. Another UPS ends the walk."""
    from .models import Device, PowerPort

    found: dict = {}
    frontier = {device.pk}
    for _ in range(MAX_DEPTH):
        terminals = set(PowerPort.objects.filter(
            device__in=frontier, type=DC_TERMINAL).values_list("pk", flat=True))
        far = _far_ends("power_port", terminals, tenant) if terminals else set()
        new = Device.objects.filter(
            tenant=tenant, pk__in=PowerPort.objects.filter(
                pk__in=far, type=DC_TERMINAL).values("device"),
            device_type__ups__kind="battery",
        ).exclude(pk__in={device.pk, *found}).select_related("device_type")
        frontier = set()
        for d in new:
            found[d.pk] = d
            frontier.add(d.pk)
        if not frontier:
            break
    return sorted(found.values(), key=lambda d: (d.name, str(d.pk)))


def _batteries(device, modules, bays) -> dict:
    """One device's strings: ``{"strings", "wh", "wh_known", "incomplete"}``."""
    strings = 0
    wh = 0
    known = True
    incomplete = []

    def add(energies):
        nonlocal strings, wh, known
        strings += 1
        for e in energies:
            if e is None:
                known = False
            else:
                wh += e

    own = ((device.device_type.ups if device.device_type_id else None) or {}).get("battery")
    if own:
        add([own.get("wh")])
    fitted = {m.module_bay_id: (m.module_type.ups or {}) for m in modules}
    # A wide module fills its neighbours' bays too: those are not empty.
    filled = {name for m in modules if m.module_type.bay_width > 1
              for name in next_names(m.module_bay.name, m.module_type.bay_width)}
    groups: dict[str, list] = {}
    for bay in bays:
        block = fitted.get(bay.pk)
        if block is None and bay.name in filled:
            continue
        if bay.group:
            groups.setdefault(bay.group, []).append(block)
        elif block and block.get("kind") == "battery":
            add([block.get("wh")])
    for name, blocks in groups.items():
        batteries = [b for b in blocks if b and b.get("kind") == "battery"]
        if not batteries:
            continue
        if len(batteries) == len(blocks):
            add([b.get("wh") for b in batteries])
        else:
            incomplete.append({"group": name, "fitted": len(batteries), "bays": len(blocks)})
    return {"strings": strings, "wh": wh, "wh_known": known, "incomplete": incomplete}


def summary(device, user, tenant) -> dict | None:
    """What a UPS or battery cabinet can do as it is fitted now, or None for
    any other device. Names only what ``user`` may view."""
    from auth_api import rbac

    from .models import Device, Module, ModuleBay, PowerPanel

    block = (device.device_type.ups if device.device_type_id else None) or {}
    kind = block.get("kind")
    if kind not in _KINDS["device"]:
        return None
    cabinets = battery_cabinets(device, tenant) if kind == "ups" else []
    everyone = [device, *cabinets]
    modules: dict = {d.pk: [] for d in everyone}
    for m in Module.objects.filter(device__in=everyone).select_related(
            "module_type", "module_bay"):
        modules[m.device_id].append(m)
    bays: dict = {d.pk: [] for d in everyone}
    for bay in ModuleBay.objects.filter(device__in=everyone):
        bays[bay.device_id].append(bay)
    visible = set(rbac.restrict_queryset(
        Device.objects.filter(pk__in=[c.pk for c in cabinets]), user, tenant, "device", "view",
    ).values_list("pk", flat=True)) if cabinets else set()
    sources = []
    for d in everyone:
        got = _batteries(d, modules[d.pk], bays[d.pk])
        seen = d.pk == device.pk or d.pk in visible
        sources.append({
            "device": {"id": str(d.pk), "name": d.name} if seen else None, **got})
    dates = [m.replace_by for d in everyone for m in modules[d.pk]
             if m.replace_by and (m.module_type.ups or {}).get("kind") == "battery"]
    strings = sum(s["strings"] for s in sources)
    out = {
        "kind": kind,
        "strings": strings,
        "wh": sum(s["wh"] for s in sources) if all(s["wh_known"] for s in sources) else None,
        "batteries": [{k: v for k, v in s.items() if k != "wh_known"} for s in sources],
        "replace_by": min(dates).isoformat() if dates else None,
    }
    if kind == "battery":
        return out

    power = sorted((m.module_type.ups["kw"] for m in modules[device.pk]
                    if (m.module_type.ups or {}).get("kind") == "power"
                    and m.module_type.ups.get("kw")), reverse=True)
    frame = block.get("kw")
    fitted_kw = round(sum(power), 2) if power else None
    limits = [v for v in (frame, fitted_kw) if v is not None]
    rated = min(limits) if limits else None
    spare = None
    if len(power) > 1:
        rest = round(sum(power[1:]), 2)
        spare = min(rest, frame) if frame is not None else rest
    load = load_of(device, tenant)
    kw = load["allocated_w"] / 1000
    points = next((r["points"] for r in block.get("runtime") or []
                   if r["strings"] == strings), None)
    panels = PowerPanel.objects.filter(tenant=tenant, ups=device)
    out.update({
        "rated_kw": rated,
        "frame_kw": frame,
        "power_modules": len(power),
        # What is left with the largest power module gone.
        "one_lost_kw": spare,
        "load": load,
        "load_pct": round(kw / rated * 100, 1) if rated else None,
        "runtime": runtime_at(points, kw) if points else None,
        "runtime_full": runtime_at(points, rated) if points and rated else None,
        "has_table": points is not None,
        "panels": [
            {"id": str(p.pk), "name": p.name} for p in rbac.restrict_queryset(
                panels, user, tenant, "powerpanel", "view").order_by("name")
        ],
    })
    return out
