"""How the connections of the active tenant are doing, for Settings →
Integrations: how many there are, how many are off and how many failed the
last time. No addresses, no logins and no error texts; those stay on the page
of the integration.
"""
from __future__ import annotations

from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from auth_api.permissions import can_manage_admin


def _summary(rows) -> dict:
    """``rows``: (name, enabled, failed, last_at) of each connection."""
    rows = list(rows)
    times = [at for _name, on, _failed, at in rows if on and at]
    return {
        "count": len(rows),
        "name": rows[0][0] if len(rows) == 1 else "",
        "off": sum(1 for _name, on, _failed, _at in rows if not on),
        "failed": sum(1 for _name, on, failed, _at in rows if on and failed),
        "last_at": max(times) if times else None,
    }


def _synced(qs):
    return ((name, on, status == "failed", at) for name, on, status, at in
            qs.values_list("name", "enabled", "last_sync_status", "last_sync_at"))


def connection_states(tenant) -> dict[str, dict]:
    """IntegrationSettings field → how its connections are doing."""
    from oxidized.models import OxidizedConnection
    from prtg.models import PrtgConnection
    from zabbix.models import ZabbixConnection

    from .models import (
        CatalystConnection,
        ServiceNowConnection,
        VirtualizationSource,
        WindowsServerConnection,
    )

    windows = WindowsServerConnection.objects.filter(tenant=tenant)
    out = {
        "dhcp_sync_enabled": _summary(_synced(windows.filter(dhcp_enabled=True))),
        "dns_sync_enabled": _summary(_synced(windows.filter(dns_enabled=True))),
        "servicenow_enabled": _summary(
            _synced(ServiceNowConnection.objects.filter(tenant=tenant))),
        "catalyst_enabled": _summary(
            _synced(CatalystConnection.objects.filter(tenant=tenant))),
        "zabbix_enabled": _summary(
            (name, on, bool(error), checked and max(checked, read or checked))
            for name, on, error, checked, read in
            ZabbixConnection.objects.filter(tenant=tenant).values_list(
                "name", "enabled", "last_error", "last_checked_at", "last_status_sync_at")),
        "prtg_enabled": _summary(
            (name, on, bool(error), checked and max(checked, read or checked))
            for name, on, error, checked, read in
            PrtgConnection.objects.filter(tenant=tenant).values_list(
                "name", "enabled", "last_error", "last_checked_at", "last_status_at")),
        "oxidized_enabled": _summary(
            (name, on, bool(error or (summary or {}).get("error")), tried or checked)
            for name, on, error, summary, checked, tried in
            OxidizedConnection.objects.filter(tenant=tenant).values_list(
                "name", "enabled", "last_error", "last_sync_summary",
                "last_checked_at", "last_sync_attempt_at")),
    }
    sources = VirtualizationSource.objects.filter(tenant=tenant)
    for kind in ("proxmox", "vcenter", "vcloud", "datalix", "azure"):
        out[f"virt_{kind}_enabled"] = _summary(_synced(sources.filter(kind=kind)))
    return out


@extend_schema(
    summary="How the connections of each integration are doing",
    description="Per integration: how many connections there are, how many are "
                "off, how many failed the last time, and when one was last read. "
                "For tenant administrators.",
    tags=["integrations"],
    request=None,
    responses=serializers.DictField(child=inline_serializer(
        name="ConnectionState",
        fields={
            "count": serializers.IntegerField(),
            "name": serializers.CharField(help_text="With one connection, its name."),
            "off": serializers.IntegerField(),
            "failed": serializers.IntegerField(),
            "last_at": serializers.DateTimeField(allow_null=True),
        },
    )),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def integration_connections(request):
    from api.views import _get_active_tenant

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "Choose a tenant first."}, status=400)
    if not can_manage_admin(request.user, tenant):
        return Response({"detail": "Only tenant administrators can do this."}, status=403)
    return Response(connection_states(tenant))
