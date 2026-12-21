"""Accepting a ServiceNow proposal: the only code that changes the inventory.

A person's accept re-checks their rights and scope on the objects as they are
now; Automatic runs the same code without a person. Either way the proposal's
row is locked first, so accepting it twice changes things once, and nothing is
written over a value that moved since it was shown.
"""
from __future__ import annotations

from django.db import IntegrityError, transaction
from rest_framework import serializers

from api.models import Device, DeviceRole, DeviceType, IPAddress, Site
from api.vrf_placement import Placement, existing_row, place
from audit.context import cause
from auth_api import rbac

from . import servicenow_assets as assets
from . import servicenow_runs as runs_
from .models import ServiceNowAsset, ServiceNowChange, ServiceNowLink, ServiceNowLocationMap
from .servicenow_assets import ASSET_TABLE
from .servicenow_custom import device_tags, tag_key, tag_sides
from .servicenow_fields import (
    CF_PREFIX,
    DEVICE_COLUMNS,
    TAG_PREFIX,
    TAKE,
    compare,
    device_sides,
    digest,
    needs_choice,
    version,
    without_kept,
)
from .servicenow_plan import KEPT_WHEN_CONTESTED

C = ServiceNowChange
CAUSE = "ServiceNow sync"
DANBYTE, SERVICENOW = "danbyte", "servicenow"


class Refused(ValueError):
    """The proposal can't be applied as it stands; the text says why."""


class Gone(Refused):
    """Handled already, or no longer true."""


class NeedsChoice(Refused):
    """A person has to open it and choose first."""


class Moved(Refused):
    """A value changed since the proposal was shown."""


def _allowed(user, tenant, slug, action, obj) -> bool:
    return user is None or rbac.can_act_on(user, tenant, slug, action, obj)


def _require(user, tenant, slug, action, obj, text) -> None:
    if not _allowed(user, tenant, slug, action, obj):
        raise Refused(text)


# ─── Both sides, now ─────────────────────────────────────────────────────────


def live_entries(change, rules: dict) -> list[dict]:
    """The proposal's differences against the device as it is now."""
    row = Device.objects.filter(pk=change.device_id, tenant_id=change.tenant_id).values(
        *DEVICE_COLUMNS).first()
    if row is None:
        return []
    linking = change.kind == C.LINK
    theirs = (change.detail or {}).get("values") or {}
    link = ServiceNowLink.objects.filter(
        connection_id=change.connection_id, sys_id=change.sys_id).only(
        "kept", "tags", "device_id").first()
    ours = device_sides(row)
    if any(k.startswith(TAG_PREFIX) for k in theirs):
        mine = link is not None and link.device_id == row["id"]
        ours.update(tag_sides(theirs, device_tags([row["id"]]).get(row["id"], {}),
                              (link.tags or {}) if mine else {}))
    entries = compare(theirs, ours, rules, linking=linking)
    if linking:
        return entries
    return without_kept(entries, (link.kept if link else None) or {})


def shown_version(change, entries=None) -> str:
    """What an accept must name: it differs once anything shown has changed."""
    if change.table == ASSET_TABLE:
        return digest([change.kind, change.fingerprint, str(change.site_id or ""),
                       str(change.device_id or ""), (change.detail or {}).get("asset")])
    if change.kind in (C.LINK, C.UPDATE):
        shown = version((change.detail or {}).get("entries") or []
                        if entries is None else entries)
        return digest([change.kind, str(change.device_id), shown])
    return digest([change.kind, change.fingerprint, str(change.site_id or "")])


def rules_of(conn) -> dict:
    """Who is right per field: device fields, then custom fields."""
    rules = dict(conn.field_maps.values_list("field", "rule"))
    for column, key, rule in conn.column_maps.values_list(
        "column", "custom_field__key", "rule"
    ):
        if key is None:
            rules[f"{TAG_PREFIX}{column}"] = TAKE
        else:
            rules[f"{CF_PREFIX}{key}"] = rule
    return rules


