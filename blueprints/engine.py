"""Review and apply a blueprint at a site (docs/features/blueprints.md).

One routine does both. Every object goes through its own create API: the
type's viewset checks ``add`` (RBACObjectPermission), its serializer
validates the payload with the tenant and site fences, ``perform_create``
does what a create does there (a device's components from its type, the
unique-name check, a prefix's gateway), a prefix takes the allocation lock,
and ``_assert_write_in_site_scope`` refuses anything outside the caller's
scope. Review runs it in a transaction that is always rolled back, so the
review is the apply that did not commit.

The conflict check is the planned-change one: review hands out a token
built from what the plan read (the blueprint version, the values, the target,
and ``updated_at`` of every existing row it uses); apply recomputes it and
answers 409 with a fresh review when it differs, or when anything fails.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import uuid
from dataclasses import dataclass, field

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from api.models import NumIdMixin
from core import numbers, trial

from . import adopt as adopting
from . import allocate, floor, schema
from . import includes as including
from . import lookup as existing
from . import parts as partlist
from .models import Blueprint, BlueprintDeployment, BlueprintDeploymentObject


class Conflict(Exception):
    """Something changed since the review; carries the fresh review."""

    def __init__(self, reason: str, plan: PlanResult):
        super().__init__(reason)
        self.reason = reason
        self.plan = plan


class _Rollback(Exception):
    pass


@dataclass
class PlanResult:
    ok: bool
    token: str = ""
    errors: list = field(default_factory=list)        # [{where, message}]
    value_errors: dict = field(default_factory=dict)  # {param: message}
    objects: list = field(default_factory=list)
    summary: dict = field(default_factory=dict)
    deployment: BlueprintDeployment | None = None
    #: How many objects it adopts, changes and only uses.
    counts: dict = field(default_factory=dict)
    #: What the deployment keeps of its includes (blueprints.includes.record).
    includes: dict = field(default_factory=dict)
    #: What it makes, counted (:mod:`blueprints.parts`), and the physical
    #: checks of the racks it fills. Neither is in the token.
    parts: dict = field(default_factory=lambda: {k: [] for k in partlist.EMPTY})
    checks: list = field(default_factory=list)
    #: The objects the run made, for the checks; never sent.
    made: list = field(default_factory=list, repr=False)

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "token": self.token,
            "errors": self.errors,
            "value_errors": self.value_errors,
            "objects": self.objects,
            "summary": self.summary,
            "summary_text": schema.summary_text(self.summary),
            "counts": self.counts,
            "includes": including.public_groups(self.includes),
            "parts": self.parts,
            "checks": self.checks,
        }


# ── Catalog lookups ──────────────────────────────────────────────────────

def _catalogs():
    from api.models import (
        VRF,
        CableType,
        DeviceRole,
        DeviceType,
        IPRole,
        Platform,
        PrefixRole,
        RackRole,
        RackType,
        Status,
        TrayType,
        VLANGroup,
    )

    # slug → (model, the text key a blueprint may name it by, its label)
    return {
        "cabletype": (CableType, "name", "cable type"),
        "devicetype": (DeviceType, "model", "device type"),
        "devicerole": (DeviceRole, "slug", "device role"),
        "platform": (Platform, "slug", "platform"),
        "rackrole": (RackRole, "slug", "rack role"),
        "racktype": (RackType, "name", "rack type"),
        "vlangroup": (VLANGroup, "slug", "VLAN group"),
        "vrf": (VRF, "name", "VRF"),
        "iprole": (IPRole, "slug", "IP role"),
        "prefixrole": (PrefixRole, "slug", "prefix role"),
        "status": (Status, "slug", "status"),
        "traytype": (TrayType, "name", "tray type"),
    }


def _display(obj) -> str:
    for attr in ("name", "model", "cidr", "slug"):
        v = getattr(obj, attr, None)
        if v:
            return str(v)
    return str(obj)


class _Lookup:
    """Finds catalog rows the caller may view, global or local to the site,
    and remembers each one read for the conflict token."""

    def __init__(self, request, tenant, site):
        self.request = request
        self.tenant = tenant
        self.site = site
        self.read: dict[tuple[str, str], str] = {}
        self._cache: dict = {}
        #: How included blueprints are found (blueprints.includes); set by _prepare.
        self.includes = None

    def note(self, obj):
        stamp = getattr(obj, "updated_at", None)
        self.read[(obj._meta.label_lower, str(obj.pk))] = stamp.isoformat() if stamp else ""

    def catalog(self, slug: str, value: str):
        """``(obj, error)``."""
        from auth_api import rbac

        key = (slug, value)
        if key in self._cache:
            return self._cache[key]
        model, text_key, label = _catalogs()[slug]
        qs = model._default_manager.all()
        if any(f.name == "tenant" for f in model._meta.fields):
            qs = qs.filter(tenant=self.tenant)
        if any(f.name == "owning_site" for f in model._meta.fields):
            from django.db.models import Q

            qs = qs.filter(Q(owning_site__isnull=True) | Q(owning_site=self.site))
        qs = rbac.restrict_queryset(qs, self.request.user, self.tenant, slug, "view")
        try:
            pk = uuid.UUID(str(value))
            found = list(qs.filter(pk=pk)[:2])
        except ValueError:
            found = list(qs.filter(**{text_key: value})[:2])
        if len(found) == 1:
            self.note(found[0])
            out = (found[0], None)
        elif not found:
            out = (None, f"No {label} {value} that you can use here.")
        else:
            out = (None, f"{value} names more than one {label}; use a parameter to pick one.")
        self._cache[key] = out
        return out


# ── Gate ─────────────────────────────────────────────────────────────────

def check_gate(request, tenant, blueprint: Blueprint, site, location=None) -> None:
    """Who may deploy what where. Raises PermissionDenied/ValidationError."""
    from api.models import Site
    from auth_api import rbac

    user = request.user
    if blueprint.tenant_id != tenant.pk:
        raise PermissionDenied("This blueprint is not in the active tenant.")
    if site is None or site.tenant_id != tenant.pk or not rbac.restrict_queryset(
            Site.objects.filter(pk=site.pk), user, tenant, "site", "view").exists():
        raise ValidationError({"site_id": "Pick a site of this tenant you can see."})
    if location is not None and location.site_id != site.pk:
        raise ValidationError({"location_id": f"Pick a location at {site.name}."})
    if not rbac.has_action(user, tenant, "blueprint", "deploy"):
        raise PermissionDenied("You don't have permission to deploy blueprints.")
    if not rbac.can_act_at_site(user, tenant, "blueprint", "deploy", blueprint, site.pk):
        sites = rbac.granted_site_ids(user, tenant, "blueprint", "deploy")
        if sites:
            names = sorted(Site.objects.filter(pk__in=sites).values_list("name", flat=True))
            raise PermissionDenied(
                f"You may deploy blueprints only at {', '.join(names[:5])}"
                f"{' and more' if len(names) > 5 else ''}.")
        raise PermissionDenied("You don't have permission to deploy this blueprint.")
    if blueprint.owning_site_id and blueprint.owning_site_id != site.pk:
        raise ValidationError({"site_id": (
            f"This blueprint is local to {blueprint.owning_site.name}; it deploys only there. "
            "Make it global to use it at other sites.")})


# ── Making one object ────────────────────────────────────────────────────

def _viewset_for(kind):
    from api.viewsets import (
        CableViewSet,
        DeviceViewSet,
        FloorPlanTileViewSet,
        FloorPlanTrayViewSet,
        FloorPlanViewSet,
        InterfaceViewSet,
        IPAddressViewSet,
        PrefixViewSet,
        RackViewSet,
        VLANViewSet,
    )

    return {
        "rack": RackViewSet, "device": DeviceViewSet, "interface": InterfaceViewSet,
        "cable": CableViewSet, "vlan": VLANViewSet, "prefix": PrefixViewSet,
        "ip": IPAddressViewSet, "floor_plan": FloorPlanViewSet,
        "tile": FloorPlanTileViewSet, "tray": FloorPlanTrayViewSet,
    }[kind]


def _create(request, kind, payload, tenant):
    """Create through the type's viewset, as ``POST /api/<type>/`` would."""
    vs = _viewset_for(kind)()
    vs.request = request
    vs.args = ()
    vs.kwargs = {}
    vs.format_kwarg = None
    vs.action = "create"
    vs.headers = {}
    try:
        vs.check_permissions(request)
    except PermissionDenied:
        raise PermissionDenied(
            f"You don't have permission to add {schema.KIND_LABELS[kind][1]}.") from None
    plan = payload.pop("route_on", None)
    ser = vs.get_serializer(data=payload)
    ser.is_valid(raise_exception=True)
    if kind == "prefix":
        import ipaddress

        from api.prefix_space_views import lock_holders

        net = ipaddress.ip_network(str(payload["cidr"]), strict=False)
        lock_holders(tenant.pk, payload.get("vrf_id"), net)
    vs.perform_create(ser)
    obj = ser.instance
    vs._assert_write_in_site_scope(Response({"id": obj.pk}), "add")
    if plan is not None:
        floor.route(plan, obj)
    return obj


