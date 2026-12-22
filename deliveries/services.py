"""Send, change, cancel, decline and confirm a delivery
(docs/features/deliveries.md).

Every write is all or nothing and row-locked: the delivery first, then its
devices and parts, the order the Equipment tab's Received takes them in too.
``dry_run`` answers what would happen, per row, and what is in the way,
without writing. The number of queries does not grow with the rows.

Equipment is read and written through the caller's own grants
(``rbac.restrict_queryset``). The one exception is the move between sites of
Send, Cancel and Decline, which the delivery itself authorises
(``deliveries.access``): it is the only path on which a device may leave the
sender's scope.
"""
from __future__ import annotations

import contextvars
from contextlib import contextmanager
from datetime import date

from django.contrib.contenttypes.models import ContentType
from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Coalesce
from django.utils import timezone
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError

from api import arrival
from api.models import Device, InventoryItem, Site, Status
from auth_api import rbac
from auth_api.people_scope import for_viewer

from . import access, activity
from .models import Delivery, DeliveryEvent, DeliveryItem

Kind = DeliveryEvent.Kind

#: The most rows one delivery takes.
ROW_CAP = 500

#: What Send clears on a device and a cancel puts back (attnames).
DEVICE_PLACE = (
    "rack_id", "position", "face", "rack_side", "mount", "mount_offset_mm", "mount_span_u",
    "mount_pathway_id", "ear_position", "cabinet_id", "din_rail_id", "din_offset_mm",
    "location_id", "room_id", "latitude", "longitude",
)
PART_PLACE = ("location_id",)
_BLANK = {"face": "", "rack_side": "", "mount": "", "ear_position": ""}

#: Set while a delivery writes, so deliveries.signals leaves its own rows be.
_writing = contextvars.ContextVar("delivery_writing", default=False)


@contextmanager
def writing():
    token = _writing.set(True)
    try:
        yield
    finally:
        _writing.reset(token)


def is_writing() -> bool:
    return _writing.get()


# ─── Small helpers ───────────────────────────────────────────────────────────

