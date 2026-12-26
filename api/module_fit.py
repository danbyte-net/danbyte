"""Which module types fit a bay, and which one the ports on a device prove.

``ModuleCatalog`` holds a tenant's module types, ``bays_of_types`` the bays
device types ship with. A bay whose template lists part numbers
(``suggested_modules``) takes exactly those; one that lists none takes the
types of the same maker and kind (ports, power or fan), told by the name.

``explain_ports`` works a module out from interface names. Only a type whose
ports are *all and only* the ports in the bay's slot counts: some switches
list the uplink ports of every module they could take, and those prove
nothing. It never says anything about power supplies and fans.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .anchor_names import long_form

PORTS, POWER, FAN, OTHER = "ports", "power", "fan", "other"
_FAN = re.compile(r"\bfan|blower", re.I)
_POWER = re.compile(r"\bps\b|\bpsu|\bps[-_ ]?[a-z0-9]\b|power|\bpem\b|\bpwr", re.I)
_SPLIT = re.compile(r"([a-z-]+)(\d+(?:/\d+)+)$")
#: Beside api.anchor_names: families that are never on a faceplate.
_MORE_SHORT = {"vl": "vlan", "lo": "loopback", "tu": "tunnel"}


def port_key(name: str) -> str:
    """``Gi1/0/1`` and ``GigabitEthernet1/0/1`` give the same key."""
    name = " ".join((name or "").split())
    m = re.fullmatch(r"([A-Za-z]+)\s?(\d.*)", name)
    if m and m.group(1).casefold() in _MORE_SHORT:
        name = _MORE_SHORT[m.group(1).casefold()] + m.group(2)
    return long_form(name).casefold().replace(" ", "")


def part_key(text) -> str:
    """A part number as it is compared; Cisco writes a spare with ``=``."""
    return str(text or "").strip().rstrip("=").casefold()


@dataclass(frozen=True)
class TypeInfo:
    """One module type."""

    id: str
    name: str
    part_number: str
    maker_id: str
    interfaces: tuple[str, ...] = ()
    has_power: bool = False

    @property
    def kind(self) -> str:
        if self.interfaces:
            return PORTS
        if self.has_power:
            return POWER
        return FAN if _FAN.search(f"{self.name} {self.part_number}") else OTHER

    def as_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "part_number": self.part_number}


@dataclass
class BayInfo:
    """One bay of a device type. ``name`` is the template's: a device's own
    bay may have its stack member number in it."""

    name: str
    label: str
    position: str
    parts: list[str] = field(default_factory=list)
    kind: str = OTHER
    fits: list[TypeInfo] = field(default_factory=list)


class ModuleCatalog:
    """The tenant's module types, those a person may see when ``rows`` says so."""

    def __init__(self, tenant, rows=None):
        from core.effective_settings import separation_enabled

        from .models import ModuleInterfaceTemplate, ModulePowerPortTemplate, ModuleType

        rows = ModuleType.objects.filter(tenant=tenant) if rows is None else rows
        # A site's local copy shares its origin's part number.
        rows = rows.filter(copied_from__isnull=True)
        if separation_enabled(tenant):
            rows = rows.filter(owning_site=None)
        names: dict = {}
        for pk, name in ModuleInterfaceTemplate.objects.filter(
            module_type__tenant=tenant).values_list("module_type_id", "name"):
            names.setdefault(pk, []).append(name)
        power = set(ModulePowerPortTemplate.objects.filter(
            module_type__tenant=tenant).values_list("module_type_id", flat=True))
        self.types = [
            TypeInfo(str(pk), name, part or "", str(maker or ""), tuple(names.get(pk, ())),
                     pk in power)
            for pk, name, part, maker in rows.order_by("name").values_list(
                "id", "name", "part_number", "manufacturer_id")]
        self.by_id = {t.id: t for t in self.types}
        self._parts: dict[str, list[TypeInfo]] = {}
        for t in self.types:
            for key in {part_key(t.part_number), part_key(t.name)} - {""}:
                self._parts.setdefault(key, []).append(t)

    def match(self, part: str) -> TypeInfo | None:
        """The one type with this part number, else None."""
        found = self._parts.get(part_key(part), [])
        return found[0] if len(found) == 1 else None

    def fitting(self, name: str, parts: list[str], maker_id: str) -> tuple[str, list[TypeInfo]]:
        """``(kind, types)`` of a bay, in the order its list has."""
        if parts:
            types = []
            for part in parts:
                types += [t for t in self._parts.get(part_key(part), []) if t not in types]
            kinds = {t.kind for t in types}
            kind = kinds.pop() if len(kinds) == 1 else kind_by_name(name)
            return kind, types
        kind = kind_by_name(name)
        return kind, [t for t in self.types if t.maker_id == maker_id and t.kind == kind
                      and kind != OTHER]


def kind_by_name(name: str) -> str:
    if _FAN.search(name or ""):
        return FAN
    if _POWER.search(name or ""):
        return POWER
    return PORTS if re.search(r"module|slot|uplink|line ?card|network", name or "", re.I) else OTHER


