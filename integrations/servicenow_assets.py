"""Hardware assets (``alm_hardware``): planned devices and stock per site.

Reads only, like :mod:`servicenow_plan`: :class:`AssetPlanner` turns a page of
asset rows into outcomes for the preview and the review list. Accepting them
is :mod:`servicenow_apply`'s.

What an asset's state means (``install_status``):

* **On order** - a planned device at its site, with the order number and the
  delivery date.
* **In stock** - a stock item at its site and location. An asset that is a
  device already makes a planned device *Inventory* (received).
* **In use** - linked to its device: the device its CI is linked to, else by
  serial number, asset tag, or the CI's name at the same site. A planned or
  not-installed device becomes *Active*. Without a device it is reported.
* Retired, missing, consumed, in maintenance, in transit, build: reported;
  nothing changes.

A device never goes back: an Active one is not made planned again because
ServiceNow still says on order. An asset kept as a stock item that is now in
use is the one case that removes something - the stock item, as its device
stands for it now - and it waits for a person in every mode.

``detail`` of an asset row: ``values`` and ``info`` as for a CI, ``notes``,
``record`` (``state``, ``state_name``, ``order_ref``, ``expected_on``) and
``asset`` (``action``, ``label``, ``summary``, ``status``, ``from``,
``fills``, ``item``, ``location``).
"""
from __future__ import annotations

import datetime
import re
from collections import Counter

from django.db.models import Q
from django.db.models.functions import Lower

from api.models import Device, InventoryItem, Location, Status

from .models import ServiceNowAsset, ServiceNowChange, ServiceNowLink
from .servicenow_client import TableScan, cell, valid_sys_id
from .servicenow_fields import _reference, clean, digest, identity, side

C = ServiceNowChange
ASSET_TABLE = "alm_hardware"
CATEGORY_TABLE = "cmdb_model_category"
ASSET_COLUMNS = (
    "sys_id", "display_name", "asset_tag", "serial_number", "model", "model_category",
    "location", "stockroom", "stockroom.location", "install_status", "substatus", "ci",
    "po_number", "delivery_date",
)
MAX_CATEGORIES = 200

ON_ORDER, IN_STOCK, IN_USE, GONE, OTHER = "on_order", "in_stock", "in_use", "gone", "other"
#: ``alm_asset.install_status``.
STATES = {"2": ON_ORDER, "6": IN_STOCK, "1": IN_USE, "7": GONE, "8": GONE, "10": GONE}
STATE_NAMES = {ON_ORDER: "On order", IN_STOCK: "In stock", IN_USE: "In use"}
#: How far along each state is; a device only moves forward.
STAGE = {ON_ORDER: 0, IN_STOCK: 1, IN_USE: 2}
#: The built-in device statuses of equipment that is here but not in service,
#: as the site's Equipment tab reads them (``api.site_equipment``).
READY_SLUGS = ("inventory", "staged")

DEVICE_COLUMNS = (
    "id", "name", "site_id", "site__name", "serial_number", "asset_tag", "status_id",
    "status__name", "status__is_planned", "status__slug", "expected_on", "order_ref",
)
ITEM_COLUMNS = ("id", "name", "site_id", "site__name", "serial_number", "asset_tag")


def _date(text: str) -> str:
    match = re.match(r"(\d{4}-\d{2}-\d{2})", (text or "").strip())
    if not match:
        return ""
    try:
        return datetime.date.fromisoformat(match.group(1)).isoformat()
    except ValueError:
        return ""


class AssetRecord:
    """One ``alm_hardware`` row, cleaned."""

    table = ASSET_TABLE
    kind = "Hardware asset"
    manufacturer = ""

    def __init__(self, row: dict):
        self.sys_id = cell(row, "sys_id")[0]
        for name, limit in (("asset_tag", 128), ("serial_number", 255)):
            text = clean(cell(row, name)[1], limit + 1)
            setattr(self, name, text if len(text) <= limit and identity(text) else "")
        self.model, self.model_name = _reference(row, "model")
        self.category = cell(row, "model_category")[0]
        self.location, self.location_name = _reference(row, "location")
        if not self.location:  # kept in a stockroom: where the stockroom is
            self.location, self.location_name = _reference(row, "stockroom.location")
        self.stockroom = _reference(row, "stockroom")[1]
        self.status, shown = cell(row, "install_status")
        self.status_name = clean(shown, 60)
        self.substatus = clean(cell(row, "substatus")[1], 60)
        self.state = STATES.get(self.status, OTHER)
        self.ci, self.ci_name = _reference(row, "ci")
        self.order_ref = clean(cell(row, "po_number")[1], 128)
        self.expected_on = _date(cell(row, "delivery_date")[0])
        self.display = clean(cell(row, "display_name")[1])
        #: A device's name: its CI's, else the asset tag a person can find.
        self.name = self.ci_name or self.asset_tag or self.display or self.serial_number