def _adopt_gateway(request, payload, tenant, made):
    """The address a prefix of this deployment already got from the site's
    gateway policy, updated with the step's fields, or None.

    A blueprint that gives a router its prefix's .1 would otherwise clash
    with the gateway the same prefix just made. Only an unassigned address
    in a prefix this deployment made is taken over, through the viewset's
    own update path, so nothing that existed before is touched."""
    from api.models import IPAddress, Prefix

    ours = {o.pk for o in made.values() if isinstance(o, Prefix)}
    prefix_id = payload.get("prefix_id")
    if not prefix_id or not ours or str(prefix_id) not in {str(pk) for pk in ours}:
        return None
    host = str(payload.get("ip_address") or "").split("/")[0]
    existing = (IPAddress.objects.filter(tenant=tenant, prefix_id=prefix_id,
                                         ip_address=host,
                                         assigned_interface__isnull=True)
                .first() if host else None)
    if existing is None:
        return None
    vs = _viewset_for("ip")()
    vs.request = request
    vs.args = ()
    vs.kwargs = {"pk": str(existing.pk)}
    vs.format_kwarg = None
    vs.action = "partial_update"
    vs.headers = {}
    try:
        vs.check_permissions(request)
        vs.check_object_permissions(request, existing)
    except PermissionDenied:
        raise PermissionDenied("You don't have permission to change IP addresses.") from None
    data = {k: v for k, v in payload.items() if k not in ("ip_address", "prefix_id")}
    ser = vs.get_serializer(existing, data=data, partial=True)
    ser.is_valid(raise_exception=True)
    vs.perform_update(ser)
    return ser.instance


def _port(device, kind, name):
    from api.models import (
        ConsolePort,
        ConsoleServerPort,
        FrontPort,
        Interface,
        PowerOutlet,
        PowerPort,
        RearPort,
    )

    model = {
        "interface": Interface, "front_port": FrontPort, "rear_port": RearPort,
        "console_port": ConsolePort, "console_server_port": ConsoleServerPort,
        "power_port": PowerPort, "power_outlet": PowerOutlet,
    }[kind]
    return model.objects.filter(device=device, name=name).first()