def _custom_values(tenant, values: dict) -> dict:
    """The custom-field values among ``values`` (``{compared key: text}``),
    checked and typed by the field definitions as they are now."""
    from customization.cf_validation import clean_custom_field_patch

    given = {k[len(CF_PREFIX):]: v for k, v in values.items() if k.startswith(CF_PREFIX)}
    if not given:
        return {}
    sets, _clears, errors = clean_custom_field_patch(tenant, "device", given)
    if errors:
        key, message = next(iter(errors.items()))
        raise Refused(f"Custom field {key}: {message}")
    return sets


def refresh(change, rules: dict) -> None:
    """Store the differences as they are now on a ``link`` or ``update`` row."""
    if change.table == ASSET_TABLE:
        _refresh_asset(change)
        return
    if change.kind not in (C.LINK, C.UPDATE):
        return
    entries = live_entries(change, rules)
    if entries != (change.detail or {}).get("entries"):
        change.detail = {**change.detail, "entries": entries}
        change.needs_choice = needs_choice(entries)
        C.objects.filter(pk=change.pk).update(
            detail=change.detail, needs_choice=change.needs_choice)


# ─── Accept ──────────────────────────────────────────────────────────────────


def accept(change_id, *, tenant, user=None, request=None, shown=None, choices=None,
           picks=None) -> str:
    """Apply one proposal; a sentence for the operator.

    ``shown`` is the :func:`shown_version` the person looked at. Without it
    (bulk, Automatic) the proposal must still be as the last run stored it and
    must need no choice. ``choices`` maps a field to ``danbyte`` or
    ``servicenow``; ``picks`` may name ``site``, ``role`` and ``device_type``
    for a new device."""
    try:
        with runs_.tentative(), cause(CAUSE), transaction.atomic():
            rows = C.objects.select_for_update(of=("self",)).filter(
                pk=change_id, tenant=tenant)
            if user is not None:
                rows = rbac.restrict_queryset(
                    rows, user, tenant, "servicenowchange", "change")
            change = rows.select_related("connection__tenant", "connection__vrf").first()
            if change is None:
                raise Gone("This change was already handled.")
            if change.ignored:
                raise Refused("This change is ignored. Restore it first.")
            handlers = _ASSET_HANDLERS if change.table == ASSET_TABLE else _HANDLERS
            return handlers[change.kind](
                change, _Accept(tenant, user, request, shown, choices or {}, picks))
    except Moved:
        _refresh_row(change_id)
        raise
    except serializers.ValidationError as exc:
        raise Refused(_first_error(exc.detail)) from None
    except IntegrityError:
        raise Refused("Another object took this name or link meanwhile.") from None


def _refresh_row(change_id) -> None:
    with transaction.atomic():
        change = C.objects.select_for_update(of=("self",)).filter(pk=change_id).select_related(
            "connection").first()
        if change is not None:
            refresh(change, rules_of(change.connection))


def _first_error(detail) -> str:
    while isinstance(detail, (dict, list)) and detail:
        detail = next(iter(detail.values())) if isinstance(detail, dict) else detail[0]
    return str(detail or "Danbyte refused these values.")


class _Accept:
    def __init__(self, tenant, user, request, shown, choices, picks):
        self.tenant, self.user, self.request = tenant, user, request
        self.shown, self.choices, self.picks = shown, choices, picks

    def check_version(self, change, entries=None) -> None:
        expected = self.shown or shown_version(change)
        if shown_version(change, entries) != expected:
            raise Moved("The values changed meanwhile. Check them again.")

    @property
    def context(self) -> dict:
        return {"request": self.request}


def _site(change, how: _Accept) -> str:
    how.check_version(change)
    spot = ServiceNowLocationMap.objects.select_for_update().filter(
        connection=change.connection, sys_id=change.sys_id, create=True).first()
    if spot is None:
        raise Gone("This location is no longer set to become a site.")
    site = spot.site
    if site is None:
        # By name first: somebody may have made the site since.
        site = Site.objects.filter(tenant=how.tenant, name__iexact=change.name).first()
        if site is not None:
            _require(how.user, how.tenant, "site", "view", site,
                     "A site with this name exists, but you may not see it.")
            done = f"{site.name} linked."
        else:
            if how.user is not None and not rbac.has_action(
                how.user, how.tenant, "site", "add"
            ):
                raise Refused("You may not add sites.")
            site = Site.objects.create(
                tenant=how.tenant, name=change.name,
                location=(change.detail.get("address") or "")[:255],
            )
            _require(how.user, how.tenant, "site", "add", site,
                     "The site would be outside your permission scope.")
            runs_.note("sites", site)
            done = f"{site.name} added."
        spot.site = site
        spot.save()
    else:
        done = f"{site.name} is there already."
    C.objects.filter(
        connection=change.connection, kind=C.NEW, site=None, detail__waits_for=change.sys_id,
    ).update(site=site)
    change.delete()
    return done