# ─── Statuses ────────────────────────────────────────────────────────────────


def _status(st) -> dict | None:
    return {"id": str(st.pk), "name": st.name, "color": st.color,
            "text_color": st.text_color} if st else None


def statuses(tenant) -> dict:
    """The statuses an asset's state maps onto, or None where the tenant has
    none: ``planned`` (a device status marked Planned; the built-in one
    first), ``ready`` (Inventory, else Staged), ``active``, and ``stock``
    for a stock item."""
    device = Status.objects.filter(tenant=tenant, available_to__contains=["device"])
    planned = sorted(device.filter(is_planned=True), key=lambda s: (s.slug != "planned", s.name))
    ready = sorted(device.filter(is_planned=False, slug__in=READY_SLUGS),
                   key=lambda s: READY_SLUGS.index(s.slug))
    items = Status.objects.filter(
        tenant=tenant, available_to__contains=["inventoryitem"], is_planned=False)
    return {
        "planned": planned[0] if planned else None,
        "ready": ready[0] if ready else None,
        "active": device.filter(is_planned=False, slug="active").first(),
        "stock": (items.filter(slug="in_stock").first()
                  or items.filter(default_for__contains=["inventoryitem"]).first()),
    }


def stage(row: dict) -> int:
    """How far along a device is: planned, here but not installed, in service."""
    if row.get("status__is_planned"):
        return 0
    return 1 if row.get("status__slug") in READY_SLUGS else 2


# ─── What a state means for one device ───────────────────────────────────────


def for_device(record: dict, dev: dict, st: dict, *, linked: bool) -> dict | None:
    """The ``asset`` detail for an asset that is ``dev``, or None when there is
    nothing to do. ``record`` is the row's ``record`` detail plus its serial
    number and asset tag."""
    state = record["state"]
    notes = []
    move = None
    if state in STAGE and STAGE[state] > stage(dev):
        move = st["ready"] if STAGE[state] == 1 else st["active"]
        if move is None:
            notes.append("No Inventory or Staged status for devices." if STAGE[state] == 1
                         else "No Active status for devices.")
    fills = {f: record[f] for f in ("serial_number", "asset_tag")
             if record.get(f) and not dev[f]}
    if dev.get("status__is_planned") and state == ON_ORDER:
        if record.get("order_ref") and not dev["order_ref"]:
            fills["order_ref"] = record["order_ref"]
        if record.get("expected_on") and not dev["expected_on"]:
            fills["expected_on"] = record["expected_on"]
    was = {"id": str(dev["status_id"]), "name": dev["status__name"]} if dev["status_id"] else None
    said = STATE_NAMES.get(state, record.get("state_name") or "")
    if move is not None:
        action = "receive" if STAGE[state] == 1 else "install"
        label = "Received" if action == "receive" else "Installed"
        summary = f"{said} in ServiceNow. {dev['name']}: {(was or {}).get('name') or 'no status'}" \
                  f" → {move.name}."
    elif not linked:
        action, label = "link", "Matched"
        summary = f"{said} in ServiceNow. Links to {dev['name']}."
    elif fills:
        action, label = "fill", "Changed"
        summary = f"{dev['name']}: fills {', '.join(_FILL_LABELS[f] for f in fills)}."
    else:
        return None
    if fills and action != "fill":
        summary += f" Fills {', '.join(_FILL_LABELS[f] for f in fills)}."
    return {"action": action, "label": label, "summary": summary, "status": _status(move),
            "from": was, "fills": fills, "item": None, "location": None, "notes": notes}


_FILL_LABELS = {"serial_number": "serial number", "asset_tag": "asset tag",
                "order_ref": "order reference", "expected_on": "expected on"}


# ─── Planning ────────────────────────────────────────────────────────────────


