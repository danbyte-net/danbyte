"""External-sync connections API: Windows servers (DHCP/DNS) + virtualization
sources, plus the per-tenant Settings → Integrations toggles.

Credentials are write-only everywhere; reads expose ``*_set`` booleans only.
The connection viewsets sit behind :class:`IntegrationToggleMixin`, so a tenant
with every toggle off sees plain 404s. The toggles endpoint itself is
tenant-admin-only and always reachable - it's how you turn things on.
"""
from __future__ import annotations

from django.db import transaction
from django.db.models import Count
from rest_framework import serializers
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.bulk_edit import BulkEditMixin, BulkEditSpec
from api.models import VRF, Site
from api.serializers import TenantScopedPrimaryKeyRelatedField
from api.viewsets import TenantScopedViewSet
from auth_api.permissions import can_manage_admin
from core import sync_lanes
from core.stored_secret import require_again

from .models import (
    DhcpLease,
    IntegrationSettings,
    VirtualizationSource,
    WindowsServerConnection,
)
from .toggles import KEYS as TOGGLE_KEYS
from .toggles import IntegrationToggleMixin
from .virt_sync import PROVIDERS


class AddressPlacementSerializerMixin(serializers.Serializer):
    """Read/write the VRF a connection's discovered addresses land in.

    ``vrf_id`` goes through :class:`TenantScopedPrimaryKeyRelatedField` so a
    foreign tenant's VRF fails validation rather than being accepted; ``vrf``
    reads back as a mini object, and ``vrf_name`` renders NULL as *Global*
    since that is a real routing context, not a blank.
    """

    PLACEMENT_FIELDS = ["vrf_mode", "vrf_id", "vrf_name", "last_sync_skipped"]
    PLACEMENT_READ_ONLY = ["vrf_name", "last_sync_skipped"]

    vrf_id = TenantScopedPrimaryKeyRelatedField(
        source="vrf", queryset=VRF.objects.all(),
        write_only=True, required=False, allow_null=True,
    )
    vrf_name = serializers.SerializerMethodField()

    def get_vrf_name(self, obj) -> str:
        return obj.vrf.name if obj.vrf_id else "Global"


# ─── Settings → Integrations toggles ─────────────────────────────────────────


class IntegrationSettingsSerializer(serializers.ModelSerializer):
    """Every toggle, taken from the registry rather than listed by hand.

    A ModelSerializer drops fields it was not told about **silently**, so a
    hand-kept list meant adding an integration and forgetting this line left a
    switch in the UI that saved nothing and reported success. Reading
    ``toggles.KEYS`` makes that impossible: the switch exists exactly when the
    integration does. ``integrations.tests_toggles`` holds the two together.
    """

    class Meta:
        model = IntegrationSettings
        fields = sorted(TOGGLE_KEYS.values())


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def integrations_enabled(request):
    """Which integrations are on for the active tenant - read-only, any
    member. The sidebar uses this to hide integration nav while it's off."""
    from api.views import _get_active_tenant

    from .toggles import ANY_OF, KEYS, integration_enabled

    tenant = _get_active_tenant(request)
    # Umbrella keys ride along, so a caller that only cares whether *any*
    # hypervisor sync is on - the sidebar - did not have to learn about the
    # split.
    keys = [*KEYS, *ANY_OF]
    return Response({
        **{k: integration_enabled(tenant, k) for k in keys},
        # Whether an Azure source reads DNS zones: the pages of prefixes and
        # addresses show their records then, also without a Windows server.
        "azure_dns": integration_enabled(tenant, "virt_azure")
        and VirtualizationSource.objects.filter(
            tenant=tenant, kind="azure", sync_dns=True).exists()})