def _v(value):
    """A value as the snapshot stores it."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _ids(raw, field: str) -> list:
    import uuid

    if raw in (None, ""):
        return []
    if not isinstance(raw, list):
        raise ValidationError({field: "Send a list of ids."})
    out = []
    for v in raw:
        try:
            out.append(uuid.UUID(str(v)))
        except ValueError:
            raise ValidationError({field: f"“{v}” is not an id."}) from None
    if len(set(out)) != len(out):
        raise ValidationError({field: "A row is listed twice."})
    return out


def _site(tenant, raw, field: str):
    if not raw:
        return None
    try:
        return Site.objects.get(tenant=tenant, pk=raw)
    except (Site.DoesNotExist, ValueError, TypeError):
        raise ValidationError({field: "No such site."}) from None


def _date(raw, field: str):
    if raw in (None, ""):
        return None
    try:
        return date.fromisoformat(str(raw))
    except ValueError:
        raise ValidationError({field: "Give a date as YYYY-MM-DD."}) from None


def _text(body, field: str, cap: int) -> str:
    v = body.get(field)
    if v is None:
        return ""
    if not isinstance(v, str):
        raise ValidationError({field: "Send text."})
    v = v.strip()
    if len(v) > cap:
        raise ValidationError({field: f"At most {cap} characters."})
    return v


def _local_to_other(obj, dest_id, separation: bool) -> bool:
    if not separation or obj is None:
        return False
    owner = getattr(obj, "owning_site_id", None)
    return owner is not None and owner != dest_id


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def lock_deliveries_of(device_ids, part_ids) -> list:
    """Lock the open deliveries ``device_ids`` and ``part_ids`` are in, in id
    order: deliveries before their equipment, as every delivery write takes
    them."""
    q = Q(pk__in=[])
    if device_ids:
        q |= Q(items__device_id__in=device_ids, items__state__in=DeliveryItem.OPEN_STATES)
    if part_ids:
        q |= Q(items__part_id__in=part_ids, items__state__in=DeliveryItem.OPEN_STATES)
    ids = list(Delivery.objects.filter(q).values_list("pk", flat=True).distinct())
    if not ids:
        return []
    return list(Delivery.objects.filter(pk__in=ids).order_by("pk").select_for_update())


def _lock_delivery(tenant, pk) -> Delivery:
    d = (Delivery.objects.filter(tenant=tenant, pk=pk).select_for_update(of=("self",))
         .select_related("origin", "destination").first())
    if d is None:
        raise NotFound()
    return d


def default_status(tenant, kinds=("device",), site=None):
    """The planned status equipment takes on the way when none is picked:
    the tenant's only planned one offered to every kind, else the only one
    of those that pauses checks (the built-in On the way), else None."""
    from core.effective_settings import separation_enabled

    qs = Status.objects.filter(tenant=tenant, is_planned=True)
    for k in kinds:
        qs = qs.filter(available_to__contains=[k])
    if site is not None and separation_enabled(tenant):
        qs = qs.filter(Q(owning_site__isnull=True) | Q(owning_site=site))
    found = list(qs[:2])
    if len(found) == 1:
        return found[0]
    pausing = list(qs.filter(pauses_checks=True)[:2])
    return pausing[0] if len(pausing) == 1 else None


def _on_the_way_status(tenant, raw, kinds, dest, separation, keep=False):
    """The planned status picked for the trip, checked for every kind sent.
    None keeps each row's own status: when asked to, or when no status for
    what is sent is marked planned - the delivery still says it is on its
    way."""
    from api.status_registry import status_label

    if keep:
        return None
    if raw:
        st = Status.objects.filter(tenant=tenant, pk=raw).first() if _is_uuid(raw) else None
        if st is None:
            raise ValidationError({"status_id": "No such status."})
    else:
        st = default_status(tenant, kinds, dest if separation else None)
        if st is None:
            planned = Status.objects.filter(tenant=tenant, is_planned=True)
            if not all(planned.filter(available_to__contains=[k]).exists() for k in kinds):
                return None
            raise ValidationError({"status_id": "Pick the status it has on the way."})
    if not st.is_planned:
        raise ValidationError({"status_id": "Pick a planned status."})
    models = {"device": Device, "inventoryitem": InventoryItem}
    for k in kinds:
        if k not in (st.available_to or []):
            raise ValidationError(
                {"status_id": f"“{st.name}” isn't a status for {status_label(models[k])}."})
    if _local_to_other(st, dest.pk, separation):
        raise ValidationError({"status_id": f"“{st.name}” is local to another site."})
    return st


def _is_uuid(v) -> bool:
    import uuid

    try:
        uuid.UUID(str(v))
        return True
    except ValueError:
        return False


# ─── What is in the way ──────────────────────────────────────────────────────

def _cabled(device_ids) -> set:
    from api.models import CableTermination

    if not device_ids:
        return set()
    owner = Coalesce(*(f"{p}__device_id" for p in (
        "interface", "front_port", "rear_port", "console_port", "console_server_port",
        "power_port", "power_outlet", "aux_port")))
    return set(CableTermination.objects.annotate(_dev=owner).filter(_dev__in=device_ids)
               .values_list("_dev", flat=True).distinct())


def _ids_of(model, field: str, values, **extra) -> set:
    if not values:
        return set()
    return set(model.objects.filter(**{f"{field}__in": values}, **extra)
               .values_list(field, flat=True).distinct())


def _device_report(devices, dest, origin_id, separation, tenant):
    """``{pk: (blocked, notes)}`` for each device, in a fixed number of
    queries."""
    from api.models import (
        CoolingSource,
        DeviceBay,
        FloorPlanTile,
        Interface,
        IoDevice,
        IPAddress,
        Module,
        SiteMarker,
        VirtualMachine,
    )
    from api.stations import split_by

    ids = [d.pk for d in devices]
    cabled = _cabled(ids)
    tiles = _ids_of(FloorPlanTile, "device_id", ids)
    markers = _ids_of(SiteMarker, "device_id", ids)
    vms = _ids_of(VirtualMachine, "device_id", ids)
    cooling = _ids_of(CoolingSource, "device_id", ids)
    io = _ids_of(IoDevice, "device_id", ids)
    split = {st.pk for st, _ in split_by(ids)}
    io_controllers = _ids_of(IoDevice, "io_system__controller_id", ids)
    in_bay = _ids_of(DeviceBay, "installed_device_id", ids)
    holds = _ids_of(DeviceBay, "device_id", ids, installed_device__isnull=False)
    addresses: dict = {}
    for dev in IPAddress.objects.filter(assigned_device_id__in=ids).values_list(
            "assigned_device_id", flat=True):
        addresses[dev] = addresses.get(dev, 0) + 1
    vlans = set()
    if origin_id:
        vlans = set(Interface.objects.filter(device_id__in=ids).filter(
            Q(vlan__site_id=origin_id) | Q(tagged_vlans__site_id=origin_id)
        ).values_list("device_id", flat=True).distinct())
    local_modules: dict = {}
    if separation:
        for dev, name in Module.objects.filter(
            device_id__in=ids, module_type__owning_site__isnull=False
        ).exclude(module_type__owning_site=dest).values_list("device_id", "module_type__name"):
            local_modules.setdefault(dev, name)
        for dev, name in InventoryItem.objects.filter(
            device_id__in=ids, module_type__owning_site__isnull=False
        ).exclude(module_type__owning_site=dest).values_list("device_id", "module_type__name"):
            local_modules.setdefault(dev, name)
    dropped = _local_tags(Device, ids, dest, separation)
    fields = _local_fields(tenant, "device", dest, separation)

    out = {}
    for d in devices:
        blocked, notes = [], []
        if d.pk in cabled:
            blocked.append("Cabled. Remove its cables first.")
        if d.virtual_chassis_id:
            blocked.append("In a stack. Take it out first.")
        if d.station_id in split:
            blocked.append("In a station. Send all its modules, or take it out first.")
        if d.pk in io:
            blocked.append("In an I/O system. Remove it there first.")
        if d.pk in io_controllers:
            blocked.append("Controls I/O devices. Remove them first.")
        if d.pk in in_bay:
            blocked.append("In a device bay. Take it out first.")
        if d.pk in holds:
            blocked.append("Holds devices in its bays.")
        if d.pk in tiles:
            blocked.append("On a floor plan. Remove it there first.")
        if d.pk in markers:
            blocked.append("On the site map. Remove it there first.")
        if d.pk in vms:
            blocked.append("Hosts virtual machines.")
        if d.pk in cooling:
            blocked.append("Feeds a cooling source.")
        if d.cluster_id and d.cluster and d.cluster.site_id not in (None, dest.pk):
            blocked.append(f"In cluster {d.cluster.name}, which is at another site.")
        if _local_to_other(d.device_type, dest.pk, separation):
            blocked.append(f"Type {d.device_type} is local to another site. "
                           "Pick a shared type, or have it made shared.")
        if d.pk in local_modules:
            blocked.append(f"Module type {local_modules[d.pk]} is local to another site.")
        if d.rack_id:
            notes.append(f"Leaves rack {d.rack.name}"
                         + (f" U{d.position}" if d.position else ""))
        elif d.cabinet_id:
            notes.append(f"Leaves cabinet {d.cabinet.name}")
        if d.location_id and not d.rack_id:
            notes.append(f"Leaves {d.location.name}")
        if d.pk in addresses:
            notes.append(f"Keeps {_plural(addresses[d.pk], 'address', 'addresses')}")
        if d.pk in vlans:
            notes.append("Its ports carry VLANs of the site it leaves")
        tags = dropped.get(d.pk)
        if tags:
            notes.append("Drops local tag" + ("s " if len(tags) > 1 else " ")
                         + ", ".join(sorted(t for _, t in tags)))
        lost = sorted(k for k in fields if (d.custom_fields or {}).get(k) not in (None, ""))
        if lost:
            notes.append("Drops local field" + ("s " if len(lost) > 1 else " ") + ", ".join(lost))
        out[d.pk] = (blocked, notes)
    return out


def _part_report(parts, dest, separation, tenant, part_ids):
    ids = [p.pk for p in parts]
    children = _ids_of(InventoryItem, "parent_id", ids)
    kids_outside = set(InventoryItem.objects.filter(parent_id__in=ids).exclude(
        pk__in=part_ids).values_list("parent_id", flat=True))
    dropped = _local_tags(InventoryItem, ids, dest, separation)
    fields = _local_fields(tenant, "inventoryitem", dest, separation)
    out = {}
    for p in parts:
        blocked, notes = [], []
        if p.device_id:
            blocked.append("Fitted in a device. Send the device, or take it out first.")
        if p.interface_id:
            blocked.append("Plugged into a port. Take it out first.")
        if p.parent_id and p.parent_id not in part_ids:
            blocked.append("Part of another part. Send that one.")
        if p.pk in children and p.pk in kids_outside:
            blocked.append("Holds parts not in this delivery.")
        if _local_to_other(p.module_type, dest.pk, separation):
            blocked.append(f"Module type {p.module_type} is local to another site.")
        if _local_to_other(p.manufacturer, dest.pk, separation):
            blocked.append(f"Manufacturer {p.manufacturer} is local to another site.")
        if p.location_id:
            notes.append(f"Leaves {p.location.name}")
        tags = dropped.get(p.pk)
        if tags:
            notes.append("Drops local tag" + ("s " if len(tags) > 1 else " ")
                         + ", ".join(sorted(t for _, t in tags)))
        lost = sorted(k for k in fields if (p.custom_fields or {}).get(k) not in (None, ""))
        if lost:
            notes.append("Drops local field" + ("s " if len(lost) > 1 else " ") + ", ".join(lost))
        out[p.pk] = (blocked, notes)
    return out


def _local_tags(model, ids, dest, separation) -> dict:
    """``{pk: [(tag id, name)]}``: tags local to another site."""
    from core.models import TaggedItem

    if not separation or not ids:
        return {}
    ct = ContentType.objects.get_for_model(model)
    out: dict = {}
    for oid, tid, name in TaggedItem.objects.filter(
        content_type=ct, object_id__in=ids, tag__owning_site__isnull=False
    ).exclude(tag__owning_site=dest).values_list("object_id", "tag_id", "tag__name"):
        out.setdefault(oid, []).append((tid, name))
    return out


def _local_fields(tenant, slug, dest, separation) -> set:
    """Keys of the custom fields local to another site that apply to ``slug``."""
    from customization.models import CustomField

    if not separation:
        return set()
    return {
        cf.key for cf in CustomField.objects.filter(
            tenant=tenant, owning_site__isnull=False).exclude(owning_site=dest)
        if slug in (cf.applies_to or [])
    }


# ─── Send ────────────────────────────────────────────────────────────────────

def _read_rows(request, tenant, device_ids, part_ids):
    """The rows the caller may change, locked, with what the checks read."""
    user = request.user
    devices, parts = {}, {}
    if device_ids:
        mine = rbac.restrict_queryset(
            Device.objects.filter(tenant=tenant, pk__in=device_ids), user, tenant,
            "device", "change").values_list("pk", flat=True)
        devices = {d.pk: d for d in Device.objects.filter(pk__in=list(mine))
                   .select_related("device_type", "rack", "cabinet", "location", "cluster",
                                   "status", "site")
                   .select_for_update(of=("self",)).order_by("pk")}
        for d in devices.values():
            d.tenant = tenant  # the change log reads it per row
    if part_ids:
        here = Q(site__tenant=tenant) | Q(device__tenant=tenant)
        mine = rbac.restrict_queryset(
            InventoryItem.objects.filter(here, pk__in=part_ids), user, tenant,
            "inventoryitem", "change").values_list("pk", flat=True)
        parts = {p.pk: p for p in InventoryItem.objects.filter(pk__in=list(mine))
                 .select_related("module_type", "manufacturer", "location", "status",
                                 "site__tenant")
                 .select_for_update(of=("self",)).order_by("pk")}
    return devices, parts


def _row_site(obj):
    return obj.site_id


def send(request, tenant, body, delivery_id=None) -> dict:
    """Start a delivery and send it, or send one being prepared.

    ``{destination_id, origin_id?, supplier?, status_id?, expected_on?,
    carrier?, tracking?, note?, responsible_id?, devices: [ids], parts: [ids],
    prepare?, dry_run?}``. ``prepare`` saves it without sending; a delivery
    being prepared is sent with its own rows and the fields given."""
    from core.effective_settings import separation_enabled

    if not isinstance(body, dict):
        raise ValidationError({"detail": "Send a JSON object."})
    dry_run = bool(body.get("dry_run"))
    prepare = bool(body.get("prepare")) and delivery_id is None
    user = request.user

    with transaction.atomic(), writing():
        existing = None
        if delivery_id is not None:
            existing = _lock_delivery(tenant, delivery_id)
            if not access.may_act(user, tenant, existing, "sender"):
                raise PermissionDenied("You may not send this delivery.")
            if existing.state != Delivery.PREPARING:
                raise ValidationError({"detail": "Already sent."})
            items = list(existing.items.filter(state__in=DeliveryItem.OPEN_STATES))
            device_ids = [i.device_id for i in items if i.device_id]
            part_ids = [i.part_id for i in items if i.part_id]
            dest = existing.destination
            origin = existing.origin
            supplier = existing.supplier
        else:
            device_ids = _ids(body.get("devices"), "devices")
            part_ids = _ids(body.get("parts"), "parts")
            dest = _site(tenant, body.get("destination_id"), "destination_id")
            origin = _site(tenant, body.get("origin_id"), "origin_id")
            supplier = _text(body, "supplier", 200)
        if dest is None:
            raise ValidationError({"destination_id": "Pick the site it goes to."})
        if not device_ids and not part_ids:
            raise ValidationError({"detail": "Pick what to send."})
        if len(device_ids) + len(part_ids) > ROW_CAP:
            raise ValidationError({"detail": f"At most {ROW_CAP} in one delivery."})
        separation = separation_enabled(tenant)

        devices, parts = _read_rows(request, tenant, device_ids, part_ids)
        # The site it leaves: the one every row is at.
        at = {_row_site(o) for o in [*devices.values(), *parts.values()]}
        mixed = origin is None and not supplier and len(at) > 1
        if origin is None and not supplier and len(at) == 1:
            only = next(iter(at))
            if only and only != dest.pk:
                origin = Site.objects.filter(pk=only).first()
        if origin is not None and origin.pk == dest.pk:
            raise ValidationError({"destination_id": "It is at that site already."})
        sender_site = origin or dest

        # Rights: delivery add (change, for one being prepared) at the
        # sending site; with sending between sites off, device change at the
        # destination as well. Rows from several sites are refused below.
        verb = "change" if existing else "add"
        # Nothing the caller may change: every row says so below, rather than
        # naming a sending site that was only guessed.
        if (not mixed and (at or existing)
                and not access.in_scope(user, tenant, "delivery", verb, sender_site.pk)):
            raise PermissionDenied(f"You may not send deliveries from {sender_site.name}.")
        if origin is not None and not access.sites_may_send(tenant):
            if not access.in_scope(user, tenant, "device", "change", dest.pk):
                raise PermissionDenied(
                    f"Sending between sites is off: you need rights at {dest.name}.")

        kinds = (["device"] if device_ids else []) + (["inventoryitem"] if part_ids else [])
        status = None if prepare else _on_the_way_status(
            tenant, body.get("status_id") or None, kinds, dest, separation,
            keep=bool(body.get("keep_status")))

        fields = {
            "expected_on": _date(body.get("expected_on"), "expected_on")
            if "expected_on" in body else (existing.expected_on if existing else None),
            "carrier": _text(body, "carrier", 100) if "carrier" in body
            else (existing.carrier if existing else ""),
            "tracking": _text(body, "tracking", 500) if "tracking" in body
            else (existing.tracking if existing else ""),
            "note": _text(body, "note", 2000) if "note" in body
            else (existing.note if existing else ""),
        }
        responsible = _responsible(tenant, body, existing, user)
        tell = _tell_picked(tenant, body, dest)

        # Per row: what happens, and what is in the way.
        busy = _busy(device_ids, part_ids, existing)
        dev_report = _device_report(list(devices.values()), dest,
                                    origin.pk if origin else None, separation, tenant)
        part_report = _part_report(list(parts.values()), dest, separation, tenant,
                                   set(part_ids))
        rows, blocked = [], 0
        for kind, wanted, found, report in (("device", device_ids, devices, dev_report),
                                            ("part", part_ids, parts, part_report)):
            for pk in wanted:
                o = found.get(pk)
                if o is None:
                    rows.append({"id": str(pk), "kind": kind, "name": None,
                                 "blocked": ["Not found, or you may not change it."],
                                 "notes": []})
                    blocked += 1
                    continue
                stops, notes = report[pk]
                stops = list(stops)
                if pk in busy:
                    stops.insert(0, "On its way in another delivery.")
                if mixed:
                    stops.insert(0, "Pick rows from one site.")
                elif origin is not None and o.site_id != origin.pk:
                    stops.insert(0, f"Not at {origin.name}.")
                elif o.site_id is None:
                    stops.insert(0, "Has no site. Give it one first.")
                elif origin is None and not supplier:
                    stops.insert(0, f"Already at {dest.name}.")
                elif origin is None and o.site_id != dest.pk:
                    stops.insert(0, f"A supplier's delivery holds equipment planned at "
                                    f"{dest.name}.")
                if stops:
                    blocked += 1
                rows.append({"id": str(pk), "kind": kind, "name": o.name,
                             "blocked": stops, "notes": notes})

        told = _told_preview(tenant, dest, user, tell)
        result = {
            "rows": rows,
            "blocked": blocked,
            "from": origin.name if origin else supplier,
            "to": dest.name,
            "status": {"id": str(status.pk), "name": status.name} if status else None,
            "told": told,
            "checks_keep_running": bool(devices and not (status and status.pauses_checks)),
        }
        if dry_run or blocked:
            # A refused send answers like the dry run, with what is in the way.
            transaction.set_rollback(True)
            if blocked and not dry_run:
                result["detail"] = f"Nothing sent: {blocked} of {len(rows)} rows need a change."
                result["refused"] = True
            return result

        delivery = existing or Delivery(tenant=tenant, created_by=_user(user))
        delivery.destination = dest
        delivery.destination_name = dest.name
        delivery.origin = origin
        delivery.origin_name = origin.name if origin else ""
        delivery.supplier = "" if origin else supplier
        delivery.responsible = responsible
        for k, v in fields.items():
            setattr(delivery, k, v)
        if not prepare:
            delivery.state = Delivery.SENT
            delivery.sent_by = _user(user)
            delivery.sent_at = timezone.now()
        delivery.save()
        if tell is not None:
            # Picked by somebody else, and not shown to this one: told still.
            people = for_viewer(user, tenant)
            delivery.tell_users.set([*tell[0], *(
                u for u in delivery.tell_users.all() if not people.sees(u.pk))])
            delivery.tell_groups.set(tell[1])
        if existing is None:
            DeliveryItem.objects.bulk_create(
                [DeliveryItem(delivery=delivery, kind="device", device_id=pk,
                              name=devices[pk].name) for pk in device_ids]
                + [DeliveryItem(delivery=delivery, kind="part", part_id=pk,
                                name=parts[pk].name) for pk in part_ids])
        if not prepare:
            _move(delivery, devices, parts, status, separation, tenant)
        activity.log(delivery, Kind.MADE if prepare else Kind.SENT, user,
                     rows=[activity.row(i) for i in delivery.items.filter(
                         state__in=DeliveryItem.OPEN_STATES)],
                     to=delivery.to_name, **{"from": delivery.from_name})
    if not prepare:
        from . import notify

        transaction.on_commit(lambda: notify.enqueue(notify.sent, delivery.pk, _uid(user)))
    from api.search_index import reindex_rows

    reindex_rows(Device, list(devices))
    result["delivery"] = {"id": str(delivery.pk), "numid": delivery.numid,
                          "state": delivery.state}
    return result


def _user(user):
    return user if getattr(user, "pk", None) and user.is_authenticated else None


def _uid(user):
    return getattr(user, "pk", None)


def _responsible(tenant, body, existing, user):
    from auth_api.people_api import tenant_members

    if "responsible_id" not in body:
        return existing.responsible if existing else _user(user)
    raw = body.get("responsible_id")
    if not raw:
        # Somebody hidden reads as nobody in the form, and is sent back so.
        held = existing.responsible if existing else None
        return held if held and not for_viewer(user, tenant).sees(held.pk) else None
    try:
        return tenant_members(tenant, user).get(pk=int(raw))
    except (ValueError, TypeError, Exception):  # noqa: BLE001 - DoesNotExist and bad ids
        raise ValidationError({"responsible_id": "No such person."}) from None


def _busy(device_ids, part_ids, existing) -> set:
    qs = DeliveryItem.objects.filter(state__in=DeliveryItem.OPEN_STATES).filter(
        Q(device_id__in=device_ids) | Q(part_id__in=part_ids))
    if existing is not None:
        qs = qs.exclude(delivery=existing)
    return {d or p for d, p in qs.values_list("device_id", "part_id")}


def _tell_picked(tenant, body, dest):
    """``(users, groups)`` the sender picked, among those who may view
    deliveries at the destination (``notify.candidates``); None when the
    body names neither (an existing delivery keeps its own)."""
    from . import notify

    if "tell_user_ids" not in body and "tell_group_ids" not in body:
        return None
    if dest is None:
        raise ValidationError({"destination_id": "Pick the site it goes to."})
    people, groups = notify.candidates(tenant, dest)
    out = []
    for key, rows in (("tell_user_ids", people), ("tell_group_ids", groups)):
        by_id = {r.pk: r for r in rows}
        raw = body.get(key) or []
        if not isinstance(raw, list) or len(raw) > 200:
            raise ValidationError({key: "A list of ids."})
        try:
            ids = {int(v) for v in raw}
        except (TypeError, ValueError):
            raise ValidationError({key: "A list of ids."}) from None
        if not ids <= set(by_id):
            raise ValidationError({key: "Can't see deliveries to this site."})
        out.append([by_id[i] for i in ids])
    return out[0], out[1]


def _told_preview(tenant, dest, user, tell=None) -> dict:
    from django.contrib.auth.models import User

    from . import notify

    people = {u.pk for u in notify.site_people(tenant, dest)}
    if tell:
        people |= {u.pk for u in tell[0]}
        people |= set(User.objects.filter(is_active=True, groups__in=tell[1])
                      .values_list("pk", flat=True))
    mailbox = notify.site_mailbox(dest)
    return {"people": len(people), "mailbox": bool(mailbox)}


def _move(delivery, devices, parts, status, separation, tenant):
    """What Send does to each row, logged as the lists' bulk edits log it."""
    from audit.bulk import log_bulk_update
    from core.models import TaggedItem

    dest = delivery.destination
    items = {(i.device_id or i.part_id): i for i in delivery.items.filter(
        state__in=DeliveryItem.OPEN_STATES)}
    now = timezone.now()
    for model, objs, place, slug in ((Device, devices, DEVICE_PLACE, "device"),
                                     (InventoryItem, parts, PART_PLACE, "inventoryitem")):
        if not objs:
            continue
        rows = list(objs.values())
        dropped = _local_tags(model, [o.pk for o in rows], dest, separation)
        local = _local_fields(tenant, slug, dest, separation)
        updates = {"site_id": dest.pk, "expected_on": delivery.expected_on}
        if status is not None:
            updates["status_id"] = status.pk
        per_row = {}
        for o in rows:
            before = {"site_id": _v(o.site_id), "status_id": _v(o.status_id),
                      "expected_on": _v(o.expected_on)}
            change = {}
            for f in place:
                before[f] = _v(getattr(o, f))
                blank = _BLANK.get(f)
                if getattr(o, f) not in (None, ""):
                    change[f] = blank
            cf = dict(o.custom_fields or {})
            gone = {k: cf.pop(k) for k in list(cf) if k in local}
            if gone:
                before["custom_fields"] = gone
                change["custom_fields"] = cf
            tags = dropped.get(o.pk)
            if tags:
                before["tags"] = [str(t) for t, _ in tags]
            per_row[o.pk] = change
            item = items[o.pk]
            item.before = before
            item.after = {"site_id": _v(dest.pk),
                          "status_id": _v(status.pk if status else o.status_id),
                          "expected_on": _v(delivery.expected_on)}
            item.name = o.name
        log_bulk_update(rows, updates, per_row=per_row)
        fields = {"site", "expected_on", "updated_at"} | ({"status"} if status else set())
        for o in rows:
            o.site_id = dest.pk
            if status is not None:
                o.status_id = status.pk
            o.expected_on = delivery.expected_on
            o.updated_at = now
            for k, v in per_row[o.pk].items():
                setattr(o, k, v)
                fields.add(k)
        model.objects.bulk_update(rows, sorted(fields), batch_size=ROW_CAP)
        if dropped:
            ct = ContentType.objects.get_for_model(model)
            TaggedItem.objects.filter(
                content_type=ct, object_id__in=list(dropped),
                tag_id__in=[t for tags in dropped.values() for t, _ in tags]).delete()
    DeliveryItem.objects.bulk_update(list(items.values()), ["before", "after", "name"])


