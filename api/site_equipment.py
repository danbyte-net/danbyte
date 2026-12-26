"""The Equipment tab of a site (docs/models/site.md#the-equipment-tab).

* ``GET  /api/sites/<id>/equipment/`` - what is arriving and what is ready,
  and how many devices are installed.
* ``POST /api/sites/<id>/equipment/add/`` - planned devices from a name range,
  with ``dry_run`` for the preview.
* ``POST /api/sites/<id>/equipment/receive/`` - serials and asset tags for
  arriving rows, and the status they take.
* ``POST /api/sites/<id>/equipment/install/`` - devices into service, with a
  rack position where one is given.

**Groups.** Arriving is :mod:`api.arrival`'s *planned*. Ready is a part in
stock, or a device in one of the *ready statuses*: no flag on a status says
"staged", so they are the caller's ``?ready=<ids>``, and without it the
built-in Staged and Inventory ones. Every other device is installed.

**Writes** are all or nothing. Each row is read through the caller's own grant
at this site (``rbac.restrict_queryset``) and checked against it again after
the write; nothing here moves equipment to another site. Reading a site is
what the route itself needs, so every action checks its own types.
"""
from __future__ import annotations

import uuid

from django.db import IntegrityError, transaction
from django.db.models import Count, F, Q, prefetch_related_objects
from django.db.models.functions import Trim, Upper
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework import status as drf_status
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from auth_api import rbac

from . import arrival, rack_units
from .models import Device, InventoryItem, Module, Status, materialize_device_components
from .natural import natural, natural_key
from .status_registry import status_offered

#: Rows of a group the tab lists, and the most one receive or install takes.
LIST_CAP = 500
#: The built-in device statuses of equipment that is here but not in service.
READY_SLUGS = ("staged", "inventory")

#: Component templates read once per type, not once per new device
#: (``materialize_device_components``).
_TEMPLATES = (
    "interface_templates", "console_port_templates", "console_server_port_templates",
    "power_port_templates", "power_outlet_templates", "cooling_intake_templates",
    "rear_port_templates", "aux_port_templates", "antenna_templates",
    "device_bay_templates", "module_bay_templates", "service_templates",
)


# ─── Reading ─────────────────────────────────────────────────────────────────

def _ready_statuses(tenant, raw: str | None) -> list[Status]:
    """The device statuses that mean ready: those ``raw`` names, else the
    built-in ones. A planned status is never one - it means arriving."""
    qs = Status.objects.filter(
        tenant=tenant, is_planned=False, available_to__contains=["device"])
    if raw is None:
        return list(qs.filter(slug__in=READY_SLUGS))
    ids = []
    for v in raw.split(","):
        try:
            ids.append(uuid.UUID(v.strip()))
        except ValueError:
            continue  # a stale link still opens the tab
    return list(qs.filter(pk__in=ids))


def _status(st) -> dict | None:
    return ({"id": str(st.pk), "name": st.name, "slug": st.slug, "color": st.color,
             "text_color": st.text_color} if st else None)


def _ref(obj) -> dict | None:
    return {"id": str(obj.pk), "name": obj.name} if obj is not None else None


def needs_position(d) -> bool:
    """Whether a device going into service has no place in a rack yet. One in
    a cabinet, side-mounted or of a 0U type takes no units."""
    if d.cabinet_id or d.mount or (d.device_type_id and d.device_type.u_height == 0):
        return False
    return d.rack_id is None or d.position is None