def _flatten(detail, prefix="") -> list[str]:
    """DRF error detail as plain lines."""
    if isinstance(detail, dict):
        out = []
        for k, v in detail.items():
            label = "" if k in ("non_field_errors", "detail") else f"{k}: "
            out += _flatten(v, prefix + label if not prefix else prefix)
        return out
    if isinstance(detail, list):
        out = []
        for v in detail:
            out += _flatten(v, prefix)
        return out
    return [f"{prefix}{detail}"]


def _upper_first(text: str) -> str:
    return text[:1].upper() + text[1:]


def _plain(lines: list[str], name: str) -> list[str]:
    """A serializer's unique-together refusal, said plainly: the name is
    taken where it would go."""
    return [f"{name} already exists here." if "must make a unique set" in line else line
            for line in lines]


def _kind_detail(kind, obj) -> list[list[str]]:
    """What the review says about one made object, as ``[label, value]``."""
    rows = []

    def add(label, value):
        if value not in (None, ""):
            rows.append([label, str(value)])

    if kind == "rack":
        add("Role", obj.role and obj.role.name)
        add("Type", getattr(obj.rack_type, "name", None) if obj.rack_type_id else None)
        add("Height", f"{obj.u_height} U" if obj.u_height else None)
        add("Location", obj.location and obj.location.name)
    elif kind == "device":
        dt = obj.device_type
        add("Type", f"{dt.manufacturer.name} {dt.model}" if dt and dt.manufacturer_id
            else dt and dt.model)
        add("Role", obj.role and obj.role.name)
        add("Rack", obj.rack and (f"{obj.rack.name} U{obj.position}" if obj.position
                                  else obj.rack.name))
        n = obj.interfaces.count()
        add("Interfaces", n or None)
    elif kind == "interface":
        add("Device", obj.device.name)
        add("Type", obj.get_type_display() if hasattr(obj, "get_type_display") else obj.type)
    elif kind == "cable":
        from api.serializers import _termination_repr

        ends = []
        for end in ("A", "B"):
            names = []
            for t in obj.terminations.all():
                if t.end != end:
                    continue
                r = _termination_repr(t)
                names.append(f"{(r.get('device') or {}).get('name', '')} {r['name']}".strip())
            ends.append(", ".join(names))
        add("From", ends[0])
        add("To", ends[1])
        add("Cable type", obj.cable_type and obj.cable_type.name)
        add("Medium", obj.type)
        add("Trays", ", ".join(obj.trays.order_by("name").values_list("name", flat=True)))
    elif kind == "vlan":
        add("VID", obj.vlan_id)
        add("Group", obj.group and obj.group.name)
    elif kind == "prefix":
        add("VLAN", obj.vlan and f"{obj.vlan.vlan_id} {obj.vlan.name}")
        add("VRF", obj.vrf and obj.vrf.name)
    elif kind == "ip":
        iface = obj.assigned_interface
        add("Interface", iface and f"{iface.device.name} {iface.name}")
    elif kind == "floor_plan":
        add("Size", f"{obj.grid_width} × {obj.grid_height} cells of {obj.cell_mm} mm")
        add("Location", obj.location and obj.location.name)
    elif kind == "tile":
        add("Place", f"{obj.x:g}, {obj.y:g}")
        add("Size", f"{obj.width:g} × {obj.height:g} cells")
        add("Front faces", _upper_first(floor.facing(obj.orientation)))
    elif kind == "tray":
        add("Floor plan", obj.floor_plan.name)
        add("Type", obj.tray_type and obj.tray_type.name)
        add("Level", obj.get_level_display())
        add("Lanes", ", ".join(x["name"] for x in obj.lane_set.lanes) if obj.lane_set_id
            else None)
    return rows


def _name_of(kind, obj) -> str:
    if kind == "cable":
        return obj.label or (f"Cable #{obj.numid}" if obj.numid else "Cable")
    if kind == "vlan":
        return f"{obj.vlan_id} {obj.name}"
    if kind == "prefix":
        return str(obj.cidr)
    if kind == "ip":
        return str(getattr(obj, "cidr", None) or obj.ip_address)
    if kind == "tile":
        return f"{obj.rack.name if obj.rack_id else obj.label or 'Tile'} on {obj.floor_plan.name}"
    return obj.name


# ── Payloads ─────────────────────────────────────────────────────────────

_CATALOG_IDS = {
    "role": "role_id", "rack_type": "rack_type_id", "status": "status_id",
    "device_type": "device_type_id", "platform": "platform_id", "group": "group_id",
    "vrf": "vrf_id", "cable_type": "cable_type_id",
    "tray_type": "tray_type_id",
}
_PLAIN = {
    "rack": {"name": "name", "u_height": "u_height", "facility_id": "facility_id",
             "description": "description"},
    "device": {"name": "name", "position": "position", "face": "face",
               "description": "description"},
    "interface": {"name": "name", "type": "type", "description": "description",
                  "enabled": "enabled", "mtu": "mtu", "mgmt_only": "mgmt_only"},
    "cable": {"type": "type", "color": "color", "length": "length",
              "length_unit": "length_unit", "label": "label", "description": "description"},
    "vlan": {"vid": "vlan_id", "name": "name", "description": "description"},
    "prefix": {"prefix": "cidr", "description": "description"},
    "ip": {"address": "ip_address", "dns_name": "dns_name", "description": "description"},
    "floor_plan": {f: f for f in ("name", "grid_width", "grid_height", "cell_mm", "ceiling_mm",
                                  "description")},
    "tile": {},
    "tray": {f: f for f in ("name", "points", "kind", "color", "level", "elevation_mm",
                            "width_mm", "side_height_mm", "capacity", "description")},
}


