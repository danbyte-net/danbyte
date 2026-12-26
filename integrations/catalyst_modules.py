"""Network modules, power supplies and fans: which one sits in which bay.

What is known about a bay comes from one of these, the first that applies:

* ``controller`` - the controller reported the part, with its serial number;
* ``ports`` - only one module type explains the ports that were read;
* ``before`` - a person chose it for this device model on an earlier accept;
* ``likely`` - several types explain the ports and one is of the device's
  family, or the only one that does is of another family;
* ``only`` - a fan bay only one type fits.

The first two are certain and are installed without asking. The others are
filled in beforehand for a person to confirm; Automatic takes ``before`` too.
A power supply is never guessed. Nothing here replaces a module somebody put
in: another serial number in the same bay is a proposal of its own.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from api.models import ModuleBay
from api.module_fit import (
    FAN,
    PORTS,
    POWER,
    BayInfo,
    ModuleCatalog,
    TypeBays,
    TypeInfo,
    bay_names,
    explain_ports,
    likeliest,
    own_family,
    part_key,
)

from .models import CatalystFieldMap
from .servicenow_fields import digest, identity, side

KEEP, TAKE = CatalystFieldMap.KEEP, CatalystFieldMap.TAKE
CONTROLLER, FROM_PORTS, BEFORE, LIKELY, ONLY = "controller", "ports", "before", "likely", "only"
CERTAIN = (CONTROLLER, FROM_PORTS)
#: The one word the pages show.
SOURCES = {CONTROLLER: "Controller", FROM_PORTS: "Ports", BEFORE: "Remembered",
           LIKELY: "Likely", ONLY: "Only fit"}
MAX_PARTS = 300

_MEMBER = re.compile(r"\b(?:switch|member|stack)\s*#?\s*(\d{1,3})\b", re.I)
_OPTIC = re.compile(r"transceiver|\bq?sfp|gbic|\boptic", re.I)
_CARD = re.compile(r"network module|line ?card|uplink|supervisor|\bmodule\b", re.I)
_WHERE = {
    POWER: re.compile(r"(?:power\s*supply(?:\s*module)?|\bpsu|\bps|\bpem|\bpower)"
                      r"\s*[-_#]?\s*(\d{1,2}|[a-z])\b", re.I),
    FAN: re.compile(r"\bfan(?:\s*tray)?\s*[-_#]?\s*(\d{1,2}|[a-z])\b", re.I),
    PORTS: re.compile(r"(?:module|slot|line ?card|\bcard)\s*[-_#]?\s*(\d{1,2})\b", re.I),
}


# ─── What the controller says ────────────────────────────────────────────────


def part_row(raw: dict) -> dict | None:
    """What is kept of one piece of equipment; None without a part number."""
    from .catalyst_fields import text

    part = text(raw, "productId", "partNumber", limit=128)
    if not part:
        return None
    name = text(raw, "name")
    about = " ".join([name, text(raw, "vendorEquipmentType"), text(raw, "type"),
                      text(raw, "description")])
    kind = ""
    if re.search(r"power|\bpsu\b|\bpwr\b", f"{about} {part.replace('-', ' ')}", re.I):
        kind = POWER
    elif re.search(r"\bfan|fan\b", about, re.I):
        kind = FAN
    elif _CARD.search(about) and not (_OPTIC.search(about) and not re.search(
        r"network module|line ?card|uplink", about, re.I)):
        kind = PORTS
    out = {"p": part, "n": name}
    if serial := text(raw, "serialNumber"):
        out["s"] = serial
    if kind:
        out["k"] = kind
    return out


def of_member(parts: list[dict], member: int) -> tuple[list[dict], int]:
    """The parts of one stack member, and how many name no member. A device on
    its own (member 0) has them all."""
    if not member:
        return parts, 0
    mine, loose = [], 0
    for p in parts:
        m = _MEMBER.search(p.get("n") or "")
        if m is None:
            loose += 1
        elif int(m.group(1)) == member:
            mine.append(p)
    return mine, loose


def _tokens(bay: BayInfo) -> set[str]:
    last = re.search(r"([A-Za-z]|\d+)\W*$", bay.name)
    found = {bay.position, bay.label, last.group(1) if last else ""}
    return {t.casefold() for t in found if t and len(t) <= 3}


def _where(part: dict, kind: str) -> str:
    """The letter or number its name puts it at: ``Power Supply B`` → ``b``."""
    text = _MEMBER.sub(" ", part.get("n") or "")
    found = _WHERE.get(kind)
    m = found.search(text) if found else None
    return m.group(1).casefold() if m else ""


@dataclass
class Offer:
    """What is known about one empty bay."""

    bay: BayInfo
    type: TypeInfo | None = None
    source: str = ""
    serial: str = ""
    #: A reported part number the tenant has no module type for.
    part: str = ""

    @property
    def mark(self) -> str:
        return f"{self.type.id if self.type else ''}|{self.serial}"


def _takes(bay: BayInfo, part: dict, found: TypeInfo | None) -> bool:
    if bay.parts:
        return part_key(part["p"]) in {part_key(p) for p in bay.parts}
    return bay.kind == (found.kind if found else part.get("k"))


def place(parts: list[dict], bays: list[BayInfo], catalog: ModuleCatalog) -> dict[str, Offer]:
    """Each reported part in the bay it is in. One that fits several bays is
    placed by its name; when the names do not tell but every bay has the same
    part, the type is certain and the serial number is left out."""
    out: dict[str, Offer] = {}
    waiting: dict[str, list] = {}
    for p in parts[:MAX_PARTS]:
        found = catalog.match(p["p"])
        fits = [b for b in bays if _takes(b, p, found)]
        if not fits and p.get("k"):
            # Not on the bay's list, but the controller says it is in there.
            spot = _where(p, p["k"])
            fits = [b for b in bays if b.kind == p["k"] and spot and spot in _tokens(b)]
            fits = fits if len(fits) == 1 else []
        if not fits:
            continue
        spot = _where(p, fits[0].kind)
        named = [b for b in fits if spot and spot in _tokens(b)]
        if len(fits) > 1 and len(named) != 1:
            waiting.setdefault(part_key(p["p"]), []).append((p, found, fits))
            continue
        bay = named[0] if len(named) == 1 else fits[0]
        if bay.name not in out:
            out[bay.name] = Offer(bay, found, CONTROLLER, _serial(p), "" if found else p["p"])
    for rows in waiting.values():
        p, found, fits = rows[0]
        free = [b for b in fits if b.name not in out]
        if len(waiting) == 1 and free and len(rows) == len(free):
            serial = _serial(p) if len(rows) == 1 else ""
            for b in free:
                out[b.name] = Offer(b, found, CONTROLLER, serial, "" if found else p["p"])
    return out


def _serial(part: dict) -> str:
    serial = part.get("s") or ""
    return serial if identity(serial) else ""


def missing_types(parts: list[dict], model: str, catalog: ModuleCatalog) -> set[str]:
    """Reported modules, power supplies and fans without a module type."""
    return {p["p"] for p in parts if p.get("k") and part_key(p["p"]) != part_key(model)
            and catalog.match(p["p"]) is None}


# ─── Every bay ───────────────────────────────────────────────────────────────


class Modules:
    """Works the bays out for many devices of one connection."""

    def __init__(self, conn, catalog: ModuleCatalog | None = None):
        self.catalog = catalog or ModuleCatalog(conn.tenant)
        self.types = TypeBays(self.catalog)
        self.remembered = conn.module_choices or {}

    def installed(self, device_ids) -> dict:
        """``{device id: {bay name: module or None}}`` for devices with bays."""
        out: dict = {}
        for bay in ModuleBay.objects.filter(device_id__in=device_ids).select_related("module"):
            out.setdefault(bay.device_id, {})[bay.name] = getattr(bay, "module", None)
        return out

    def offers(self, type_id, *, model="", member=0, parts=(), ports=(), have=None,
               position=None, left=None, remembered=True) -> list[Offer]:
        """One :class:`Offer` per empty bay of a device of this type; ``have``
        are an existing device's bays, ``position`` its own stack member
        number, ``left`` the bays a person left empty."""
        bays = every = self.types.of(type_id)
        if have is not None:
            present = bay_names(bays, position)
            every = [present[n] for n in have if n in present]
            bays = [present[n] for n, module in have.items() if module is None and n in present]
        if not bays:
            return []
        mine, _loose = of_member(list(parts), member)
        # Among all bays: a part in a filled one is not another for an empty one.
        told = place(mine, every, self.catalog)
        chosen = (self.remembered.get(str(type_id)) or {}) if remembered else {}
        names = [p["n"] for p in ports if not p.get("v")]
        out = []
        for bay in bays:
            offer = told.get(bay.name) or self._work_out(
                bay, names, chosen, type_id, model, member)
            if left and left.get(bay.name) == offer.mark:
                offer = Offer(bay)
            out.append(offer)
        return out

    def _work_out(self, bay, names, chosen, type_id, model, member) -> Offer:
        found = explain_ports(bay, names, vc_position=member or None,
                              token=self.types.token(type_id))
        own = own_family(bay.fits, model)
        if len(found) == 1 and (found[0] in own or not own):
            return Offer(bay, found[0], FROM_PORTS)
        if bay.name in chosen:
            return Offer(bay, self.catalog.by_id.get(chosen[bay.name]), BEFORE)
        if one := likeliest(found, model):
            return Offer(bay, one, LIKELY)
        if bay.kind == FAN and len(bay.fits) == 1:
            return Offer(bay, bay.fits[0], ONLY)
        return Offer(bay)

    def entries(self, type_id, have, rule: str, *, model="", member=0, parts=(), ports=(),
                position=None, left=None) -> list[dict]:
        """The compared fields for an existing device: ``modules`` (empty bays
        to fill) and ``module_swap`` (another serial number in a bay)."""
        if not have:
            return []
        out = []
        facts = {"model": model, "member": member, "parts": parts, "ports": ports, "have": have,
                 "position": position, "left": left}
        offers = [o for o in self.offers(type_id, **facts) if o.type]
        # What was picked for the model a moment ago, on another row of the same
        # accept, must not read as a value that moved.
        plain = [o for o in self.offers(type_id, **facts, remembered=False) if o.type] or offers
        serials, swaps = self._differences(type_id, have, member, parts, position=position)
        if offers or serials:
            mark = digest([[o.bay.name, o.mark] for o in plain] + [
                [name, serial] for name, _m, serial in serials])
            names = [o.bay.name for o in offers] + [f"{n} serial" for n, _m, _s in serials]
            shown = ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4
                                            else "")
            empty = sum(m is None for m in have.values())
            out.append({
                "field": "modules", "label": "Modules", "mode": "fill",
                "danbyte": side("", f"{empty} empty"),
                "catalyst": side(mark, shown, raw=mark),
                "certain": bool(serials) or any(o.source in (*CERTAIN, BEFORE) for o in offers)})
        if swaps:
            mark = digest([[n, o.mark] for n, _m, o in swaps])
            entry = {
                "field": "module_swap", "label": "Swapped modules",
                "danbyte": side("x", "; ".join(
                    f"{n}: {m.module_type.name} {m.serial_number}" for n, m, _o in swaps)),
                "catalyst": side(mark, "; ".join(
                    f"{n}: {o.type.name} {o.serial}" for n, _m, o in swaps), raw=mark)}
            entry.update({"mode": "set"} if rule == TAKE else
                         {"mode": "choose", "required": True})
            out.append(entry)
        return out

    def _differences(self, type_id, have, member, parts, *, position=None) -> tuple[list, list]:
        """``(serials to fill in, swaps)`` among the filled bays, only from
        parts whose bay is known."""
        full = {n: m for n, m in have.items() if m is not None}
        if not full or not parts:
            return [], []
        present = bay_names(self.types.of(type_id), position)
        mine, _loose = of_member(list(parts), member)
        # Every bay takes part: which one a part is in depends on all of them.
        told = place(mine, list(present.values()), self.catalog)
        serials, swaps = [], []
        for name, module in full.items():
            offer = told.get(present[name].name) if name in present else None
            if offer is None or offer.type is None or not offer.serial:
                continue
            same_type = str(module.module_type_id) == offer.type.id
            ours = identity(module.serial_number)
            if ours == identity(offer.serial):
                continue
            if not ours:
                if same_type:
                    serials.append((name, module, offer.serial))
                continue
            swaps.append((name, module, offer))
        return serials, swaps


def models_of(changes, modules: Modules, *, visible=None) -> list[dict]:
    """What an accept of ``changes`` asks about modules: one entry per device
    type with bays, the one with most devices first.

    Alike bays without ports or power (``FAN 1`` to ``FAN 3``) are one line.
    ``found`` counts what is certain per type, ``likely`` what was worked out;
    ``open`` is how many devices the choice is for, ``chosen`` what to start
    with: a remembered choice, or the one fan that fits."""
    groups: dict = {}
    for change in changes:
        detail = change.detail or {}
        fresh = change.kind == "new"
        if not fresh and not any(e["field"] == "modules" for e in detail.get("entries") or []):
            continue
        type_id = (((detail.get("values") or {}).get("device_type") or {}).get("value")
                   if fresh else change.device.device_type_id)
        if type_id:
            groups.setdefault(str(type_id), []).append(change)
    modules.types.load(groups)
    out = []
    for type_id, rows in groups.items():
        bays = modules.types.of(type_id)
        if not bays:
            continue
        have = modules.installed([c.device_id for c in rows if c.kind != "new"])
        lines: dict = {b.name: {"found": {}, "likely": {}, "open": 0, "unknown": set(),
                                "start": None} for b in bays}
        for c in rows:
            detail = c.detail or {}
            mine = None if c.kind == "new" else have.get(c.device_id, {})
            for o in modules.offers(
                type_id, model=(detail.get("info") or {}).get("model", ""),
                member=(detail.get("stack") or {}).get("member", 0),
                parts=detail.get("parts") or [], ports=detail.get("ports") or [], have=mine,
                position=c.device.vc_position if c.device_id else None,
                left=getattr(c, "bays_left", None),
            ):
                line = lines[o.bay.name]
                if o.part:
                    line["unknown"].add(o.part)
                elif o.source in CERTAIN:
                    line["found"][o.type] = line["found"].get(o.type, 0) + 1
                else:
                    line["open"] += 1
                    if o.source == LIKELY:
                        line["likely"][o.type] = line["likely"].get(o.type, 0) + 1
                    elif o.source == BEFORE:
                        line["start"] = (o.type.id if o.type else "", BEFORE)
                    elif o.source == ONLY:
                        line["start"] = (o.type.id, ONLY)
        shown: list[dict] = []
        for bay in bays:
            line = lines[bay.name]
            if not line["found"] and not line["open"] and not line["unknown"]:
                continue  # filled on every device
            row = {
                "bays": [bay.name], "label": bay.name, "kind": bay.kind, "open": line["open"],
                "found": _counted(line["found"]), "likely": _counted(line["likely"]),
                "unknown": sorted(line["unknown"]),
                "chosen": line["start"][0] if line["start"] else None,
                "source": line["start"][1] if line["start"] else "",
                "options": [t.as_dict() for t in bay.fits
                            if visible is None or t.id in visible],
                # What to look for in the library when nothing fits.
                "find": "" if bay.fits else (sorted(line["unknown"]) or bay.parts or [""])[0],
            }
            last = shown[-1] if shown else None
            if last and bay.kind not in (PORTS, POWER) and _alike(last, row):
                last["bays"].append(bay.name)
                last["label"] = f"{last['bays'][0]}-{re.sub(r'^.*?(\d+)$', r'\1', bay.name)}"
            else:
                shown.append(row)
        if shown:
            out.append({"device_type": type_id, "devices": len(rows), "bays": shown})
    return sorted(out, key=lambda m: -m["devices"])


def _counted(found: dict) -> list[dict]:
    return [{**t.as_dict(), "count": n}
            for t, n in sorted(found.items(), key=lambda x: -x[1])]


def _alike(a: dict, b: dict) -> bool:
    """Numbered bays of one name with the same answers."""
    stem = re.fullmatch(r"(.*?)\d+", a["bays"][-1])
    other = re.fullmatch(r"(.*?)\d+", b["bays"][0])
    return bool(stem and other and stem.group(1) == other.group(1)) and all(
        a[k] == b[k] for k in ("kind", "open", "found", "likely", "unknown", "chosen", "options"))


def picked(offer: Offer, picks: dict | None, *, single: bool) -> tuple[str, str]:
    """``(module type id or "", serial)`` to install in the offer's bay.

    ``picks`` is ``{bay name: type id or ""}`` from a person: for one device
    (``single``) it decides everything, for a device model only what is not
    certain. None: nobody was asked."""
    asked = picks is not None and offer.bay.name in picks
    choice = (picks or {}).get(offer.bay.name) or ""
    mine = offer.type.id if offer.type else ""
    if single and asked:
        return choice, offer.serial if choice == mine else ""
    if offer.source in CERTAIN:
        return mine, offer.serial
    if asked:
        return choice, ""
    if offer.source == BEFORE or (picks is not None and offer.source == LIKELY):
        return mine, ""
    return "", ""