def _new(change, how: _Accept) -> str:
    from api.models import materialize_device_components
    from api.serializers import DeviceSerializer
    from api.status_registry import resolve_status

    how.check_version(change)
    detail, tenant = change.detail, how.tenant
    values = detail.get("values") or {}
    picks = how.picks
    if picks is None and change.site_id is None and not detail.get("waits_for"):
        raise NeedsChoice("No site is known for this record. Open it and choose one.")
    picks = picks or {}
    site_id = picks["site"] if "site" in picks else change.site_id
    if site_id is None and detail.get("waits_for") and "site" not in picks:
        raise Refused(f"Accept the site {detail.get('waits_for_name') or ''} first.")
    if how.user is not None and not rbac.has_action(how.user, tenant, "device", "add"):
        raise Refused("You may not add devices.")
    _free_name(tenant, values["name"]["value"])
    custom = _custom_values(tenant, {k: v["value"] for k, v in values.items()})
    status = resolve_status(tenant, "active", "device")
    data = {
        "name": values["name"]["value"],
        "site_id": site_id,
        "device_type_id": (
            picks["device_type"] if "device_type" in picks
            else _still(DeviceType, tenant, (values.get("device_type") or {}).get("value"))),
        "role_id": (
            picks["role"] if "role" in picks
            else _still(DeviceRole, tenant, (detail.get("role") or {}).get("id"))),
        "status_id": status.pk if status else None,
        **{f: values[f]["value"] for f in ("serial_number", "asset_tag", "description")
           if f in values},
    }
    ser = DeviceSerializer(data=data, context=how.context)
    ser.is_valid(raise_exception=True)
    address = None
    if "primary_ip" in values:
        address = _address_row(change.connection, values["primary_ip"]["value"], None, how)
    # With its address in one save, so the change log has one entry for it.
    device = ser.save(tenant=tenant, **({"primary_ip": address} if address else {}),
                      **({"custom_fields": custom} if custom else {}))
    materialize_device_components(device)
    if address is not None:
        address.assigned_device = device
        address.save()
        _require(how.user, tenant, "ipaddress", "change", address,
                 "The address is outside your permission scope.")
    _require(how.user, tenant, "device", "add", device,
             "The device would be outside your permission scope.")
    tags, notes = _apply_tags(device, _wanted_tags(values), {}, how)
    _store_link(change, device, "created", {}, tags)
    change.delete()
    return _with_notes(f"{device.name} added.", notes)


def _still(model, tenant, pk):
    """A type or role that was deleted since is left empty."""
    return pk if pk and model.objects.filter(tenant=tenant, pk=pk).exists() else None


def _free_name(tenant, name, but=None) -> None:
    clash = Device.objects.filter(tenant=tenant, name=name)
    if clash.exclude(pk=but).exists():
        raise Refused("A device with this name already exists.")


