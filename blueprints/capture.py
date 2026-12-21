"""Save a site as a blueprint (docs/features/blueprints.md, Save as blueprint).

Reads a site's racks, devices, the interfaces they have beyond their type's
templates, the cables between them, its VLANs and prefixes, and the
addresses on those prefixes that sit on a captured interface or are the
gateway, and writes a blueprint body that would make the same again.

* Only rows the caller may view are read: every kind goes through
  ``rbac.restrict_queryset(..., "view")`` after the tenant filter.
* Names that start with the site's short name (or its name) become
  ``{{ site.short_name }}…``, so the blueprint names things after the site
  it is deployed at.
* Device types and roles are written as their natural keys (model, slug),
  or as ``object`` parameters asked when deploying.
* At most :data:`schema.MAX_OBJECTS` objects; more is an error that says
  what to leave out. Nothing is written: the body goes to the editor.
"""
from __future__ import annotations

import re
from decimal import Decimal

from django.db.models import Q

from . import files, schema

#: What can be captured, in body order.
KINDS = ("rack", "device", "interface", "cable", "vlan", "prefix", "ip")
#: Port kinds a cable end may name → the device's related manager.
_PORTS = {
    "interface": "interfaces",
    "front_port": "front_ports",
    "rear_port": "rear_ports",
    "console_port": "console_ports",
    "console_server_port": "console_server_ports",
    "power_port": "power_ports",
    "power_outlet": "power_outlets",
}
#: Notes listed in full before "and N more".
_MAX_NOTES = 20


class CaptureError(Exception):
    pass


def _viewable(qs, request, tenant, slug):
    from auth_api import rbac

    return rbac.restrict_queryset(qs, request.user, tenant, slug, "view")


def visible_site(request, tenant, site_id):
    from api.models import Site

    qs = Site.objects.filter(tenant=tenant, pk=site_id)
    return _viewable(qs, request, tenant, "site").first()


class _Names:
    """Turns a site's names into templates and hands out refs."""

    def __init__(self, site):
        self.prefixes = []
        code = (site.code or "").strip()
        if code:
            self.prefixes.append((code, "{{ site.short_name }}"))
            self.prefixes.append((site.name, "{{ site.name }}"))
        else:
            self.prefixes.append((site.name, "{{ site.short_name }}"))
        self.refs: set[str] = set()

    def template(self, name: str) -> str:
        for start, placeholder in self.prefixes:
            if not start or not name.startswith(start):
                continue
            rest = name[len(start):]
            # "A" must not eat the A of "Access": the site part ends at a
            # separator or at the end.
            if rest and rest[0].isalnum():
                continue
            return placeholder + rest
        return name

    def strip(self, name: str) -> str:
        for start, _ in self.prefixes:
            if start and name.startswith(start) and not name[len(start):][:1].isalnum():
                return name[len(start):]
        return name

    def ref(self, name: str, fallback: str) -> str:
        base = re.sub(r"[^a-z0-9]+", "_", self.strip(name).lower()).strip("_")[:40]
        if not base or not base[0].isalpha():
            base = f"{fallback}{('_' + base) if base else ''}"[:40]
        ref, n = base, 2
        while ref in self.refs:
            ref = f"{base}_{n}"
            n += 1
        self.refs.add(ref)
        return ref


def _literal_ok(*values) -> bool:
    """A captured text can't hold a placeholder of its own."""
    return not any(isinstance(v, str) and ("{{" in v or "}}" in v) for v in values)


def _slug(obj):
    return getattr(obj, "slug", None) or None if obj is not None else None


def _num(v):
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    return v


def _clean(d: dict) -> dict:
    return {k: v for k, v in d.items() if v not in (None, "")}


def _param_name(prefix: str, text: str, taken: set) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")
    base = f"{prefix}_{base}"[:36].rstrip("_") or prefix
    name, n = base, 2
    while name in taken:
        name = f"{base}_{n}"
        n += 1
    taken.add(name)
    return name


