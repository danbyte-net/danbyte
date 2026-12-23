"""Deciding what each ServiceNow record means for the inventory.

Reads only: :class:`Planner` turns a page of rows into :class:`Outcome` rows,
for the preview (which shows them) and the sync (which queues them) alike.

A record is matched by its stored link, then serial number, then asset tag,
then exact name at the same site. Several hits, or a hit that contradicts
another identity, are reported and never resolved here.

``ServiceNowChange.detail`` per kind:

* all: ``values`` (ServiceNow's side per field), ``info`` (what the record
  shows beyond the fields), ``notes``
* ``new``: ``role`` ``{id, name}`` or null, ``waits_for`` (a location whose
  site is still to be created)
* ``link``: ``matched_by``, ``entries`` (``servicenow_fields.compare``)
* ``update``: ``entries``
* ``ambiguous``: ``reason``, ``candidates`` (device ids)
* ``site``: ``address``
* ``missing``: ``since``
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from django.db.models import Q
from django.db.models.functions import Lower

from api.models import Device, DeviceRole, IPAddress, Site
from api.vrf_placement import Placement, existing_row, load_prefixes, place
from core.storable import UNSTORABLE, storable

from .models import ServiceNowChange, ServiceNowLink
from .servicenow_client import ServiceNowError, TableScan, cell, valid_sys_id
from .servicenow_custom import (
    ColumnSpec,
    TagIndex,
    convert,
    device_tags,
    stored_specs,
    tag_name,
    tag_side,
    tag_sides,
)
from .servicenow_fields import (
    CI_COLUMNS,
    DEVICE_COLUMNS,
    GONE_STATUSES,
    Record,
    TypeIndex,
    clean,
    compare,
    device_sides,
    fingerprint,
    identity,
    needs_choice,
    side,
    without_kept,
)

C = ServiceNowChange
#: What a table answers when the account may not read it.
UNREADABLE = ("forbidden", "api_unauthorized", "not_found")
#: What an unclear match keeps of a proposal.
KEPT_WHEN_CONTESTED = ("values", "info", "notes", "record")
LOCATION_COLUMNS = ("sys_id", "name", "parent", "street", "city", "zip", "country")
MAX_LOCATIONS = 20_000
#: Ids per ``IN`` query: 3.3 kB of address.
_IDS_PER_QUERY = 100
_MAX_DEPTH = 20


# ─── Locations ───────────────────────────────────────────────────────────────


class LocationTree:
    """``cmn_location`` with its parents: country, city, building, room."""

    def __init__(self):
        self.nodes: dict[str, dict] = {}
        self.truncated = False

    @classmethod
    def read(cls, client) -> LocationTree:
        tree = cls()
        try:
            for rows in client.scan("cmn_location", TableScan(), fields=LOCATION_COLUMNS):
                for row in rows:
                    sys_id = cell(row, "sys_id")[0]
                    if not valid_sys_id(sys_id):
                        continue
                    parent = cell(row, "parent")[0]
                    address = [clean(cell(row, c)[1], 100) for c in
                               ("street", "zip", "city", "country")]
                    tree.nodes[sys_id] = {
                        "name": clean(cell(row, "name")[1]),
                        "parent": parent if valid_sys_id(parent) else "",
                        "address": ", ".join(a for a in address if a)[:255],
                    }
                if len(tree.nodes) >= MAX_LOCATIONS:
                    tree.truncated = True
                    break
        except ServiceNowError as exc:
            if exc.code not in UNREADABLE:
                raise
        return tree

    def chain(self, sys_id: str) -> list[str]:
        """The location and everything above it, nearest first."""
        out: list[str] = []
        while sys_id and sys_id not in out and len(out) < _MAX_DEPTH:
            out.append(sys_id)
            sys_id = self.nodes.get(sys_id, {}).get("parent", "")
        return out

    def path(self, sys_id: str) -> str:
        names = [self.nodes[s]["name"] for s in self.chain(sys_id) if s in self.nodes]
        return " / ".join(n for n in reversed(names) if n)


def count_locations(client, tables: list[str], *, max_rows: int = 50_000):
    """``(records per location sys_id, complete)`` over ``tables``. Reads
    only the location column; stops at ``max_rows`` per table or when the
    time runs out, and says so. A table it may not read is not complete."""
    counts: Counter = Counter()
    complete = True
    for table in tables:
        scan = TableScan()
        try:
            for rows in client.scan(table, scan, fields=("location",)):
                for row in rows:
                    spot = cell(row, "location")[0]
                    if valid_sys_id(spot):
                        counts[spot] += 1
                if scan.read >= max_rows:
                    complete = False
                    break
        except ServiceNowError as exc:
            if exc.code in UNREADABLE:
                complete = False
                continue
            if exc.code != "timeout":
                raise
            return counts, False
    return counts, complete


# ─── Settings of one run ─────────────────────────────────────────────────────


@dataclass
class Place:
    """One mapped location: an existing site, or one still to be created."""

    name: str
    site_id: str | None = None
    create: bool = False


@dataclass
class ImportConfig:
    """The setup as a run uses it - the stored one, or a preview's draft."""

    tables: list[dict]
    rules: dict[str, str]
    places: dict[str, Place]
    #: The columns that go into custom fields.
    columns: list[ColumnSpec] = field(default_factory=list)
    #: The asset model categories to read (``ServiceNowConnection.import_assets``).
    assets: list[dict] = field(default_factory=list)

    def __post_init__(self):
        self.rules = {**self.rules, **{c.key: c.rule for c in self.columns}}

    @classmethod
    def stored(cls, conn) -> ImportConfig:
        return cls(
            tables=list(conn.import_tables or []),
            rules=dict(conn.field_maps.values_list("field", "rule")),
            places={
                m.sys_id: Place(m.name, str(m.site_id) if m.site_id else None, m.create)
                for m in conn.location_maps.all()
            },
            columns=stored_specs(conn),
            assets=list(conn.import_assets or []),
        )