def _device_row(d, group, changeable) -> dict:
    return {
        "id": str(d.pk), "kind": "device", "group": group, "name": d.name,
        "type": _ref(d.device_type if d.device_type_id else None),
        "part_id": "",
        "role": ({"id": str(d.role_id), "name": d.role.name, "color": d.role.color}
                 if d.role_id else None),
        "status": _status(d.status if d.status_id else None),
        "expected_on": d.expected_on.isoformat() if d.expected_on else None,
        "arrival": arrival.arrival(d), "order_ref": d.order_ref,
        "serial_number": d.serial_number, "asset_tag": d.asset_tag,
        "rack": _ref(d.rack if d.rack_id else None), "position": d.position,
        "location": _ref(d.location if d.location_id else None),
        "device": None, "home": None,
        "needs_position": needs_position(d),
        "u_height": rack_units.height(d.device_type if d.device_type_id else None),
        "half_width": bool(d.device_type_id and d.device_type.rack_width == "half"),
        "full_depth": rack_units.full_depth(d.device_type if d.device_type_id else None),
        "face": d.face,
        "can_change": d.pk in changeable,
    }


def _part_row(e, group, changeable) -> dict:
    return {
        "id": str(e.pk), "kind": "part" if e.source == "item" else "module",
        "group": group, "name": e.name,
        "type": _ref(e.module_type if e.module_type_id else None),
        "part_id": e.part_id, "role": None,
        "status": _status(e.status if e.status_id else None),
        "expected_on": e.expected_on.isoformat() if e.expected_on else None,
        "arrival": arrival.arrival(e), "order_ref": e.order_ref,
        "serial_number": e.serial_number, "asset_tag": e.asset_tag,
        "rack": None, "position": None,
        "location": _ref(e.location if e.location_id else None),
        "device": _ref(e.device if e.device_id else None), "home": e.home,
        "needs_position": False, "u_height": 1, "half_width": False, "full_depth": True,
        "face": "",
        "can_change": e.source == "item" and e.pk in changeable,
    }


def _changeable(user, tenant, slug, model, pks) -> set:
    if not pks or not rbac.has_action(user, tenant, slug, "change"):
        return set()
    qs = rbac.restrict_queryset(model.objects.filter(pk__in=pks), user, tenant, slug, "change")
    return set(qs.values_list("pk", flat=True))


def _deliveries(user, tenant, rows) -> None:
    """``delivery`` on each arriving row on its way in a delivery the reader
    may view: ``{id, numid, from, due, late}``, else null. One query."""
    from deliveries.access import visible_deliveries
    from deliveries.models import Delivery, DeliveryItem
    from deliveries.services import badge

    for r in rows:
        r["delivery"] = None
    devices = [r["id"] for r in rows if r["kind"] == "device"]
    parts = [r["id"] for r in rows if r["kind"] == "part"]
    if not devices and not parts or not rbac.has_action(user, tenant, "delivery", "view"):
        return
    items = (DeliveryItem.objects.filter(
        Q(device_id__in=devices) | Q(part_id__in=parts),
        state__in=DeliveryItem.OPEN_STATES, delivery__state__in=Delivery.UNDER_WAY,
        delivery__in=visible_deliveries(user, tenant),
    ).select_related("delivery__origin", "delivery__destination"))
    found = {str(i.device_id or i.part_id): badge(i.delivery, i) for i in items}
    for r in rows:
        r["delivery"] = found.get(r["id"])


def _soonest(row) -> tuple:
    """Late and due first, undated last, then by name."""
    return (row["expected_on"] is None, row["expected_on"] or "", natural_key(row["name"]))