def _device(change, how: _Accept) -> str:
    from api.serializers import DeviceSerializer

    tenant = how.tenant
    device = Device.objects.select_for_update(of=("self",)).filter(
        pk=change.device_id, tenant=tenant).first()
    if device is None:
        raise Gone("The device no longer exists.")
    _require(how.user, tenant, "device", "change", device, "You may not change this device.")
    entries = live_entries(change, rules_of(change.connection))
    how.check_version(change, entries)
    by_field = {e["field"]: e for e in entries}
    for name, value in how.choices.items():
        if name not in by_field or by_field[name]["mode"] != "choose":
            raise Refused(f"There is nothing to choose for {name}.")
        if value not in (DANBYTE, SERVICENOW):
            raise Refused("Choose danbyte or servicenow.")
    open_choice = [e["label"] for e in entries
                   if e.get("required") and e["field"] not in how.choices]
    if open_choice:
        raise NeedsChoice(f"Choose a value first: {', '.join(open_choice)}.")

    take, kept = {}, {}
    for e in entries:
        if e["mode"] != "choose" or how.choices.get(e["field"]) == SERVICENOW:
            take[e["field"]] = e["servicenow"]["value"]
        elif e["field"] in how.choices or e.get("required"):
            kept[e["field"]] = e["servicenow"].get("raw", "")
    fields = {f: v for f, v in take.items() if not f.startswith(TAG_PREFIX)}
    if fields:
        if "name" in fields:
            _free_name(tenant, fields["name"], device.pk)
        custom = _custom_values(tenant, fields)
        data = {
            f"{f}_id" if f in ("site", "device_type", "primary_ip") else f: v
            for f, v in fields.items() if not f.startswith(CF_PREFIX)
        }
        if "primary_ip" in fields:
            address = _address_row(change.connection, fields["primary_ip"], device, how)
            if address.assigned_device_id != device.pk:
                address.assigned_device = device
                address.save()
            data["primary_ip_id"] = address.pk
        ser = DeviceSerializer(device, data=data, partial=True, context=how.context)
        ser.is_valid(raise_exception=True)
        # Only the fields sent change; other custom values stay as they are.
        device = ser.save(**({"custom_fields": {**(device.custom_fields or {}), **custom}}
                             if custom else {}))
        _require(how.user, tenant, "device", "change", device,
                 "The device would move outside your permission scope.")
    # After the fields: a tag local to a site goes by the device's site now.
    wanted = _wanted_tags({f: {"value": v} for f, v in take.items()})
    tags, notes = None, []
    if wanted:
        link = ServiceNowLink.objects.select_for_update().filter(
            connection_id=change.connection_id, sys_id=change.sys_id, device=device).first()
        tags, notes = _apply_tags(device, wanted, (link.tags or {}) if link else {}, how)
    _store_link(change, device, change.detail.get("matched_by") or "", kept, tags)
    change.delete()
    if not take:
        done = f"{device.name} linked." if change.kind == C.LINK else f"{device.name} kept."
    else:
        done = f"{device.name} updated."
    return _with_notes(done, notes)


def _with_notes(done: str, notes: list[str]) -> str:
    return " ".join([done, *notes])


def _store_link(change, device, matched_by: str, kept: dict, tags=None) -> None:
    """``tags`` is the link's ``tags`` as they are now; None leaves them."""
    link = ServiceNowLink.objects.select_for_update().filter(
        connection_id=change.connection_id, sys_id=change.sys_id).first()
    if link is not None and link.device_id == device.pk:
        quiet = {}  # not an edit of the link: what was chosen, kept quiet
        if kept:
            quiet["kept"] = {**link.kept, **kept}
        if tags is not None and tags != link.tags:
            quiet["tags"] = tags
        if quiet:
            ServiceNowLink.objects.filter(pk=link.pk).update(**quiet)
        return
    if ServiceNowLink.objects.filter(
        connection_id=change.connection_id, device=device
    ).exclude(sys_id=change.sys_id).exists():
        raise Refused("The device is linked to another ServiceNow record.")
    if link is None:
        link = ServiceNowLink(connection_id=change.connection_id, sys_id=change.sys_id,
                              tenant_id=change.tenant_id)
    link.device, link.matched_by, link.kept = device, matched_by, kept
    link.tags = tags or {}
    link.table, link.name, link.last_seen_at = change.table, change.name, change.last_seen_at
    link.missing_since = None
    link.save()


# ─── Tags (servicenow_custom) ────────────────────────────────────────────────


class _NoTag(Exception):
    pass


def _wanted_tags(values: dict) -> dict:
    """``{column: tag name}`` among a proposal's values."""
    return {f[len(TAG_PREFIX):]: v["value"] for f, v in values.items()
            if f.startswith(TAG_PREFIX) and v.get("value")}