def _payload(step, made, lookup, site, location, run=None):
    """The create body for one step, or raise ValidationError keyed on the
    blueprint's own field names. ``run`` (a :class:`_Run`) collects the
    existing objects the step uses or changes, and its picks."""
    run = run or _Run(lookup.request)
    kind = step.kind
    f = step.fields
    body: dict = {}
    errors: dict = {}
    for src, dst in _PLAIN[kind].items():
        if f.get(src) is not None:
            body[dst] = f[src]
    for fname, ftype in schema.KINDS[kind].items():
        v = f.get(fname)
        if v is None or not ftype.startswith("catalog:"):
            continue
        obj, msg = lookup.catalog(ftype[8:], v)
        if msg:
            errors[fname] = msg
        else:
            body[_CATALOG_IDS[fname]] = str(obj.pk)

    def ref(name, label, of=None):
        if isinstance(name, dict):  # {existing: ...}
            obj, msg = existing.find(lookup, of, name["existing"])
            if msg:
                errors[label] = msg
            return obj
        obj = made.get(name)
        if obj is None:
            errors[label] = f"{name} was not made (see its error)."
        return obj

    def device_of(e, label):
        if e.get("existing"):
            obj, msg = existing.find(lookup, "device", e["device"])
            if msg:
                errors[label] = msg
            return obj
        return ref(e["device"], label)

    def changes(dev, line):
        """A port or interface of a device this run did not make: ``change``
        on that device, and a line on its review row."""
        if dev.pk in run.created:
            return True
        try:
            existing.check_change(lookup.request, "device", dev)
        except PermissionDenied as exc:
            errors.setdefault("detail", str(exc.detail))
            return False
        run.pending.append(("change", "device", dev, line))
        return True

    if kind in ("rack", "device", "vlan", "prefix", "floor_plan"):
        body["site_id"] = str(site.pk)
    if kind in ("rack", "device", "prefix", "floor_plan") and location is not None:
        body["location_id"] = str(location.pk)
    if kind == "device" and f.get("rack"):
        rack = ref(f["rack"], "rack", "rack")
        if rack is not None:
            if rack.pk not in run.created:
                run.pending.append(("use", "rack", rack, f"Holds {f.get('name')}"))
            body["rack_id"] = str(rack.pk)
            if rack.location_id:
                body["location_id"] = str(rack.location_id)
    if kind == "interface":
        dev = ref(f["device"], "device", "device")
        if dev is not None:
            body["device_id"] = str(dev.pk)
            run.device_change = (dev, f"{f.get('name')} added")
    if kind == "prefix" and f.get("vlan"):
        vlan = ref(f["vlan"], "vlan", "vlan")
        if vlan is not None:
            body["vlan_id"] = str(vlan.pk)
            if vlan.pk not in run.created:
                run.pending.append(("use", "vlan", vlan, "VLAN of {made}"))
    if kind == "prefix" and f.get("from"):
        _pick_prefix(step, f, body, errors, made, lookup, run)
    if kind == "vlan" and f.get("from"):
        _pick_vid(step, f, body, errors, lookup, site, run)
    if kind == "cable":
        names = {}
        for end in ("a", "b"):
            e = f[end]
            dev = device_of(e, f"{end}.device")
            if dev is None:
                continue
            port = _port(dev, e["kind"], e["port"])
            if port is None:
                errors[end] = f"{dev.name} has no {e['kind'].replace('_', ' ')} {e['port']}."
            else:
                body[end] = [{"kind": e["kind"], "id": str(port.pk)}]
                names[end] = (dev, e["port"])
        if len(names) == 2:
            for end, other in (("a", "b"), ("b", "a")):
                dev, port = names[end]
                far = names[other]
                changes(dev, f"{port} cabled to {far[0].name} {far[1]}")
    if kind in ("tile", "tray", "cable") and f.get("floor_plan"):
        plan = ref(f["floor_plan"], "floor_plan", "floor_plan")
        rack = ref(f["rack"], "rack", "rack") if kind == "tile" else None
        if plan is not None:
            if kind == "cable":
                body["route_on"] = plan
            else:
                body["floor_plan_id"] = str(plan.pk)
            if kind == "tray":
                floor.check_points(plan, f["points"])
            if plan.pk not in run.created:
                run.pending.append(("use", "floor_plan", plan,
                                    f"{rack.name} placed on it" if rack is not None
                                    else "Holds {made}" if kind == "tray"
                                    else "{made} runs over its trays"))
        if rack is not None:
            body.update(link_kind="rack", link_id=str(rack.pk))
            if plan is not None:
                body.update(floor.tile_body(plan, rack, f["x"], f["y"],
                                            floor.FACES[f.get("faces") or "up"]))
            if rack.pk not in run.created:
                run.pending.append(("use", "rack", rack, "Placed on a floor plan"))
    if kind == "ip":
        if f.get("from"):
            prefix = _pick_address(step, f, body, errors, made, lookup, run)
        elif f.get("prefix"):
            prefix = ref(f["prefix"], "prefix", "prefix")
        else:
            prefix = _holding_prefix(f["address"], made)
            if prefix is None:
                errors["prefix"] = (f"No prefix of this blueprint holds {f['address']}; "
                                    "add one before it.")
        if prefix is not None:
            body["prefix_id"] = str(prefix.pk)
            if prefix.pk not in run.created:
                run.pending.append(("use", "prefix", prefix, "Holds {made}"))
    if kind == "ip" and f.get("interface"):
        e = f["interface"]
        dev = device_of(e, "interface.device")
        if dev is not None:
            port = _port(dev, "interface", e["name"])
            if port is None:
                errors["interface"] = f"{dev.name} has no interface {e['name']}."
            elif changes(dev, f"{e['name']} gets {{made}}"):
                body["assigned_interface_id"] = str(port.pk)
                body["assigned_device_id"] = str(dev.pk)
    if kind in ("device", "rack", "interface") and "[" in str(f.get("name") or ""):
        from api.name_range import NAME_RANGE_RE

        if NAME_RANGE_RE.search(f["name"]):
            errors["name"] = "Use count: to make several, not a [a-b] range."
    if errors:
        raise ValidationError(errors)
    return body


