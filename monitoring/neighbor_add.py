"""Create the device a neighbour is (#581): the device, the address it answers
on, the two ports and the cable between them, in the caller's transaction."""
from __future__ import annotations

import ipaddress

from rest_framework.exceptions import PermissionDenied, ValidationError

from api.models import Cable, Device, Interface, IPAddress
from api.vrf_placement import containing_prefix, row_in_vrf
from auth_api import rbac

from .models import NetworkNeighbor
from .neighbors import find_port

NOT_YET = "The switch it is on is not documented yet."

# ─── what the form starts from ───────────────────────────────────────────────


def prefill(row: NetworkNeighbor, tenant, user) -> dict:
    """The device form's starting values. Suggestions only: everything is
    checked again when it is saved."""
    from integrations.servicenow_fields import TypeIndex

    port = None if row.seen_by_id else local_port(row)
    held = cable_in(port)
    cable_note = f"{port.name} already has a cable." if held is not None else (
        NOT_YET if row.seen_by_id else "")
    address, note = _address_hint(tenant, user, [str(a) for a in row.addresses or []])
    name = "" if _ip(row.name) else row.name
    return {
        "name": name.split(".")[0] if _drop_domain(tenant, name) else name,
        "site_id": str(row.device.site_id) if row.device.site_id else None,
        "device_type_id": _type_for(TypeIndex(tenant), row),
        "serial": row.serial,
        "address": address,
        "address_note": note,
        "local_port": {"name": port.name if port else row.port_name, "exists": port is not None},
        "port": row.remote_port_id or row.remote_port,
        # A port takes one cable, so there is none to add on a used one.
        "cable": held is None and not row.seen_by_id,
        "cable_note": cable_note,
    }


def local_port(row: NetworkNeighbor):
    """The switch's own port, when Danbyte has it."""
    if row.interface_id:
        return row.interface
    return find_port(Device.objects.filter(tenant_id=row.tenant_id), row.device_id, row.port_name)


def cable_in(port):
    if port is None:
        return None
    return Cable.objects.filter(terminations__interface=port).first()


def _drop_domain(tenant, name: str) -> bool:
    """Names are kept the way this tenant keeps them: without the domain when
    hardly any device has a dot in its name."""
    if "." not in name:
        return False
    names = Device.objects.filter(tenant=tenant).exclude(name="")
    return names.filter(name__contains=".").count() * 2 < max(names.count(), 1)


def _type_for(index, row) -> str | None:
    """The one device type the neighbour's platform or description names."""
    platform = row.platform.strip()
    texts = [platform]
    maker = ""
    if platform.lower().startswith("cisco "):
        maker, platform = "Cisco", platform[6:].strip()
        texts.append(platform)
    found = index.match(maker, texts) or index.match("", texts) if platform else None
    if found:
        return found
    # "Cisco IOS Software, C9300 Software …": every word that names a model.
    words = [w.strip(",;()[]") for w in row.description.replace("\n", " ").split()]
    hits = {
        hit for w in words if len(w) > 3 and any(c.isdecimal() for c in w)
        and (hit := index.match("", [w]))
    }
    return hits.pop() if len(hits) == 1 else None


def _ip(text) -> str:
    try:
        return str(ipaddress.ip_address(str(text or "").strip()))
    except ValueError:
        return ""


def _address_hint(tenant, user, addresses) -> tuple[str, str]:
    """The management address if it can be recorded, else why not."""
    note = ""
    for a in addresses:
        held = row_in_vrf(tenant, a)
        if held is not None:
            if held.assigned_device_id or held.assigned_vm_id:
                note = note or f"{a} is in use."
                continue
            return a, ""
        if containing_prefix(tenant, a) is not None:
            return a, ""
        note = note or f"No prefix holds {a}."
    return "", note


# ─── saving ──────────────────────────────────────────────────────────────────