def _tag_for(name: str, device, how: _Accept):
    """``(tag, "")`` to put on ``device``, or ``(None, why not)``. An existing
    tag is the tenant's of that name, case ignored; a missing one is made
    for the whole tenant when the person may add tags there."""
    from core.models import Tag
    from core.tags import find_visible_tag

    tenant = how.tenant
    tag = find_visible_tag(name, tenant)
    if tag is not None:
        if tag.owning_site_id and tag.owning_site_id != device.site_id:
            return None, f"Tag {tag.name} skipped: it belongs to another site."
        if not _allowed(how.user, tenant, "tag", "view", tag):
            return None, f"Tag {tag.name} skipped: you may not see it."
        return tag, ""
    if how.user is not None and not rbac.has_action(how.user, tenant, "tag", "add"):
        return None, f"Tag {name} skipped: you may not add tags."
    try:
        with transaction.atomic():  # undone alone when the scope refuses it
            tag = Tag(tenant=tenant, name=name)
            tag.save()  # a slug from the name, the default colour
            if not _allowed(how.user, tenant, "tag", "add", tag):
                raise _NoTag
    except _NoTag:
        return None, f"Tag {name} skipped: it would be outside your permission scope."
    runs_.note("tags", tag)
    return tag, ""


def _apply_tags(device, wanted: dict, before: dict, how: _Accept) -> tuple[dict, list[str]]:
    """Put the wanted tags on ``device``; swap out a tag a column put there
    before (``before``, the link's ``tags``), never one added by hand.

    Returns the link's ``tags`` as they are now, and notes on tags skipped.
    One change-log entry for the device, as a tag edit makes."""
    from audit.bulk import log_tag_change

    if not wanted:
        return dict(before), []
    have = {tag_key(t.name): t for t in device.tags.all()}
    now, notes, added, removed = dict(before), [], set(), set()
    # Tags another column still claims, or that one is putting on now.
    claimed = {tag_key(n) for c, n in before.items() if c not in wanted}
    claimed |= {tag_key(n) for n in wanted.values()}
    for column, name in wanted.items():
        key, old = tag_key(name), before.get(column) or ""
        if key not in have:
            tag, why = _tag_for(name, device, how)
            if tag is None:
                notes.append(why)
                continue  # the old tag stays until a new one replaces it
            device.tags.add(tag)
            have[key] = tag
            added.add(tag.name)
            now[column] = tag.name
        elif tag_key(old) != key:
            now.pop(column, None)  # there already, by hand: not this column's
        if old and tag_key(old) != key and tag_key(old) not in claimed and tag_key(old) in have:
            gone = have.pop(tag_key(old))
            device.tags.remove(gone)
            removed.add(gone.name)
    log_tag_change(device, added=added, removed=removed)
    return now, notes


def _address_row(conn, ip: str, device, how: _Accept) -> IPAddress:
    """The address's row under the connection's VRF choice, made when a
    prefix contains it. Never another object's address."""
    placement = Placement.from_policy(conn)
    row, note = existing_row(how.tenant, ip, placement)
    if row is not None:
        owner = row.assigned_device_id
        if row.assigned_vm_id or (owner and (device is None or owner != device.pk)):
            raise Refused(f"{ip} belongs to another object.")
        _require(how.user, how.tenant, "ipaddress", "change", row,
                 f"You may not change the address {ip}.")
        return row
    placed = place(how.tenant, ip, placement)
    if note or not placed.ok:
        raise Refused(note or placed.detail)
    if how.user is not None and not rbac.has_action(
        how.user, how.tenant, "ipaddress", "add"
    ):
        raise Refused(f"You may not add the address {ip}.")
    row = IPAddress.objects.create(tenant=how.tenant, ip_address=ip, prefix=placed.prefix)
    _require(how.user, how.tenant, "ipaddress", "add", row,
             f"The address {ip} would be outside your permission scope.")
    return row


def _ambiguous(change, how: _Accept) -> str:
    raise NeedsChoice("Choose the device this record is.")


def _missing(change, how: _Accept) -> str:
    """The record is gone: the device stays, the link goes."""
    how.check_version(change)
    link = ServiceNowLink.objects.select_for_update(of=("self",)).filter(
        connection_id=change.connection_id, sys_id=change.sys_id).select_related("device").first()
    if link is not None:
        if link.device is not None:
            _require(how.user, how.tenant, "device", "change", link.device,
                     "You may not change this device.")
        link.delete()
    change.delete()
    return f"{change.name} unlinked."