class _Run:
    """What one run collects besides the objects it makes: which it made,
    the values it picked, the existing rows it uses or changes."""

    def __init__(self, request, overrides=None, adopt=()):
        self.request = request
        self.overrides = overrides or {}
        self.adopt = set(adopt or ())
        self.created: set = set()
        self.picks: dict = {}
        self.pending: list = []   # (what, kind, obj, line) of the step under way
        self.rows: dict = {}      # (label, pk) → review row of an existing object
        self.adopted: list = []
        #: (device, line) of an interface step: a change on that device
        #: only once the interface is made, not adopted.
        self.device_change = None


def _pick_row(run, step, value, within, override):
    run.picks[step.where] = {"value": str(value), "within": within, "override": override}


def _parent_of(spec, made, lookup, errors):
    """The prefix a ``from`` names: one this blueprint made, or existing."""
    from api.models import Prefix

    if "ref" in spec:
        obj = made.get(spec["ref"])
        if obj is None:
            errors["from"] = f"{spec['ref']} was not made (see its error)."
        elif not isinstance(obj, Prefix):
            errors["from"] = f"{spec['ref']} is not a prefix."
            obj = None
        return obj
    obj, msg = existing.find(lookup, "prefix", spec["existing"])
    if msg:
        errors["from"] = msg
    return obj


def _pick_prefix(step, f, body, errors, made, lookup, run):
    spec = f["from"]
    override = run.overrides.get(step.where) or None
    if "status" in spec or "tag" in spec:
        candidates, msg = existing.parents(lookup, spec)
        if msg:
            errors["from"] = msg
            return
    else:
        parent = _parent_of(spec, made, lookup, errors)
        if parent is None:
            return
        candidates = [parent]
    if f.get("vrf") and body.get("vrf_id") and any(
            str(p.vrf_id) != body["vrf_id"] for p in candidates):
        errors["vrf"] = "from already sets the VRF; leave vrf out."
        return
    cidr, msg = None, None
    for parent in candidates:
        if override and not _inside(override, parent):
            continue
        cidr, msg = allocate.next_prefix(parent, f["length"], override)
        if cidr:
            break
    if not cidr:
        errors["from"] = msg or f"{override} is not inside {candidates[0].cidr}."
        return
    body["cidr"] = cidr
    body["vrf_id"] = str(parent.vrf_id) if parent.vrf_id else None
    _pick_row(run, step, cidr, parent.cidr, bool(override))
    if parent.pk not in run.created:
        run.pending.append(("use", "prefix", parent, f"Parent of {cidr}"))


def _inside(text, parent) -> bool:
    import ipaddress

    try:
        net = ipaddress.ip_network(str(text).strip(), strict=False)
        return net.subnet_of(ipaddress.ip_network(str(parent.cidr), strict=False))
    except (ValueError, TypeError):
        return False


def _pick_address(step, f, body, errors, made, lookup, run):
    prefix = _parent_of(f["from"], made, lookup, errors)
    if prefix is None:
        return None
    override = run.overrides.get(step.where) or None
    address, msg = allocate.next_address(prefix, override)
    if msg:
        errors["from"] = msg
        return None
    body["ip_address"] = address
    _pick_row(run, step, address, prefix.cidr, bool(override))
    return prefix


def _pick_vid(step, f, body, errors, lookup, site, run):
    spec = f["from"]
    group = None
    if spec.get("group"):
        group, msg = lookup.catalog("vlangroup", spec["group"])
        if msg:
            errors["from"] = msg
            return
        body["group_id"] = str(group.pk)
    elif body.get("group_id"):
        from api.models import VLANGroup

        group = VLANGroup.objects.filter(pk=body["group_id"]).first()
    lo, hi = (spec.get("range") or [None, None])
    override = run.overrides.get(step.where)
    vid, msg = allocate.next_vid(lookup.tenant, site, group, lo, hi, override)
    if msg:
        errors["from"] = msg
        return
    body["vlan_id"] = vid
    within = (f"{group.name} " if group else "") + (f"{lo}-{hi}" if lo else "")
    _pick_row(run, step, vid, within.strip() or site.name, override not in (None, ""))


def _holding_prefix(address, made):
    """The most specific prefix this deployment made that holds ``address``."""
    import ipaddress

    from api.models import Prefix

    try:
        addr = ipaddress.ip_interface(str(address)).ip
    except ValueError:
        return None
    best = None
    for obj in made.values():
        if not isinstance(obj, Prefix):
            continue
        try:
            net = ipaddress.ip_network(str(obj.cidr), strict=False)
        except ValueError:
            continue
        if addr in net and (best is None or net.prefixlen > best[0]):
            best = (net.prefixlen, obj)
    return best[1] if best else None


# ── The run ──────────────────────────────────────────────────────────────