class AssetPlanner:
    """The asset half of a run; shares the run's :class:`Planner` for the
    location tree, sites, models and counts."""

    def __init__(self, planner):
        from .servicenow_plan import Outcome

        self.Outcome = Outcome
        self.p = planner
        self.conn, self.tenant = planner.conn, planner.tenant
        self.st = statuses(self.tenant)
        self.roles = {
            a["sys_id"]: planner.roles.get(a.get("ci_class") or "")
            for a in planner.config.assets
        }
        self._locations: dict[str, dict[str, list[str]]] = {}
        self._claimed: dict[object, str] = {}
        self._seen: set[bytes] = set()

    def query(self, since: str = "") -> str:
        ids = [a["sys_id"] for a in self.p.config.assets if valid_sys_id(a.get("sys_id", ""))]
        query = f"model_categoryIN{','.join(ids)}"
        return f"{query}^{since}" if since else query

    def read(self, scans: dict, query: str = ""):
        scans[ASSET_TABLE] = scan = TableScan()
        for rows in self.p.client.scan(ASSET_TABLE, scan, fields=ASSET_COLUMNS,
                                       query=self.query(query)):
            yield ASSET_TABLE, self.page(rows)

    # ── lookups ──────────────────────────────────────────────────────

    def _devices(self, q: Q) -> list[dict]:
        return list(Device.objects.filter(tenant=self.tenant).filter(q).values(*DEVICE_COLUMNS))

    def _candidates(self, records):
        serials = {identity(r.serial_number) for r in records} - {""}
        tags = {identity(r.asset_tag) for r in records} - {""}
        names = {r.ci_name.casefold() for r in records} - {""}
        by = {"serial": {}, "asset_tag": {}, "name": {}}
        items = {"serial": {}, "asset_tag": {}}
        if serials or tags or names:
            for d in Device.objects.filter(tenant=self.tenant).annotate(
                _serial=Lower("serial_number"), _tag=Lower("asset_tag"), _name=Lower("name"),
            ).filter(Q(_serial__in=serials) | Q(_tag__in=tags) | Q(_name__in=names)).values(
                *DEVICE_COLUMNS
            ):
                for level, key in (("serial", identity(d["serial_number"])),
                                   ("asset_tag", identity(d["asset_tag"])),
                                   ("name", d["name"].casefold())):
                    if key:
                        by[level].setdefault(key, []).append(d)
        if serials or tags:
            for i in InventoryItem.objects.filter(
                site__tenant=self.tenant, device__isnull=True,
            ).annotate(_serial=Lower("serial_number"), _tag=Lower("asset_tag")).filter(
                Q(_serial__in=serials) | Q(_tag__in=tags)
            ).values(*ITEM_COLUMNS):
                for level, key in (("serial", identity(i["serial_number"])),
                                   ("asset_tag", identity(i["asset_tag"]))):
                    if key:
                        items[level].setdefault(key, []).append(i)
        return by, items

    def _location(self, r: AssetRecord, site_id: str) -> dict | None:
        """The site's location the asset is kept in: its stockroom's name, or
        a ServiceNow location below the site's, by name. None when no single
        one matches."""
        if site_id not in self._locations:
            names: dict[str, list[str]] = {}
            for pk, name in Location.objects.filter(
                tenant=self.tenant, site_id=site_id
            ).values_list("id", "name"):
                names.setdefault(name.casefold(), []).append(str(pk))
            self._locations[site_id] = names
        names = self._locations[site_id]
        spot = self.p._place(r.location) if r.location else ""
        wanted = [r.stockroom]
        for s in self.p.tree.chain(r.location) if r.location else []:
            if s == spot:
                break
            wanted.append(self.p.tree.nodes.get(s, {}).get("name", ""))
        for name in wanted:
            hits = names.get((name or "").casefold(), [])
            if len(hits) == 1:
                return {"id": hits[0], "name": name}
        return None

    # ── one page ─────────────────────────────────────────────────────

    def page(self, rows: list[dict]) -> list:
        records = []
        for row in rows:
            r = AssetRecord(row)
            if not valid_sys_id(r.sys_id):
                continue
            key = bytes.fromhex(r.sys_id)
            if key not in self._seen:
                self._seen.add(key)
                records.append(r)
        if not records:
            return []
        p = self.p
        p.counts["read"] += len(records)
        p.counts["assets"] += len(records)
        p._load_models(records)
        links = {a.sys_id: a for a in ServiceNowAsset.objects.filter(
            connection=self.conn, sys_id__in=[r.sys_id for r in records])}
        by_ci = dict(ServiceNowLink.objects.filter(
            connection=self.conn, device__isnull=False,
            sys_id__in=[r.ci for r in records if r.ci],
        ).values_list("sys_id", "device_id"))
        open_records = [r for r in records if r.sys_id not in links
                        or not (links[r.sys_id].device_id or links[r.sys_id].item_id)]
        by, items = self._candidates(open_records)
        wanted = {k.device_id for k in links.values() if k.device_id} | set(by_ci.values())
        devices = {d["id"]: d for d in self._devices(Q(pk__in=wanted))} if wanted else {}
        held_items = {
            i["id"]: i for i in InventoryItem.objects.filter(
                site__tenant=self.tenant, device__isnull=True,
                pk__in=[k.item_id for k in links.values() if k.item_id],
            ).values(*ITEM_COLUMNS)
        }
        near_devices = set(devices) | {d["id"] for lv in by.values() for ds in lv.values()
                                       for d in ds}
        near_items = set(held_items) | {i["id"] for lv in items.values() for its in lv.values()
                                        for i in its}
        taken = {
            **dict(ServiceNowAsset.objects.filter(
                connection=self.conn, device__in=near_devices).values_list("device_id", "sys_id")),
            **dict(ServiceNowAsset.objects.filter(
                connection=self.conn, item__in=near_items).values_list("item_id", "sys_id")),
        }
        ctx = {"links": links, "by_ci": by_ci, "by": by, "items": items, "devices": devices,
               "held_items": held_items, "taken": taken}
        out = [self._decide(r, ctx) for r in records]
        for o in out:
            self._contest(o)
            o.fingerprint = digest([
                {f: s.get("raw", s["value"]) for f, s in (o.detail.get("values") or {}).items()},
                o.detail.get("record"),
            ])
            if o.kind == "skipped":
                p.skipped[o.reason] += 1
            p.counts[o.kind] += 1
        return out

    def _contest(self, o) -> None:
        if o.kind != C.LINK:
            return
        target = o.device_id or (o.detail.get("asset") or {}).get("item", {}).get("id")
        first = self._claimed.setdefault(target, o.record.sys_id)
        if first != o.record.sys_id:
            reason = "Several ServiceNow assets match the same device or stock item."
            self.p.contested[first] = reason
            self.p.contest(o, reason)

    def _skip(self, r, reason: str, note: str = ""):
        self.p._note(r, note or reason)
        return self.Outcome(r, "skipped", reason=reason)

    def _base(self, r: AssetRecord, site_id) -> dict:
        values = {}
        for name in ("name", "serial_number", "asset_tag"):
            text = getattr(r, name)
            if text:
                values[name] = side(text, raw=text)
        type_id = self.p._device_type(r)
        if type_id:
            values["device_type"] = side(
                type_id, self.p.types.labels[type_id], raw=r.model or r.model_name)
        if site_id:
            values["site"] = side(site_id, self.p.sites[site_id], raw=r.location)
        status = r.status_name + (f" ({r.substatus})" if r.substatus else "")
        return {
            "values": values,
            "info": {"class": r.kind, "manufacturer": self.p._models.get(r.model, ("",) * 3)[2],
                     "model": r.model_name or r.display,
                     "location": " / ".join(x for x in (
                         self.p.tree.path(r.location) or r.location_name, r.stockroom) if x),
                     "status": status},
            "notes": [],
            "record": {"state": r.state, "state_name": r.status_name,
                       "order_ref": r.order_ref, "expected_on": r.expected_on},
        }

    def _decide(self, r: AssetRecord, ctx: dict):
        link = ctx["links"].get(r.sys_id)
        site_id, waits_for = self.p._site(r)
        detail = self._base(r, site_id)
        facts = {**detail["record"], "serial_number": r.serial_number, "asset_tag": r.asset_tag}
        said = r.status_name or STATE_NAMES.get(r.state, "")

        if link is not None and link.device_id in ctx["devices"]:
            dev = ctx["devices"][link.device_id]
            if r.state not in STAGE:
                return self._skip(r, f"{said or 'Retired'} in ServiceNow; kept in Danbyte",
                                  f"{dev['name']}: {said} in ServiceNow; kept in Danbyte")
            asset = for_device(facts, dev, self.st, linked=True)
            if asset is None:
                return self.Outcome(r, "same", dev["id"])
            detail["asset"] = asset
            detail["notes"] += asset.pop("notes")
            return self.Outcome(r, C.UPDATE, dev["id"], detail=detail)

        if link is not None and link.item_id in ctx["held_items"]:
            item = ctx["held_items"][link.item_id]
            if r.state != IN_USE:
                if r.state in STAGE:
                    return self.Outcome(r, "same")
                return self._skip(r, f"{said or 'Retired'} in ServiceNow; kept in Danbyte",
                                  f"{item['name']}: {said} in ServiceNow; kept in stock")
            dev, how, reason = self._device_of(r, ctx, site_id)
            if reason or dev is None:
                return self._skip(r, "In use; no device found",
                                  f"{r.name}: {reason or 'in use; no device found. Import its CI.'}")
            detail["asset"] = {
                "action": "unstock", "label": "Out of stock",
                "summary": f"In use in ServiceNow as {dev['name']}. Removes the stock item "
                           f"{item['name']} at {item['site__name']}.",
                "status": None, "from": None, "fills": {},
                "item": {"id": str(item["id"]), "name": item["name"]}, "location": None,
            }
            detail["matched_by"] = how
            return self.Outcome(r, C.UPDATE, dev["id"], site_id=str(item["site_id"]),
                                detail=detail, needs_choice=True)

        held = link is not None
        if r.state not in STAGE:
            return self._skip(r, f"{said or 'Retired'} in ServiceNow")

        dev, how, reason = self._device_of(r, ctx, site_id)
        if reason:
            detail["reason"] = reason
            detail["candidates"] = [str(c) for c in (dev or [])]
            return self.Outcome(r, C.AMBIGUOUS, detail=detail, needs_choice=True)
        if dev is not None:
            asset = for_device(facts, dev, self.st, linked=False)
            detail["asset"] = asset
            detail["notes"] += asset.pop("notes")
            detail["matched_by"] = how
            return self.Outcome(r, C.LINK, dev["id"], detail=detail, held=held)

        if r.state == IN_STOCK:
            item, reason, candidates = self._item_of(r, ctx)
            if reason:
                detail.update(reason=reason, candidates=[])
                return self.Outcome(r, C.AMBIGUOUS, detail=detail, needs_choice=True)
            if item is not None:
                detail["asset"] = {
                    "action": "link", "label": "Matched",
                    "summary": f"In stock in ServiceNow. Links to the stock item {item['name']}.",
                    "status": None, "from": None, "fills": {},
                    "item": {"id": str(item["id"]), "name": item["name"]}, "location": None,
                }
                return self.Outcome(r, C.LINK, site_id=str(item["site_id"]), detail=detail,
                                    held=held)

        if r.state == IN_USE:
            return self._skip(r, "In use; no device found",
                              f"{r.name}: in use; no device found. Import its CI.")
        if not r.name:
            return self._skip(r, "No name")
        where = self.p.sites.get(site_id) or (
            self.p.config.places[waits_for].name if waits_for else "")
        location = self._location(r, site_id) if site_id else None
        if r.state == ON_ORDER:
            status = self.st["planned"]
            if status is None:
                return self._skip(r, "No device status is marked Planned")
            when = f", expected {r.expected_on}" if r.expected_on else ""
            detail["asset"] = {
                "action": "plan", "label": "Planned device",
                "summary": f"On order in ServiceNow. Added as {status.name}"
                           f"{f' at {where}' if where else ''}{when}.",
                "status": _status(status), "from": None, "fills": {}, "item": None,
                "location": location,
            }
            detail["role"] = self.roles.get(r.category)
        else:
            status = self.st["stock"]
            place = " / ".join(x for x in (where, (location or {}).get("name")) if x)
            detail["asset"] = {
                "action": "stock", "label": "Stock",
                "summary": f"In stock in ServiceNow. Added to stock{f' at {place}' if place else ''}.",
                "status": _status(status), "from": None, "fills": {}, "item": None,
                "location": location,
            }
            if site_id and location is None and (r.stockroom or r.location_name):
                detail["notes"].append(
                    f"No location {r.stockroom or r.location_name} at {where}: kept at the site.")
        detail["waits_for"] = waits_for
        if waits_for:
            detail["waits_for_name"] = self.p.config.places[waits_for].name
        return self.Outcome(r, C.NEW, site_id=site_id, detail=detail,
                            needs_choice=not (site_id or waits_for), held=held)

    def _device_of(self, r: AssetRecord, ctx: dict, site_id):
        """``(device, how, reason)``; with a reason, ``device`` is the list of
        candidates."""
        if r.ci and r.ci in ctx["by_ci"]:
            dev = ctx["devices"].get(ctx["by_ci"][r.ci])
            if dev is not None:
                if ctx["taken"].get(dev["id"], r.sys_id) != r.sys_id:
                    return [], None, "The device of its CI is linked to another asset."
                return dev, "ci", ""
        serial, tag = identity(r.serial_number), identity(r.asset_tag)
        by = ctx["by"]
        for level, label, hits in (
            ("serial", "serial number", by["serial"].get(serial, []) if serial else []),
            ("asset_tag", "asset tag", by["asset_tag"].get(tag, []) if tag else []),
            ("name", "name", by["name"].get(r.ci_name.casefold(), []) if r.ci_name else []),
        ):
            if not hits:
                continue
            ids = [d["id"] for d in hits]
            if len(hits) > 1:
                return ids, None, f"{len(hits)} devices have this {label}."
            d = hits[0]
            if ctx["taken"].get(d["id"], r.sys_id) != r.sys_id:
                return [], None, f"The device with this {label} is linked to another asset."
            theirs = identity(d["serial_number"])
            if level != "serial" and serial and theirs and theirs != serial:
                return ids, None, f"A device has this {label} but another serial number."
            if level == "name" and (d["name"] != r.ci_name
                                    or not site_id or str(d["site_id"] or "") != site_id):
                return ids, None, "A device has this name, but not at the same known site."
            return d, level, ""
        return None, None, ""

    def _item_of(self, r: AssetRecord, ctx: dict):
        serial, tag = identity(r.serial_number), identity(r.asset_tag)
        for label, hits in (
            ("serial number", ctx["items"]["serial"].get(serial, []) if serial else []),
            ("asset tag", ctx["items"]["asset_tag"].get(tag, []) if tag else []),
        ):
            if not hits:
                continue
            if len(hits) > 1:
                return None, f"{len(hits)} stock items have this {label}.", []
            i = hits[0]
            if ctx["taken"].get(i["id"], r.sys_id) != r.sys_id:
                return None, f"The stock item with this {label} is linked to another asset.", []
            return i, "", []
        return None, "", []