def add_device(request, row: NetworkNeighbor, tenant) -> dict:
    """The device made from the request, as its own endpoint returns it. Call
    inside a transaction, ``row`` locked."""
    from .neighbor_api import _Reader, settle

    user = request.user
    if row.matched_device_id:
        reader = _Reader(tenant, user, [row])
        known = reader.names.get(str(row.matched_device_id))
        raise ValidationError({"detail": (
            f"This neighbour is {known} already." if known
            else "This neighbour is a device you can't view.")})
    payload = dict(request.data)
    wanted = payload.pop("connection", None) or {}
    if not isinstance(wanted, dict):
        raise ValidationError({"connection": "Expected an object."})
    address = str(wanted.get("address") or "").strip()
    port_name = str(wanted.get("port") or "").strip()
    cable = wanted.get("cable", not row.seen_by_id)
    if not isinstance(cable, bool):
        raise ValidationError({"cable": "true or false."})
    if cable and row.seen_by_id:
        raise ValidationError({"cable": (
            f"{NOT_YET} Add that first, or leave the cable out.")})
    if address and not _ip(address):
        raise ValidationError({"address": "Not an IP address."})
    if len(port_name) > Interface._meta.get_field("name").max_length:
        raise ValidationError({"port": "At most 64 characters."})
    if cable and not port_name:
        raise ValidationError({"port": "Name the port the cable goes to."})

    device, data = _create(request, payload)
    if address:
        _give_address(user, tenant, device, _ip(address))
        data["primary_ip"] = {"id": str(device.primary_ip_id), "ip_address": _ip(address)}
    local = None if row.seen_by_id else local_port(row)
    if cable and local is None:
        local = _new_port(user, tenant, row.device, row.port_name, "", "port")
    if port_name:
        remote = find_port(
            Device.objects.filter(pk=device.pk), device.pk, port_name,
            *({row.remote_port_id, row.remote_port} if port_name in (
                row.remote_port_id, row.remote_port) else ()),
        ) or _new_port(user, tenant, device, port_name, local.type if local else "", "port")
        if cable:
            _connect(request, tenant, local, remote, str(wanted.get("cable_type") or ""))
    if local is not None and row.interface_id is None:
        NetworkNeighbor.objects.filter(pk=row.pk).update(interface=local)
    settle(row, device)
    return data


def _create(request, payload, viewset=None, slug="device") -> tuple:
    """Through the device's (or VM's) endpoint itself, so every rule of a normal
    create holds: the fields one may write, components from the type, site
    scope."""
    from api.viewsets import DeviceViewSet

    view = (viewset or DeviceViewSet)()
    view.request, view.format_kwarg, view.args, view.kwargs = request, None, (), {}
    view.action = "create"
    view.check_permissions(request)
    serializer = view.get_serializer(data=payload)
    serializer.is_valid(raise_exception=True)
    view.perform_create(serializer)
    device = serializer.instance
    if not rbac.can_act_on(request.user, serializer.instance.tenant, slug, "add", device):
        raise PermissionDenied(
            f"The {'device' if slug == 'device' else 'VM'} would be outside your permission scope.")
    return device, dict(serializer.data)


def _need(user, tenant, slug, action, obj, message):
    if not rbac.can_act_on(user, tenant, slug, action, obj):
        raise PermissionDenied(message)


def _give_address(user, tenant, device, address: str, held=None) -> None:
    """``device``: a device or VM. ``held``: the row of ``address`` when known."""
    field = "assigned_device" if isinstance(device, Device) else "assigned_vm"
    held = held or row_in_vrf(tenant, address)
    if held is None:
        prefix = containing_prefix(tenant, address)
        if prefix is None:
            raise ValidationError({"address": (
                f"No prefix holds {address}. Add the prefix first, or leave this blank.")})
        if not rbac.has_action(user, tenant, "ipaddress", "add"):
            raise PermissionDenied("You may not add IP addresses. Leave the address blank.")
        held = IPAddress.objects.create(
            tenant=tenant, ip_address=address, prefix=prefix, **{field: device})
        action = "add"
    else:
        if held.assigned_device_id or held.assigned_vm_id or held.assigned_interface_id:
            raise ValidationError({"address": f"{address} belongs to another object."})
        _need(user, tenant, "ipaddress", "change", held, "You may not change that address.")
        setattr(held, field, device)
        held.save()
        action = "change"
    _need(user, tenant, "ipaddress", action, held,
          "The address would be outside your permission scope.")
    device.primary_ip = held
    device.save(update_fields=["primary_ip"])


def _new_port(user, tenant, device, name: str, kind: str, field: str):
    if not name:
        raise ValidationError({field: "The port has no name. Add it to the switch first."})
    if not rbac.has_action(user, tenant, "interface", "add"):
        raise PermissionDenied(f"You may not add the port {name} to {device.name}.")
    port = Interface.objects.create(device=device, name=name[:64], type=kind)
    _need(user, tenant, "interface", "add", port,
          f"You may not add the port {name} to {device.name}.")
    return port


def _connect(request, tenant, local, remote, kind: str) -> None:
    from api.cable_scope import can_act_on_cable
    from api.serializers import CableSerializer

    if not rbac.has_action(request.user, tenant, "cable", "add"):
        raise PermissionDenied("You may not add cables.")
    if cable_in(local) is not None:
        raise ValidationError({"cable": f"{local.name} already has a cable."})
    serializer = CableSerializer(data={
        "type": kind,
        "a": [{"kind": "interface", "id": str(local.id)}],
        "b": [{"kind": "interface", "id": str(remote.id)}],
    }, context={"request": request})
    if not serializer.is_valid():
        errors = serializer.errors
        raise ValidationError(
            {"cable_type": errors["type"]} if "type" in errors
            else {"cable": next(iter(errors.values()))})
    cable = serializer.save(tenant=tenant)
    if not can_act_on_cable(request.user, tenant, "add", cable):
        raise PermissionDenied("Your cable grant does not cover both ends.")