def _prepare(request, tenant, blueprint, site, location, raw_values, includes=None,
             check_includes=False):
    """Parse, check values, resolve object parameters, render.
    ``(steps, values, errors, value_errors, lookup)``; ``lookup.includes`` is
    the resolver the includes went through.

    ``includes``: what a deployment stored of its includes, to replay those
    bodies (None: find the included blueprints now). ``check_includes``: a
    replay still asks that each is there and viewable (a staged apply)."""
    lookup = _Lookup(request, tenant, site)
    if includes is None:
        lookup.includes = including.Live(request, tenant, site=site, lookup=lookup)
    else:
        lookup.includes = including.Replay(includes, check=including.Live(
            request, tenant, site=site, lookup=lookup) if check_includes else None)
    lookup.note(site)
    if location is not None:
        lookup.note(location)
    try:
        body = schema.load(blueprint.body)
    except schema.BlueprintError as exc:
        return [], {}, [{"where": "blueprint", "message": str(exc)}], {}, lookup
    params, errors = schema.normalise_parameters(body["parameters"])
    if errors:
        return [], {}, [{"where": "blueprint", "message": f"{e['where']}: {e['message']}"}
                        for e in errors], {}, lookup
    values, value_errors = schema.check_values(params, raw_values)
    ctx_values = dict(values)
    for p in params:
        if p["type"] != "object" or p["name"] in value_errors:
            continue
        if p["object"] in schema.SITE_OBJECT_TYPES:
            obj, msg = existing.find(lookup, p["object"], values[p["name"]])
        else:
            obj, msg = lookup.catalog(p["object"], values[p["name"]])
        if msg:
            value_errors[p["name"]] = msg
        else:
            ctx_values[p["name"]] = {"id": str(obj.pk), "name": _display(obj),
                                     "slug": getattr(obj, "slug", "") or "",
                                     "type": p["object"]}
    if value_errors:
        return [], values, [], value_errors, lookup
    steps, errors = schema.render(
        body, params, ctx_values,
        site=schema.place_context(site),
        location=schema.place_context(location) if location else None,
        includes=lookup.includes,
        chain=(blueprint.slug,) if getattr(blueprint, "slug", "") else (),
    )
    return steps, values, errors, {}, lookup


#: The token is what the plan read (this many characters), then what the
#: run picked and adopted (the rest).
_READ = 24


def _hash(data, n) -> str:
    raw = json.dumps(data, sort_keys=True, default=str).encode()
    return hashlib.sha256(raw).hexdigest()[:n]


def _token(blueprint, site, location, values, lookup, overrides=None, adopt=()) -> str:
    return _hash({
        "blueprint": str(blueprint.pk),
        "version": blueprint.version,
        "site": str(site.pk),
        "location": str(location.pk) if location else None,
        "values": values,
        "overrides": overrides or {},
        "adopt": sorted(adopt or ()),
        "read": sorted([list(k) + [v] for k, v in lookup.read.items()]),
    }, _READ)


def _outcome(run) -> str:
    return _hash({"picks": {k: v["value"] for k, v in run.picks.items()},
                  "adopted": sorted(run.adopted)}, 40 - _READ)


def _prefetch(steps, lookup) -> None:
    """Read every catalog row and existing object the steps name before
    anything is written, so the review and the apply read the same rows and
    an object the run makes is never taken for an existing one."""
    for step in steps:
        for fname, ftype in schema.KINDS[step.kind].items():
            v = step.fields.get(fname)
            if not v:
                continue
            if ftype.startswith("catalog:"):
                lookup.catalog(ftype[8:], v)
            elif ftype.startswith("ref:") and isinstance(v, dict):
                existing.find(lookup, ftype[4:], v["existing"])
            elif ftype in ("end", "iface") and v.get("existing"):
                existing.find(lookup, "device", v["device"])
            elif ftype.startswith("from:"):
                if "existing" in v:
                    existing.find(lookup, "prefix", v["existing"])
                elif "status" in v or "tag" in v:
                    existing.parents(lookup, v)
                elif v.get("group"):
                    lookup.catalog("vlangroup", v["group"])


def _cause_for(blueprint, deployment) -> str:
    return f"Deployed from blueprint {blueprint.name} v{blueprint.version} (deployment #{deployment.numid})"


def _clean_choices(overrides, adopt):
    """The person's own picks (``{where: value}``) and adopted rows
    (``[where]``), as plain text; anything else is dropped."""
    out = {}
    if isinstance(overrides, dict):
        for k, v in list(overrides.items())[:schema.MAX_OBJECTS]:
            if isinstance(k, str) and isinstance(v, (str, int)) and not isinstance(v, bool):
                v = str(v).strip()[:64]
                if v:
                    out[k[:200]] = v
    rows = sorted({str(a)[:200] for a in (adopt or [])[:schema.MAX_OBJECTS]
                   if isinstance(a, str)})
    return out, rows


#: How long a review starts over for people who are saving what it needs.
PATIENCE = 30


def trying(commit):
    """The transaction of a run. A review's is undone in any case, takes no
    numbers and gives way to whoever waits for it (:mod:`core.trial`)."""
    return transaction.atomic() if commit else trial.undone(gives_way=True, inside=False)


def run(*args, commit=False, **kwargs) -> PlanResult:
    """:func:`_run`; a review starts over when it was in somebody's way."""
    if commit:
        return _run(*args, commit=True, **kwargs)
    return trial.again(lambda: _run(*args, **kwargs), seconds=PATIENCE)


def numbered(tenant, steps, commit, *, deployment=True):
    """Around a run: the numbers of what a real one makes, taken beforehand.
    Taken one by one, nobody could create a device until the last is there
    (:mod:`core.numbers`)."""
    if not commit:
        return contextlib.nullcontext(None)
    wanted: dict = {"blueprints.blueprintdeployment": 1} if deployment else {}
    for step in steps:
        model = _viewset_for(step.kind).queryset.model
        if issubclass(model, NumIdMixin):
            label = model._meta.label_lower
            wanted[label] = wanted.get(label, 0) + 1
    return numbers.reserved(tenant.pk, wanted)