_HANDLERS = {
    C.SITE: _site, C.NEW: _new, C.LINK: _device, C.UPDATE: _device,
    C.AMBIGUOUS: _ambiguous, C.MISSING: _missing,
}


# ─── Assets (servicenow_assets) ──────────────────────────────────────────────


def _asset_facts(change) -> dict:
    values = change.detail.get("values") or {}
    return {**(change.detail.get("record") or {}),
            **{f: (values.get(f) or {}).get("value", "") for f in ("serial_number", "asset_tag")}}


def _asset_detail_now(change, tenant):
    """The ``asset`` detail of a row on a device, as the device is now; None
    when nothing is left to do."""
    row = Device.objects.filter(pk=change.device_id, tenant=tenant).values(
        *assets.DEVICE_COLUMNS).first()
    if row is None:
        return None
    linked = ServiceNowAsset.objects.filter(
        connection_id=change.connection_id, sys_id=change.sys_id, device=row["id"]).exists()
    found = assets.for_device(_asset_facts(change), row, assets.statuses(tenant), linked=linked)
    if found is not None:
        found.pop("notes")
    return found


def _refresh_asset(change) -> None:
    """A row on a device whose status moved since the run made it."""
    action = (change.detail.get("asset") or {}).get("action")
    if change.kind not in (C.LINK, C.UPDATE) or action in ("unstock", None) or (
        change.device_id is None
    ):
        return
    now = _asset_detail_now(change, change.connection.tenant)
    if now is None:
        change.delete()
    elif now != change.detail.get("asset"):
        change.detail = {**change.detail, "asset": now}
        C.objects.filter(pk=change.pk).update(detail=change.detail)


def _asset_site(change, how, picks):
    detail = change.detail
    if picks is None and change.site_id is None and not detail.get("waits_for"):
        raise NeedsChoice("No site is known for this asset. Open it and choose one.")
    picks = picks or {}
    site_id = picks["site"] if "site" in picks else change.site_id
    if site_id is None and detail.get("waits_for") and "site" not in picks:
        raise Refused(f"Accept the site {detail.get('waits_for_name') or ''} first.")
    if site_id is None:
        raise NeedsChoice("Choose a site first.")
    found = _still(Site, how.tenant, site_id)
    if found is None:
        raise Gone("The site no longer exists.")
    return found


def _asset_new(change, how: _Accept) -> str:
    """A planned device for an asset on order, or a stock item for one in stock."""
    from api.models import Location, Status, materialize_device_components
    from api.serializers import DeviceSerializer, InventoryItemSerializer

    how.check_version(change)
    detail, tenant = change.detail, how.tenant
    values, asset = detail.get("values") or {}, detail.get("asset") or {}
    record = detail.get("record") or {}
    picks = how.picks
    site_id = _asset_site(change, how, picks)
    location = (asset.get("location") or {}).get("id")
    if location and (str(site_id) != str(change.site_id) or not Location.objects.filter(
        tenant=tenant, site_id=site_id, pk=location
    ).exists()):
        location = None
    status = Status.objects.filter(
        tenant=tenant, pk=(asset.get("status") or {}).get("id")).first()
    text = {f: values[f]["value"] for f in ("serial_number", "asset_tag") if f in values}
    if asset.get("action") == "plan":
        if status is None or not status.is_planned:
            raise Refused("Mark a device status as Planned first.")
        if how.user is not None and not rbac.has_action(how.user, tenant, "device", "add"):
            raise Refused("You may not add devices.")
        _free_name(tenant, values["name"]["value"])
        picks = picks or {}
        ser = DeviceSerializer(data={
            "name": values["name"]["value"], "site_id": site_id, "location_id": location,
            "device_type_id": (
                picks["device_type"] if "device_type" in picks
                else _still(DeviceType, tenant, (values.get("device_type") or {}).get("value"))),
            "role_id": (
                picks["role"] if "role" in picks
                else _still(DeviceRole, tenant, (detail.get("role") or {}).get("id"))),
            "status_id": status.pk, "order_ref": record.get("order_ref", ""),
            "expected_on": record.get("expected_on") or None, **text,
        }, context=how.context)
        ser.is_valid(raise_exception=True)
        device = ser.save(tenant=tenant)
        materialize_device_components(device)
        _require(how.user, tenant, "device", "add", device,
                 "The device would be outside your permission scope.")
        _store_asset(change, device=device)
        change.delete()
        return f"{device.name} planned."
    if how.user is not None and not rbac.has_action(how.user, tenant, "inventoryitem", "add"):
        raise Refused("You may not add inventory items.")
    name = ((detail.get("info") or {}).get("model") or values["name"]["value"])[:128]
    ser = InventoryItemSerializer(data={
        "name": name, "site_id": site_id, "location_id": location,
        "status_id": status.pk if status else None, **text,
    }, context=how.context)
    ser.is_valid(raise_exception=True)
    item = ser.save()
    _require(how.user, tenant, "inventoryitem", "add", item,
             "The stock item would be outside your permission scope.")
    _store_asset(change, item=item)
    change.delete()
    return f"{item.name} in stock at {item.site.name}."