# ─── Change ──────────────────────────────────────────────────────────────────

def update(request, tenant, delivery_id, body) -> Delivery:
    """Date, carrier, tracking, note and responsible person; while being
    prepared, its rows too (``devices``, ``parts``: the whole new list)."""
    if not isinstance(body, dict):
        raise ValidationError({"detail": "Send a JSON object."})
    user = request.user
    with transaction.atomic(), writing():
        d = _lock_delivery(tenant, delivery_id)
        if not access.may_act(user, tenant, d, "sender"):
            raise PermissionDenied("You may not change this delivery.")
        if not d.is_open:
            raise ValidationError({"detail": "This delivery is closed."})
        changed = []
        was = _told_apart(d)
        rows = []
        if "expected_on" in body:
            new = _date(body.get("expected_on"), "expected_on")
            if new != d.expected_on:
                d.expected_on = new
                d.late_told_on = None
                changed.append("expected_on")
        for f, cap in (("carrier", 100), ("tracking", 500), ("note", 2000)):
            if f in body:
                setattr(d, f, _text(body, f, cap))
        if "responsible_id" in body:
            d.responsible = _responsible(tenant, body, d, user)
        if ("devices" in body or "parts" in body):
            if d.state != Delivery.PREPARING:
                raise ValidationError({"detail": "Its rows are fixed once it is sent."})
            rows = _replace_rows(request, tenant, d, body)
        d.save()
        now = _told_apart(d)
        changes = [{"field": f, "from": was[f], "to": now[f]} for f in now if now[f] != was[f]]
        if changes or rows:
            activity.log(d, Kind.CHANGED, user, changes=changes, rows=rows)
        if "expected_on" in changed and d.state in Delivery.UNDER_WAY:
            # The open rows show the new date as theirs.
            open_items = d.items.filter(state__in=DeliveryItem.OPEN_STATES)
            Device.objects.filter(pk__in=open_items.exclude(device=None).values("device_id"),
                                  site_id=d.destination_id).update(expected_on=d.expected_on)
            InventoryItem.objects.filter(
                pk__in=open_items.exclude(part=None).values("part_id"),
                site_id=d.destination_id).update(expected_on=d.expected_on)
    if "expected_on" in changed and d.state in Delivery.UNDER_WAY:
        from . import notify

        transaction.on_commit(lambda: notify.enqueue(notify.changed, d.pk, _uid(user)))
    return d


