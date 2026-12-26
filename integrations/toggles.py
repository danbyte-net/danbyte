"""Per-tenant master toggles for the external-sync integrations.

Settings → Integrations writes :class:`~integrations.models.IntegrationSettings`;
everything else asks this module. Enforcement is server-side and layered:
viewsets 404 through :class:`IntegrationToggleMixin` (a disabled integration is
invisible, mirroring ``plugins.viewsets.PluginEnabledMixin``), and scheduled
jobs re-check at run time so a toggle flipped between enqueue and execution
still wins.
"""
from __future__ import annotations

from rest_framework.exceptions import NotFound

#: toggle key → IntegrationSettings field
KEYS = {
    "dhcp": "dhcp_sync_enabled",
    "dns": "dns_sync_enabled",
    "virt_proxmox": "virt_proxmox_enabled",
    "virt_vcenter": "virt_vcenter_enabled",
    "virt_vcloud": "virt_vcloud_enabled",
    "virt_datalix": "virt_datalix_enabled",
    "virt_azure": "virt_azure_enabled",
    "ai": "ai_access_enabled",
    "ai_writes": "ai_writes_enabled",
    "ai_chat": "ai_chat_enabled",
    "zabbix": "zabbix_enabled",
    "prtg": "prtg_enabled",
    "oxidized": "oxidized_enabled",
    "discovery": "discovery_enabled",
    "servicenow": "servicenow_enabled",
    "catalyst": "catalyst_enabled",
}

#: Keys that also need a deployment-wide switch: the tenant toggle alone
#: does not turn them on (dotted path of a function answering it).
DEPLOYMENT_GATES = {
    "discovery": "discovery.gate.deployment_enabled",
}

#: Umbrella keys, true when any of their members is. A page that serves both
#: hypervisors stays reachable while either one is on, so splitting the
#: switch did not have to touch every viewset that guards it.
ANY_OF = {
    "virtualization": (
        "virt_proxmox", "virt_vcenter", "virt_vcloud", "virt_datalix", "virt_azure"),
}


def integration_enabled(tenant, key: str) -> bool:
    """True when the integration ``key`` is switched on for ``tenant``."""
    if tenant is None:
        return False
    members = ANY_OF.get(key)
    if members is not None:
        return any(integration_enabled(tenant, member) for member in members)
    field = KEYS.get(key)
    if field is None:
        return False
    gate = DEPLOYMENT_GATES.get(key)
    if gate is not None:
        from django.utils.module_loading import import_string

        if not import_string(gate)():
            return False
    from .models import IntegrationSettings

    row = IntegrationSettings.objects.filter(tenant=tenant).only(field).first()
    return bool(getattr(row, field, False)) if row else False


class IntegrationToggleMixin:
    """404 the whole viewset while the integration is off for the active tenant.

    ``integration_keys`` holds one or more toggle keys; any enabled key opens
    the viewset (a Windows connection can serve DHCP and DNS, so its endpoint
    stays reachable while either toggle is on).
    """

    integration_keys: tuple[str, ...] = ()

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        from api.views import _get_active_tenant

        tenant = _get_active_tenant(request)
        if self.integration_keys and not any(
            integration_enabled(tenant, k) for k in self.integration_keys
        ):
            raise NotFound("Integration not enabled.")