def equipment(request, tenant, site) -> dict:
    """The tab's rows, in a fixed number of queries."""
    from .inventory_list import RELATED, scoped

    user = request.user
    ready = _ready_statuses(tenant, request.query_params.get("ready"))
    ready_ids = [s.pk for s in ready]
    groups: dict[str, dict] = {g: {"count": 0, "late": 0, "rows": []}
                               for g in ("arriving", "ready")}
    installed = None

    sees_devices = rbac.has_action(user, tenant, "device", "view")
    picked = {"arriving": [], "ready": []}
    if sees_devices:
        base = rbac.restrict_queryset(
            Device.objects.filter(tenant=tenant, site=site), user, tenant, "device", "view")
        is_ready = Q(status_id__in=ready_ids)
        rows = base.select_related(
            "device_type__manufacturer", "role", "status", "rack", "location")
        for group, q in (("arriving", arrival.planned_q()), ("ready", is_ready)):
            got = base.filter(q)
            groups[group]["count"] += got.count()
            if group == "arriving":
                groups[group]["late"] += base.filter(arrival.late_q()).count()
            picked[group] = list(rows.filter(q).order_by(
                *_soonest_sql(), natural("name"), "pk")[:LIST_CAP])
        # Counted only: a site may hold thousands (the Devices list pages them).
        statuses = dict(base.filter(arrival.installed_q()).exclude(is_ready)
                        .order_by().values_list("status_id").annotate(n=Count("pk")))
        installed = {
            "count": sum(statuses.values()),
            "statuses": sorted(str(s or "__none__") for s in statuses),
        }
        mine = _changeable(user, tenant, "device", Device,
                           [d.pk for g in picked.values() for d in g])
        for group, devices in picked.items():
            groups[group]["rows"] += [_device_row(d, group, mine) for d in devices]

    sees_parts = (rbac.has_action(user, tenant, "inventoryitem", "view")
                  or rbac.has_action(user, tenant, "module", "view"))
    if sees_parts:
        base = scoped(request, tenant, at_working_site=False).filter(site=site)
        parts = {}
        for group, q in (("arriving", arrival.planned_q()),
                         ("ready", Q(home="stock") & arrival.installed_q())):
            groups[group]["count"] += base.filter(q).count()
            parts[group] = list(base.filter(q).select_related(*RELATED).order_by(
                *_soonest_sql(), natural("name"), "pk")[:LIST_CAP])
        groups["arriving"]["late"] += base.filter(arrival.late_q()).count()
        mine = _changeable(user, tenant, "inventoryitem", InventoryItem,
                           [e.pk for g in parts.values() for e in g if e.source == "item"])
        for group, entries in parts.items():
            groups[group]["rows"] += [_part_row(e, group, mine) for e in entries]

    for g in groups.values():
        g["rows"] = sorted(g["rows"], key=_soonest)[:LIST_CAP]
    _deliveries(user, tenant, groups["arriving"]["rows"])
    flagged = Status.objects.filter(tenant=tenant, is_planned=True)
    return {
        "arriving": groups["arriving"],
        "ready": groups["ready"],
        "installed": installed,
        "ready_statuses": [str(s.pk) for s in ready],
        "planned_devices_marked": any(status_offered(s, Device) for s in flagged),
        "can_add": _may_add(user, tenant, site),
        "add_max": _range_cap(),
    }


def _soonest_sql():
    return (F("expected_on").asc(nulls_last=True),)


def _range_cap() -> int:
    from .name_range import RANGE_CAP

    return RANGE_CAP


def _may_add(user, tenant, site) -> bool:
    if not rbac.has_action(user, tenant, "device", "add"):
        return False
    reach = rbac.site_scope(user, tenant, "device", "add")
    return reach is None or site.pk in reach


# ─── Checks the writes share ─────────────────────────────────────────────────

class _Related(serializers.Serializer):
    """The ids of a write, inside the tenant and the caller's site fence."""

    def __init__(self, *args, **kwargs):
        from .models import DeviceRole, DeviceType
        from .serializers import TenantScopedPrimaryKeyRelatedField as Scoped

        super().__init__(*args, **kwargs)
        for name, model, needed in (
            ("status_id", Status, False), ("part_status_id", Status, False),
            ("device_type_id", DeviceType, False), ("role_id", DeviceRole, False),
        ):
            self.fields[name] = Scoped(
                queryset=model.objects.all(), required=needed, allow_null=True)