def _told_apart(d) -> dict:
    """The fields the activity list tells the change of."""
    who = d.responsible
    return {"expected_on": _v(d.expected_on), "carrier": d.carrier, "tracking": d.tracking,
            "note": d.note,
            "responsible": {"id": who.pk, "name": who.get_full_name() or who.get_username()}
            if who else None}


def _replace_rows(request, tenant, d, body) -> list:
    """Returns what was added and taken out, for the activity list."""
    device_ids = _ids(body.get("devices", [i.device_id for i in d.items.all() if i.device_id]),
                      "devices")
    part_ids = _ids(body.get("parts", [i.part_id for i in d.items.all() if i.part_id]), "parts")
    if not device_ids and not part_ids:
        raise ValidationError({"detail": "Pick what to send."})
    if len(device_ids) + len(part_ids) > ROW_CAP:
        raise ValidationError({"detail": f"At most {ROW_CAP} in one delivery."})
    devices, parts = _read_rows(request, tenant, device_ids, part_ids)
    missing = [str(p) for p in device_ids if p not in devices] + [
        str(p) for p in part_ids if p not in parts]
    if missing:
        raise ValidationError({"detail": "Not found, or you may not change it.",
                               "rows": {m: {"detail": "Not found."} for m in missing}})
    busy = _busy(device_ids, part_ids, d)
    if busy:
        raise ValidationError({"detail": "On its way in another delivery.",
                               "rows": {str(b): {"detail": "In another delivery."}
                                        for b in busy}})
    keep = set(device_ids) | set(part_ids)
    out = d.items.filter(state__in=DeliveryItem.OPEN_STATES).exclude(
        Q(device_id__in=keep) | Q(part_id__in=keep))
    told = [activity.row(i, DeliveryItem.REMOVED) for i in out]
    out.delete()
    have = {i.device_id or i.part_id for i in d.items.filter(
        state__in=DeliveryItem.OPEN_STATES)}
    new = ([DeliveryItem(delivery=d, kind="device", device_id=pk, name=devices[pk].name)
            for pk in device_ids if pk not in have]
           + [DeliveryItem(delivery=d, kind="part", part_id=pk, name=parts[pk].name)
              for pk in part_ids if pk not in have])
    DeliveryItem.objects.bulk_create(new)
    return told + [activity.row(i, "added") for i in new]


