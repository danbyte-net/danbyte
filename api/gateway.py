"""Making an address the gateway of its prefix (``POST /api/ips/{id}/set-gateway/``).

Creating the gateway with a new prefix is ``api.views._autospawn_gateway``.
"""
from __future__ import annotations

from .models import IPAddress


def set_gateway(ip, changeable) -> None:
    """Write ``ip`` into its prefix's Gateway, and move the gateway role to it.

    ``changeable`` is the addresses the caller may change: another one keeps its
    role. An address with a role of its own (a VIP, HSRP) keeps that one.
    """
    from .views import _tenant_gateway_role

    prefix = ip.prefix
    role = _tenant_gateway_role(prefix.tenant)
    if role is not None:
        for other in changeable.filter(prefix=prefix, role=role).exclude(pk=ip.pk):
            other.role = None
            other.save(update_fields=["role", "updated_at"])
        if ip.role_id is None:
            ip.role = role
            ip.save(update_fields=["role", "updated_at"])
    prefix.gateway = ip.ip_address
    prefix.save(update_fields=["gateway", "updated_at"])


def changeable_addresses(user, tenant):
    from auth_api import rbac

    return rbac.restrict_queryset(
        IPAddress.objects.filter(tenant=tenant), user, tenant, "ipaddress", "change")