def _run(request, tenant, blueprint: Blueprint, site, location, raw_values, *, commit=False,
        token: str | None = None, overrides=None, adopt=None,
        deployment: BlueprintDeployment | None = None, includes=None) -> PlanResult:
    """Review (``commit=False``) or apply. Apply raises :class:`Conflict`
    when the token differs or anything fails; nothing is written then.
    ``overrides`` are values typed in place of picks, by step; ``adopt`` the
    steps whose clash the person chose to adopt; ``deployment`` a planned one
    to fill in (:mod:`blueprints.staging`); ``includes`` the included bodies
    it stored, replayed after checking each is still viewable."""
    check_gate(request, tenant, blueprint, site, location)
    overrides, adopt = _clean_choices(overrides, adopt)

    def again():
        return run(request, tenant, blueprint, site, location, raw_values,
                   overrides=overrides, adopt=adopt, includes=includes)

    steps, values, errors, value_errors, lookup = _prepare(
        request, tenant, blueprint, site, location, raw_values, includes=includes,
        check_includes=includes is not None)
    if errors or value_errors:
        result = PlanResult(ok=False, errors=errors, value_errors=value_errors)
        if commit:
            raise Conflict(_conflict_reason(token, ""), result)
        return result
    # Rows the steps name, read before anything is written, so the token is
    # the same for the review and the apply.
    _prefetch(steps, lookup)
    fresh = _token(blueprint, site, location, values, lookup, overrides, adopt)
    if commit and (token or "")[:_READ] != fresh:
        raise Conflict(_conflict_reason(token, fresh), again())

    result = PlanResult(ok=True, summary=schema.summarise(steps),
                        includes=including.record(lookup.includes, steps))
    moved = False
    with numbered(tenant, steps, commit) as block:
        try:
            with trying(commit):
                if commit:
                    from api.models import Site

                    Site.objects.select_for_update().filter(pk=site.pk).first()
                state = _Run(request, overrides, adopt)
                _execute(request, tenant, blueprint, site, location, values, steps, result,
                         lookup, state, deployment if commit else None)
                if result.ok:
                    # Before the rollback: the figures of the racks it fills.
                    result.checks = partlist.rack_checks(request, tenant, result.made,
                                                         show_new_ids=commit)
                    result.checks += floor.checks(request, tenant, result.made,
                                                  show_new_ids=commit)
                    result.token = fresh + _outcome(state)
                    moved = commit and result.token != token
                if not result.ok or not commit or moved:
                    raise _Rollback
        except _Rollback:
            pass
        if block is not None:
            block.saved = result.ok and not moved
    if moved:
        # Picked under the lock, something else came out than in the review.
        raise Conflict("A value picked for you, or an object to adopt, changed since the "
                       "review. Check the fresh review and apply again.", again())
    if commit and not result.ok:
        # The review passed with this token, so the world moved under it.
        raise Conflict("Something at the site changed since the review.",
                       _strip(result))
    return result if commit else _strip(result)


def _strip(result: PlanResult) -> PlanResult:
    """A review never names ids of rows that were rolled back; rows that
    were there before keep theirs."""
    for o in result.objects:
        if o.get("role", "created") == "created":
            o["id"] = None
    result.deployment = None
    result.made = []
    if not result.ok:
        result.token = ""
    return result


def _conflict_reason(token, fresh) -> str:
    if not token:
        return "Review the blueprint before applying it."
    return ("The blueprint or something it uses changed since the review. "
            "Check the fresh review and apply again.")


def _execute(request, tenant, blueprint, site, location, values, steps, result, lookup,
             state=None, deployment=None):
    from django.utils import timezone

    from audit.context import cause

    state = state or _Run(request)
    started = timezone.now()

    if deployment is None:
        deployment = BlueprintDeployment(
            tenant=tenant, blueprint=blueprint, blueprint_name=blueprint.name,
            blueprint_version=blueprint.version, body=blueprint.body, site=site,
            location=location, values=values, summary=result.summary,
            includes=result.includes,
            created_by=request.user if request.user.is_authenticated else None,
        )
        deployment.save()
    deployment.cause = _cause_for(blueprint, deployment)[:255]
    deployment.started_at = started
    deployment.save(update_fields=["cause", "started_at"])
    result.deployment = deployment
    made: dict = {}
    with cause(deployment.cause):
        for position, step in enumerate(steps):
            row = new_row(step)
            result.objects.append(row)
            obj = make_step(request, tenant, site, location, step, made, lookup, state,
                            started, row, result.objects)
            if obj is None:
                result.ok = False
                continue
            # By ref for later steps; unnamed ones too, by position, so an
            # address finds the prefix it sits in.
            made[step.ref or (position,)] = obj
            BlueprintDeploymentObject.objects.create(
                tenant=tenant, deployment=deployment, kind=step.kind, ref=step.ref,
                object_type=row["object_type"], object_id=obj.pk, name=row["name"][:255],
                position=position, role=row["role"],
            )
        # Existing objects it changed are part of the record too.
        for row in state.rows.values():
            if row["role"] == "changed":
                BlueprintDeploymentObject.objects.create(
                    tenant=tenant, deployment=deployment, kind=row["kind"], ref="",
                    object_type=row["object_type"], object_id=row["id"],
                    name=row["name"][:255], position=len(steps),
                    role=BlueprintDeploymentObject.CHANGED,
                )
    made_rows = [o for o in result.objects if o.get("role") == "created"]
    result.summary = {k: n for k in schema.KINDS
                      if (n := sum(1 for o in made_rows if o["kind"] == k))}
    result.counts = {r: n for r in ("adopted", "changed", "existing")
                     if (n := sum(1 for o in result.objects if o.get("role") == r))}
    result.made = [o for o in made.values() if o.pk in state.created]
    if result.ok:
        result.parts = partlist.parts_of(result.made)
    # After the last write: what changes later is "changed since" (teardown).
    deployment.summary = {**result.summary, "parts": result.parts}
    deployment.applied_at = timezone.now()
    deployment.save(update_fields=["summary", "applied_at", "updated_at"])


