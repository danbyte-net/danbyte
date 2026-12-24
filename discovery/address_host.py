"""Add the device or VM behind an address a scan found open ports on: what the
form starts from, and the create that gives it the address. Always somebody's
doing: nothing here is called by a scan."""
from __future__ import annotations

import re

from rest_framework.exceptions import PermissionDenied, ValidationError

from auth_api import rbac

HAS_HOST = "This address belongs to a device or VM already."
_HOSTNAME = re.compile(r"^(?=.{2,253}$)[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9-]+)*$", re.I)


def is_hostname(name: str) -> bool:
    """A name a host can have: no address, no wildcard."""
    from monitoring.neighbor_add import _ip

    return not _ip(name) and bool(_HOSTNAME.match(name))


def has_host(ip) -> bool:
    return bool(ip.assigned_device_id or ip.assigned_interface_id or ip.assigned_vm_id
                or ip.assigned_vm_interface_id)


def _name(tenant, ip) -> tuple[str, str]:
    """The host's name as far as the scan knows, and where from: DNS, then a
    certificate it showed."""
    from monitoring.neighbor_add import _drop_domain, _ip

    from .models import ObservedService

    found = [("dns", ip.dns_name)]
    for tls in ObservedService.objects.filter(ip_address=ip, gone_at__isnull=True).exclude(
            tls={}).order_by("port").values_list("tls", flat=True):
        found += [("certificate", n) for n in (tls.get("subject_cn"), *(tls.get("san_dns") or []))]
    for source, raw in found:
        name = str(raw or "").strip().rstrip(".")
        if name.lower() == "localhost" or _ip(name) or not _HOSTNAME.match(name):
            continue
        return (name.split(".")[0] if _drop_domain(tenant, name) else name), source
    return "", ""


def prefill(tenant, ip) -> dict:
    name, source = _name(tenant, ip)
    site = ip.site_id or (ip.prefix.site_id if ip.prefix_id else None)
    return {"id": str(ip.pk), "ip_address": ip.ip_address, "name": name, "name_from": source,
            "site_id": str(site) if site else None}


def add(request, tenant, ip, kind: str) -> dict:
    """Create the device or VM through its own endpoint, with every rule of a
    normal create, and give it the address as its primary one. ``ip`` locked,
    in the caller's transaction. Services on the address move along when it is
    saved (``discovery.signals``)."""
    from api.viewsets import DeviceViewSet, VirtualMachineViewSet
    from monitoring.neighbor_add import _create, _give_address

    if has_host(ip):
        raise ValidationError({"detail": HAS_HOST})
    if not rbac.can_act_on(request.user, tenant, "ipaddress", "change", ip):
        raise PermissionDenied("You may not change that address.")
    payload = {k: v for k, v in dict(request.data).items() if k != "primary_ip_id"}
    view, slug = ((DeviceViewSet, "device") if kind == "device"
                  else (VirtualMachineViewSet, "virtualmachine"))
    host, data = _create(request, payload, view, slug)
    _give_address(request.user, tenant, host, ip.ip_address, held=ip)
    data["primary_ip"] = {"id": str(ip.pk), "ip_address": ip.ip_address}
    return data