def _related(request, tenant, site, body, *names) -> dict:
    """``names`` of ``body`` as rows: the tenant's, and with enhanced site
    separation on, shared or this site's own."""
    from core.effective_settings import separation_enabled

    ser = _Related(data={n: body.get(n) or None for n in names}, context={"request": request})
    ser.is_valid(raise_exception=True)
    out = {n: ser.validated_data.get(n) for n in names}
    if separation_enabled(tenant):
        foreign = {n: "Belongs to another site." for n, obj in out.items()
                   if obj is not None and obj.owning_site_id not in (None, site.pk)}
        if foreign:
            raise ValidationError(foreign)
    return out


def _target_status(status, model, field: str):
    """``status`` as one to move equipment to: picked, offered, not planned."""
    from .serializers import offered_status

    if status is None:
        raise ValidationError({field: "Pick a status."})
    try:
        offered_status(status, model, None)
    except serializers.ValidationError as exc:
        raise ValidationError({field: exc.detail}) from None
    if status.is_planned:
        raise ValidationError({field: "A planned status means it has not arrived."})
    return status


def _body(request) -> dict:
    if not isinstance(request.data, dict):
        raise ValidationError({"detail": "Send a JSON object."})
    return request.data


class _Row(serializers.Serializer):
    id = serializers.UUIDField()
    kind = serializers.ChoiceField(choices=["device", "part"], default="device")


class _ReceiveRow(_Row):
    serial_number = serializers.CharField(max_length=255, required=False, allow_blank=True)
    asset_tag = serializers.CharField(max_length=128, required=False, allow_blank=True)


class _InstallRow(_Row):
    rack_id = serializers.UUIDField(required=False, allow_null=True)
    position = serializers.IntegerField(required=False, allow_null=True, min_value=1,
                                        max_value=1000)
    face = serializers.ChoiceField(choices=["", "front", "rear"], required=False)
    rack_side = serializers.ChoiceField(choices=["", "left", "right"], required=False)


def _rows(body, row_class) -> list[dict]:
    raw = body.get("rows")
    if not isinstance(raw, list) or not raw:
        raise ValidationError({"rows": "Pick at least one row."})
    if len(raw) > LIST_CAP:
        raise ValidationError({"rows": f"At most {LIST_CAP} at once."})
    rows, errors = [], {}
    for i, r in enumerate(raw):
        ser = row_class(data=r)
        if ser.is_valid():
            rows.append(dict(ser.validated_data))
        else:
            key = str(r.get("id") or i) if isinstance(r, dict) else str(i)
            errors[key] = _texts(ser.errors)
    _refuse(errors, len(raw))
    if len({r["id"] for r in rows}) != len(rows):
        raise ValidationError({"rows": "A row is listed twice."})
    return rows


def _texts(errors) -> dict[str, str]:
    """Field errors as one text each."""
    if not isinstance(errors, dict):
        errors = {"detail": errors}
    out = {}
    for k, v in errors.items():
        while isinstance(v, (list, tuple, dict)) and v:
            v = next(iter(v.values())) if isinstance(v, dict) else v[0]
        out[k] = str(v)
    return out


def _refuse(errors: dict, total: int) -> None:
    """400 with ``{rows: {id: {field: message}}}`` when a row failed."""
    if errors:
        raise ValidationError({
            "detail": f"Nothing saved: {len(errors)} of {total} rows need a change.",
            "rows": errors,
        })


def _lock(request, tenant, site, slug, pks) -> dict:
    """The rows of ``pks`` at ``site`` the caller may change, locked."""
    if not pks:
        return {}
    user = request.user
    if not rbac.has_action(user, tenant, slug, "change"):
        noun = "devices" if slug == "device" else "inventory items"
        raise PermissionDenied(f"You may not change {noun}.")
    if slug == "device":
        model, here = Device, Q(tenant=tenant, site=site)
        related = ("status", "device_type", "rack", "site")
    else:
        model, here = InventoryItem, Q(device__site=site) | Q(device__isnull=True, site=site)
        related = ("status", "device", "site")
    mine = rbac.restrict_queryset(
        model.objects.filter(here, pk__in=pks), user, tenant, slug, "change")
    qs = (model.objects.filter(here, pk__in=list(mine.values_list("pk", flat=True)))
          .select_related(*related).select_for_update(of=("self",)).order_by("pk"))
    out = {o.pk: o for o in qs}
    if slug == "device":
        for o in out.values():
            o.tenant = tenant  # the change log reads it per row
    return out


