"""Deciding what each Catalyst Center record means for the inventory.

Reads only: :class:`Planner` turns what was read (:class:`Inventory`) into
:class:`Outcome` rows, for the preview (which shows them) and the sync (which
queues them) alike.

A record is matched by its stored link, then serial number, then management
address, then name at the same site. Several hits, or a hit that contradicts
the serial number, are reported and never resolved here. An address proves
nothing alone, because private ones overlap: see :meth:`Planner._address_doubt`.

``CatalystChange.detail`` per kind:

* all: ``values`` (the controller's side per field), ``info`` (what the record
  shows beyond the fields), ``notes``, ``link`` (its link, when it has one)
* ``new`` and ``ambiguous``: ``waits_for`` (a place whose site is still to be
  created)
* ``new``: ``ports``, ``parts``, ``stack``
* ``link``: ``matched_by``, ``entries`` (``catalyst_fields.compare``),
  ``ports``, ``parts``, ``stack``
* ``update``: ``entries``, ``ports``, ``parts``, ``stack``
* ``ambiguous``: ``reason``, ``candidates`` (device ids)
* ``site``: ``address``
* ``missing``: ``since``, ``status`` (the one proposed)
"""
from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field
from itertools import batched

from django.db.models import Q
from django.db.models.functions import Lower

from api.models import Device, DeviceRole, Interface, IPAddress, Site
from api.vrf_placement import Placement, existing_row, load_prefixes, place
from core.storable import UNSTORABLE

from .catalyst_fields import (
    DEVICE_COLUMNS,
    GROUPS,
    KEEP,
    NAME_LIMIT,
    PORT_COLUMNS,
    SiteTree,
    Unit,
    compare,
    fingerprint,
    give_keys,
    mac,
    needs_choice,
    share_ports,
    side,
    units_of,
    without_kept,
)
from .catalyst_modules import Modules, missing_types
from .models import CatalystChange, CatalystLink
from .servicenow_fields import TypeIndex, _squash, identity

C = CatalystChange
#: What an unclear match keeps of a proposal.
KEPT_WHEN_CONTESTED = ("values", "info", "notes", "ports", "parts", "stack", "link", "waits_for",
                       "waits_for_name")
#: Records compared per round of queries.
CHUNK = 200
MAKER = "Cisco"
ODD = "Could not be compared"
log = logging.getLogger("danbyte.external_sync")


@dataclass
class Place:
    """One mapped place: an existing site, or one still to be created."""

    name: str
    site_id: str | None = None
    create: bool = False


@dataclass
class Config:
    """The setup as a run uses it - the stored one, or a preview's draft."""

    #: Kinds of device to read → the role new ones get, or None.
    groups: dict[str, str | None]
    rules: dict[str, str]
    places: dict[str, Place]
    interfaces: bool = True
    modules: bool = True

    @classmethod
    def stored(cls, conn) -> Config:
        return cls(
            groups={g["key"]: g.get("role") for g in conn.groups or [] if g.get("key")},
            rules=dict(conn.field_maps.values_list("field", "rule")),
            places={m.ext_id: Place(m.name, str(m.site_id) if m.site_id else None, m.create)
                    for m in conn.site_maps.all()},
            interfaces=conn.read_interfaces, modules=conn.read_modules,
        )


@dataclass
class Inventory:
    """Everything one pass read, in the shapes of ``catalyst_fields``."""

    sites: list[dict] = field(default_factory=list)
    #: device id → the place it is assigned to.
    assigned: dict[str, str] = field(default_factory=dict)
    devices: list[dict] = field(default_factory=list)
    #: device id → its stack members.
    members: dict[str, list[dict]] = field(default_factory=dict)
    #: device id → its interfaces.
    ports: dict[str, list[dict]] = field(default_factory=dict)
    #: device id → its modules, power supplies and fans.
    parts: dict[str, list[dict]] = field(default_factory=dict)
    #: The site assignment could be read.
    placed: bool = True