class TypeBays:
    """The bays of device types, read once each."""

    def __init__(self, catalog: ModuleCatalog):
        self.catalog = catalog
        self._bays: dict[str, list[BayInfo]] = {}
        self._tokens: dict[str, str | None] = {}

    def load(self, type_ids) -> None:
        from .models import DeviceType, InterfaceTemplate, ModuleBayTemplate, member_token

        ids = {str(i) for i in type_ids if i} - self._bays.keys()
        if not ids:
            return
        self._bays.update({i: [] for i in ids})
        makers = {str(pk): str(maker or "") for pk, maker in DeviceType.objects.filter(
            pk__in=ids).values_list("id", "manufacturer_id")}
        for t in ModuleBayTemplate.objects.filter(device_type_id__in=ids):
            dt = str(t.device_type_id)
            kind, fits = self.catalog.fitting(
                t.name, list(t.suggested_modules or []), makers.get(dt, ""))
            self._bays[dt].append(BayInfo(
                t.name, t.label, t.position, list(t.suggested_modules or []), kind, fits))
        names: dict[str, list[str]] = {}
        with_bays = [i for i in ids if self._bays[i]]
        for dt, name in InterfaceTemplate.objects.filter(
            device_type_id__in=with_bays, name__contains="{position",
        ).values_list("device_type_id", "name"):
            names.setdefault(str(dt), []).append(name)
        self._tokens.update({i: member_token(names.get(i, [])) for i in ids})

    def of(self, type_id) -> list[BayInfo]:
        if not type_id:
            return []
        self.load([type_id])
        return self._bays[str(type_id)]

    def token(self, type_id) -> str | None:
        return self._tokens.get(str(type_id))


def rendered(t: TypeInfo, bay: BayInfo, vc_position, token) -> list[str]:
    """The interface names ``t`` has in ``bay``."""
    from .models import render_module_component

    return [render_module_component(n, bay.position, vc_position, token) for n in t.interfaces]


def _slot(key: str) -> str:
    m = _SPLIT.fullmatch(key)
    return m.group(2).rpartition("/")[0] if m else ""


def explain_ports(bay: BayInfo, names, *, vc_position=None, token=None) -> list[TypeInfo]:
    """The fitting types whose ports are all and only the ports in the bay's
    slot. Two ports at least: one says too little."""
    if bay.kind != PORTS or not bay.parts:
        return []
    want = {t: {port_key(n) for n in rendered(t, bay, vc_position, token)} for t in bay.fits}
    slots = {_slot(k) for keys in want.values() for k in keys} - {""}
    there = {k for k in map(port_key, names) if _slot(k) in slots}
    return [t for t, keys in want.items() if len(keys) > 1 and keys == there]


def own_family(types: list[TypeInfo], model: str) -> list[TypeInfo]:
    """Those of the device's own family: C9300-NM-8X for a C9300-24P, not
    C3850-NM-8-10G."""
    family = part_key(model).partition("-")[0]
    return [t for t in types if family and part_key(t.part_number or t.name).startswith(
        (f"{family}-", f"{family}x-"))]


def likeliest(types: list[TypeInfo], model: str) -> TypeInfo | None:
    """The one type meant when the ports alone leave a doubt."""
    if len(types) == 1:
        return types[0]
    own = own_family(types, model)
    return own[0] if len(own) == 1 else None


def bay_names(bays: list[BayInfo], vc_position) -> dict[str, BayInfo]:
    """A device's own bay names → the type's bays."""
    from .models import render_component_name

    return {render_component_name(b.name, vc_position): b for b in bays}


def suggest_for_device(device, catalog=None) -> dict:
    """``{bay id: TypeInfo}`` for the empty bays the device's own interfaces
    explain."""
    from .models import Interface, ModuleBay

    if not device.device_type_id:
        return {}
    empty = list(ModuleBay.objects.filter(device=device, module__isnull=True))
    if not empty:
        return {}
    kinds = TypeBays(catalog or ModuleCatalog(device.tenant))
    by_name = bay_names(kinds.of(device.device_type_id), device.vc_position)
    names = None
    out = {}
    for bay in empty:
        info = by_name.get(bay.name)
        if info is None or info.kind != PORTS:
            continue
        if names is None:
            names = list(Interface.objects.filter(
                device=device, module__isnull=True).values_list("name", flat=True))
        found = explain_ports(info, names, vc_position=device.vc_position,
                              token=kinds.token(device.device_type_id))
        dt = device.device_type
        one = likeliest(found, dt.part_number or dt.model)
        if one is not None:
            out[bay.id] = one
    return out


def align_ports(module) -> int:
    """Give the device's own interfaces the spelling the module uses, before
    it adopts them: ``Te1/1/1`` and ``TenGigabitEthernet1/1/1`` are one port,
    and installing by name alone would make it two. Returns how many."""
    from .models import Interface, _module_interface_names

    wanted = {port_key(n): n for n in _module_interface_names(module)}
    if not wanted:
        return 0
    rows = list(Interface.objects.filter(device=module.device))
    have, done = {r.name for r in rows}, 0
    for row in rows:
        name = wanted.get(port_key(row.name))
        if name is None or row.name == name or name in have or row.module_id:
            continue
        have.add(name)
        fields = ["name", "updated_at"]
        if row.marker_key == row.name:
            row.marker_key = name
            fields.append("marker_key")
        row.name = name
        row.save(update_fields=fields)
        done += 1
    return done