# ─── Put back: cancel and decline ────────────────────────────────────────────

def cancel(request, tenant, delivery_id, body, *, decline=False) -> dict:
    """The sender takes a delivery back (cancel), or the destination sends
    what is left of it back (decline): each open row goes back to its site,
    place and status, unless something changed it since or took its place.
    ``{reason?, dry_run?}``. Returns what could not be put back."""
    if not isinstance(body, dict):
        raise ValidationError({"detail": "Send a JSON object."})
    user = request.user
    dry_run = bool(body.get("dry_run"))
    reason = _text(body, "reason", 2000)
    with transaction.atomic(), writing():
        d = _lock_delivery(tenant, delivery_id)
        side = "destination" if decline else "sender"
        if not access.may_act(user, tenant, d, side):
            raise PermissionDenied(
                "You may not decline this delivery." if decline
                else "You may not cancel this delivery.")
        if decline:
            if d.state not in Delivery.UNDER_WAY:
                raise ValidationError({"detail": "Only a delivery on its way can be declined."})
        elif d.state == Delivery.PARTLY:
            raise ValidationError(
                {"detail": "Part of it is confirmed. The destination may decline the rest."})
        elif not d.is_open:
            raise ValidationError({"detail": "This delivery is closed."})
        items = list(d.items.filter(state__in=DeliveryItem.OPEN_STATES))
        moved = d.state != Delivery.PREPARING
        report = _put_back(request, tenant, d, items, decline, dry_run) if moved else []
        if dry_run:
            transaction.set_rollback(True)
            return {"rows": report, "count": len(items)}
        DeliveryItem.objects.filter(pk__in=[i.pk for i in items]).update(
            state=DeliveryItem.RETURNED if moved else DeliveryItem.REMOVED,
            updated_at=timezone.now())
        delivered = d.items.filter(state=DeliveryItem.DELIVERED).exists()
        d.state = Delivery.DELIVERED if delivered else Delivery.CANCELLED
        d.declined = decline
        d.reason = reason
        d.closed_by = _user(user)
        d.closed_at = timezone.now()
        d.save()
        activity.log(d, Kind.DECLINED if decline else Kind.CANCELLED, user, comment=reason,
                     rows=[activity.row(i, DeliveryItem.RETURNED) for i in items], moved=moved,
                     **{"from": d.from_name})
    from api.search_index import reindex_rows

    reindex_rows(Device, [i.device_id for i in items if i.device_id])
    if moved:
        from . import notify

        func = notify.declined if decline else notify.cancelled
        transaction.on_commit(lambda: notify.enqueue(func, d.pk, _uid(user)))
    return {"rows": report, "count": len(items)}