# ─── Setup ───────────────────────────────────────────────────────────────────


def read_categories(client, tables: list[str]) -> dict:
    """The model categories assets can be picked by, each ticked when its CI
    class is one of ``tables``. ``readable`` is False when the account may not
    read them; the categories met on the first assets stand in then."""
    from .servicenow_client import ServiceNowError
    from .servicenow_plan import UNREADABLE

    rows, readable = [], True
    try:
        read = client.read_all(CATEGORY_TABLE, fields=("sys_id", "name", "cmdb_ci_class"),
                               max_rows=MAX_CATEGORIES)
        for row in read.rows:
            sys_id = cell(row, "sys_id")[0]
            if valid_sys_id(sys_id):
                rows.append({"sys_id": sys_id, "name": clean(cell(row, "name")[1], 100),
                             "ci_class": clean(cell(row, "cmdb_ci_class")[0], 80)})
    except ServiceNowError as exc:
        if exc.code not in UNREADABLE:
            raise
        readable = False
        seen: Counter = Counter()
        names = {}
        for row in client.page(ASSET_TABLE, fields=("model_category",), limit=1000).rows:
            sys_id, shown = cell(row, "model_category")
            if valid_sys_id(sys_id):
                seen[sys_id] += 1
                names[sys_id] = clean(shown, 100)
        rows = [{"sys_id": s, "name": names[s], "ci_class": ""} for s, _n in seen.most_common()]
    for row in rows:
        row["suggested"] = bool(row["ci_class"]) and row["ci_class"] in tables
    rows.sort(key=lambda r: (not r["suggested"], r["name"].casefold()))
    return {"readable": readable, "assets_readable": True, "categories": rows[:MAX_CATEGORIES]}
