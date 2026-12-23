"""The Zabbix API surface.

Every viewset carries ``integration_keys = ("zabbix",)`` so the whole surface
404s while the tenant switch is off - a disabled integration is invisible, not
merely inert.
"""
from __future__ import annotations

from django.db import transaction
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from api.models import Device, IPAddress
from api.views import _get_active_tenant
from api.viewsets import TenantScopedViewSet
from auth_api import rbac
from core.secret_routes import decides, goes_elsewhere, may_send_on, release
from integrations.toggles import IntegrationToggleMixin, integration_enabled
from monitoring.external.queue import ChangeQueueMixin
from monitoring.models import SnmpProfile

from .models import (
    ZabbixAdoptionRule,
    ZabbixChange,
    ZabbixConnection,
    ZabbixHostFacts,
    ZabbixHostLink,
    ZabbixMaintenance,
    ZabbixProvisionRule,
)
from .serializers import (
    ZabbixAdoptionRuleSerializer,
    ZabbixChangeSerializer,
    ZabbixConnectionSerializer,
    ZabbixDefaultsSerializer,
    ZabbixHostLinkSerializer,
    ZabbixMaintenanceSerializer,
    ZabbixProvisionRuleSerializer,
)


class ZabbixConnectionViewSet(IntegrationToggleMixin, TenantScopedViewSet):
    integration_keys = ("zabbix",)
    queryset = ZabbixConnection.objects.all().order_by("name")
    serializer_class = ZabbixConnectionSerializer

    def perform_create(self, serializer):
        if serializer.validated_data.get("send_snmp_credentials"):
            decides(self.request, "send stored logins to Zabbix",
                    tenant=self._tenant_or_403(), reveals=(SnmpProfile,))
        super().perform_create(serializer)

    def perform_update(self, serializer):
        """As a PRTG connection's (``prtg.viewsets``)."""
        conn, new = serializer.instance, serializer.validated_data
        elsewhere = goes_elsewhere(conn, new, urls=("url",), secret="token")
        again = conn.logins_held and new.get("logins_held") is False
        new.pop("logins_held", None)  # only set here
        with transaction.atomic():
            if again:
                release(self.request, conn, (SnmpProfile,))
                new["logins_held"] = False
            if new.get("send_snmp_credentials") and not conn.send_snmp_credentials:
                decides(self.request, "send stored logins to Zabbix",
                        tenant=conn.tenant, reveals=(SnmpProfile,))
            elif elsewhere and not again and conn.send_snmp_credentials and not conn.logins_held:
                new["logins_held"] = not may_send_on(
                    self.request, conn.tenant, (SnmpProfile,),
                    "go on sending stored logins to Zabbix")
            super().perform_update(serializer)

    @action(detail=False, methods=["get"])
    def defaults(self, request):
        """Severities, their default mapping and the statuses they can map
        onto, so the form hard-codes neither Zabbix's enum nor Danbyte's."""
        return Response(
            ZabbixDefaultsSerializer.payload(_get_active_tenant(request))
        )

    @action(detail=True, methods=["get"])
    def templates(self, request, pk=None):
        """Every template on the server, so a rule is picked rather than typed.

        Never fails the request: an unreachable Zabbix means the form falls
        back to typing names, which is worse but still works - and being unable
        to reach the server is not a reason to refuse to edit a rule.
        """
        from .client import ZabbixError
        from .provision import _client

        try:
            client = _client(self.get_object())
            return Response({
                "templates": client.all_templates(),
                # Proxies ride the same request: the rule form wants both, and
                # a second round-trip to a single-threaded API is not free.
                "proxies": client.all_proxies(),
                "error": "",
            })
        except ZabbixError as exc:
            return Response({"templates": [], "proxies": [], "error": str(exc)[:300]})

    @action(detail=True, methods=["post"])
    def test(self, request, pk=None):
        """Reach the server and describe it. Records what it learned."""
        from .driver import test_connection

        result = test_connection(self.get_object())
        return Response(result, status=200 if result["ok"] else 502)

    @action(detail=True, methods=["get"])
    def scope(self, request, pk=None):
        """Which devices this connection should keep hosts for, and where each
        has got to - linked, waiting on a proposal, or neither."""
        from .provision import scope_report

        return Response({"devices": scope_report(self.get_object())})

    @action(detail=True, methods=["post"])
    def sync(self, request, pk=None):
        """Work out what provisioning would do now - and in auto mode, do it.

        The same entry point the scheduled pass uses, so a button and a timer
        can never drift apart.
        """
        from .provision import sync

        return Response(sync(self.get_object()))

    @action(detail=True, methods=["post"], url_path="sync-maintenance")
    def sync_maintenance(self, request, pk=None):
        """Reconcile Danbyte's windows into Zabbix now. The same function the
        timer and the workflow hooks run, so the button cannot drift - and it
        heals: a window whose period lost its id is adopted by name.

        Never a second pass beside one already queued or running: that is
        how a period gets created twice. 202 with ``busy`` says which.
        """
        from .maintenance import is_queued, reconcile_locked

        conn = self.get_object()
        if not conn.sync_maintenance:
            return Response({"detail": "Maintenance sync is off."}, status=400)
        if is_queued(conn.pk):
            return Response(
                {"busy": "queued", "detail": "A maintenance sync is already queued."},
                status=202,
            )
        counts = reconcile_locked(conn)
        if counts is None:
            return Response(
                {"busy": "running", "detail": "A maintenance sync is already running."},
                status=202,
            )
        return Response(counts)


