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

import hashlib
import json
import uuid
from dataclasses import dataclass, field

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from . import schema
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

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "token": self.token,
            "errors": self.errors,
            "value_errors": self.value_errors,
            "objects": self.objects,
            "summary": self.summary,
            "summary_text": schema.summary_text(self.summary),
        }


# ── Catalog lookups ──────────────────────────────────────────────────────

def _catalogs():
    from api.models import (
        VRF,
        DeviceRole,
        DeviceType,
        IPRole,
        Platform,
        RackRole,
        RackType,
        Status,
        VLANGroup,
    )

    # slug → (model, the text key a blueprint may name it by, its label)
    return {
        "devicetype": (DeviceType, "model", "device type"),
        "devicerole": (DeviceRole, "slug", "device role"),
        "platform": (Platform, "slug", "platform"),
        "rackrole": (RackRole, "slug", "rack role"),
        "racktype": (RackType, "name", "rack type"),
        "vlangroup": (VLANGroup, "slug", "VLAN group"),
        "vrf": (VRF, "name", "VRF"),
        "iprole": (IPRole, "slug", "IP role"),
        "status": (Status, "slug", "status"),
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
        InterfaceViewSet,
        IPAddressViewSet,
        PrefixViewSet,
        RackViewSet,
        VLANViewSet,
    )

    return {
        "rack": RackViewSet, "device": DeviceViewSet, "interface": InterfaceViewSet,
        "cable": CableViewSet, "vlan": VLANViewSet, "prefix": PrefixViewSet,
        "ip": IPAddressViewSet,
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
        add("Type", obj.type)
    elif kind == "vlan":
        add("VID", obj.vlan_id)
        add("Group", obj.group and obj.group.name)
    elif kind == "prefix":
        add("VLAN", obj.vlan and f"{obj.vlan.vlan_id} {obj.vlan.name}")
        add("VRF", obj.vrf and obj.vrf.name)
    elif kind == "ip":
        iface = obj.assigned_interface
        add("Interface", iface and f"{iface.device.name} {iface.name}")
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
    return obj.name


# ── Payloads ─────────────────────────────────────────────────────────────

_CATALOG_IDS = {
    "role": "role_id", "rack_type": "rack_type_id", "status": "status_id",
    "device_type": "device_type_id", "platform": "platform_id", "group": "group_id",
    "vrf": "vrf_id",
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
}


def _payload(step, made, lookup, site, location):
    """The create body for one step, or raise ValidationError keyed on the
    blueprint's own field names."""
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

    def ref(name, label):
        obj = made.get(name)
        if obj is None:
            errors[label] = f"{name} was not made (see its error)."
        return obj

    if kind in ("rack", "device", "vlan", "prefix"):
        body["site_id"] = str(site.pk)
    if kind in ("rack", "device", "prefix") and location is not None:
        body["location_id"] = str(location.pk)
    if kind == "device" and f.get("rack"):
        rack = ref(f["rack"], "rack")
        if rack is not None:
            body["rack_id"] = str(rack.pk)
            if rack.location_id:
                body["location_id"] = str(rack.location_id)
    if kind == "interface":
        dev = ref(f["device"], "device")
        if dev is not None:
            body["device_id"] = str(dev.pk)
    if kind == "prefix" and f.get("vlan"):
        vlan = ref(f["vlan"], "vlan")
        if vlan is not None:
            body["vlan_id"] = str(vlan.pk)
    if kind == "cable":
        for end in ("a", "b"):
            e = f[end]
            dev = ref(e["device"], f"{end}.device")
            if dev is None:
                continue
            port = _port(dev, e["kind"], e["port"])
            if port is None:
                errors[end] = f"{dev.name} has no {e['kind'].replace('_', ' ')} {e['port']}."
            else:
                body[end] = [{"kind": e["kind"], "id": str(port.pk)}]
    if kind == "ip":
        prefix = ref(f["prefix"], "prefix") if f.get("prefix") else _holding_prefix(
            f["address"], made)
        if prefix is None and not f.get("prefix"):
            errors["prefix"] = (f"No prefix of this blueprint holds {f['address']}; "
                                "add one before it.")
        elif prefix is not None:
            body["prefix_id"] = str(prefix.pk)
    if kind == "ip" and f.get("interface"):
        e = f["interface"]
        dev = ref(e["device"], "interface.device")
        if dev is not None:
            port = _port(dev, "interface", e["name"])
            if port is None:
                errors["interface"] = f"{dev.name} has no interface {e['name']}."
            else:
                body["assigned_interface_id"] = str(port.pk)
                body["assigned_device_id"] = str(dev.pk)
    if kind in ("device", "rack", "interface") and "[" in str(f.get("name") or ""):
        from api.name_range import NAME_RANGE_RE

        if NAME_RANGE_RE.search(f["name"]):
            errors["name"] = "Use count: to make several, not a [a-b] range."
    if errors:
        raise ValidationError(errors)
    return body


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

def _prepare(request, tenant, blueprint, site, location, raw_values):
    """Parse, check values, resolve object parameters, render.
    ``(steps, values, errors, value_errors, lookup)``."""
    lookup = _Lookup(request, tenant, site)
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
        obj, msg = lookup.catalog(p["object"], values[p["name"]])
        if msg:
            value_errors[p["name"]] = msg
        else:
            ctx_values[p["name"]] = {"id": str(obj.pk), "name": _display(obj),
                                     "slug": getattr(obj, "slug", "") or ""}
    if value_errors:
        return [], values, [], value_errors, lookup
    steps, errors = schema.render(
        body, params, ctx_values,
        site=schema.place_context(site),
        location=schema.place_context(location) if location else None,
    )
    return steps, values, errors, {}, lookup


def _token(blueprint, site, location, values, lookup) -> str:
    data = {
        "blueprint": str(blueprint.pk),
        "version": blueprint.version,
        "site": str(site.pk),
        "location": str(location.pk) if location else None,
        "values": values,
        "read": sorted([list(k) + [v] for k, v in lookup.read.items()]),
    }
    raw = json.dumps(data, sort_keys=True, default=str).encode()
    return hashlib.sha256(raw).hexdigest()[:40]


def _cause_for(blueprint, deployment) -> str:
    return f"Deployed from blueprint {blueprint.name} v{blueprint.version} (deployment #{deployment.numid})"


def run(request, tenant, blueprint: Blueprint, site, location, raw_values, *, commit=False,
        token: str | None = None, deployment: BlueprintDeployment | None = None) -> PlanResult:
    """Review (``commit=False``) or apply. Apply raises :class:`Conflict`
    when the token differs or anything fails; nothing is written then.
    ``deployment``: a planned one to fill in (:mod:`blueprints.staging`)."""
    check_gate(request, tenant, blueprint, site, location)
    steps, values, errors, value_errors, lookup = _prepare(
        request, tenant, blueprint, site, location, raw_values)
    if errors or value_errors:
        result = PlanResult(ok=False, errors=errors, value_errors=value_errors)
        if commit:
            raise Conflict(_conflict_reason(token, ""), result)
        return result
    # Catalog rows the steps name, read before anything is written, so the
    # token is the same for the review and the apply.
    for step in steps:
        for fname, ftype in schema.KINDS[step.kind].items():
            if ftype.startswith("catalog:") and step.fields.get(fname):
                lookup.catalog(ftype[8:], step.fields[fname])
    fresh = _token(blueprint, site, location, values, lookup)
    if commit and token != fresh:
        raise Conflict(_conflict_reason(token, fresh),
                       run(request, tenant, blueprint, site, location, raw_values))

    result = PlanResult(ok=True, summary=schema.summarise(steps))
    try:
        with transaction.atomic():
            if commit:
                from api.models import Site

                Site.objects.select_for_update().filter(pk=site.pk).first()
            _execute(request, tenant, blueprint, site, location, values, steps, result, lookup,
                     deployment if commit else None)
            if not result.ok or not commit:
                raise _Rollback
    except _Rollback:
        pass
    if commit and not result.ok:
        # The review passed with this token, so the world moved under it.
        raise Conflict("Something at the site changed since the review.",
                       _strip(result))
    if result.ok:
        result.token = fresh
    return result if commit else _strip(result)


def _strip(result: PlanResult) -> PlanResult:
    """A review never names ids of rows that were rolled back."""
    for o in result.objects:
        o["id"] = None
    result.deployment = None
    if not result.ok:
        result.token = ""
    return result


def _conflict_reason(token, fresh) -> str:
    if not token:
        return "Review the blueprint before applying it."
    return ("The blueprint or something it uses changed since the review. "
            "Check the fresh review and apply again.")


def _execute(request, tenant, blueprint, site, location, values, steps, result, lookup,
             deployment=None):
    from django.utils import timezone

    from audit.context import cause

    if deployment is None:
        deployment = BlueprintDeployment(
            tenant=tenant, blueprint=blueprint, blueprint_name=blueprint.name,
            blueprint_version=blueprint.version, body=blueprint.body, site=site,
            location=location, values=values, summary=result.summary,
            created_by=request.user if request.user.is_authenticated else None,
        )
        deployment.save()
    deployment.cause = _cause_for(blueprint, deployment)[:255]
    deployment.save(update_fields=["cause"])
    result.deployment = deployment
    made: dict = {}
    with cause(deployment.cause):
        for position, step in enumerate(steps):
            row = {"kind": step.kind, "ref": step.ref, "where": step.where,
                   # An address's `prefix` is a ref, not its name.
                   "name": str(step.fields.get("name")
                               or (step.fields.get("address") if step.kind == "ip"
                                   else step.fields.get("prefix"))
                               or step.fields.get("address")
                               or _upper_first(schema.KIND_LABELS[step.kind][0])),
                   "detail": [], "errors": [], "id": None, "object_type": ""}
            result.objects.append(row)
            try:
                body = _payload(step, made, lookup, site, location)
                with transaction.atomic():
                    obj = (step.kind == "ip"
                           and _adopt_gateway(request, body, tenant, made)) or _create(
                        request, step.kind, body, tenant)
            except (ValidationError, PermissionDenied) as exc:
                result.ok = False
                row["errors"] = _plain(_flatten(exc.detail) or [str(exc)], row["name"])
                continue
            except DjangoValidationError as exc:
                result.ok = False
                row["errors"] = _flatten(getattr(exc, "message_dict", None) or exc.messages)
                continue
            except IntegrityError as exc:
                result.ok = False
                taken = "unique" in str(exc).lower() or "uniq_" in str(exc)
                row["errors"] = [f"{row['name']} already exists." if taken
                                 else "The database refused it: a required value is missing."]
                continue
            # By ref for later steps; unnamed ones too, by position, so an
            # address finds the prefix it sits in.
            made[step.ref or (position,)] = obj
            label = obj._meta.label_lower
            row.update(id=str(obj.pk), object_type=label, name=_name_of(step.kind, obj),
                       detail=_kind_detail(step.kind, obj))
            BlueprintDeploymentObject.objects.create(
                tenant=tenant, deployment=deployment, kind=step.kind, ref=step.ref,
                object_type=label, object_id=obj.pk, name=row["name"][:255],
                position=position,
            )
    # After the last write: what changes later is "changed since" (teardown).
    deployment.applied_at = timezone.now()
    deployment.save(update_fields=["applied_at", "updated_at"])


__all__ = ["Conflict", "PlanResult", "check_gate", "run"]