@dataclass
class Outcome:
    unit: Unit
    #: A ``CatalystChange`` kind, "same" (nothing to do) or "skipped".
    kind: str
    device_id: object = None
    site_id: str | None = None
    detail: dict = field(default_factory=dict)
    needs_choice: bool = False
    link_id: object = None
    #: Differences exist but were all settled for Danbyte.
    settled: bool = False
    #: The device was deleted in Danbyte: never added again by itself.
    held: bool = False
    reason: str = ""
    fingerprint: str = ""


class Planner:
    def __init__(self, conn, config: Config, read: Inventory):
        self.conn, self.config, self.read = conn, config, read
        self.tenant = conn.tenant
        self.types = TypeIndex(self.tenant)
        self.tree = SiteTree(read.sites)
        self.placement = Placement.from_policy(conn)
        self.prefixes = None
        ids = {p.site_id for p in config.places.values() if p.site_id}
        self.sites = {str(pk): name for pk, name in Site.objects.filter(
            tenant=self.tenant, pk__in=ids).values_list("id", "name")}
        self.roles = {str(pk): name for pk, name in DeviceRole.objects.filter(
            tenant=self.tenant, pk__in=[r for r in config.groups.values() if r],
        ).values_list("id", "name")}
        self.counts: Counter = Counter()
        self.skipped: Counter = Counter()
        self.skip_samples: list[str] = []
        self.unmatched: Counter = Counter()
        self.unmatched_parts: Counter = Counter()
        self.modules = Modules(conn)
        #: Links whose record is still on the controller.
        #: ``{reachable: {link ids}}`` of the links met.
        self.seen_links: dict[str, set] = {}
        self.units = self._units()
        self._keys = {u.key for u in self.units}
        #: Management addresses found outside the connection's own VRF.
        self._other_vrf: set[str] = set()

    # ── the records ──────────────────────────────────────────────────

    def _units(self) -> list[Unit]:
        out: list[Unit] = []
        met: set[str] = set()
        for d in self.read.devices:
            if not d["id"]:
                self._note(d["name"], "No id")
                self.skipped["No id"] += 1
                self.counts["skipped"] += 1
                continue
            if d["id"] in met:  # the list moved while it was read
                continue
            met.add(d["id"])
            try:
                units = units_of(d, self.read.members.get(d["id"]))
                share_ports(units, self.read.ports.get(d["id"], []))
            except Exception as exc:  # noqa: BLE001 - one odd device never stops a run
                self._odd(d["name"], exc)
                self.counts["skipped"] += 1
                self.skipped[ODD] += 1
                continue
            for u in units:
                u.place = self.read.assigned.get(d["id"], "")
                u.parts = self.read.parts.get(d["id"], [])
            if d["group"] in self.config.groups:
                self.unmatched_parts.update(missing_types(
                    units[0].parts, units[0].model, self.modules.catalog))
            out += units
        give_keys(out)
        return out

    def _place(self, ext_id: str) -> str:
        """The mapped place ``ext_id`` belongs to, or ""."""
        return next((s for s in self.tree.chain(ext_id) if s in self.config.places), "")

    def _site(self, u: Unit) -> tuple[str | None, str]:
        """``(site id, place whose site is still to be created)``."""
        spot = self._place(u.place) if u.place else ""
        if not spot:
            return None, ""
        mapped = self.config.places[spot]
        if mapped.site_id in self.sites:
            return mapped.site_id, ""
        return None, spot if mapped.create else ""

    def _note(self, name: str, text: str) -> None:
        if len(self.skip_samples) < 200:
            self.skip_samples.append(f"{name or 'Unnamed device'}: {text}")

    def unstorable(self, unit) -> None:
        """The database can't hold what this record says: it is left out and
        named, and the run goes on."""
        self._note(unit.name, UNSTORABLE)
        self.counts["skipped"] += 1

    # ── one round ────────────────────────────────────────────────────

    def outcomes(self, tick=None) -> list[Outcome]:
        """Every record, decided. ``tick`` is called between rounds."""
        out: list[Outcome] = []
        for chunk in batched(self.units, CHUNK, strict=False):
            if tick is not None:
                tick()
            out += self._round(chunk)
        self._contest(out)
        for o in out:
            self.counts["read"] += 1
            self.counts[o.kind] += 1
            if o.kind == "skipped":
                self.skipped[o.reason] += 1
            else:
                o.fingerprint = fingerprint(
                    o.detail.get("values") or {}, o.detail.get("ports") or [])
        return out

    def _links(self, units) -> dict[str, CatalystLink]:
        """The link of each unit: by its key, else by the controller's id when
        the hardware behind that id is another one now."""
        rows = list(CatalystLink.objects.filter(connection=self.conn).filter(
            Q(key__in=[u.key for u in units]) | Q(ext_id__in={u.ext_id for u in units})))
        by_key = {k.key: k for k in rows}
        by_ext = {(k.ext_id, k.member): k for k in rows
                  if k.ext_id and k.key not in self._keys}
        found = {}
        for u in units:
            link = by_key.get(u.key) or by_ext.get((u.ext_id, u.member))
            if link is not None:
                found[u.key] = link
                self.seen_links.setdefault(u.reach, set()).add(link.pk)
        return found

    def _round(self, units) -> list[Outcome]:
        links = self._links(units)
        linked = {d["id"]: d for d in Device.objects.filter(
            tenant=self.tenant, pk__in=[k.device_id for k in links.values() if k.device_id],
        ).values(*DEVICE_COLUMNS)}
        loose = [u for u in units
                 if u.key not in links or links[u.key].device_id not in linked]
        addresses = self._addresses(units)
        by = self._candidates(loose, addresses)
        macs = self._macs([d for ds in by["address"].values() for d in ds])
        near = {d["id"] for level in by.values() for ds in level.values() for d in ds}
        taken = dict(CatalystLink.objects.filter(
            connection=self.conn, device__in=near).values_list("device_id", "key"))
        have: dict = {}
        if self.config.interfaces:
            for row in Interface.objects.filter(
                device__in=near | set(linked)).values(*PORT_COLUMNS):
                have.setdefault(row["device_id"], []).append(row)
        self.modules.types.load([d["device_type_id"] for d in linked.values()])
        bays = self.modules.installed(near | set(linked)) if self.config.modules else {}
        out = []
        for u in units:
            link = links.get(u.key)
            try:
                out.append(self._decide(u, link, linked, by, taken, addresses, have,
                                        macs, bays))
            except Exception as exc:  # noqa: BLE001 - one odd device never stops a run
                self._odd(u.name, exc)
                out.append(Outcome(u, "skipped", reason=ODD, link_id=link and link.pk))
        return out

    @staticmethod
    def _macs(devices) -> dict:
        """The MAC addresses on the interfaces of ``devices``, by device id."""
        found: dict = {}
        for device_id, value in Interface.objects.filter(
            device__in={d["id"] for d in devices}
        ).exclude(mac_address="").values_list("device_id", "mac_address"):
            found.setdefault(device_id, set()).add(mac(value))
        return found

    def _odd(self, name: str, exc: Exception) -> None:
        # The type only: the text may quote the record.
        log.warning("catalyst: a device could not be compared: %s", type(exc).__name__)
        self._note(name, ODD)

    def _addresses(self, units) -> dict[str, list]:
        ips = {u.ip for u in units if u.ip}
        found: dict[str, list] = {ip: [] for ip in ips}
        for row in IPAddress.objects.filter(
            tenant=self.tenant, ip_address__in=ips
        ).select_related("vrf"):
            found.setdefault(str(row.ip_address).split("/")[0], []).append(row)
        return found

    def _address_note(self, ip: str, rows: list, device_id) -> str:
        """Why ``ip`` can't be recorded for the device, or ""."""
        row, note = existing_row(self.tenant, ip, self.placement, rows=rows)
        if row is not None:
            if row.assigned_device_id and row.assigned_device_id != device_id:
                return f"{ip} belongs to another device"
            if row.assigned_vm_id:
                return f"{ip} belongs to a virtual machine"
            return ""
        if note:
            return note
        if self.prefixes is None:
            self.prefixes = load_prefixes(self.tenant)
        return place(self.tenant, ip, self.placement, prefixes=self.prefixes).detail

    @staticmethod
    def _names(u: Unit) -> list[str]:
        """The names a device may have here: the controller's, without the
        domain, and for a stack's active member the stack's own."""
        names = [u.name]
        if u.stack and u.stack["master"]:
            names.append(u.hostname)
        names += [n.partition(".")[0] for n in list(names)]
        return list(dict.fromkeys(n.casefold() for n in names if n))

    def _candidates(self, units, addresses) -> dict[str, dict]:
        """Devices that could be any of these units, by each identity."""
        serials = {identity(u.serial) for u in units} - {""}
        names = {n for u in units for n in self._names(u)}
        owners: dict = {}
        for u in units:
            row, _note = existing_row(
                self.tenant, u.ip, self.placement, rows=addresses.get(u.ip) or []
            ) if u.ip else (None, "")
            if row is not None and row.assigned_device_id:
                owners[u.ip] = row.assigned_device_id
                if row.vrf_id != self.placement.preferred_id:
                    self._other_vrf.add(u.ip)
        by: dict[str, dict] = {"serial": {}, "address": {}, "name": {}}
        if not (serials or names or owners):
            return by
        rows = (
            Device.objects.filter(tenant=self.tenant)
            .annotate(_serial=Lower("serial_number"), _name=Lower("name"))
            .filter(Q(_serial__in=serials) | Q(_name__in=names) | Q(pk__in=owners.values()))
            .values(*DEVICE_COLUMNS)
        )
        for d in rows:
            serial = identity(d["serial_number"])
            if serial:
                by["serial"].setdefault(serial, []).append(d)
            by["name"].setdefault(d["name"].casefold(), []).append(d)
            for ip, owner in owners.items():
                if owner == d["id"]:
                    by["address"].setdefault(ip, []).append(d)
        return by

    # ── one record ───────────────────────────────────────────────────

    def _skip(self, u: Unit, reason: str, link=None) -> Outcome:
        self._note(u.name or u.serial, reason)
        return Outcome(u, "skipped", reason=reason, link_id=link and link.pk)

    def _device_type(self, u: Unit) -> str | None:
        if not u.model:
            return None
        found = self.types.match(MAKER, [u.model]) or self.types.match("", [u.model])
        if found is None:
            self.unmatched[u.model] += 1
        return found

    def _values(self, u: Unit, site_id, device_id, addresses) -> tuple[dict, list[str]]:
        """The controller's side, and what of it could not be used."""
        notes, values = [], {}
        if u.name:
            values["name"] = side(u.name, raw=u.name)
        if identity(u.serial):
            values["serial_number"] = side(u.serial, raw=u.serial)
        type_id = self._device_type(u)
        if type_id:
            values["device_type"] = side(type_id, self.types.labels[type_id], raw=u.model)
        elif u.model:
            notes.append(f"No device type matches {u.model}")
        if u.version:
            values["software_version"] = side(u.version, raw=u.version)
        if site_id:
            values["site"] = side(site_id, self.sites[site_id], raw=u.place)
        role = self.config.groups.get(u.group)
        if role in self.roles:
            values["role"] = side(role, self.roles[role], raw=u.group)
        if u.ip:
            why = self._address_note(u.ip, addresses.get(u.ip) or [], device_id)
            if why:
                notes.append(why)
                self.counts["addresses_skipped"] += 1
            else:
                values["primary_ip"] = side(u.ip, raw=u.ip)
        if u.stack:
            values["stack"] = side(u.member, f"{u.hostname}, member {u.member}")
        return values, notes

    def _decide(self, u, link, linked, by, taken, addresses, have, macs,
                bays) -> Outcome:
        device = linked.get(link.device_id) if link else None
        if u.group not in self.config.groups:
            self.counts["not_chosen"] += 1
            return Outcome(u, "skipped", reason="Kind not chosen", link_id=link and link.pk)
        site_id, waits_for = self._site(u)
        if device is None:
            if not u.name:
                return self._skip(u, "No name", link)
            if len(u.name) > NAME_LIMIT:
                return self._skip(u, "Name is too long", link)
            if u.place and not site_id and not waits_for:
                self.counts["left_out"] += 1
                return Outcome(u, "skipped", reason="Building left out",
                               link_id=link and link.pk)
            how, device, reason, candidates = self._match(
                u, site_id, waits_for, by, taken, macs)
        else:
            how, reason, candidates = "link", "", []

        device_id = device["id"] if device else None
        values, notes = self._values(u, site_id, device_id, addresses)
        detail = {
            "values": values,
            "info": {
                "model": u.model, "hostname": u.hostname, "family": u.family, "role": u.role,
                "location": self.tree.path(u.place), "status": u.status, "software": u.os,
                "reach": u.reach,
                "kind": dict(GROUPS).get(u.group, ""),
            },
            "notes": notes,
        }
        if self.config.interfaces and u.ports:
            detail["ports"] = u.ports
        if self.config.modules and u.parts:
            detail["parts"] = u.parts
        if u.stack:
            detail["stack"] = {**u.stack, "member": u.member, "name": u.hostname}
        if link:
            detail["link"] = str(link.pk)
        common = {"link_id": link.pk if link else None, "site_id": site_id, "detail": detail}

        if device is None and waits_for:
            detail.update(waits_for=waits_for,
                          waits_for_name=self.config.places[waits_for].name)
        if reason:
            detail.update(reason=reason, candidates=[str(c) for c in candidates])
            return Outcome(u, C.AMBIGUOUS, needs_choice=True, **common)
        if device is None:
            return Outcome(u, C.NEW, needs_choice=not (site_id or waits_for),
                           held=link is not None, **common)
        common["site_id"] = None  # the device's own site decides
        entries = compare(
            values, device, self.config.rules, have=have.get(device_id),
            ports=detail.get("ports"), linking=how != "link",
            modules=self.modules.entries(
                device["device_type_id"], bays.get(device_id),
                self.config.rules.get("modules", KEEP), model=u.model, member=u.member,
                position=device["vc_position"],
                parts=u.parts, ports=u.ports,
                left=(link.kept or {}).get("bays_left") if link else None))
        if how != "link":
            detail.update(entries=entries, matched_by=how)
            return Outcome(u, C.LINK, device_id, needs_choice=needs_choice(entries),
                           held=link is not None, **common)
        detail["entries"] = without_kept(entries, link.kept or {})
        if not detail["entries"]:
            return Outcome(u, "same", device_id, settled=bool(entries), **common)
        return Outcome(u, C.UPDATE, device_id,
                       needs_choice=needs_choice(detail["entries"]), **common)

    def _same_type(self, u: Unit, d: dict) -> bool | None:
        """Whether the device's type is the unit's model; None when either is
        not known."""
        if not u.model or not d["device_type_id"]:
            return None
        found = self.types.match(MAKER, [u.model]) or self.types.match("", [u.model])
        if found and found in (str(d["device_type_id"]), str(d["device_type__copied_from_id"])):
            return True
        names = {_squash(d[f"device_type__{f}"]) for f in ("part_number", "model", "name")}
        return _squash(u.model) in names

    def _address_doubt(self, u: Unit, d: dict, site_id, waits_for, macs, named) -> str:
        """Why a device with the unit's management address may be another one,
        or "" when enough agrees.

        Something else has to agree: the name, a MAC address or the type. For
        a stack member the type is not enough, since a whole closet has the
        same one. And nothing may contradict it: another site, another VRF,
        or another name and another type together."""
        name = d["name"].casefold()
        same_name = bool({name, name.partition(".")[0]} & set(self._names(u)))
        same_type = self._same_type(u, d)
        mine = {u.mac, *(p.get("m", "") for p in u.ports if not p.get("v"))} - {""}
        same_mac = bool(mine & macs.get(d["id"], set()))
        has = "A device has this management address, but"
        if u.ip in self._other_vrf:
            return f"{has} in another VRF."
        if d["site_id"] and (waits_for or (site_id and str(d["site_id"]) != site_id)):
            return f"{has} at another site."
        if not same_name and same_type is False:
            return f"{has} another name and another type."
        if same_name or same_mac:
            return ""
        if named and d["id"] not in {n["id"] for n in named}:
            return f"{has} another device has this name."
        if same_type and not u.stack:
            return ""
        return f"{has} another name." if same_type else f"{has} nothing else agrees."

    def _match(self, u: Unit, site_id, waits_for, by, taken, macs):
        """``(level, device, reason, candidates)``: a device, or a reason it
        takes a person, or neither - the record is new."""
        if u.problem:
            hits = by["serial"].get(identity(u.serial), [])
            return None, None, u.problem, [d["id"] for d in hits]
        serial = identity(u.serial)
        named = []
        for name in self._names(u):
            named = named or by["name"].get(name, [])
        #: An address that proves nothing only counts when no name fits.
        doubt: tuple = ("", [])
        for level, label, hits in (
            ("serial", "serial number", by["serial"].get(serial, []) if serial else []),
            ("address", "management address", by["address"].get(u.ip, []) if u.ip else []),
            ("name", "name", named),
        ):
            if level == "address" and serial:
                # An address moves on; hardware with another serial is not it.
                hits = [d for d in hits if identity(d["serial_number"]) in ("", serial)]
            if not hits:
                continue
            ids = [d["id"] for d in hits]
            if len(hits) > 1:
                return None, None, f"{len(hits)} devices have this {label}.", ids
            d = hits[0]
            if level == "address":
                why = self._address_doubt(u, d, site_id, waits_for, macs, named)
                if why:
                    # Linked to another record already: then it is not this one.
                    if taken.get(d["id"], u.key) == u.key:
                        doubt = (why, ids)
                    continue
            if taken.get(d["id"], u.key) != u.key:
                return None, None, (
                    f"The device with this {label} is linked to another record."), []
            theirs = identity(d["serial_number"])
            if level == "name":
                if serial and theirs and theirs != serial:
                    return None, None, "A device has this name but another serial number.", ids
                if not site_id or str(d["site_id"] or "") != site_id:
                    return None, None, (
                        "A device has this name, but not at the same known site."), ids
            return level, d, "", []
        return None, None, *doubt

    def _contest(self, outcomes: list[Outcome]) -> None:
        """Two records for one device or one name: neither is guessed, both
        wait for a person."""
        claims: dict = {}
        for o in outcomes:
            if o.kind == C.LINK:
                claims.setdefault(("device", o.device_id), []).append(o)
            elif o.kind == C.NEW:
                claims.setdefault(("name", o.unit.name.casefold()), []).append(o)
        for (what, _key), rows in claims.items():
            if len(rows) < 2:
                continue
            reason = ("Several controller records match the same device." if what == "device"
                      else "Another device on the controller has the same name.")
            for o in rows:
                candidates = [str(o.device_id)] if o.device_id else []
                o.detail = {k: o.detail[k] for k in KEPT_WHEN_CONTESTED if k in o.detail}
                o.detail.update(reason=reason, candidates=candidates)
                o.kind, o.device_id, o.needs_choice = C.AMBIGUOUS, None, True

    def unmatched_models(self, cap: int = 500) -> list[dict]:
        return [{"kind": kind, "manufacturer": MAKER, "model": model, "count": n}
                for kind, found in (("device", self.unmatched), ("module", self.unmatched_parts))
                for model, n in found.most_common(cap)]