class ZabbixMaintenanceViewSet(IntegrationToggleMixin, TenantScopedViewSet):
    """Read-only: a period is written by the reconcile pass, never by hand."""

    integration_keys = ("zabbix",)
    http_method_names = ["get", "head", "options"]
    queryset = ZabbixMaintenance.objects.select_related("event").order_by("-starts_at")
    serializer_class = ZabbixMaintenanceSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        conn = self.request.query_params.get("connection") if self.request else None
        return qs.filter(connection_id=conn) if conn else qs


class ZabbixHostLinkViewSet(IntegrationToggleMixin, TenantScopedViewSet):
    """Read-only: a link is made by matching, not by hand.

    Deleting one is the exception - it is how an operator says "that pairing
    is wrong", and the next pass then re-matches from scratch.
    """

    integration_keys = ("zabbix",)
    http_method_names = ["get", "delete", "head", "options"]
    queryset = ZabbixHostLink.objects.select_related("device").order_by("host_name")
    serializer_class = ZabbixHostLinkSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        conn = self.request.query_params.get("connection") if self.request else None
        return qs.filter(connection_id=conn) if conn else qs

    def perform_destroy(self, instance):
        # Unlinking says "that pairing is wrong", so what the host said about
        # this device stops being an observation of it.
        from .facts import forget

        conn, device = instance.connection, instance.device
        super().perform_destroy(instance)
        forget(conn, device)


class ZabbixChangeViewSet(IntegrationToggleMixin, ChangeQueueMixin, TenantScopedViewSet):
    """The review queue. Changes are proposed by a sync pass, never created
    here - so this offers apply, dismiss, restore and apply-all (the shared
    queue actions), and nothing else."""

    integration_keys = ("zabbix",)
    http_method_names = ["get", "post", "head", "options"]
    queryset = (
        ZabbixChange.objects.select_related("device", "connection")
        .order_by("kind", "-created_at")
    )
    serializer_class = ZabbixChangeSerializer
    change_model = ZabbixChange
    connection_model = ZabbixConnection

    def apply_change(self, change) -> str:
        from .provision import apply_change

        return apply_change(change)

    def apply_pending(self, conn) -> dict:
        from .provision import apply_pending

        return apply_pending(conn)

    def remote_errors(self) -> tuple:
        from .client import ZabbixError

        return (ZabbixError,)


class ZabbixProvisionRuleViewSet(IntegrationToggleMixin, TenantScopedViewSet):
    """Which Zabbix templates a kind of device should carry.

    Rules stack: a device gets the union of every rule that matches it, so
    small statements compose instead of one list per model.
    """

    integration_keys = ("zabbix",)
    queryset = ZabbixProvisionRule.objects.all().order_by("scope", "-created_at")
    serializer_class = ZabbixProvisionRuleSerializer

    def get_queryset(self):
        from audit.api import scope_generic_links

        qs = super().get_queryset()
        conn = self.request.query_params.get("connection") if self.request else None
        qs = qs.filter(connection_id=conn) if conn else qs
        # A rule about a site, role, type, … is in reach only when that
        # object is; the tenant-wide rule names none.
        return scope_generic_links(
            self.request, qs, type_field="scope", resolve=_rule_target_model,
            keep_unlinked=True,
        )

    def _check_target(self, serializer):
        from audit.api import _can_view_object

        scope = serializer.validated_data.get(
            "scope", getattr(serializer.instance, "scope", None)
        )
        oid = serializer.validated_data.get(
            "object_id", getattr(serializer.instance, "object_id", None)
        )
        if oid is None:
            return
        model = _rule_target_model(scope)
        if model is None or not _can_view_object(
            self.request, model._meta.label_lower, str(oid)
        ):
            raise ValidationError({"object_id": "Not found in this tenant."})

    def perform_create(self, serializer):
        self._check_target(serializer)
        super().perform_create(serializer)

    def perform_update(self, serializer):
        self._check_target(serializer)
        super().perform_update(serializer)

    @action(detail=False, methods=["get"])
    def scopes(self, request):
        """What a rule can be about, and the catalog behind each - so the form
        does not hard-code Danbyte's own object model in TypeScript."""
        return Response({"scopes": [
            {"value": v, "label": label,
             "catalog": _SCOPE_ENDPOINT.get(v, "")}
            for v, label in ZabbixProvisionRule.SCOPE_CHOICES
        ]})