def _recheck(request, tenant, slug, model, pks, action_) -> None:
    """The written rows are still the caller's: a write may not put one
    outside the grant that allowed it."""
    pks = set(pks)
    if not pks:
        return
    left = rbac.restrict_queryset(
        model.objects.filter(pk__in=pks), request.user, tenant, slug, action_)
    if left.values("pk").distinct().count() != len(pks):
        raise PermissionDenied("This would put equipment outside your permission scope.")


NOT_HERE = "Not at this site, or you may not change it."


def _taken(request, tenant, rows) -> dict[str, dict[str, str]]:
    """Serials and asset tags of ``rows`` used twice: in the rows themselves,
    or by other equipment of the tenant. A serial is compared within its kind
    (a chassis is often recorded on its device as a part too), an asset tag
    across all. ``{row id: {field: message}}``."""
    user = request.user
    ids = {r["id"] for r in rows}
    errors: dict[str, dict[str, str]] = {}
    parts = Q(device__tenant=tenant) | Q(device__isnull=True, site__tenant=tenant)
    sources = (
        (Device, "device", Q(tenant=tenant), "device"),
        (InventoryItem, "inventoryitem", parts, "part"),
        (Module, "module", Q(device__tenant=tenant), "part"),
    )
    for field in ("serial_number", "asset_tag"):
        wanted: dict[tuple, list] = {}
        for r in rows:
            value = (r.get(field) or "").strip()
            if value:
                kind = r["kind"] if field == "serial_number" else ""
                wanted.setdefault((kind, value.upper()), []).append(r)
        for same in wanted.values():
            if len(same) > 1:
                for r in same:
                    errors.setdefault(str(r["id"]), {})[field] = "Entered twice."
        for model, slug, q, kind in sources:
            keys = {v for k, v in wanted if not k or k == kind}
            if not keys:
                continue
            others = (model.objects.filter(q).exclude(pk__in=ids)
                      .annotate(_key=Upper(Trim(field))).filter(_key__in=keys))
            found = dict(others.order_by("pk").values_list("_key", "pk"))
            if not found:
                continue
            # Say where only to a reader who may view it.
            seen = {o.pk: getattr(o, "name", None) or str(o) for o in rbac.restrict_queryset(
                model.objects.filter(pk__in=found.values()), user, tenant, slug, "view")
                .select_related(*(("module_type", "module_bay", "device")
                                  if model is Module else ()))}
            for (k, value), same in wanted.items():
                if value not in found or (k and k != kind):
                    continue
                name = seen.get(found[value])
                for r in same:
                    errors.setdefault(str(r["id"]), {}).setdefault(
                        field, f"Already on {name}." if name else "Already in use.")
    return errors


def _write(objs: list, status, per_row: dict) -> None:
    """``status`` and each row's own values, one statement and one change-log
    entry per row, as the lists' bulk edits write."""
    from audit.bulk import log_bulk_update

    if not objs:
        return
    log_bulk_update(objs, {"status_id": status.pk}, per_row=per_row)
    now = timezone.now()
    fields = {"status", "updated_at"}
    for o in objs:
        o.status = status
        o.updated_at = now
        for k, v in (per_row.get(o.pk) or {}).items():
            setattr(o, k, v)
            fields.add(k)
    type(objs[0]).objects.bulk_update(objs, sorted(fields), batch_size=LIST_CAP)


# ─── Add planned equipment ───────────────────────────────────────────────────