# ─── Planning ────────────────────────────────────────────────────────────────


@dataclass
class Outcome:
    record: Record
    #: A ``ServiceNowChange`` kind, "same" (nothing to do) or "skipped".
    kind: str
    device_id: object = None
    site_id: str | None = None
    detail: dict = field(default_factory=dict)
    needs_choice: bool = False
    #: The link this record already has.
    link_id: object = None
    #: Differences exist but were all settled for Danbyte.
    settled: bool = False
    #: The device was deleted in Danbyte: never added again by itself.
    held: bool = False
    reason: str = ""
    fingerprint: str = ""


class Planner:
    def __init__(self, conn, config: ImportConfig, client, *, full: bool = True):
        self.conn, self.config, self.client = conn, config, client
        self.tenant = conn.tenant
        #: A full pass meets every record, so what earlier runs queued for
        #: records it has not met yet says nothing.
        self.full = full
        self.types = TypeIndex(self.tenant)
        self.tree = LocationTree.read(client)
        self.placement = Placement.from_policy(conn)
        self.prefixes = None
        site_ids = {p.site_id for p in config.places.values() if p.site_id}
        self.sites = {
            str(pk): name for pk, name in
            Site.objects.filter(tenant=self.tenant, pk__in=site_ids).values_list("id", "name")
        }
        role_ids = [t.get("role") for t in config.tables if t.get("role")]
        roles = {
            str(pk): name for pk, name in DeviceRole.objects.filter(
                tenant=self.tenant, pk__in=role_ids).values_list("id", "name")
        }
        self.roles = {
            t["table"]: {"id": t["role"], "name": roles[t["role"]]}
            for t in config.tables if t.get("role") in roles
        }
        self._place_cache: dict[str, str] = {}
        self._models: dict[str, tuple] = {}
        self._models_readable = True
        # One small entry per record, so doubles are seen across pages.
        self._seen: set[bytes] = set()
        self._claimed: dict[object, str] = {}
        self._new_names: dict[str, str] = {}
        self._new_serials: dict[str, str] = {}
        #: Earlier outcomes that turned out to be contested: sys_id → reason.
        self.contested: dict[str, str] = {}
        self.counts: Counter = Counter()
        self.skipped: Counter = Counter()
        self.skip_samples: list[str] = []
        self.unmatched: Counter = Counter()
        #: Values met per column that are no choice of their field yet.
        self.new_choices: dict[str, set] = {}
        self.extra = tuple(dict.fromkeys(
            c.column for c in config.columns if c.column not in CI_COLUMNS))
        #: The tenant's tags, and the records per tag, when a column is a tag.
        self.tags = TagIndex(self.tenant) if any(c.tag for c in config.columns) else None
        self._device_tags: dict = {}

    # ── lookups, one query per page ──────────────────────────────────

    def _load_models(self, records) -> None:
        """The model records of a page. One that can't be read is left to the
        name the device itself shows."""
        ids = sorted({r.model for r in records if r.model} - self._models.keys())
        for i in range(0, len(ids), _IDS_PER_QUERY):
            if not self._models_readable:
                return
            chunk = ids[i:i + _IDS_PER_QUERY]
            self._models.update(dict.fromkeys(chunk, ("", "", "")))
            try:
                rows = self.client.page(
                    "cmdb_model", fields=("sys_id", "name", "model_number", "manufacturer"),
                    query=f"sys_idIN{','.join(chunk)}", limit=_IDS_PER_QUERY,
                ).rows
            except ServiceNowError as exc:
                if exc.code not in UNREADABLE:
                    raise
                self._models_readable = False
                return
            for row in rows:
                self._models[cell(row, "sys_id")[0]] = (
                    clean(cell(row, "name")[1]), clean(cell(row, "model_number")[1]),
                    clean(cell(row, "manufacturer")[1]),
                )

    def _device_type(self, r: Record) -> str | None:
        name, number, maker = self._models.get(r.model, ("", "", ""))
        maker = r.manufacturer or maker
        texts = [number, name, r.model_name]
        if not any(texts):
            return None
        # The exact id a person would look for first: the part number.
        for group in ([number], [name, r.model_name]):
            found = self.types.match(maker, group) if any(group) else None
            if found:
                return found
        self.unmatched[(maker, name or r.model_name or number)] += 1
        return None

    def _place(self, location: str) -> str:
        """The mapped location a record's location belongs to, or ""."""
        if location not in self._place_cache:
            self._place_cache[location] = next(
                (s for s in self.tree.chain(location) if s in self.config.places), ""
            )
        return self._place_cache[location]

    def _site(self, r: Record) -> tuple[str | None, str]:
        """``(site id, location whose site is still to be created)``."""
        spot = self._place(r.location) if r.location else ""
        if not spot:
            return None, ""
        mapped = self.config.places[spot]
        if mapped.site_id in self.sites:
            return mapped.site_id, ""
        return None, spot if mapped.create else ""

    def _addresses(self, records) -> dict[str, list]:
        ips = {r.ip for r in records if r.ip}
        found: dict[str, list] = {ip: [] for ip in ips}
        for row in IPAddress.objects.filter(
            tenant=self.tenant, ip_address__in=ips
        ).select_related("vrf"):
            found.setdefault(str(row.ip_address).split("/")[0], []).append(row)
        return found

    def _address(self, ip: str, rows: list, device_id) -> str:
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

    def _candidates(self, records):
        """Devices that could be any of these records, by each identity."""
        serials = {identity(r.serial_number) for r in records} - {""}
        tags = {identity(r.asset_tag) for r in records} - {""}
        names = {r.name.casefold() for r in records} - {""}
        by = {"serial": {}, "asset_tag": {}, "name": {}}
        if not (serials or tags or names):
            return by
        rows = (
            Device.objects.filter(tenant=self.tenant)
            .annotate(_serial=Lower("serial_number"), _tag=Lower("asset_tag"),
                      _name=Lower("name"))
            .filter(Q(_serial__in=serials) | Q(_tag__in=tags) | Q(_name__in=names))
            .values(*DEVICE_COLUMNS)
        )
        for d in rows:
            for level, key in (("serial", identity(d["serial_number"])),
                               ("asset_tag", identity(d["asset_tag"])),
                               ("name", d["name"].casefold())):
                if key:
                    by[level].setdefault(key, []).append(d)
        return by

    # ── one page ─────────────────────────────────────────────────────

    def page(self, table: str, rows: list[dict]) -> list[Outcome]:
        records = []
        for row in rows:
            r = Record(row, table, extra=[c.column for c in self.config.columns])
            if not valid_sys_id(r.sys_id):
                continue
            key = bytes.fromhex(r.sys_id)
            if key not in self._seen:  # read through a parent table before
                self._seen.add(key)
                records.append(r)
        if not records:
            return []
        self.counts["read"] += len(records)
        self._load_models(records)
        links = {
            link.sys_id: link for link in ServiceNowLink.objects.filter(
                connection=self.conn, sys_id__in=[r.sys_id for r in records])
        }
        linked = {
            d["id"]: d for d in Device.objects.filter(
                tenant=self.tenant,
                pk__in=[k.device_id for k in links.values() if k.device_id],
            ).values(*DEVICE_COLUMNS)
        }
        open_records = [
            r for r in records
            if r.sys_id not in links or links[r.sys_id].device_id not in linked
        ]
        by = self._candidates(open_records)
        near = {d["id"] for level in by.values() for ds in level.values() for d in ds}
        taken = dict(ServiceNowLink.objects.filter(
            connection=self.conn, device__in=near).values_list("device_id", "sys_id"))
        if not self.full:
            self._recall(near, open_records)
        if self.tags is not None:
            self._device_tags = device_tags([*linked, *near])
        addresses = self._addresses(records)
        out = [
            self._decide(r, links.get(r.sys_id), linked, by, taken, addresses)
            for r in records
        ]
        for o in out:
            self._contest(o)
        for o in out:
            # The earlier of two records may be on this page.
            if o.kind in (C.LINK, C.NEW) and o.record.sys_id in self.contested:
                self.contest(o, self.contested.pop(o.record.sys_id))
            o.fingerprint = fingerprint(o.detail.get("values") or {})
            if o.kind == "skipped":
                self.skipped[o.reason] += 1
            self.counts[o.kind] += 1
        return out

    def _recall(self, near, records) -> None:
        """An incremental run sees only what changed: what earlier runs queued
        for other records still claims its device. Not what a person ignored."""
        mine = [r.sys_id for r in records]
        for device_id, sys_id in C.objects.filter(
            connection=self.conn, kind=C.LINK, device__in=near, ignored=False,
        ).exclude(sys_id__in=mine).values_list("device_id", "sys_id"):
            self._claimed.setdefault(device_id, sys_id)
        for name, sys_id in C.objects.filter(
            connection=self.conn, kind=C.NEW, name__in=[r.name for r in records],
            ignored=False,
        ).exclude(sys_id__in=mine).values_list("name", "sys_id"):
            self._new_names.setdefault(name.casefold(), sys_id)
        serials = [r.serial_number for r in records if identity(r.serial_number)]
        for serial, sys_id in C.objects.filter(
            connection=self.conn, kind=C.NEW, detail__values__serial_number__value__in=serials,
            ignored=False,
        ).exclude(sys_id__in=mine).values_list("detail__values__serial_number__value", "sys_id"):
            self._new_serials.setdefault(identity(serial), sys_id)

    def _note(self, r: Record, text: str) -> None:
        if len(self.skip_samples) < 200:
            self.skip_samples.append(f"{r.name or r.sys_id}: {text}")

    def unstorable(self, r: Record) -> None:
        """The database can't hold what this record says: it is left out and
        named, and the run goes on."""
        self._note(r, UNSTORABLE)
        self.counts["skipped"] += 1

    def _skip(self, r: Record, reason: str, **kw) -> Outcome:
        self._note(r, reason)
        return Outcome(r, "skipped", reason=reason, **kw)

    def _values(self, r: Record, site_id, device_id, addresses) -> tuple[dict, list[str]]:
        """ServiceNow's side, and what of it could not be used."""
        notes = []
        values = {}
        for name in ("name", "serial_number", "asset_tag", "description"):
            text = getattr(r, name)
            if text:
                values[name] = side(text, raw=text)
        if r.too_long:
            notes.append(f"{r.too_long} is too long")
        type_id = self._device_type(r)
        if type_id:
            values["device_type"] = side(
                type_id, self.types.labels[type_id], raw=r.model or r.model_name)
        if site_id:
            values["site"] = side(site_id, self.sites[site_id], raw=r.location)
        if r.ip:
            why = self._address(r.ip, addresses.get(r.ip) or [], device_id)
            if why:
                notes.append(why)
                self._note(r, why)
                self.counts["addresses_skipped"] += 1
            else:
                values["primary_ip"] = side(r.ip, raw=r.ip)
        for spec in self.config.columns:
            value, shown = r.extra.get(spec.column, ("", ""))
            if spec.tag:
                name, why = tag_name(spec, value, shown)
                if name:
                    tag = self.tags.get(name)
                    values[spec.key] = tag_side(
                        tag, tag.name if tag else name, raw=storable(value),
                        field=spec.title)
                    self.tags.count(spec.column, name)
                elif why:
                    notes.append(f"{spec.title}: {why}")
                continue
            text, why, choice = convert(spec.field, value, shown, self.tenant)
            if text:
                values[spec.key] = side(
                    text, raw=storable(value), field=spec.field.label)
            elif why:
                notes.append(f"{spec.field.label}: {why}")
            if choice and len(self.new_choices.setdefault(spec.column, set())) < 50:
                self.new_choices[spec.column].add(choice)
        return values, notes

    def _decide(self, r, link, linked, by, taken, addresses) -> Outcome:
        if r.virtual:
            return self._skip(r, "Virtual server", link_id=link and link.id)
        device = linked.get(link.device_id) if link else None
        site_id, waits_for = self._site(r)
        if device is None:
            if not r.name:
                return self._skip(r, f"{r.too_long} is too long" if r.too_long else "No name")
            how, device, reason, candidates = self._match(r, site_id, by, taken)
        else:
            how, reason, candidates = "link", "", []

        device_id = device["id"] if device else None
        values, notes = self._values(r, site_id, device_id, addresses)
        detail = {
            "values": values,
            "info": {
                "class": r.kind, "manufacturer": r.manufacturer, "model": r.model_name,
                "location": self.tree.path(r.location) or r.location_name,
                "status": r.status_name,
            },
            "notes": notes,
        }
        common = {"link_id": link.id if link else None, "site_id": site_id, "detail": detail}

        if reason:
            detail.update(reason=reason, candidates=[str(c) for c in candidates])
            return Outcome(r, C.AMBIGUOUS, needs_choice=True, **common)
        if device is None:
            if r.status in GONE_STATUSES:
                return self._skip(
                    r, f"{r.status_name or 'Retired'} in ServiceNow", link_id=common["link_id"])
            detail.update(role=self.roles.get(r.table), waits_for=waits_for)
            if waits_for:
                detail["waits_for_name"] = self.config.places[waits_for].name
            return Outcome(r, C.NEW, needs_choice=not (site_id or waits_for),
                           held=link is not None, **common)
        common["site_id"] = None  # the device's own site decides
        ours = device_sides(device)
        if self.tags is not None:
            mine = link is not None and link.device_id == device["id"]
            ours.update(tag_sides(values, self._device_tags.get(device["id"], {}),
                                  (link.tags or {}) if mine else {}))
        if how != "link":
            detail["entries"] = compare(values, ours, self.config.rules, linking=True)
            detail["matched_by"] = how
            return Outcome(r, C.LINK, device_id, needs_choice=needs_choice(detail["entries"]),
                           held=link is not None, **common)
        entries = compare(values, ours, self.config.rules)
        detail["entries"] = without_kept(entries, link.kept or {})
        if not detail["entries"]:
            return Outcome(r, "same", device_id, settled=bool(entries), **common)
        return Outcome(r, C.UPDATE, device_id,
                       needs_choice=needs_choice(detail["entries"]), **common)

    def _match(self, r, site_id, by, taken):
        """``(level, device, reason, candidates)``: a device, or a reason it
        takes a person, or neither - the record is new."""
        serial, tag = identity(r.serial_number), identity(r.asset_tag)
        for level, label, hits in (
            ("serial", "serial number", by["serial"].get(serial, []) if serial else []),
            ("asset_tag", "asset tag", by["asset_tag"].get(tag, []) if tag else []),
            ("name", "name", by["name"].get(r.name.casefold(), [])),
        ):
            if not hits:
                continue
            ids = [d["id"] for d in hits]
            if len(hits) > 1:
                return None, None, f"{len(hits)} devices have this {label}.", ids
            d = hits[0]
            if taken.get(d["id"], r.sys_id) != r.sys_id:
                return None, None, (
                    f"The device with this {label} is linked to another record."), []
            theirs = identity(d["serial_number"])
            if level != "serial" and serial and theirs and theirs != serial:
                return None, None, (
                    f"A device has this {label} but another serial number."), ids
            if level == "name":
                other = identity(d["asset_tag"])
                if tag and other and other != tag:
                    return None, None, "A device has this name but another asset tag.", ids
                if d["name"] != r.name:
                    return None, None, "A device's name differs only in case.", ids
                if not site_id or str(d["site_id"] or "") != site_id:
                    return None, None, (
                        "A device has this name, but not at the same known site."), ids
            return level, d, "", []
        return None, None, "", []

    def _contest(self, o: Outcome) -> None:
        """Two records for one device, one serial number or one name: neither
        is guessed, both wait for a person."""
        if o.kind == C.LINK:
            first = self._claimed.setdefault(o.device_id, o.record.sys_id)
            if first != o.record.sys_id:
                reason = "Several ServiceNow records match the same device."
                self.contested[first] = reason
                self.contest(o, reason)
        elif o.kind == C.NEW:
            serial = identity(o.record.serial_number)
            for seen, key, reason in (
                (self._new_serials, serial,
                 "Another ServiceNow record has the same serial number."),
                (self._new_names, o.record.name.casefold(),
                 "Another ServiceNow record has the same name."),
            ):
                if not key:
                    continue
                first = seen.setdefault(key, o.record.sys_id)
                if first != o.record.sys_id:
                    self.contested.setdefault(first, reason)
                    self.contest(o, reason)
                    return

    @staticmethod
    def contest(o: Outcome, reason: str) -> None:
        o.detail = {
            **{k: o.detail[k] for k in KEPT_WHEN_CONTESTED if k in o.detail}, "reason": reason,
            "candidates": [str(o.device_id)] if o.device_id else [],
        }
        o.kind, o.device_id, o.needs_choice = C.AMBIGUOUS, None, True

    # ── the whole import ─────────────────────────────────────────────

    def read(self, scans: dict, *, query: str = ""):
        """``(table, outcomes)`` per page of every chosen table."""
        for entry in self.config.tables:
            table = entry["table"]
            scans[table] = scan = TableScan()
            fields = (*CI_COLUMNS, *self.extra)
            for rows in self.client.scan(table, scan, fields=fields, query=query):
                yield table, self.page(table, rows)
        if self.config.assets:
            from .servicenow_assets import AssetPlanner

            yield from AssetPlanner(self).read(scans, query)

    def unmatched_models(self, cap: int = 500) -> list[dict]:
        return [
            {"manufacturer": maker, "model": model, "count": n}
            for (maker, model), n in self.unmatched.most_common(cap)
        ]