def _put_back(request, tenant, d, items, decline, dry_run) -> list:
    """Rows back where they came from. ``[{id, kind, name, kept: [texts]}]``
    for the rows not fully put back; names only for rows the caller may
    view."""
    from audit.bulk import log_bulk_update
    from core.models import Tag, TaggedItem

    user = request.user
    dev_ids = [i.device_id for i in items if i.device_id]
    part_ids = [i.part_id for i in items if i.part_id]
    devices = {o.pk: o for o in Device.objects.filter(pk__in=dev_ids)
               .select_related("device_type").select_for_update(of=("self",)).order_by("pk")}
    parts = {o.pk: o for o in InventoryItem.objects.filter(pk__in=part_ids)
             .select_for_update(of=("self",)).order_by("pk")}
    if decline:
        # The destination sends them back through its own grants.
        for model, slug, objs in ((Device, "device", devices),
                                  (InventoryItem, "inventoryitem", parts)):
            if objs:
                mine = rbac.restrict_queryset(model.objects.filter(pk__in=list(objs)),
                                              user, tenant, slug, "change")
                if mine.count() != len(objs):
                    raise PermissionDenied("You may not change all of what is in it.")
    else:
        # The sender puts them back where it may change them.
        for slug, objs in (("device", devices), ("inventoryitem", parts)):
            if objs and not access.in_scope(user, tenant, slug, "change", d.sender_site_id):
                raise PermissionDenied("You may not change what is in it at its old site.")

    stay = _stay_together(items, devices)
    racks = _racks_of(items)
    seen = access.visible_ids(user, tenant, Device, "device", dev_ids) | access.visible_ids(
        user, tenant, InventoryItem, "inventoryitem", part_ids)
    report = []
    tag_rows = []
    groups = {Device: ([], {}), InventoryItem: ([], {})}
    for item in items:
        o = devices.get(item.device_id) if item.device_id else parts.get(item.part_id)
        if o is None:
            continue
        b, a = item.before or {}, item.after or {}
        kept, change = [], {}
        back = b.get("site_id")
        if o.pk in stay:
            kept.append(stay[o.pk])
        elif back and str(o.site_id) == a.get("site_id"):
            change["site_id"] = back
        elif back:
            kept.append("Moved since; left where it is.")
        if str(o.status_id) == a.get("status_id") and "status_id" in b:
            change["status_id"] = b["status_id"]
        elif "status_id" in b:
            kept.append("Status changed since; kept.")
        if _v(o.expected_on) == a.get("expected_on") and "expected_on" in b:
            change["expected_on"] = date.fromisoformat(b["expected_on"]) if b["expected_on"] \
                else None
        if "site_id" in change:
            place, why = _place_back(o, b, racks)
            change.update(place)
            if why:
                kept.append(why)
            cf = dict(o.custom_fields or {})
            for k, v in (b.get("custom_fields") or {}).items():
                cf.setdefault(k, v)
            if b.get("custom_fields"):
                change["custom_fields"] = cf
            tag_rows += [(type(o), o.pk, t) for t in b.get("tags") or []]
        rows, per_row = groups[type(o)]
        rows.append(o)
        per_row[o.pk] = change
        if kept:
            name = o.name if o.pk in seen else None
            report.append({"id": str(o.pk), "kind": item.kind, "name": name, "kept": kept})
    if dry_run:
        return report
    now = timezone.now()
    for model, (rows, per_row) in groups.items():
        if not rows:
            continue
        log_bulk_update(rows, {}, per_row=per_row)
        fields = {"updated_at"}
        for o in rows:
            o.updated_at = now
            for k, v in per_row[o.pk].items():
                setattr(o, k, v)
                fields.add(k)
        model.objects.bulk_update(rows, sorted(fields), batch_size=ROW_CAP)
    if tag_rows:
        live = {str(t): t for t in Tag.objects.filter(
            pk__in=[t for _, _, t in tag_rows]).values_list("pk", flat=True)}
        TaggedItem.objects.bulk_create(
            [TaggedItem(content_type=ContentType.objects.get_for_model(m), object_id=pk,
                        tag_id=live[t]) for m, pk, t in tag_rows if t in live],
            ignore_conflicts=True)
    return report


def _stay_together(items, devices) -> dict:
    """``{device id: why}`` for the devices that can't go back: since they
    were sent, each joined an I/O system or a station whose other devices are
    not going to the same site (#570). They stay where they are. One that
    stays holds the others of its group, so it is worked out until nothing
    changes. The groups' rows are locked: none gains a device meanwhile."""
    from api.models import IoDevice, IoSystem, Station

    going = {}
    for i in items:
        o = devices.get(i.device_id)
        back = (i.before or {}).get("site_id")
        if o is not None and back and str(o.site_id) == (i.after or {}).get("site_id"):
            going[o.pk] = back
    if not going:
        return {}
    systems = IoSystem.objects.filter(
        Q(devices__device__in=going) | Q(controller__in=going)).values("pk")
    stations = Station.objects.filter(
        Q(members__in=going) | Q(controller__in=going)).values("pk")
    groups = []  # (why, stored site when there is no controller, its devices)
    for why, model, pks in (
        ("In an I/O system here; left where it is. Remove it there to move it.",
         IoSystem, systems),
        ("In a station here; left where it is. Take it out to move it.", Station, stations),
    ):
        for g in model.objects.filter(pk__in=pks).select_for_update().order_by("pk"):
            members = (IoDevice.objects.filter(io_system=g).values_list("device_id", flat=True)
                       if model is IoSystem else g.members.values_list("pk", flat=True))
            groups.append((why, g, {*members, g.controller_id} - {None}))
    at = {pk: _v(site) for pk, site in Device.objects.filter(
        pk__in={d for _, _, ds in groups for d in ds}).values_list("pk", "site_id")}
    stay: dict = {}
    settled = False
    while not settled:
        settled = True
        for why, g, members in groups:
            sites = {going.get(d, at.get(d)) for d in members}
            if g.controller_id is None:
                sites.add(_v(g.site_id))
            leaving = [d for d in members if d in going]
            if len(sites) > 1 and leaving:
                for d in leaving:
                    stay[d] = why
                    del going[d]
                settled = False
    return stay