def _asset_link(change, how: _Accept) -> str:
    """Link, receive, install or fill: the asset's device moves forward."""
    from api.models import InventoryItem
    from api.serializers import DeviceSerializer

    tenant = how.tenant
    asset = change.detail.get("asset") or {}
    if asset.get("action") == "unstock":
        return _asset_unstock(change, how)
    if change.device_id is None:  # a stock item it already is
        item = InventoryItem.objects.select_for_update(of=("self",)).filter(
            pk=(asset.get("item") or {}).get("id"), site__tenant=tenant,
            device__isnull=True).first()
        if item is None:
            raise Gone("The stock item no longer exists.")
        how.check_version(change)
        _require(how.user, tenant, "inventoryitem", "change", item,
                 "You may not change this stock item.")
        _store_asset(change, item=item)
        change.delete()
        return f"{item.name} linked."
    device = Device.objects.select_for_update(of=("self",)).filter(
        pk=change.device_id, tenant=tenant).first()
    if device is None:
        raise Gone("The device no longer exists.")
    _require(how.user, tenant, "device", "change", device, "You may not change this device.")
    how.check_version(change)
    if _asset_detail_now(change, tenant) != asset:
        raise Moved("The device changed meanwhile. Check it again.")
    data = dict(asset.get("fills") or {})
    if asset.get("status"):
        data["status_id"] = asset["status"]["id"]
    if data:
        ser = DeviceSerializer(device, data=data, partial=True, context=how.context)
        ser.is_valid(raise_exception=True)
        device = ser.save()
        _require(how.user, tenant, "device", "change", device,
                 "The device would move outside your permission scope.")
    _store_asset(change, device=device)
    change.delete()
    return {"receive": f"{device.name} received.", "install": f"{device.name} installed.",
            "fill": f"{device.name} updated."}.get(asset.get("action"), f"{device.name} linked.")


def _asset_unstock(change, how: _Accept) -> str:
    """The asset kept as a stock item is in use as a device now: the stock item
    goes, the device stands for it. Only with a person who looked at it."""
    from api.models import InventoryItem

    if how.shown is None:
        raise NeedsChoice("Open it to confirm.")
    tenant = how.tenant
    item = InventoryItem.objects.select_for_update(of=("self",)).filter(
        pk=(change.detail["asset"].get("item") or {}).get("id"), site__tenant=tenant,
        device__isnull=True).first()
    device = Device.objects.select_for_update(of=("self",)).filter(
        pk=change.device_id, tenant=tenant).first()
    if item is None or device is None:
        raise Gone("The stock item or the device no longer exists.")
    how.check_version(change)
    _require(how.user, tenant, "inventoryitem", "delete", item,
             "You may not remove this stock item.")
    _require(how.user, tenant, "device", "change", device, "You may not change this device.")
    _store_asset(change, device=device)
    name = item.name
    item.delete()
    change.delete()
    return f"{name} out of stock; {device.name} linked."


def _store_asset(change, *, device=None, item=None) -> None:
    for field, obj, noun in (("device", device, "device"), ("item", item, "stock item")):
        if obj is not None and ServiceNowAsset.objects.filter(
            connection_id=change.connection_id, **{field: obj}
        ).exclude(sys_id=change.sys_id).exists():
            raise Refused(f"The {noun} is linked to another ServiceNow asset.")
    link = ServiceNowAsset.objects.select_for_update().filter(
        connection_id=change.connection_id, sys_id=change.sys_id).first()
    if link is None:
        link = ServiceNowAsset(connection_id=change.connection_id, sys_id=change.sys_id,
                               tenant_id=change.tenant_id)
    link.device, link.item = device, item
    link.name, link.last_seen_at, link.missing_since = change.name, change.last_seen_at, None
    link.state = (change.detail.get("record") or {}).get("state", "")
    link.save()