def _spots(device_type, first: int, side: str, count: int) -> list[tuple[int, str]]:
    """``count`` places from unit ``first`` up, one device above the other;
    half-width ones two to a place, left then right, from ``side`` on."""
    h = rack_units.height(device_type)
    if device_type is not None and device_type.rack_width == "half":
        skip = 1 if side == "right" else 0
        return [(first + (i // 2) * h, "right" if i % 2 else "left")
                for i in range(skip, count + skip)]
    return [(first + i * h, "") for i in range(count)]


def add(request, tenant, site) -> Response:
    """Planned devices, one per name of the range. ``dry_run`` answers what
    would be made, each name with what stands in its way."""
    from .name_range import expand_name_range, range_error
    from .search_index import deferred, reindex_rows
    from .serializers import DeviceSerializer
    from .viewsets import _plan_prtg_on_save

    if not _may_add(request.user, tenant, site):
        raise PermissionDenied("You may not add devices at this site.")
    body = _body(request)
    dry_run = body.get("dry_run") is True
    name = str(body.get("name") or "").strip()
    err = range_error(name) if name else "Enter a name."
    if err:
        raise ValidationError({"name": err})
    names = expand_name_range(name)
    longest = Device._meta.get_field("name").max_length
    if any(len(n) > longest for n in names):
        raise ValidationError({"name": f"At most {longest} characters."})

    got = _related(request, tenant, site, body, "device_type_id", "role_id", "status_id")
    if got["device_type_id"] is None:
        raise ValidationError({"device_type_id": "Pick a device type."})
    status = got["status_id"]
    if status is None or not status.is_planned:
        raise ValidationError({"status_id": "Pick a status marked planned."})

    position = body.get("position")
    if position in ("", None):
        position = None
    elif isinstance(position, bool) or not isinstance(position, int) or position < 1:
        raise ValidationError({"position": "A whole number."})
    if position is not None and not body.get("rack_id"):
        raise ValidationError({"rack_id": "Pick a rack."})

    errors: dict[str, str] = {}
    created: list[Device] = []
    try:
        with deferred(flush=False), transaction.atomic():
            # What every device shares is checked once, as the device form
            # checks it: rack and site, cooling, the status's scope.
            ser = DeviceSerializer(data={
                "name": names[0], "site_id": str(site.pk),
                "device_type_id": body.get("device_type_id"),
                "role_id": body.get("role_id") or None,
                "status_id": str(status.pk),
                "expected_on": body.get("expected_on") or None,
                "order_ref": str(body.get("order_ref") or "").strip(),
                "rack_id": body.get("rack_id") or None,
            }, context={"request": request})
            ser.is_valid(raise_exception=True)
            shared = dict(ser.validated_data)
            shared.pop("name")
            rack, dt = shared.get("rack"), got["device_type_id"]
            face = body.get("face") or ""
            if face not in ("", "front", "rear"):
                raise ValidationError({"face": "front or rear."})

            for n in Device.objects.filter(tenant=tenant, name__in=names).values_list(
                    "name", flat=True):
                errors[n] = "Already exists."
            spots = [(None, "")] * len(names)
            if position is not None:
                spots = _spots(dt, position, body.get("rack_side"), len(names))
                others = list(rack.devices.filter(position__isnull=False)
                              .select_related("device_type"))
                for n, (at, side) in zip(names, spots, strict=True):
                    why = rack_units.spot_error(rack, others, dt, at, face, side)
                    if why:
                        errors.setdefault(n, why)
            if not dry_run and not errors:
                shared["device_type"] = dt
                prefetch_related_objects([dt], *_TEMPLATES)
                for n, (at, side) in zip(names, spots, strict=True):
                    device = Device(tenant=tenant, **{
                        **shared, "name": n, "position": at, "rack_side": side,
                        "face": face if at is not None else ""})
                    device.save()
                    materialize_device_components(device)
                    _plan_prtg_on_save(device, ("inherit", ""))
                    created.append(device)
                _recheck(request, tenant, "device", Device, [d.pk for d in created], "add")
    except IntegrityError:
        raise ValidationError({
            "name": "One of these names was just taken.",
            "detail": "Nothing created: one of these names was just taken.",
        }) from None
    reindex_rows(Device, [d.pk for d in created])

    if dry_run:
        return Response({"names": [
            {"name": n, "position": at, "rack_side": side, "error": errors.get(n)}
            for n, (at, side) in zip(names, spots, strict=True)]})
    if errors:
        first = next(n for n in names if n in errors)
        raise ValidationError({
            "name": f"{first}: {errors[first]}",
            "detail": f"Nothing created: {len(errors)} of {len(names)} can't be added.",
            "names": [{"name": n, "error": errors[n]} for n in names if n in errors],
        })
    return Response({
        "count": len(created),
        "results": [{"id": str(d.pk), "name": d.name} for d in created],
    }, status=drf_status.HTTP_201_CREATED)


# ─── Received ────────────────────────────────────────────────────────────────

def receive(request, tenant, site) -> Response:
    """Arriving rows with their serial and asset tag: devices to
    ``status_id``, parts to ``part_status_id``. A row on its way in a
    delivery is delivered with it (deliveries.signals)."""
    from deliveries.services import lock_deliveries_of

    from .search_index import reindex_rows

    body = _body(request)
    rows = _rows(body, _ReceiveRow)
    got = _related(request, tenant, site, body, "status_id", "part_status_id")
    target = receive_targets(rows, got["status_id"], got["part_status_id"])

    with transaction.atomic():
        # Deliveries before devices, the order a confirm locks them in.
        lock_deliveries_of(
            [r["id"] for r in rows if r["kind"] == "device"],
            [r["id"] for r in rows if r["kind"] == "part"],
        )
        objs = receive_rows(request, tenant, site, rows, target)
    reindex_rows(Device, objs["device"])
    return Response({"updated": len(rows)})


def receive_targets(rows, status, part_status) -> dict:
    """The statuses received devices and parts take, checked."""
    target = {}
    if any(r["kind"] == "device" for r in rows):
        target["device"] = _target_status(status, Device, "status_id")
    if any(r["kind"] == "part" for r in rows):
        target["part"] = _target_status(part_status, InventoryItem, "part_status_id")
    return target


def receive_rows(request, tenant, site, rows, target, *, extra_errors=None) -> dict:
    """The Received step, inside the caller's transaction: each row at
    ``site`` through the caller's own grant, still arriving, its serial and
    asset tag not used elsewhere; all written or none. Confirming a delivery
    runs it too (deliveries.services.confirm). ``{kind: {pk: row}}``."""
    by_kind = {k: [r for r in rows if r["kind"] == k] for k in ("device", "part")}
    errors: dict[str, dict[str, str]] = dict(extra_errors or {})
    objs: dict[str, dict] = {}
    for kind, slug in (("device", "device"), ("part", "inventoryitem")):
        objs[kind] = _lock(request, tenant, site, slug, [r["id"] for r in by_kind[kind]])
        for r in by_kind[kind]:
            o = objs[kind].get(r["id"])
            if o is None:
                errors[str(r["id"])] = {"detail": NOT_HERE}
            elif arrival.arrival(o) is None:
                errors[str(r["id"])] = {"detail": "Already received."}
    for rid, found in _taken(request, tenant, rows).items():
        errors.setdefault(rid, found)
    _refuse(errors, len(rows))
    for kind, slug, model in (("device", "device", Device),
                              ("part", "inventoryitem", InventoryItem)):
        if not by_kind[kind]:
            continue
        per_row = {r["id"]: {f: r[f].strip() for f in ("serial_number", "asset_tag")
                             if f in r} for r in by_kind[kind]}
        _write(list(objs[kind].values()), target[kind], per_row)
        _recheck(request, tenant, slug, model, objs[kind], "change")
    return objs


# ─── Installed ───────────────────────────────────────────────────────────────

def install(request, tenant, site) -> Response:
    """Devices into service: ``status_id``, and a rack and position for the
    rows that bring one - checked as the device form checks it."""
    from .search_index import deferred, reindex_rows
    from .serializers import DeviceSerializer

    body = _body(request)
    rows = _rows(body, _InstallRow)
    if any(r["kind"] != "device" for r in rows):
        raise ValidationError({"rows": "Parts are installed from their device or port."})
    got = _related(request, tenant, site, body, "status_id")
    status = _target_status(got["status_id"], Device, "status_id")

    with deferred(flush=False), transaction.atomic():
        devices = _lock(request, tenant, site, "device", [r["id"] for r in rows])
        errors: dict[str, dict[str, str]] = {}
        plain = []
        for r in rows:
            d = devices.get(r["id"])
            if d is None:
                errors[str(r["id"])] = {"detail": NOT_HERE}
                continue
            if not r.get("rack_id"):
                if r.get("position") is not None:
                    errors[str(r["id"])] = {"rack_id": "Pick a rack."}
                plain.append(d)
                continue
            # Saved in turn, so each row sees the ones placed before it.
            # A face or side the row leaves out stays as it is.
            ser = DeviceSerializer(d, data={
                "status_id": str(status.pk), "rack_id": str(r["rack_id"]),
                "position": r.get("position"),
                **{f: r[f] for f in ("face", "rack_side") if f in r},
            }, partial=True, context={"request": request})
            if ser.is_valid():
                ser.save()
            else:
                errors[str(r["id"])] = _texts(ser.errors)
        _refuse(errors, len(rows))
        _write(plain, status, {})
        _recheck(request, tenant, "device", Device, devices, "change")
    reindex_rows(Device, devices)
    return Response({"updated": len(rows)})


# ─── The actions ─────────────────────────────────────────────────────────────

class SiteEquipmentMixin:
    """The Equipment tab's endpoints on the site viewset. The route needs view
    on the site; each write checks devices and inventory items itself."""

    equipment_rbac = {
        "equipment_add": "view", "equipment_receive": "view", "equipment_install": "view",
    }

    @extend_schema(summary="Equipment arriving at and ready on a site",
                   responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["get"], url_path="equipment")
    def equipment(self, request, pk=None):
        """The site page's Equipment tab. ``?ready=<status ids>`` names the
        device statuses that mean ready."""
        return Response(equipment(request, self._tenant_or_403(), self.get_object()))

    @extend_schema(summary="Add planned devices to a site", request=OpenApiTypes.OBJECT,
                   responses={200: OpenApiTypes.OBJECT, 201: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["post"], url_path="equipment/add")
    def equipment_add(self, request, pk=None):
        """``{name, device_type_id, status_id, role_id?, expected_on?, order_ref?,
        rack_id?, position?, rack_side?, face?, dry_run?}``: one device per
        name of the ``[a-b]`` range, all or nothing; ``position`` (and for a
        half-width type ``rack_side``) is the first one's place."""
        return add(request, self._tenant_or_403(), self.get_object())

    @extend_schema(summary="Receive equipment at a site", request=OpenApiTypes.OBJECT,
                   responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["post"], url_path="equipment/receive")
    def equipment_receive(self, request, pk=None):
        """``{rows: [{id, kind, serial_number?, asset_tag?}], status_id?,
        part_status_id?}``, all or nothing."""
        return receive(request, self._tenant_or_403(), self.get_object())

    @extend_schema(summary="Put a site's devices into service", request=OpenApiTypes.OBJECT,
                   responses={200: OpenApiTypes.OBJECT})
    @action(detail=True, methods=["post"], url_path="equipment/install")
    def equipment_install(self, request, pk=None):
        """``{status_id, rows: [{id, rack_id?, position?, face?, rack_side?}]}``,
        all or nothing."""
        return install(request, self._tenant_or_403(), self.get_object())