def _uuid(v):
    import uuid

    return uuid.UUID(str(v))


def _racks_of(items) -> dict:
    """The racks the rows came from, each with the devices racked in it now,
    read once: ``{rack id: (rack, [devices])}``."""
    from api.models import Rack

    ids = {(i.before or {}).get("rack_id") for i in items} - {None}
    if not ids:
        return {}
    racks = {str(r.pk): (r, []) for r in Rack.objects.filter(pk__in=ids)
             .select_for_update(of=("self",)).order_by("pk")}
    for dev in Device.objects.filter(rack_id__in=ids, position__isnull=False).select_related(
            "device_type"):
        racks[str(dev.rack_id)][1].append(dev)
    return racks


def _place_back(o, before, racks) -> tuple[dict, str]:
    """The place to put ``o`` back in, and why not, when it can't."""
    from decimal import Decimal

    from api import rack_units

    out = {}
    if not isinstance(o, Device):
        if before.get("location_id"):
            out["location_id"] = before["location_id"]
        return out, ""
    rack_id = before.get("rack_id")
    why = ""
    if rack_id:
        rack, others = racks.get(rack_id, (None, []))
        if rack is None or str(rack.site_id) != before.get("site_id"):
            return _loose(before), "Its rack is gone; not racked."
        pos = before.get("position")
        if pos:
            err = rack_units.spot_error(rack, [d for d in others if d.pk != o.pk],
                                        o.device_type, int(pos), before.get("face") or "",
                                        before.get("rack_side") or "")
            if err:
                return _loose(before), f"Its place in {rack.name} is taken; not racked."
            # Rows put back after it see it there.
            from types import SimpleNamespace

            others.append(SimpleNamespace(
                pk=o.pk, name=o.name, position=int(pos), device_type=o.device_type,
                face=before.get("face") or "", rack_side=before.get("rack_side") or ""))
        for f in DEVICE_PLACE:
            if f in before and f not in ("cabinet_id", "din_rail_id", "din_offset_mm"):
                out[f] = _typed(f, before[f])
        return out, why
    if before.get("cabinet_id"):
        # A DIN rail place is not checked again: the device goes back into
        # the cabinet, off its rail.
        out = _loose(before)
        out["cabinet_id"] = before["cabinet_id"]
        if before.get("din_rail_id"):
            why = "Not put back on its DIN rail."
        return out, why
    out = _loose(before)
    for f in ("latitude", "longitude"):
        if before.get(f) is not None:
            out[f] = Decimal(before[f])
    return out, why


def _loose(before) -> dict:
    return {f: before[f] for f in ("location_id", "room_id") if before.get(f)}


def _typed(f, v):
    from decimal import Decimal

    if v is None:
        return _BLANK.get(f)
    if f in ("latitude", "longitude", "din_offset_mm"):
        return Decimal(v)
    return v


# ─── Confirm ─────────────────────────────────────────────────────────────────

OUTCOMES = ("delivered", "missing", "damaged")


def confirm(request, tenant, delivery_id, body) -> dict:
    """At the destination: per row Delivered, Missing or Damaged, with the
    serial and asset tag the Received grid takes. Delivered rows are
    received (api.site_equipment.receive_rows) and take ``status_id`` /
    ``part_status_id``; the rest keeps the delivery open.

    ``{rows: [{id, kind, outcome, serial_number?, asset_tag?, note?}],
    status_id?, part_status_id?}``; rows left out stay as they are."""
    from api.site_equipment import (
        _ReceiveRow,
        _related,
        _rows,
        receive_rows,
        receive_targets,
    )

    if not isinstance(body, dict):
        raise ValidationError({"detail": "Send a JSON object."})
    user = request.user
    raw = body.get("rows")
    outcomes, notes = {}, {}
    if isinstance(raw, list):
        for r in raw:
            if isinstance(r, dict) and r.get("id"):
                outcome = r.get("outcome") or "delivered"
                if outcome not in OUTCOMES:
                    raise ValidationError({"rows": f"“{outcome}” is not an outcome."})
                outcomes[str(r["id"])] = outcome
                note = r.get("note") or ""
                if not isinstance(note, str) or len(note) > 500:
                    raise ValidationError({"rows": "A note is at most 500 characters."})
                notes[str(r["id"])] = note.strip()
    rows = _rows(body, _ReceiveRow)

    with transaction.atomic(), writing():
        d = _lock_delivery(tenant, delivery_id)
        if not access.may_act(user, tenant, d, "destination"):
            raise PermissionDenied("You may not confirm this delivery.")
        if d.state not in Delivery.UNDER_WAY:
            raise ValidationError({"detail": "Only a delivery on its way can be confirmed."})
        items = {str(i.device_id or i.part_id): i for i in d.items.filter(
            state__in=DeliveryItem.OPEN_STATES)}
        errors = {}
        for r in rows:
            i = items.get(str(r["id"]))
            if i is None or i.kind != r["kind"]:
                errors[str(r["id"])] = {"detail": "Not in this delivery, or already delivered."}
        if errors:
            raise ValidationError({
                "detail": f"Nothing saved: {len(errors)} of {len(rows)} rows need a change.",
                "rows": errors})
        here = [r for r in rows if outcomes.get(str(r["id"]), "delivered") == "delivered"]
        objs = {"device": {}, "part": {}}
        rest = [r for r in rows if r not in here]
        # Rows sent with their own status (not planned) are not received:
        # they keep their status, serial and asset tag.
        kept = _kept(tenant, here)
        if kept:
            here = [r for r in here if str(r["id"]) not in kept]
            rest = rest + [r for r in rows if str(r["id"]) in kept]
        if rest:
            # Rows not delivered are still read through the caller's grant.
            _check_rows(request, tenant, d, rest)
        if here:
            got = _related(request, tenant, d.destination, body, "status_id", "part_status_id")
            target = receive_targets(here, got["status_id"], got["part_status_id"])
            objs = receive_rows(request, tenant, d.destination, here, target)
        now = timezone.now()
        changed = []
        for r in rows:
            i = items[str(r["id"])]
            outcome = outcomes.get(str(r["id"]), "delivered")
            i.state = {"delivered": DeliveryItem.DELIVERED, "missing": DeliveryItem.MISSING,
                       "damaged": DeliveryItem.DAMAGED}[outcome]
            i.note = notes.get(str(r["id"]), "")
            i.confirmed_by = _user(user)
            i.confirmed_at = now
            changed.append(i)
        DeliveryItem.objects.bulk_update(
            changed, ["state", "note", "confirmed_by", "confirmed_at", "updated_at"])
        closed = settle(d)
        activity.log(d, Kind.CONFIRMED, user, state=d.state,
                     rows=[activity.row(i, note=i.note) for i in changed])
    from api.search_index import reindex_rows

    reindex_rows(Device, objs["device"])
    from . import notify

    transaction.on_commit(lambda: notify.enqueue(notify.result, d.pk, _uid(user)))
    return {"state": d.state, "closed": closed, "updated": len(rows)}