def _asset_missing(change, how: _Accept) -> str:
    """The asset is gone from ServiceNow: what it stood for stays, the link goes."""
    how.check_version(change)
    link = ServiceNowAsset.objects.select_for_update(of=("self",)).filter(
        connection_id=change.connection_id, sys_id=change.sys_id).select_related(
        "device", "item").first()
    if link is not None:
        if link.device is not None:
            _require(how.user, how.tenant, "device", "change", link.device,
                     "You may not change this device.")
        if link.item is not None:
            _require(how.user, how.tenant, "inventoryitem", "change", link.item,
                     "You may not change this stock item.")
        link.delete()
    change.delete()
    return f"{change.name} unlinked."


_ASSET_HANDLERS = {
    C.NEW: _asset_new, C.LINK: _asset_link, C.UPDATE: _asset_link,
    C.AMBIGUOUS: _ambiguous, C.MISSING: _asset_missing,
}


# ─── Ignore, restore, pick ───────────────────────────────────────────────────


def ignore(change) -> None:
    """Quiet until ServiceNow says something else. For a change to a device
    that is the same as choosing Danbyte's value for every field in it."""
    with transaction.atomic():
        change = C.objects.select_for_update(of=("self",)).filter(pk=change.pk).first()
        if change is None or change.ignored:
            return
        if change.kind == C.UPDATE:
            _keep(change, {e["field"]: e["servicenow"].get("raw", "")
                           for e in change.detail.get("entries") or []}, ())
        C.objects.filter(pk=change.pk).update(ignored=True, error="")


def restore(change) -> None:
    with transaction.atomic():
        change = C.objects.select_for_update(of=("self",)).filter(pk=change.pk).first()
        if change is None or not change.ignored:
            return
        if change.kind == C.UPDATE:
            _keep(change, {}, {e["field"] for e in change.detail.get("entries") or []})
        C.objects.filter(pk=change.pk).update(ignored=False)


def _keep(change, add: dict, drop) -> None:
    link = ServiceNowLink.objects.select_for_update().filter(
        connection_id=change.connection_id, sys_id=change.sys_id).first()
    if link is not None:
        kept = {k: v for k, v in {**link.kept, **add}.items() if k not in drop}
        ServiceNowLink.objects.filter(pk=link.pk).update(kept=kept)


def pick(change_id, device, *, tenant, user):
    """The operator says which device a record is: the row becomes a match,
    to be compared and accepted like any other."""
    with transaction.atomic():
        change = rbac.restrict_queryset(
            C.objects.select_for_update(of=("self",)).filter(pk=change_id, tenant=tenant),
            user, tenant, "servicenowchange", "change",
        ).select_related("connection").first()
        if change is None or change.ignored or change.kind not in (C.AMBIGUOUS, C.NEW):
            raise Gone("This change was already handled.")
        _require(user, tenant, "device", "change", device, "You may not change this device.")
        asset = change.table == ASSET_TABLE
        links = ServiceNowAsset if asset else ServiceNowLink
        if links.objects.filter(
            connection_id=change.connection_id, device=device
        ).exclude(sys_id=change.sys_id).exists():
            raise Refused("The device is linked to another ServiceNow "
                          f"{'asset' if asset else 'record'}.")
        keep = {k: change.detail[k] for k in KEPT_WHEN_CONTESTED if k in change.detail}
        change.kind, change.device, change.site = C.LINK, device, None
        change.detail = {**keep, "matched_by": "manual"}
        if asset:
            change.detail["asset"] = _asset_detail_now(change, tenant)
            change.needs_choice, change.error = False, ""
            change.save()
            return change
        entries = live_entries(change, rules_of(change.connection))
        change.detail["entries"] = entries
        change.needs_choice, change.error = needs_choice(entries), ""
        change.save()
        return change