def available(request, tenant, site) -> dict:
    """What the site has to capture, per kind, among the rows the caller may
    view. Interfaces, cables and addresses are counted only when the
    devices and prefixes are within the cap."""
    from api.models import VLAN, Device, Prefix, Rack

    out = {
        "rack": _viewable(Rack.objects.filter(tenant=tenant, site=site),
                          request, tenant, "rack").count(),
        "device": _viewable(Device.objects.filter(tenant=tenant, site=site),
                            request, tenant, "device").count(),
        "vlan": _viewable(VLAN.objects.filter(tenant=tenant, site=site),
                          request, tenant, "vlan").count(),
        "prefix": _viewable(Prefix.objects.filter(tenant=tenant, site=site),
                            request, tenant, "prefix").count(),
        "interface": None, "cable": None, "ip": None,
    }
    if out["device"] + out["prefix"] <= schema.MAX_OBJECTS:
        found = capture(request, tenant, site, set(KINDS), as_parameters=False,
                        enforce_cap=False)
        for k in ("interface", "cable", "ip"):
            out[k] = found["counts"].get(k, 0)
    return {"counts": out, "max_objects": schema.MAX_OBJECTS}


def capture(request, tenant, site, include: set, *, as_parameters: bool,
            enforce_cap: bool = True) -> dict:
    """``{name, description, body, counts, notes, errors}``. Raises
    :class:`CaptureError` past the cap."""
    from api.models import VLAN, CableTermination, Device, Interface, IPAddress, Prefix, Rack

    names = _Names(site)
    notes: list[str] = []
    params: dict = {}
    taken: set[str] = set()
    entries: list[dict] = []
    counts: dict[str, int] = {}

    def add(kind, spec):
        entries.append({kind: spec})
        counts[kind] = counts.get(kind, 0) + 1

    def cap_check(n):
        if enforce_cap and n > schema.MAX_OBJECTS:
            raise CaptureError(
                f"This would capture {n} objects; a blueprint holds at most "
                f"{schema.MAX_OBJECTS}. Untick some kinds and try again.")

    # Cheap counts first, so a big site is refused before the heavy reads.
    racks_qs = devices_qs = vlans_qs = prefixes_qs = None
    if "rack" in include:
        racks_qs = _viewable(Rack.objects.filter(tenant=tenant, site=site), request,
                             tenant, "rack")
    want_devices = include & {"device", "interface", "cable"}
    if want_devices:
        devices_qs = _viewable(Device.objects.filter(tenant=tenant, site=site), request,
                               tenant, "device")
    if "vlan" in include:
        vlans_qs = _viewable(VLAN.objects.filter(tenant=tenant, site=site), request,
                             tenant, "vlan")
    if include & {"prefix", "ip"}:
        prefixes_qs = _viewable(Prefix.objects.filter(tenant=tenant, site=site), request,
                                tenant, "prefix")
    cap_check(sum(q.count() for q in (racks_qs, vlans_qs) if q is not None)
              + (devices_qs.count() if devices_qs is not None and "device" in include else 0)
              + (prefixes_qs.count() if prefixes_qs is not None and "prefix" in include
                 else 0))

    # ── Racks ──
    rack_refs: dict = {}
    if racks_qs is not None:
        for r in racks_qs.select_related("role", "rack_type", "status").order_by("name"):
            if not _literal_ok(r.name, r.facility_id, r.description):
                notes.append(f"Rack {r.name}: its text holds {{{{ or }}}}; left out.")
                continue
            ref = names.ref(r.name, "rack")
            rack_refs[r.pk] = ref
            add("rack", _clean({
                "ref": ref, "name": names.template(r.name), "role": _slug(r.role),
                "rack_type": r.rack_type.name if r.rack_type_id else None,
                "status": _slug(r.status), "u_height": r.u_height,
                "facility_id": r.facility_id, "description": r.description,
            }))

    # ── Devices ──
    dev_refs: dict = {}
    devices = []
    if devices_qs is not None and "device" in include:
        devices = list(devices_qs.select_related(
            "device_type", "role", "platform", "status", "rack").order_by(
            "rack__name", "position", "name"))
        type_params: dict = {}
        role_params: dict = {}
        for d in devices:
            if not d.name or not _literal_ok(d.name, d.description):
                notes.append(f"Device {d.name or d.pk}: no name, or its text holds "
                             "{{ or }}; left out.")
                continue
            if d.device_type_id is None or d.role_id is None:
                notes.append(f"Device {d.name}: no type or role; left out.")
                continue
            dtype = d.device_type.model
            role = d.role.slug
            if as_parameters:
                if d.device_type_id not in type_params:
                    pname = _param_name("type", dtype, taken)
                    type_params[d.device_type_id] = pname
                    params[pname] = {"type": "object", "object": "devicetype",
                                     "label": f"Type for {dtype}"[:80]}
                if d.role_id not in role_params:
                    pname = _param_name("role", role, taken)
                    role_params[d.role_id] = pname
                    params[pname] = {"type": "object", "object": "devicerole",
                                     "label": f"Role for {d.role.name}"[:80]}
                dtype = "{{ " + type_params[d.device_type_id] + " }}"
                role = "{{ " + role_params[d.role_id] + " }}"
            ref = names.ref(d.name, "dev")
            dev_refs[d.pk] = ref
            spec = {
                "ref": ref, "name": names.template(d.name), "device_type": dtype,
                "role": role, "platform": _slug(d.platform), "status": _slug(d.status),
                "description": d.description,
            }
            if d.rack_id in rack_refs:
                spec["rack"] = rack_refs[d.rack_id]
                if d.position:
                    spec["position"] = int(d.position)
                    spec["face"] = d.face or None
            add("device", _clean(spec))
    captured = [d for d in devices if d.pk in dev_refs]
    dev_types = {d.pk: d.device_type_id for d in captured}

    # ── Interfaces beyond the templates ──
    template_names: dict = {}
    for d in captured:
        if d.device_type_id not in template_names:
            template_names[d.device_type_id] = {
                kind: set(getattr(d.device_type, f"{kind}_templates")
                          .values_list("name", flat=True))
                for kind in _PORTS
            }
    added_ifaces: set = set()  # (device pk, name) the blueprint makes
    if captured and "interface" in include:
        ifaces = _viewable(
            Interface.objects.filter(device__in=[d.pk for d in captured],
                                     module__isnull=True),
            request, tenant, "interface").order_by("device__name", "name")
        for i in ifaces:
            if i.name in template_names[dev_types[i.device_id]]["interface"]:
                continue
            if not i.type or not _literal_ok(i.name, i.description):
                notes.append(f"Interface {i.name}: no type, or its text holds "
                             "{{ or }}; left out.")
                continue
            added_ifaces.add((i.device_id, i.name))
            add("interface", _clean({
                "device": dev_refs[i.device_id], "name": i.name, "type": i.type,
                "description": i.description, "mtu": i.mtu,
                "enabled": False if not i.enabled else None,
                "mgmt_only": True if i.mgmt_only else None,
            }))

    def port_ok(device_id, kind, name):
        if kind == "interface" and (device_id, name) in added_ifaces:
            return True
        types = template_names.get(dev_types.get(device_id))
        return bool(types) and name in types[kind]

    # ── Cables between captured devices ──
    if captured and "cable" in include:
        ids = [d.pk for d in captured]
        q = Q()
        for kind in _PORTS:
            q |= Q(**{f"{kind}__device_id__in": ids})
        terms = (CableTermination.objects.filter(cable__tenant=tenant).filter(q)
                 .select_related(*_PORTS))
        cable_ids = {t.cable_id for t in terms}
        from api.models import Cable

        cables = _viewable(Cable.objects.filter(tenant=tenant, pk__in=cable_ids),
                           request, tenant, "cable").select_related("status")
        all_terms: dict = {}
        for t in CableTermination.objects.filter(cable__in=cables).select_related(*_PORTS):
            all_terms.setdefault(t.cable_id, []).append(t)
        for c in cables.order_by("pk"):
            ends = {}
            ok = True
            for t in all_terms.get(c.pk, []):
                kind = next((k for k in _PORTS if getattr(t, f"{k}_id")), None)
                port = getattr(t, kind) if kind else None
                if (port is None or t.end in ends or port.device_id not in dev_refs
                        or not port_ok(port.device_id, kind, port.name)):
                    ok = False
                    break
                ends[t.end] = {"device": dev_refs[port.device_id], "port": port.name,
                               **({"kind": kind} if kind != "interface" else {})}
            if not ok or set(ends) != {"A", "B"} or not _literal_ok(c.label, c.description):
                notes.append(f"Cable {c.label or c.numid or c.pk}: not one port at each "
                             "end between captured devices; left out.")
                continue
            add("cable", _clean({
                "a": ends["A"], "b": ends["B"], "type": c.type, "status": _slug(c.status),
                "color": c.color, "length": _num(c.length),
                "length_unit": c.length_unit if c.length is not None else None,
                "label": c.label, "description": c.description,
            }))

    # ── VLANs ──
    vlan_refs: dict = {}
    if vlans_qs is not None:
        for v in vlans_qs.select_related("group", "status").order_by("vlan_id", "name"):
            if not _literal_ok(v.name, v.description):
                notes.append(f"VLAN {v.vlan_id}: its text holds {{{{ or }}}}; left out.")
                continue
            ref = names.ref(f"vlan{v.vlan_id}", "vlan")
            vlan_refs[v.pk] = ref
            add("vlan", _clean({
                "ref": ref, "vid": v.vlan_id, "name": names.template(v.name),
                "group": _slug(v.group), "status": _slug(v.status),
                "description": v.description,
            }))

    # ── Prefixes ──
    prefix_refs: dict = {}
    prefixes = []
    if prefixes_qs is not None and "prefix" in include:
        prefixes = list(prefixes_qs.select_related("vrf", "status").order_by("cidr"))
        for p in prefixes:
            if not _literal_ok(p.description):
                notes.append(f"Prefix {p.cidr}: its text holds {{{{ or }}}}; left out.")
                continue
            ref = names.ref("net_" + str(p.cidr), "net")
            prefix_refs[p.pk] = ref
            add("prefix", _clean({
                "ref": ref, "prefix": str(p.cidr), "vrf": p.vrf.name if p.vrf_id else None,
                "vlan": vlan_refs.get(p.vlan_id), "status": _slug(p.status),
                "description": p.description,
            }))

    # ── Addresses: on a captured interface, or the gateway ──
    if prefix_refs and "ip" in include:
        gateways = {p.pk: p.gateway for p in prefixes if p.gateway}
        ips = _viewable(
            IPAddress.objects.filter(tenant=tenant, prefix_id__in=list(prefix_refs)),
            request, tenant, "ipaddress",
        ).select_related("prefix", "status", "role", "assigned_interface").order_by(
            "prefix__cidr", "ip_address")
        for ip in ips:
            iface = ip.assigned_interface
            on_iface = (iface is not None and iface.device_id in dev_refs
                        and port_ok(iface.device_id, "interface", iface.name))
            is_gw = (str(ip.ip_address) == str(gateways.get(ip.prefix_id) or "")
                     or bool(ip.role_id and getattr(ip.role, "is_gateway", False)))
            if not on_iface and not is_gw:
                continue
            if not _literal_ok(ip.dns_name, ip.description):
                notes.append(f"Address {ip.ip_address}: its text holds {{{{ or }}}}; "
                             "left out.")
                continue
            add("ip", _clean({
                "address": f"{ip.ip_address}/{ip.prefix_length}",
                "prefix": prefix_refs[ip.prefix_id],
                "interface": ({"device": dev_refs[iface.device_id], "name": iface.name}
                              if on_iface else None),
                "status": _slug(ip.status), "role": _slug(ip.role),
                "dns_name": ip.dns_name, "description": ip.description,
            }))

    cap_check(sum(counts.values()))
    doc: dict = {}
    if params:
        doc["parameters"] = params
    doc["objects"] = entries
    body = files.dump(doc)
    if enforce_cap and len(body) > schema.MAX_BODY:
        raise CaptureError(
            f"The body would be larger than {schema.MAX_BODY // 1024} KB. "
            "Untick some kinds and try again.")
    if len(notes) > _MAX_NOTES:
        notes = notes[:_MAX_NOTES] + [f"And {len(notes) - _MAX_NOTES} more left out."]
    found = schema.analyse(body) if enforce_cap else {"errors": []}
    return {
        "name": site.name,
        "description": f"Saved from {site.name}.",
        "body": body,
        "counts": {k: counts[k] for k in KINDS if k in counts},
        "notes": notes,
        "errors": found["errors"],
    }