def _kept(tenant, rows) -> set:
    """The ids of rows whose status is not planned."""
    out = set()
    for kind, model in (("device", Device), ("part", InventoryItem)):
        ids = [r["id"] for r in rows if r["kind"] == kind]
        if ids:
            out |= {str(p) for p in model.objects.filter(pk__in=ids).exclude(
                status__is_planned=True).values_list("pk", flat=True)}
    return out


def _check_rows(request, tenant, d, rows):
    from api.site_equipment import NOT_HERE, _lock, _refuse

    errors = {}
    for kind, slug in (("device", "device"), ("part", "inventoryitem")):
        ids = [r["id"] for r in rows if r["kind"] == kind]
        found = _lock(request, tenant, d.destination, slug, ids)
        for pk in ids:
            if pk not in found:
                errors[str(pk)] = {"detail": NOT_HERE}
    _refuse(errors, len(rows))


# ─── Settle ──────────────────────────────────────────────────────────────────

def settle(d: Delivery) -> bool:
    """The delivery's state from its rows: nothing open left closes it,
    delivered if anything was, else cancelled; something delivered and
    something open is partly delivered. True when it closed now."""
    if not d.is_open:
        return False
    states = set(d.items.values_list("state", flat=True))
    open_left = bool(states & set(DeliveryItem.OPEN_STATES))
    delivered = DeliveryItem.DELIVERED in states
    before = d.state
    if not open_left:
        d.state = Delivery.DELIVERED if delivered else Delivery.CANCELLED
        d.closed_at = timezone.now()
        if not delivered and not d.reason:
            d.reason = "Nothing left in it."
            activity.log(d, Kind.CLOSED, comment=d.reason)
    elif delivered and d.state == Delivery.SENT:
        d.state = Delivery.PARTLY
    if d.state != before:
        d.save()
    return before in Delivery.OPEN_STATES and not d.is_open


def reconcile(model, changes: dict) -> None:
    """Rows changed by hand: ``{pk: {"site_id": new or None, "status_id":
    new or None, "device_id": new or None}}`` for the fields that changed. A
    row moved away from its delivery's destination (or, while prepared, its
    origin) leaves the delivery; a row given a status that is not planned at
    the destination is delivered. Its delivery settles."""
    if is_writing() or not changes:
        return
    field = "device_id" if model is Device else "part_id"
    items = list(DeliveryItem.objects.filter(
        **{f"{field}__in": list(changes)}, state__in=DeliveryItem.OPEN_STATES,
    ).select_related("delivery"))
    if not items:
        return
    status_ids = {c.get("status_id") for c in changes.values()} - {None}
    planned = set(Status.objects.filter(pk__in=status_ids, is_planned=True)
                  .values_list("pk", flat=True))
    from audit.context import current_user

    who = current_user()
    who = who if getattr(who, "pk", None) else None
    now = timezone.now()
    touched, did = {}, {}
    for i in items:
        c = changes[getattr(i, field)]
        d = i.delivery
        home = d.destination_id if d.state in Delivery.UNDER_WAY else (
            d.origin_id or d.destination_id)
        if "site_id" in c and str(c["site_id"]) != str(home):
            i.state, i.note = DeliveryItem.REMOVED, "Moved by hand."
        elif c.get("device_id"):
            i.state, i.note = DeliveryItem.REMOVED, "Fitted in a device by hand."
        elif ("status_id" in c and d.state in Delivery.UNDER_WAY
              and c["status_id"] is not None and _uuid(c["status_id"]) not in planned):
            i.state, i.confirmed_by, i.confirmed_at = DeliveryItem.DELIVERED, who, now
        else:
            continue
        i.save(update_fields=["state", "note", "confirmed_by", "confirmed_at", "updated_at"])
        touched[d.pk] = d
        did.setdefault(d.pk, []).append(activity.row(i, note=i.note))
    for d in touched.values():
        locked = Delivery.objects.select_for_update().get(pk=d.pk)
        at = timezone.now()
        closed = settle(locked)
        for kind, rows in ((Kind.CONFIRMED, [r for r in did[d.pk]
                                             if r["state"] == DeliveryItem.DELIVERED]),
                           (Kind.REMOVED, [r for r in did[d.pk]
                                           if r["state"] == DeliveryItem.REMOVED])):
            if rows:
                activity.log(locked, kind, who, at=at, rows=rows, state=locked.state)
        if closed and locked.state == Delivery.DELIVERED:
            from . import notify

            pk = locked.pk
            transaction.on_commit(lambda pk=pk: notify.enqueue(notify.result, pk, None))


def settle_ids(ids) -> None:
    """Settle these deliveries, each in its own lock (after a delete)."""
    for pk in set(ids):
        with transaction.atomic():
            d = Delivery.objects.select_for_update().filter(pk=pk).first()
            if d is not None:
                settle(d)


# ─── Reading ─────────────────────────────────────────────────────────────────

def on_the_way(device) -> dict | None:
    """The badge on a device: ``{id, numid, from, due, late}`` while it is in
    a delivery on its way, else None."""
    item = (DeliveryItem.objects.filter(device=device, state__in=DeliveryItem.OPEN_STATES,
                                        delivery__state__in=Delivery.UNDER_WAY)
            .select_related("delivery", "delivery__origin").first())
    if item is None:
        return None
    return badge(item.delivery, item)


def badge(d: Delivery, item=None) -> dict:
    today = timezone.localdate()
    return {
        "id": str(d.pk), "numid": d.numid, "from": d.from_name, "to": d.to_name,
        "due": d.expected_on.isoformat() if d.expected_on else None,
        "late": bool(d.expected_on and d.expected_on < today),
        "state": item.state if item is not None else None,
    }


def arrival_state(d) -> str | None:
    """``late`` past its date, else ``due``, like api.arrival for equipment."""
    if d.state not in Delivery.UNDER_WAY:
        return None
    if d.expected_on and d.expected_on < timezone.localdate():
        return "late"
    return "due"


__all__ = [
    "arrival", "badge", "cancel", "confirm", "default_status", "lock_deliveries_of",
    "on_the_way", "reconcile", "send", "settle", "update",
]