@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def integration_settings(request):
    """The active tenant's integration toggles (tenant-admin only, both verbs)."""
    from api.views import _get_active_tenant

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=400)
    if not can_manage_admin(request.user, tenant):
        return Response({"detail": "Only tenant administrators can do this."}, status=403)
    obj, _ = IntegrationSettings.objects.get_or_create(tenant=tenant)
    if request.method == "PUT":
        ser = IntegrationSettingsSerializer(obj, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
    return Response(IntegrationSettingsSerializer(obj).data)


# ─── Windows server connections (WinRM) ──────────────────────────────────────


class WindowsServerConnectionSerializer(
    AddressPlacementSerializerMixin, serializers.ModelSerializer
):
    password = serializers.CharField(
        write_only=True, required=False, allow_blank=True, trim_whitespace=False
    )
    password_set = serializers.SerializerMethodField()
    # Detail-tab counts, served from the viewset's annotations so the list
    # stays one query; the fallback covers a serializer built by hand.
    lease_count = serializers.SerializerMethodField()
    zone_count = serializers.SerializerMethodField()

    def get_password_set(self, obj) -> bool:
        return bool((obj.credentials or {}).get("password"))

    def get_lease_count(self, obj) -> int:
        v = getattr(obj, "lease_count_annotated", None)
        if v is not None:
            return v
        return DhcpLease.objects.filter(scope__connection=obj).count()

    def get_zone_count(self, obj) -> int:
        v = getattr(obj, "zone_count_annotated", None)
        return v if v is not None else obj.dns_zones.count()

    def validate(self, attrs):
        pw = attrs.pop("password", None)
        require_again(
            "password", self.instance, attrs, given=pw,
            stored=self.instance and (self.instance.credentials or {}).get("password"),
            address=("host", "port"), tls=("use_tls",), checks=("verify_ssl",),
        )
        if pw:
            attrs["credentials"] = {"password": pw}
        elif self.instance is None:
            raise serializers.ValidationError({"password": "A password is required."})
        # blank/missing on update = keep the stored one
        return attrs

    class Meta:
        model = WindowsServerConnection
        fields = ["id", "name", "host", "port", "use_tls", "verify_ssl",
                  "auth_mode", "username", "password", "password_set",
                  "dhcp_enabled", "dns_enabled", "poll_interval_minutes",
                  *AddressPlacementSerializerMixin.PLACEMENT_FIELDS,
                  "enabled", "last_sync_at", "last_sync_status",
                  "last_sync_error", "lease_count", "zone_count",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "password_set", "last_sync_at",
                            "last_sync_status", "last_sync_error",
                            "lease_count", "zone_count",
                            "created_at", "updated_at",
                            *AddressPlacementSerializerMixin.PLACEMENT_READ_ONLY]


class WindowsServerConnectionViewSet(
    BulkEditMixin, IntegrationToggleMixin, TenantScopedViewSet
):
    integration_keys = ("dhcp", "dns")
    queryset = WindowsServerConnection.objects.all().order_by("name")
    serializer_class = WindowsServerConnectionSerializer

    def perform_update(self, serializer):
        super().perform_update(serializer)
        from .sync_tasks import windows_lane

        sync_lanes.forget(windows_lane(serializer.instance.pk))

    # The switches and the poll interval; host, login and VRF stay per server.
    bulk_edit = BulkEditSpec(
        fields=("enabled", "dhcp_enabled", "dns_enabled", "poll_interval_minutes"),
        tags=False,
    )

    def get_queryset(self):
        # Leases across the connection's scopes + its zones - two reverse
        # joins, so distinct on each or they multiply.
        qs = super().get_queryset().annotate(
            lease_count_annotated=Count("dhcp_scopes__leases", distinct=True),
            zone_count_annotated=Count("dns_zones", distinct=True),
        )
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(host__icontains=s)
        return qs

    @action(detail=True, methods=["post"])
    def test(self, request, pk=None):
        """Reachability + per-role probe: PS version, scope/zone counts."""
        from .winrm_client import NOT_POWERSHELL, WinRMError, run_json

        conn = self.get_object()
        parts = ["$r = [ordered]@{ ps_version = $PSVersionTable.PSVersion.ToString() }"]
        if conn.dhcp_enabled:
            parts.append(
                "try { $r.dhcp_scopes = @(Get-DhcpServerv4Scope -ErrorAction Stop).Count }"
                " catch { $r.dhcp_error = $_.Exception.Message }"
            )
        if conn.dns_enabled:
            parts.append(
                "try { $r.dns_zones = @(Get-DnsServerZone -ErrorAction Stop).Count }"
                " catch { $r.dns_error = $_.Exception.Message }"
            )
        parts.append("$r | ConvertTo-Json")
        try:
            data = run_json(conn, "\n".join(parts))
            if not isinstance(data, dict) or not isinstance(data.get("ps_version"), str):
                raise WinRMError(NOT_POWERSHELL)
        except WinRMError as exc:
            return Response({"ok": False, "error": str(exc)}, status=502)
        data["ok"] = "dhcp_error" not in data and "dns_error" not in data
        return Response(data)

    @action(detail=True, methods=["post"])
    def sync(self, request, pk=None):
        """Sync now, synchronously - the button behind the sync log."""
        from .sync_tasks import run_windows_sync, windows_lane

        conn = self.get_object()
        result = run_windows_sync(str(conn.id))
        sync_lanes.outcome(windows_lane(conn.id), result)
        if "error" in result:
            return Response({"ok": False, **result}, status=502)
        return Response({"ok": True, **result})


# ─── Virtualization sources ──────────────────────────────────────────────────


class VirtualizationSourceSerializer(
    AddressPlacementSerializerMixin, serializers.ModelSerializer
):
    # Proxmox credentials: API token id + secret.
    token_id = serializers.CharField(write_only=True, required=False, allow_blank=True)
    secret = serializers.CharField(
        write_only=True, required=False, allow_blank=True, trim_whitespace=False
    )
    # vCenter and Cloud Director credentials: username + password. Cloud
    # Director's username carries the org (``read_user@my-org``), which is
    # what scopes the connection to one organization.
    username = serializers.CharField(write_only=True, required=False, allow_blank=True)
    password = serializers.CharField(
        write_only=True, required=False, allow_blank=True, trim_whitespace=False
    )
    # Azure: the app registration. Its two ids are no secret and are shown.
    directory_id = serializers.CharField(required=False, allow_blank=True, write_only=True)
    client_id = serializers.CharField(required=False, allow_blank=True, write_only=True)
    credentials_set = serializers.SerializerMethodField()
    kind_display = serializers.CharField(source="get_kind_display", read_only=True)
    pending_count = serializers.SerializerMethodField()
    #: Where servers go when no placement rule matches.
    site_id = TenantScopedPrimaryKeyRelatedField(
        source="site", queryset=Site.objects.all(), required=False, allow_null=True)
    site_name = serializers.CharField(source="site.name", read_only=True, default=None)
    #: ``{state, done, of}`` while a sync waits or runs.
    syncing = serializers.SerializerMethodField()
    resting = serializers.SerializerMethodField()
    unplaced = serializers.SerializerMethodField()
    services_chosen = serializers.SerializerMethodField()
    services_new = serializers.SerializerMethodField()
    #: The newest API this release was tested against, so the source page can
    #: say whether an appliance is inside that window without duplicating the
    #: number in the frontend.
    api_version_tested = serializers.SerializerMethodField()

    def get_api_version_tested(self, obj) -> str:
        if obj.kind != "vcloud":
            return ""
        from .vcloud_client import TESTED_API_VERSION, format_version

        return format_version(TESTED_API_VERSION)

    def get_services_chosen(self, obj) -> int:
        return sum(1 for s in obj.services if s.get("chosen"))

    def get_services_new(self, obj) -> int:
        """Servers nobody has said yes or no to."""
        return sum(1 for s in obj.services if s["kind"] and s.get("chosen") is None)

    def get_syncing(self, obj) -> dict | None:
        from .sync_tasks import virt_lane

        return sync_lanes.state(virt_lane(obj.pk))

    def get_resting(self, obj) -> dict | None:
        """Scheduled syncs that wait after failures in a row."""
        from .sync_tasks import virt_lane

        return sync_lanes.resting(virt_lane(obj.pk)) if obj.last_sync_error else None

    def get_unplaced(self, obj) -> list[dict]:
        return [u for u in obj.unplaced if u.get("name")]

    def to_representation(self, obj):
        shown = (obj.credentials or {}) if obj.kind == "azure" else {}
        return {**super().to_representation(obj),
                **{k: shown.get(k, "") for k in ("directory_id", "client_id")}}

    def get_credentials_set(self, obj) -> bool:
        creds = obj.credentials or {}
        return bool(creds.get("secret") or creds.get("password"))

    def get_pending_count(self, obj) -> int:
        return obj.changes.filter(ignored=False).count()

    def validate(self, attrs):
        token_id = attrs.pop("token_id", None)
        secret = attrs.pop("secret", None)
        username = attrs.pop("username", None)
        password = attrs.pop("password", None)
        app = {k: attrs.pop(k) for k in ("directory_id", "client_id") if k in attrs}
        # Kind may be omitted on update - fall back to the stored one.
        kind = attrs.get("kind") or (self.instance.kind if self.instance else "proxmox")

        # Each hypervisor has its own switch, and the picker hides a kind
        # whose switch is off. Hidden is a convenience; this is the rule.
        from api.views import _get_active_tenant

        from .toggles import integration_enabled

        request = self.context.get("request")
        tenant = _get_active_tenant(request) if request is not None else None
        if not integration_enabled(tenant, f"virt_{kind}"):
            label = dict(VirtualizationSource.KIND_CHOICES).get(kind, kind)
            raise serializers.ValidationError(
                {"kind": f"{label} sync is off for this tenant. Turn it on under "
                         f"Settings \u2192 Integrations first."}
            )

        if self.instance is not None and kind != self.instance.kind and {
                kind, self.instance.kind} & set(PROVIDERS):
            raise serializers.ValidationError({"kind": "Add a new source instead."})
        if kind == "datalix":
            return self._datalix(attrs, secret)
        if kind == "azure":
            return self._azure(attrs, app, secret)
        if not (attrs.get("host") or self.instance):
            raise serializers.ValidationError({"host": "This field is required."})

        existing = (self.instance.credentials or {}) if self.instance else {}
        field = "password" if kind in ("vcenter", "vcloud") else "secret"
        require_again(
            field, self.instance, attrs,
            given=password if field == "password" else secret,
            stored=existing.get("secret") or existing.get("password"),
            address=("kind", "host", "port"), checks=("verify_ssl",),
        )

        if kind in ("vcenter", "vcloud"):
            if password:
                attrs["credentials"] = {
                    "username": username or existing.get("username", ""),
                    "password": password,
                }
            elif username and self.instance is not None:
                creds = dict(existing)
                creds["username"] = username
                attrs["credentials"] = creds
            elif self.instance is None:
                label = ("Cloud Director" if kind == "vcloud" else "vCenter")
                raise serializers.ValidationError(
                    {"password": f"A {label} username and password are required."}
                )
        else:  # proxmox
            if secret:
                attrs["credentials"] = {
                    "token_id": token_id or existing.get("token_id", ""),
                    "secret": secret,
                }
            elif token_id and self.instance is not None:
                creds = dict(existing)
                creds["token_id"] = token_id
                attrs["credentials"] = creds
            elif self.instance is None:
                raise serializers.ValidationError(
                    {"secret": "An API token (id + secret) is required."}
                )
        return attrs

    def _datalix(self, attrs, key):
        """An API key and nothing else: the address is Datalix' own, always
        verified, and nothing that is gone there is deleted here."""
        from .datalix_client import HOST, PORT, valid_key

        if attrs.get("host", HOST) not in ("", HOST) or attrs.get("port", PORT) != PORT:
            raise serializers.ValidationError(
                {"host": "The address of Datalix can't be changed."})
        key = (key or "").strip()
        if key:
            if not valid_key(key):
                raise serializers.ValidationError(
                    {"secret": "This is not an API key. Copy it again from Datalix."})
            attrs["credentials"] = {"secret": key}
        elif self.instance is None:
            raise serializers.ValidationError({"secret": "An API key is required."})
        return {**attrs, "host": HOST, "port": PORT, "verify_ssl": True, "auto_prune": False,
                "skip_offline_vms": False, "sync_networks": False}

    def _azure(self, attrs, app, secret):
        """An app registration. The address is Azure's own, always verified,
        and nothing that is gone there is deleted here."""
        from .azure_client import HOST, PORT, guid, valid_secret

        if attrs.get("host", HOST) not in ("", HOST) or attrs.get("port", PORT) != PORT:
            raise serializers.ValidationError({"host": "The address of Azure can't be changed."})
        old = (self.instance.credentials or {}) if self.instance else {}
        new, errors = {}, {}
        for key, label in (("directory_id", "directory"), ("client_id", "application")):
            new[key] = guid(app.get(key, old.get(key, "")))
            if not new[key]:
                errors[key] = (f"This is not the ID of the {label}. It looks like "
                               "00000000-0000-0000-0000-000000000000.")
        secret = (secret or "").strip()
        if secret and not valid_secret(secret):
            errors["secret"] = "This is not a client secret. Copy its value again."
        elif not secret and not old.get("secret"):
            errors["secret"] = "A client secret is required."
        elif not secret and any(new[k] != old.get(k) for k in new):
            # The stored one was typed for that application in that directory.
            errors["secret"] = "Enter it again: the application or directory changed."
        if errors:
            raise serializers.ValidationError(errors)
        attrs["credentials"] = {**new, "secret": secret or old["secret"]}
        if self.instance is None:
            attrs.setdefault("sync_nat", True)
        return {**attrs, "host": HOST, "port": PORT, "verify_ssl": True, "auto_prune": False,
                "skip_offline_vms": False, "sync_networks": False, "sync_allowed_networks": []}

    def validate_auto_prune_after_days(self, value):
        # A year of grace is not a grace period, it is "off" written the long
        # way - and `auto_prune` already says that plainly.
        if value > 365:
            raise serializers.ValidationError(
                "Prune delay must be 365 days or fewer. To keep missing VMs "
                "indefinitely, turn auto-prune off."
            )
        return value

    def validate_vnet_zone(self, value):
        from api.pve_vnet import is_pve_vnet

        value = (value or "").strip()
        if value and not is_pve_vnet(value):
            raise serializers.ValidationError(
                "A zone id is 1-8 characters: a lowercase letter, then lowercase "
                "letters or digits."
            )
        return value

    def validate_vnet_name_pattern(self, value):
        import re

        from api.pve_vnet import is_pve_vnet

        value = (value or "").strip()
        if not value:
            return value
        if not re.fullmatch(r"[a-z0-9]*\{n(?::0?\d{1,2}d?)?\}[a-z0-9]*", value):
            raise serializers.ValidationError(
                "Use letters and digits around one {n} (the cable number), "
                "e.g. c{n:04}."
            )
        sample = value.format(n=1)
        if not is_pve_vnet(sample):
            raise serializers.ValidationError(
                f"This gives {sample!r} for cable 1, which is not a VNet id "
                "(1-8 characters, starting with a lowercase letter)."
            )
        return value

    def validate_vnet_tag_range(self, value):
        from .network_plan import parse_tag_range

        value = (value or "").strip()
        if value and parse_tag_range(value) is None:
            raise serializers.ValidationError(
                "Give a range like 1000-1999 (low first), or leave it blank."
            )
        return value

    def validate_sync_allowed_networks(self, value):
        import ipaddress

        if not isinstance(value, list):
            raise serializers.ValidationError("Provide a list of CIDRs.")
        cleaned = []
        for raw in value:
            text = str(raw).strip()
            if not text:
                continue
            try:
                cleaned.append(str(ipaddress.ip_network(text, strict=False)))
            except ValueError:
                raise serializers.ValidationError(
                    f"{text!r} is not a valid network (use CIDR, e.g. "
                    "10.0.9.0/24)."
                )
        return cleaned

    class Meta:
        model = VirtualizationSource
        fields = ["id", "name", "kind", "kind_display", "host", "port",
                  "verify_ssl", "token_id", "secret", "username", "password",
                  "directory_id", "client_id", "vrf_per_network", "sync_dns",
                  "credentials_set", "sync_mode", "poll_interval_minutes",
                  "sync_disks", "sync_networks", "match_existing_vlans", "sync_hosts",
                  "sync_host_hardware", "sync_platforms",
                  "sync_vm_interface_mtu", "skip_offline_vms",
                  "api_version", "api_version_used", "api_version_tested",
                  "sync_nat", "sync_vm_groups", "sync_templates",
                  "cables_from_vnets", "vnet_zone", "vnet_name_pattern",
                  "vnet_tag_range",
                  "auto_prune", "auto_prune_after_days",
                  "sync_allowed_networks", "site_id", "site_name", "syncing",
                  "services_chosen", "services_new", "unplaced", "resting",
                  "last_sync_counts",
                  *AddressPlacementSerializerMixin.PLACEMENT_FIELDS,
                  "enabled", "pending_count", "last_sync_at", "last_sync_status",
                  "last_sync_error", "last_sync_log",
                  "created_at", "updated_at"]
        read_only_fields = ["id", "kind_display", "credentials_set",
                            "api_version_used", "api_version_tested",
                            "pending_count", "last_sync_at", "last_sync_status",
                            "last_sync_log",
                            "last_sync_error", "last_sync_counts",
                            "created_at", "updated_at",
                            *AddressPlacementSerializerMixin.PLACEMENT_READ_ONLY]
        # Fixed for Datalix and Azure; :meth:`validate` asks for it on the others.
        extra_kwargs = {"host": {"required": False}}


def _is_uuid(value) -> bool:
    import uuid

    try:
        uuid.UUID(str(value))
    except ValueError:
        return False
    return True


class VirtualizationSourceViewSet(BulkEditMixin, IntegrationToggleMixin, TenantScopedViewSet):
    integration_keys = ("virtualization",)
    queryset = VirtualizationSource.objects.all().order_by("name")
    serializer_class = VirtualizationSourceSerializer

    def perform_update(self, serializer):
        super().perform_update(serializer)
        from .sync_tasks import virt_lane

        # What was changed may be just what it failed on.
        sync_lanes.forget(virt_lane(serializer.instance.pk))
    rbac_action_map = {**BulkEditMixin.rbac_action_map, "diagnostics": "change"}
    # The switch, the mode and the poll interval; the API, login and sync scope
    # stay per source.
    bulk_edit = BulkEditSpec(
        fields=("enabled", "sync_mode", "poll_interval_minutes"), tags=False
    )

    def get_queryset(self):
        qs = super().get_queryset()
        if self.request:
            s = self.request.query_params.get("search", "").strip()
            if s:
                qs = qs.filter(name__icontains=s) | qs.filter(host__icontains=s)
        return qs

    @action(detail=True, methods=["post"])
    def test(self, request, pk=None):
        """API reachability: version + node/host count."""
        from .virt_client import VCenterClient, VirtAPIError, proxmox_get

        source = self.get_object()
        if source.kind == "vcloud":
            return self._test_vcloud(source)
        if source.kind == "datalix":
            return self._test_datalix(source)
        if source.kind == "azure":
            return self._test_azure(source)
        if source.kind == "vcenter":
            client = VCenterClient(source)
            try:
                client.login()
                hosts = client.get("vcenter/host") or []
                vms = client.get("vcenter/vm") or []
            except VirtAPIError as exc:
                return Response({"ok": False, "error": str(exc)}, status=502)
            finally:
                client.close()
            return Response({
                "ok": True,
                # The client can't name the product from the source alone, and
                # guessing it there is how a vCenter probe came to report
                # "Proxmox VE". vSphere's REST list endpoints carry no version.
                "product": "VMware vCenter",
                "version": "",
                "nodes": len(hosts),
                "online_nodes": sum(
                    1 for h in hosts if h.get("connection_state") == "CONNECTED"
                ),
                "vms": len(vms),
            })
        try:
            version = proxmox_get(source, "version") or {}
            nodes = proxmox_get(source, "nodes") or []
        except VirtAPIError as exc:
            return Response({"ok": False, "error": str(exc)}, status=502)
        return Response({
            "ok": True,
            "product": "Proxmox VE",
            "version": version.get("version", ""),
            "nodes": len(nodes),
            "online_nodes": sum(1 for n in nodes if n.get("status") == "online"),
        })

    def _test_datalix(self, source):
        """List the account's services: what the person then chooses from."""
        from .datalix_client import DatalixClient
        from .datalix_diagnostics import keep_log
        from .datalix_sync import remember_services
        from .virt_client import VirtAPIError

        with DatalixClient(source) as client:
            try:
                rows = client.services()
            except VirtAPIError as exc:
                return Response({"ok": False, "error": str(exc)}, status=502)
            finally:
                keep_log(source, "test", client.log)
        remember_services(source.pk, rows)
        kinds = [r["kind"] for r in rows]
        servers, others = kinds.count("dedicated"), kinds.count("")
        said = [f"{servers} dedicated server{'' if servers == 1 else 's'}"]
        if others:
            said.append(f"{others} other service{'' if others == 1 else 's'}")
        return Response({"ok": True, "product": "Datalix", "version": "", "nodes": 0,
                         "online_nodes": 0, "vms": kinds.count("kvm"),
                         "detail": ", ".join(said)})

    def _test_azure(self, source):
        """Sign in, list the subscriptions, then read from them: an error says
        how far it came."""
        from .azure_client import ROLE_HINT, AzureClient
        from .azure_diagnostics import keep_log
        from .azure_sync import remember_subscriptions
        from .virt_client import VirtAPIError

        so_far = ""
        with AzureClient(source) as client:
            try:
                client.sign_in(renew=True)
                so_far = "The sign-in works, but the subscriptions can't be listed. "
                rows = client.subscriptions()
                remember_subscriptions(source.pk, rows)
                if not rows:
                    raise VirtAPIError(f"There are none for this application. {ROLE_HINT}")
                so_far = "The sign-in works, but the subscriptions can't be read. "
                can = client.readable([r["id"] for r in rows])
                if not can:
                    raise VirtAPIError(ROLE_HINT)
            except VirtAPIError as exc:
                return Response({"ok": False, "error": f"{so_far}{exc}"}, status=502)
            finally:
                keep_log(source, "test", client.log)
        said = f"{len(can)} subscription{'' if len(can) == 1 else 's'}"
        not_read = [r["name"] for r in rows if r["id"] not in can]
        if not_read:
            said += f". Can't be read: {', '.join(not_read[:3])}. {ROLE_HINT}"
        return Response({"ok": True, "product": "Microsoft Azure", "version": "", "nodes": 0,
                         "online_nodes": 0, "detail": said})

    @action(detail=True, methods=["get", "post"])
    def services(self, request, pk=None):
        """The services of a Datalix account, or the subscriptions of an Azure
        source, as last listed. Nothing is read
        about one until it is chosen: POST ``{"chosen": [ids], "seen": [ids]}``, where
        ``seen`` are the ones the person had in front of them."""
        from . import azure_sync, datalix_sync

        source = self.get_object()
        if source.kind not in PROVIDERS:
            raise serializers.ValidationError({"detail": "Only for Datalix and Azure sources."})
        azure = source.kind == "azure"
        if request.method == "POST":
            given = {}
            for key in ("chosen", "seen"):
                ids = request.data.get(key)
                if key == "seen" and ids is None:
                    given[key] = None
                    continue
                if not isinstance(ids, list) or any(not isinstance(i, str) for i in ids):
                    raise serializers.ValidationError({key: "Give a list of ids."})
                given[key] = set(ids)
            try:
                if azure:
                    azure_sync.choose_subscriptions(source, given["chosen"], given["seen"])
                else:
                    datalix_sync.choose_services(source.pk, given["chosen"], given["seen"])
            except datalix_sync.Refused as exc:
                raise serializers.ValidationError({"chosen": str(exc)}) from None
            source.refresh_from_db()
        rows = (azure_sync.subscription_rows if azure else datalix_sync.service_rows)(
            source, user=request.user)
        return Response({"results": rows, "count": len(rows)})

    @action(detail=True, methods=["get", "post"])
    def places(self, request, pk=None):
        """The places nobody said the site of, each with the sites it may be.
        POST ``{scope, name, site_id, location_id}`` answers one: that becomes
        a placement rule, and the servers that waited go on."""
        from api.models import Site
        from api.views import _get_active_tenant
        from auth_api import rbac

        from . import placement
        from .azure_regions import region_name
        from .models import VirtPlacementRule
        from .sync_tasks import ask_for_virt_sync
        from .virt_api import VirtPlacementRuleSerializer

        source, tenant = self.get_object(), _get_active_tenant(request)
        if request.method == "POST":
            scope, name = request.data.get("scope"), request.data.get("name")
            if not any(u["scope"] == scope and u["name"] == name for u in source.unplaced):
                raise serializers.ValidationError(
                    {"name": "This place is answered already."})
            if not rbac.has_action(request.user, tenant, "virtplacementrule", "add"):
                raise serializers.ValidationError(
                    {"detail": "You may not add placement rules."})
            rule = VirtPlacementRuleSerializer(data={
                "source": source.pk, "scope": scope, "pattern": placement.literal(name),
                "site_id": request.data.get("site_id"),
                "location_id": request.data.get("location_id"),
            }, context=self.get_serializer_context())
            rule.is_valid(raise_exception=True)
            rule.save()
            with transaction.atomic():
                row = VirtualizationSource.objects.select_for_update().get(pk=source.pk)
                row.unplaced = [u for u in row.unplaced
                                if (u["scope"], u["name"]) != (scope, name)]
                VirtualizationSource.objects.filter(pk=row.pk).update(unplaced=row.unplaced)
            source.unplaced = row.unplaced
            if source.enabled:
                ask_for_virt_sync(source.pk)
        sites = list(rbac.restrict_queryset(
            Site.objects.filter(tenant=tenant), request.user, tenant, "site", "view",
        ).only("id", "name", "code"))

        def label(place) -> str:
            region = source.kind == "azure" and place["scope"] == "datacenter"
            return region_name(place["name"]) if region else place["name"]

        return Response({
            "results": [{**u, "label": label(u), "similar": [
                {"id": str(s.pk), "name": s.name}
                for s in placement.similar_sites(u["name"], sites)[:3]]}
                for u in source.unplaced if u.get("name")],
            "may_answer": rbac.has_action(request.user, tenant, "virtualizationsource", "change")
            and rbac.has_action(request.user, tenant, "virtplacementrule", "add"),
            "may_create": rbac.has_action(request.user, tenant, "site", "add")})

    @action(detail=True, methods=["get"])
    def diagnostics(self, request, pk=None):
        """How Datalix or Azure answered, by field names and types: no values."""
        from . import azure_diagnostics, datalix_diagnostics

        source = self.get_object()
        if source.kind not in PROVIDERS:
            raise serializers.ValidationError({"detail": "Only for Datalix and Azure sources."})
        part = azure_diagnostics if source.kind == "azure" else datalix_diagnostics
        resp = Response(part.report(source))
        resp["Content-Disposition"] = (
            f'attachment; filename="danbyte-{source.kind}-diagnostics.json"')
        return resp

    def _test_vcloud(self, source):
        """Reach Cloud Director, and report which API version it agreed on.

        The version matters more here than anywhere else: it is negotiated,
        not configured, so an operator needs to see what was chosen before
        they trust a sync that used it.
        """
        from .vcloud_client import (
            TESTED_API_VERSION,
            VCloudClient,
            format_version,
        )
        from .virt_client import VirtAPIError

        client = VCloudClient(source)
        try:
            client.login()
            page = client.query_page("vm")
        except VirtAPIError as exc:
            return Response({"ok": False, "error": str(exc)}, status=502)
        finally:
            client.close()
        spoken = format_version(client.version)
        if source.api_version_used != spoken:
            source.api_version_used = spoken
            source.save(update_fields=["api_version_used"])
        return Response({
            "ok": True,
            "product": "VMware Cloud Director",
            "version": spoken,
            "tested_version": format_version(TESTED_API_VERSION),
            "detail": client.version_note,
            # Cloud Director has no hypervisor hosts an org-scoped account
            # can see, so there is no node count to report.
            "nodes": 0,
            "online_nodes": 0,
            "vms": int(page.get("total") or 0),
        })

    @action(detail=True, methods=["get"], url_path="discovered")
    def discovered(self, request, pk=None):
        """What this source actually contains, for authoring placement rules.

        Typing a pattern by hand invites typos that fail silently - a rule that
        matches nothing looks identical to no rule. So the rule editor offers
        the real datacenter / cluster / folder / host names, read live.
        """
        from .placement import strip_builtin_folders
        from .virt_client import VCenterClient, VirtAPIError, proxmox_get

        source = self.get_object()
        out = {"datacenter": [], "cluster": [], "folder": [], "host": []}
        try:
            if source.kind == "vcloud":
                return Response({"ok": True, **self._discovered_vcloud(source)})
            if source.kind in PROVIDERS:
                # From the last sync: reading the account can take minutes.
                found = self._found(source)["found"]
                return Response({"ok": True, **{
                    scope: sorted(r["name"] for r in found.get(scope, [])) for scope in out}})
            if source.kind == "vcenter":
                client = VCenterClient(source)
                try:
                    client.login()
                    out["datacenter"] = sorted(
                        {d.get("name") for d in client.get("vcenter/datacenter") or []}
                        - {None, ""}
                    )
                    out["cluster"] = sorted(
                        {c.get("name") for c in client.get("vcenter/cluster") or []}
                        - {None, ""}
                    )
                    out["host"] = sorted(
                        {h.get("name") for h in client.get("vcenter/host") or []}
                        - {None, ""}
                    )
                    out["folder"] = sorted(
                        set(strip_builtin_folders(
                            f.get("name") for f in client.get("vcenter/folder") or []
                        ))
                    )
                finally:
                    client.close()
            else:
                status = proxmox_get(source, "cluster/status") or []
                out["cluster"] = sorted(
                    {s.get("name") for s in status if s.get("type") == "cluster"}
                    - {None, ""}
                ) or [source.name]
                out["host"] = sorted(
                    {s.get("name") for s in status if s.get("type") == "node"}
                    - {None, ""}
                )
        except VirtAPIError as exc:
            return Response({"ok": False, "error": str(exc)}, status=502)
        return Response({"ok": True, **out})

    def _found(self, source) -> dict:
        from .placement import StoredPath, found_names

        paths = [StoredPath(p) for p in source.guests.exclude(place={}).values_list(
            "place", flat=True)]
        rules = list(source.placement_rules.select_related("site", "location"))
        return {"found": found_names(paths, rules), "total": len(paths)}

    @action(detail=True, methods=["get"])
    def names(self, request, pk=None):
        """The names a placement rule can use, from the last sync, each with
        the machines it covers; those no rule reaches yet come first. With
        ``?scope=&pattern=`` also what that rule would match now."""
        from api.models import Device, VirtualMachine
        from auth_api import rbac

        from .models import VirtPlacementRule
        from .placement import StoredPath

        source = self.get_object()
        out = self._found(source)
        scope, pattern = (request.query_params.get(k, "").strip() for k in ("scope", "pattern"))
        if not pattern:
            return Response(out)
        if len(pattern) > 255 or not any(
                rbac.has_action(request.user, source.tenant, "virtplacementrule", a)
                for a in ("add", "change")):
            raise serializers.ValidationError({"pattern": "You may not write rules."})
        if scope not in dict(VirtPlacementRule.SCOPE_CHOICES):
            raise serializers.ValidationError({"scope": "Unknown."})
        hits = [g for g in source.guests.exclude(place={})
                if StoredPath(g.place).matches(scope, pattern)]
        listed = {s["id"]: s["name"] for s in source.services}
        names = {}
        for field, model in (("vm_id", VirtualMachine), ("device_id", Device)):
            ids = {getattr(g, field) for g in hits} - {None}
            names |= dict(rbac.restrict_queryset(
                model.objects.filter(tenant=source.tenant, pk__in=ids), request.user,
                source.tenant, model._meta.model_name, "view").values_list("pk", "name"))
        said = [names.get(g.vm_id or g.device_id) or listed.get(g.ext_id) for g in hits]
        return Response({**out, "matches": {
            "count": len(hits), "names": sorted(n for n in said if n)[:5]}})

    def _discovered_vcloud(self, source):
        """Org / Org VDC / vApp names, read off the VM query.

        An org-scoped account cannot list VDCs or vApps directly, but every VM
        record names all three - so this is both the only way and the cheapest
        one. There are no hosts to offer.
        """
        from .vcloud_client import VCloudClient

        client = VCloudClient(source)
        try:
            client.login()
            records = client.query("vm")
        finally:
            client.close()

        def names(field):
            return sorted(
                {(r.get(field) or "").strip() for r in records} - {""}
            )

        return {
            "datacenter": names("orgName"),
            "cluster": names("vdcName"),
            "folder": names("containerName"),
            "host": [],
        }

    @action(detail=True, methods=["get"], url_path="network-plan")
    def network_plan(self, request, pk=None):
        """What Proxmox SDN should look like, from the cables between this
        source's VMs - read-only (see :mod:`integrations.network_plan`).

        ``?device=<id>`` scopes it to that device's VM and its cable peers;
        ``?format=json`` answers with a download.
        """
        from rest_framework.exceptions import ValidationError

        from api.models import Device
        from api.views import _get_active_tenant
        from auth_api import rbac

        from .network_plan import build_plan

        source = self.get_object()
        if source.kind != "proxmox":
            raise ValidationError({"detail": "A network plan is for Proxmox sources."})
        tenant = _get_active_tenant(request)
        device = None
        device_id = request.query_params.get("device")
        if device_id:
            device = rbac.restrict_queryset(
                Device.objects.filter(tenant=tenant), request.user, tenant,
                "device", "view",
            ).filter(pk=device_id).first() if _is_uuid(device_id) else None
            if device is None:
                raise ValidationError({"device": "Unknown device."})
        plan = build_plan(source, user=request.user, tenant=tenant, device=device)
        resp = Response(plan)
        if request.query_params.get("format") == "json":
            stem = f"network-plan-{source.name}"
            if device is not None:
                stem += f"-{device.name}"
            safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in stem)
            resp["Content-Disposition"] = f'attachment; filename="{safe}.json"'
        return resp

    @action(detail=True, methods=["post"])
    def sync(self, request, pk=None):
        """Sync now, synchronously. Datalix and Azure are read in the
        background, since their request limits can make that take minutes: ahead of
        all scheduled work, and once more after a sync that is running."""
        from .sync_tasks import ask_for_virt_sync, run_virt_sync, virt_lane

        source = self.get_object()
        if source.kind in PROVIDERS:
            if not source.enabled:
                return Response({"detail": "This source is off."}, status=400)
            return Response({"ok": True, "queued": True, "state": ask_for_virt_sync(source.pk)},
                            status=202)
        result = run_virt_sync(str(source.id))
        sync_lanes.outcome(virt_lane(source.id), result)
        if "error" in result:
            # 502 says "the hypervisor failed us"; a fault in Danbyte itself
            # is a 500, or the operator goes looking in the wrong place (#232).
            status = 500 if result.get("internal") else 502
            return Response({"ok": False, **result}, status=status)
        return Response({"ok": True, **result})