class ZabbixAdoptionRuleViewSet(IntegrationToggleMixin, TenantScopedViewSet):
    """Where an adopted host lands, decided by its name, group or address.

    First match wins in weight order - the same shape as the VM placement
    rules, and the same matcher.
    """

    integration_keys = ("zabbix",)
    queryset = (
        ZabbixAdoptionRule.objects.select_related("site", "role", "device_type")
        .order_by("weight", "pattern")
    )
    serializer_class = ZabbixAdoptionRuleSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        conn = self.request.query_params.get("connection") if self.request else None
        return qs.filter(connection_id=conn) if conn else qs


#: Where the SPA fetches the options for each scope.
_SCOPE_ENDPOINT = {
    ZabbixProvisionRule.SCOPE_SITE: "/api/sites/",
    ZabbixProvisionRule.SCOPE_ROLE: "/api/device-roles/",
    ZabbixProvisionRule.SCOPE_PLATFORM: "/api/platforms/",
    ZabbixProvisionRule.SCOPE_TYPE: "/api/device-types/",
    ZabbixProvisionRule.SCOPE_MANUFACTURER: "/api/manufacturers/",
}

#: The model a provision rule's ``scope`` names (``object_id`` is its row).
_SCOPE_MODEL = {
    ZabbixProvisionRule.SCOPE_SITE: "Site",
    ZabbixProvisionRule.SCOPE_ROLE: "DeviceRole",
    ZabbixProvisionRule.SCOPE_PLATFORM: "Platform",
    ZabbixProvisionRule.SCOPE_TYPE: "DeviceType",
    ZabbixProvisionRule.SCOPE_MANUFACTURER: "Manufacturer",
}


def _rule_target_model(scope):
    from django.apps import apps

    name = _SCOPE_MODEL.get(scope)
    return apps.get_model("api", name) if name else None


class ZabbixHostStatusView(APIView):
    """What Zabbix says about a device's hosts - ``?device=<id>`` or
    ``?ip=<id>`` (resolved through the address's device).

    An empty list means the device is not linked to any host. 404 while the
    integration is off, like the rest of the surface. Read access is the
    device's own: a viewer who may see the device may see what Zabbix says
    about it, and one who may not sees nothing at all.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request):
        tenant = _get_active_tenant(request)
        if tenant is None or not integration_enabled(tenant, "zabbix"):
            raise NotFound("Integration not enabled.")
        device_id = (request.query_params.get("device") or "").strip()
        ip_id = (request.query_params.get("ip") or "").strip()
        if ip_id and not device_id:
            ip = rbac.restrict_queryset(
                IPAddress.objects.filter(tenant=tenant, id=ip_id),
                request.user, tenant, "ipaddress", "view",
            ).first()
            if ip is None or not ip.assigned_device_id:
                return Response([])
            device_id = str(ip.assigned_device_id)
        if not device_id:
            return Response({"detail": "device or ip is required."}, status=400)
        device = rbac.restrict_queryset(
            Device.objects.filter(tenant=tenant, id=device_id),
            request.user, tenant, "device", "view",
        ).first()
        if device is None:
            return Response([])
        return Response(host_status_for(device))


def host_status_for(device) -> list[dict]:
    """One entry per link, with the facts row's status fields and the
    connection's severity map applied so the panel can show a pill in
    Danbyte's words beside Zabbix's own severity."""
    from .severity import clean_map, worst

    links = (
        ZabbixHostLink.objects.filter(device=device, connection__enabled=True)
        .select_related("connection")
        .order_by("connection__name")
    )
    facts_by_conn = {
        f.connection_id: f
        for f in ZabbixHostFacts.objects.filter(device=device)
    }
    out = []
    for link in links:
        conn = link.connection
        f = facts_by_conn.get(conn.id)
        mapping = clean_map(conn.severity_map)
        problems = list(f.problems) if f else []
        out.append({
            "connection": {
                "id": str(conn.id), "name": conn.name, "url": conn.url,
                "read_host_status": conn.read_host_status,
            },
            "host": {"hostid": link.hostid, "name": link.host_name},
            "link": {"matched_by": link.matched_by, "created_here": link.created_here},
            "status": {
                "problems": problems,
                "problem_count": f.problem_count if f else 0,
                "worst_severity": f.worst_severity if f else "",
                "worst_status": worst(
                    (p.get("severity") for p in problems), mapping
                ) if problems else ("up" if f and f.status_polled_at else None),
                "availability": dict(f.availability) if f else {},
                "maintenance": bool(f and f.maintenance),
                "disabled": bool(f and f.disabled),
                "polled_at": f.status_polled_at if f else None,
            },
        })
    return out