def new_row(step) -> dict:
    """The review row of one step, before it is made."""
    return {"kind": step.kind, "ref": step.ref, "where": step.where,
            "include": schema.path_of(step),
            # An address's `prefix` is a ref, not its name.
            "name": str(step.fields.get("name") or _tile_name(step)
                        or (step.fields.get("address") if step.kind == "ip"
                            else step.fields.get("prefix"))
                        or step.fields.get("address")
                        or _upper_first(schema.KIND_LABELS[step.kind][0])),
            "detail": [], "errors": [], "id": None, "object_type": "",
            "role": "created", "notes": []}


def _tile_name(step) -> str:
    """The rack a tile names, as far as the text says it."""
    rack = step.fields.get("rack") if step.kind == "tile" else None
    if isinstance(rack, dict):
        rack = None if schema._is_uuid(rack["existing"]) else rack["existing"]
    return f"{rack} on a floor plan" if rack else ""


def make_step(request, tenant, site, location, step, made, lookup, state, started, row,
              rows) -> object | None:
    """Make one step's object through its create API, or adopt the one
    already there; fill in ``row``. ``rows`` is the review's list, which
    gains a row for each existing object the step uses or changes. None
    when it failed (the row says why)."""
    state.pending = []
    state.device_change = None
    if step.where in state.overrides:
        # Shown even when it fails, so it can be typed over again.
        row["picked"] = {"value": state.overrides[step.where], "within": "",
                         "override": True}
    wants = step.adopt or step.where in state.adopt
    obj = body = None
    try:
        body = _payload(step, made, lookup, site, location, state)
        with transaction.atomic():
            obj = step.kind == "ip" and _adopt_gateway(request, body, tenant, made)
            if not obj and wants:
                obj = _adoptable(request, tenant, site, step.kind, body, state, started)
                if obj is not None:
                    row["role"] = "adopted"
                    row["notes"].append("Already here; left as it is.")
            if not obj:
                _claim_device_change(state)
                obj = _create(request, step.kind, body, tenant)
    except (ValidationError, PermissionDenied) as exc:
        row["errors"] = _plain(_flatten(exc.detail) or [str(exc)], row["name"])
        _offer_adopt(request, tenant, site, step, body, state, started, row, wants)
        return None
    except DjangoValidationError as exc:
        row["errors"] = _flatten(getattr(exc, "message_dict", None) or exc.messages)
        return None
    except IntegrityError as exc:
        taken = "unique" in str(exc).lower() or "uniq_" in str(exc)
        row["errors"] = [f"{row['name']} already exists." if taken
                         else "The database refused it: a required value is missing."]
        _offer_adopt(request, tenant, site, step, body, state, started, row, wants)
        return None
    label = obj._meta.label_lower
    if row["role"] == "created":
        state.created.add(obj.pk)
    else:
        state.adopted.append((label, str(obj.pk)))
    row.update(id=str(obj.pk), object_type=label, name=_name_of(step.kind, obj),
               detail=_kind_detail(step.kind, obj))
    if step.where in state.picks:
        row["picked"] = state.picks[step.where]
    _touch(state, rows, row["name"])
    return obj


def _claim_device_change(state):
    """An interface is about to be made on a device this run did not make:
    ``change`` on that device, and a line on its review row."""
    if state.device_change is None:
        return
    dev, line = state.device_change
    if dev.pk in state.created:
        return
    existing.check_change(state.request, "device", dev)
    state.pending.append(("change", "device", dev, line))


def _adoptable(request, tenant, site, kind, body, state, started):
    """The existing object this step may adopt, or None. Never one this run
    made (that would differ between the review and the apply)."""
    if kind not in schema.ADOPTABLE or not body:
        return None
    obj = adopting.find(request, tenant, site, kind, body)
    if obj is None or obj.pk in state.created:
        return None
    made_at = getattr(obj, "created_at", None)
    if made_at is not None and made_at >= started:
        return None
    return obj


def _offer_adopt(request, tenant, site, step, body, state, started, row, wants):
    """A clash with an object that could be adopted: say so on the row."""
    if wants or not body:
        return
    try:
        with transaction.atomic():
            obj = _adoptable(request, tenant, site, step.kind, body, state, started)
    except Exception:  # noqa: BLE001 - only an offer; the row keeps its error
        obj = None
    if obj is not None:
        row["adoptable"] = True


def _touch(state, rows, made_name):
    """Rows for the existing objects the step just used or changed."""
    for what, kind, obj, line in state.pending:
        key = (obj._meta.label_lower, str(obj.pk))
        row = state.rows.get(key)
        if row is None:
            adopted = next((o for o in rows
                            if o.get("id") == str(obj.pk) and o.get("role") == "adopted"),
                           None)
            row = adopted or {
                "kind": kind, "ref": "", "where": f"existing {key[0]} {key[1]}",
                "include": "",
                "name": _name_of(kind, obj), "detail": _kind_detail(kind, obj),
                "errors": [], "id": str(obj.pk), "object_type": key[0],
                "role": "existing", "notes": [],
            }
            state.rows[key] = row
            if adopted is None:
                rows.append(row)
        if what == "change" and row["role"] == "existing":
            row["role"] = "changed"
        row["notes"].append(line.replace("{made}", made_name))
    state.pending = []


__all__ = ["Conflict", "PlanResult", "check_gate", "run"]
