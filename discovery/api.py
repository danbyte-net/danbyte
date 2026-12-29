"""Discovery endpoints (#451 B2). Every one but ``status/`` answers 404
while Discovery is off for the active tenant (``gate.require``).

``discovery/status/``                       GET: the two switches
``discovery/deployment/``                   PATCH (deployment admin): the stored
                                            deployment switch
``discovery/settings/``                     GET, PATCH (tenant admin): deny subnets
``discovery/profiles/``                     inventory profiles, CRUD
``discovery/profiles/<id>/run/``            POST: Run now (``scan``)
``discovery/profiles/<id>/hosts/``          GET: the scope as it resolves now
``discovery/policy-scopes/[<id>/]``         GET: monitoring policy scopes as profile
                                            fields, to copy into a profile
``discovery/runs/``                         runs (``?profile=``), read-only
``discovery/runs/<id>/hosts/``              per-host results of one run
``discovery/exempt/``                       POST: set ``scan_exempt`` on a host,
                                            address or prefix, or up to 500 at
                                            once (``change`` on each)
``devices|virtual-machines/<id>/packages/`` the host's inventoried packages
                                            (its updates: ``updates_api``)

Profiles are an RBAC type (``inventoryprofile``) with a ``scan`` verb that
no built-in role holds. Runs and host results read with the profile's
``view``; a host result, a scope host and a package list show only hosts
the caller may view, and packages need ``installedsoftware`` view as well.
"""
from __future__ import annotations

import ipaddress
import json
import uuid

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.db.models import Case, Q, When
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_field
from rest_framework import serializers, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from api.bulk_delete import bulk_ids
from api.bulk_edit import BulkEditMixin, BulkEditSpec
from api.models import (
    VRF,
    Device,
    DeviceRole,
    DeviceType,
    IPAddress,
    Platform,
    Prefix,
    Region,
    Site,
    VirtualMachine,
)
from api.serializers import ObjectPermsSerializerMixin, TenantScopedPrimaryKeyRelatedField
from api.viewsets import StandardPagination, TenantScopedViewSet
from api.visible_ips import keep_hidden, visible_children
from auth_api import rbac
from auth_api.people_scope import current as people_now
from auth_api.permissions import can_manage_admin, can_manage_deployment
from core.job_switch import job_state
from core.json_body import text_of
from core.secret_routes import decides, decides_outpost
from danbyte_checks import nmap as danbyte_nmap
from danbyte_checks import service_scan
from monitoring.host_key_trust import Accepters
from monitoring.models import (
    DeviceCredential,
    MonitoringEngine,
    MonitoringPolicy,
    SharedCredential,
)
from monitoring.policy_scopes import BY_VALUE as POLICY_SCOPES
from monitoring.serializers import shared_credential_site_limit

from . import (
    automatic,
    follow,
    gate,
    host_antivirus,
    host_updates,
    outposts,
    runner,
    scope,
    services,
    shared_scope,
)
from . import nmap as nmap_engine
from .models import (
    PROFILE_KINDS,
    RUNS_ON,
    DiscoverySettings,
    HostOsFact,
    HostPackage,
    HostUpdate,
    InventoryHostResult,
    InventoryProfile,
    InventoryRun,
)

DENY_MAX = 500
#: Transport switch → DiscoverySettings field, most secure first.
TRANSPORT_FIELDS = {"ssh_key": "ssh_key_enabled", "ssh_password": "ssh_password_enabled",
                    "winrm": "winrm_enabled"}
ID_FIELDS = {"sites": "site_ids", "prefixes": "prefix_ids", "devices": "device_ids",
             "virtual_machines": "virtual_machine_ids", "regions": "region_ids",
             "vrfs": "vrf_ids", "platforms": "platform_ids",
             "device_types": "device_type_ids", "device_roles": "device_role_ids"}
#: Profile scope field → (model, RBAC slug). The monitoring kinds take
#: their slug from the policy scope registry, as the policy form does.
SCOPE_MEMBERS = {
    "sites": (Site, "site"),
    "prefixes": (Prefix, "prefix"),
    "devices": (Device, "device"),
    "virtual_machines": (VirtualMachine, "virtualmachine"),
    **{field: (model, POLICY_SCOPES[kind].rbac_slug)
       for kind, field, model in (("region", "regions", Region), ("vrf", "vrfs", VRF),
                                  ("platform", "platforms", Platform),
                                  ("device_type", "device_types", DeviceType),
                                  ("device_role", "device_roles", DeviceRole))},
}
#: The members that are at a site, so not every reader sees them.
SITE_BOUND_SCOPE = {
    f: SCOPE_MEMBERS[f][1] for f in ("sites", "prefixes", "devices", "virtual_machines")}
#: The profile fields that name a monitoring policy scope kind, by field.
WIDE_FIELDS = {f: k for k, f in shared_scope.RESOLVED_FIELDS.items()}


def _ref(obj, label="name") -> dict | None:
    if obj is None:
        return None
    return {"id": str(obj.pk), "name": str(getattr(obj, label))}


def _who_can_accept(accepters, h) -> str:
    """Names, for a host whose login stayed home for want of an accepted key;
    as whoever reads the result may see them, and as things are now."""
    host = h.device or h.virtual_machine
    if h.inside_address and (h.status == "unreachable" or h.message == runner.PUBLIC_OTHER_KEY):
        return ""  # it showed no key, or one that nobody should accept yet
    if host is None or not (h.status == "host_key_refused" or any(
            "SSH host key" in str(a.get("reason") or "") for a in h.attempts or [])):
        return ""
    return accepters.of(host)


def _paginate(request, qs, rows):
    pager = StandardPagination()
    page = pager.paginate_queryset(qs, request)
    return pager.get_paginated_response(rows(page))


def run_dict(r: InventoryRun) -> dict:
    return {
        "id": str(r.pk),
        "profile": {"id": str(r.profile_id), "name": r.profile.name},
        "trigger": r.trigger,
        "kind": r.kind,
        "started_by_name": people_now().stored(r.started_by_name, r.started_by_id),
        "authorisation": r.authorisation,
        "authorised_by_name": people_now().stored(r.authorised_by_name),
        "engine": r.engine,
        "status": r.status,
        "created_at": r.created_at,
        "started_at": r.started_at,
        "finished_at": r.finished_at,
        "counts": r.counts or {},
        "summary": runner.summary(r.counts or {}),
        "accept_new_host_keys": r.accept_new_host_keys,
        "options": {k: r.options[k] for k in ("steps", "limit") if k in (r.options or {})},
        "errors": r.errors or [],
        # A run on Outposts: hosts still waiting for or with their Outpost.
        "outstanding": r.work_items.filter(status__in=outposts.OPEN).count()
        if r.engine != "server" and r.status == "running" else 0,
    }


# ─── status, settings ────────────────────────────────────────────────────────


def _deployment(request, tenant=None) -> dict:
    """The deployment switch as the Discovery card shows it: on or off,
    whether the environment locks it, and - for tenant and deployment
    admins - the last change of the stored setting (who, when) from the
    change log."""
    from audit.models import ChangeLogEntry

    source = gate.deployment_source()
    out = {"enabled": gate.deployment_enabled(), "source": source, "changed_by": "",
           "changed_at": None,
           "can_change": source == "setting" and can_manage_deployment(request.user)}
    if source == "setting" and (out["can_change"]
                                or can_manage_admin(request.user, tenant)):
        last = ChangeLogEntry.objects.filter(
            object_type="core.deploymentsettings",
            changes__has_key="discovery_enabled").order_by("-timestamp").first()
        if last is not None:
            out["changed_by"], out["changed_at"] = people_now().stored(
                last.user_name, last.user_id), last.timestamp
    return out


def _status(request, tenant) -> dict:
    from integrations.models import IntegrationSettings

    toggle = IntegrationSettings.objects.filter(
        tenant=tenant, discovery_enabled=True).exists()
    deployment = _deployment(request, tenant)
    return {"deployment_enabled": deployment["enabled"], "deployment": deployment,
            "enabled": toggle, "active": gate.active(tenant),
            "can_manage": can_manage_admin(request.user, tenant),
            "first_use_keys_allowed": gate.first_use_keys_allowed()}


@extend_schema(summary="Whether discovery is on", tags=["discovery"],
               responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def discovery_status(request):
    """The deployment switch (``deployment``: on/off, ``source`` env or
    setting, the last change), the tenant's Discovery toggle, and whether
    both are on. Any tenant member."""
    from api.views import _get_active_tenant

    tenant = _get_active_tenant(request)
    if tenant is None:
        raise PermissionDenied("No active tenant selected.")
    return Response(_status(request, tenant))


@extend_schema(summary="Allow discovery on this deployment", tags=["discovery"],
               request=OpenApiTypes.OBJECT,
               responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
@api_view(["PATCH"])
@permission_classes([IsAuthenticated])
def discovery_deployment(request):
    """``{enabled: bool}``: the stored deployment switch. Deployment admins
    only (``can_manage_deployment``: a tenant admin is refused). Refused
    with 409 while ``DANBYTE_DISCOVERY_ENABLED`` decides. Change-logged on
    the deployment settings. Answers the status, as ``status/`` does."""
    from api.views import _get_active_tenant
    from core.models import DeploymentSettings

    if not can_manage_deployment(request.user):
        raise PermissionDenied("Only administrators can do this.")
    if gate.deployment_source() == "env":
        return Response({"detail": "Locked by DANBYTE_DISCOVERY_ENABLED in the server "
                                   "environment."}, status=409)
    data = request.data if isinstance(request.data, dict) else {}
    if not isinstance(data.get("enabled"), bool):
        raise ValidationError({"enabled": "true or false."})
    row = DeploymentSettings.load()
    if row.discovery_enabled != data["enabled"]:
        row.discovery_enabled = data["enabled"]
        row.save(update_fields=["discovery_enabled", "updated_at"])
        transaction.on_commit(_rematch_all)
    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"deployment": _deployment(request)})
    return Response(_status(request, tenant))


def _rematch_all() -> None:
    """Package matches exist only while discovery is on: the deployment
    switch flipping re-matches every tenant with the Discovery toggle on."""
    from integrations.models import IntegrationSettings
    from vulnerabilities import jobs
    from vulnerabilities.models import VulnerabilitySettings

    if not VulnerabilitySettings.objects.filter(pk=1, enabled=True).exists():
        return
    for tenant_id in IntegrationSettings.objects.filter(
            discovery_enabled=True).values_list("tenant_id", flat=True):
        jobs.enqueue_recompute(tenant_id)


def _has_logins(tenant) -> bool:
    kinds = (*scope.SSH_KINDS, scope.WINRM_KIND)
    return SharedCredential.objects.filter(tenant=tenant, enabled=True, kind__in=kinds).exists() \
        or DeviceCredential.objects.filter(tenant=tenant, kind__in=kinds).exists()


def _clean_cidrs(value) -> list[str]:
    if not isinstance(value, list) or len(value) > DENY_MAX:
        raise ValidationError({"deny_subnets": f"A list of at most {DENY_MAX} CIDRs."})
    out, bad = [], []
    for raw in value:
        try:
            net = ipaddress.ip_network(str(raw).strip(), strict=False)
        except (ValueError, TypeError):
            bad.append(str(raw)[:64])
            continue
        if str(net) not in out:
            out.append(str(net))
    if bad:
        raise ValidationError({"deny_subnets": f"Not a CIDR: {', '.join(bad[:5])}."})
    return out


@extend_schema(summary="The tenant's discovery settings", tags=["discovery"],
               request=OpenApiTypes.OBJECT,
               responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
@api_view(["GET", "PATCH"])
@permission_classes([IsAuthenticated])
def discovery_settings(request):
    """Deny subnets (CIDRs, any VRF) nothing in the tenant's discovery
    contacts, and the transport switches (``transports``: ``ssh_key``,
    ``ssh_password``, ``winrm``; WinRM only while ``winrm.available``). Read
    by tenant admins and whoever may view profiles; changed by tenant
    admins."""
    tenant = gate.require(request)
    admin = can_manage_admin(request.user, tenant)
    if not admin and not rbac.has_action(request.user, tenant, "inventoryprofile", "view"):
        raise PermissionDenied("inventoryprofile.view required.")
    row = DiscoverySettings.for_tenant(tenant)
    winrm_ok, winrm_label, winrm_reason = gate.winrm_state()
    nmap_state = nmap_engine.state()
    if request.method == "PATCH":
        if not admin:
            raise PermissionDenied("Only tenant administrators can do this.")
        if not isinstance(request.data, dict):
            raise ValidationError({"detail": "A JSON object."})
        fields = []
        if "deny_subnets" in request.data:
            row.deny_subnets = _clean_cidrs(request.data["deny_subnets"])
            fields.append("deny_subnets")
        if "transports" in request.data:
            t = request.data["transports"]
            if not isinstance(t, dict) or set(t) - set(TRANSPORT_FIELDS) or not all(
                    isinstance(v, bool) for v in t.values()):
                raise ValidationError({"transports": "An object of ssh_key, ssh_password "
                                                     "and winrm, each true or false."})
            if t.get("winrm") and not winrm_ok:
                raise ValidationError({"transports": f"WinRM: {winrm_reason}"})
            for key, value in t.items():
                setattr(row, TRANSPORT_FIELDS[key], value)
                fields.append(TRANSPORT_FIELDS[key])
        if "nmap" in request.data:
            on = request.data["nmap"]
            if not isinstance(on, bool):
                raise ValidationError({"nmap": "true or false."})
            if on and not nmap_state["available"] and not _outposts_with_nmap(tenant):
                raise ValidationError({"nmap": f"nmap: {nmap_state['label']}."})
            row.nmap_enabled = on
            fields.append("nmap_enabled")
        for name, choices in (("auto_accept", automatic.LEVELS), ("auto_map", automatic.MAPS)):
            if name in request.data:
                if request.data[name] not in choices:
                    raise ValidationError({name: f"One of: {', '.join(choices)}."})
                setattr(row, name, request.data[name])
                fields.append(name)
        if fields:
            row.save(update_fields=[*fields, "updated_at"])
    return Response({
        "deny_subnets": row.deny_subnets,
        "transports": {key: getattr(row, f) for key, f in TRANSPORT_FIELDS.items()},
        "winrm": {"available": winrm_ok, "label": winrm_label, "reason": winrm_reason},
        "nmap": {**nmap_state,
                 "enabled": row.nmap_enabled and (nmap_state["available"]
                                                  or bool(_outposts_with_nmap(tenant))),
                 "outposts": _outposts_with_nmap(tenant)},
        "auto_accept": row.auto_accept, "auto_map": row.auto_map,
        # Whether a new profile has anything to sign in with.
        "logins": _has_logins(tenant),
        "can_change": admin, "updated_at": row.updated_at})


def _outposts_with_nmap(tenant) -> list[str]:
    """The names of the tenant's Outposts whose agent found an nmap it may
    run (as their last hello said)."""
    if not nmap_engine.allowed():
        return []
    return sorted(e.name for e in MonitoringEngine.objects.filter(
        tenant=tenant, kind=MonitoringEngine.REMOTE, enabled=True)
        if (outposts.capabilities(e).get("nmap") or {}).get("version"))


def outpost_dict(engine, now=None) -> dict:
    """An Outpost as the Runs on picker shows it: online, agent, and per
    work kind whether it can take it now and why not."""
    caps = outposts.capabilities(engine)
    can = {}
    for key, kind, scan_engine in (("inventory", "inventory", "builtin"),
                                   ("service_scan", "service_scan", "builtin"),
                                   ("nmap", "service_scan", "nmap")):
        status, message = outposts.why_not(engine, kind, scan_engine, now=now)
        can[key] = {"ok": not status, "status": status, "reason": message}
    return {"id": str(engine.pk), "name": engine.name, "enabled": engine.enabled,
            "transport": engine.transport, "online": outposts.online(engine, now),
            "last_seen_at": engine.last_seen_at, "agent_version": engine.agent_version,
            "kinds": caps.get("kinds") or [],
            "nmap_version": (caps.get("nmap") or {}).get("version", ""),
            "can": can}


@extend_schema(summary="Outposts discovery can run on", tags=["discovery"],
               responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def discovery_outposts(request):
    """The tenant's Outposts with what each can run now (``can``: inventory,
    service_scan, nmap - ``ok`` or the reason), for the Runs on picker.
    Whoever may view profiles. Filter: ``search``."""
    tenant = gate.require(request)
    if not request.user.is_superuser and not rbac.has_action(
            request.user, tenant, "inventoryprofile", "view"):
        raise PermissionDenied("inventoryprofile.view required.")
    qs = MonitoringEngine.objects.filter(tenant=tenant, kind=MonitoringEngine.REMOTE)
    q = (request.query_params.get("search") or "").strip()
    if q:
        qs = qs.filter(name__icontains=q)
    now = timezone.now()
    rows = [outpost_dict(e, now) for e in qs.select_related("tenant").order_by("name", "pk")[:500]]
    return Response({"results": rows, "count": len(rows),
                     "agent_version": outposts.AGENT_VERSION})


# ─── profiles ────────────────────────────────────────────────────────────────


class InventoryProfileSerializer(ObjectPermsSerializerMixin, serializers.ModelSerializer):
    site_ids = TenantScopedPrimaryKeyRelatedField(
        source="sites", many=True, required=False, queryset=Site.objects.all())
    prefix_ids = TenantScopedPrimaryKeyRelatedField(
        source="prefixes", many=True, required=False, queryset=Prefix.objects.all())
    device_ids = TenantScopedPrimaryKeyRelatedField(
        source="devices", many=True, required=False, queryset=Device.objects.all())
    virtual_machine_ids = TenantScopedPrimaryKeyRelatedField(
        source="virtual_machines", many=True, required=False,
        queryset=VirtualMachine.objects.all())
    region_ids = TenantScopedPrimaryKeyRelatedField(
        source="regions", many=True, required=False, queryset=Region.objects.all())
    vrf_ids = TenantScopedPrimaryKeyRelatedField(
        source="vrfs", many=True, required=False, queryset=VRF.objects.all())
    platform_ids = TenantScopedPrimaryKeyRelatedField(
        source="platforms", many=True, required=False, queryset=Platform.objects.all())
    device_type_ids = TenantScopedPrimaryKeyRelatedField(
        source="device_types", many=True, required=False, queryset=DeviceType.objects.all())
    device_role_ids = TenantScopedPrimaryKeyRelatedField(
        source="device_roles", many=True, required=False, queryset=DeviceRole.objects.all())
    scope_global = serializers.BooleanField(required=False)
    shared_credential_id = TenantScopedPrimaryKeyRelatedField(
        source="shared_credential", required=False, allow_null=True,
        queryset=SharedCredential.objects.all())
    shared_credential = serializers.SerializerMethodField()
    runs_on = serializers.ChoiceField(choices=[k for k, _l in RUNS_ON], required=False)
    outpost_id = TenantScopedPrimaryKeyRelatedField(
        source="outpost", required=False, allow_null=True,
        queryset=MonitoringEngine.objects.filter(kind=MonitoringEngine.REMOTE))
    outpost = serializers.SerializerMethodField()
    scope = serializers.SerializerMethodField()
    authorised = serializers.BooleanField(read_only=True)
    kind = serializers.ChoiceField(choices=[k for k, _l in PROFILE_KINDS], required=False)
    #: What it does, ports first. ``kind`` is from before there could be two.
    kinds = serializers.ListField(
        child=serializers.ChoiceField(choices=[k for k, _l in PROFILE_KINDS]), required=False)
    ports = serializers.JSONField(required=False)
    rate_cap = serializers.SerializerMethodField()
    authorised_by_name = serializers.SerializerMethodField()
    blocked_reason = serializers.SerializerMethodField()
    auto_accept = serializers.ChoiceField(choices=["", *automatic.LEVELS], required=False)
    #: What the next run accepts by itself, and what stands in the way.
    accepts = serializers.SerializerMethodField()
    accept_note = serializers.SerializerMethodField()
    auto_map = serializers.ChoiceField(choices=["", *automatic.MAPS], required=False)
    maps = serializers.SerializerMethodField()
    last_run = serializers.SerializerMethodField()
    last_runs = serializers.SerializerMethodField()
    next_run_at = serializers.SerializerMethodField()

    class Meta:
        model = InventoryProfile
        fields = [
            "id", "numid", "name", "description", "enabled", "kind", "kinds",
            "site_ids", "prefix_ids", "device_ids", "virtual_machine_ids",
            "region_ids", "vrf_ids", "platform_ids", "device_type_ids", "device_role_ids",
            "scope_global", "scope",
            "shared_credential_id", "shared_credential",
            "interval_hours", "window_start", "window_end", "max_concurrency",
            "timeout_seconds", "ports", "connects_per_second", "rate_cap",
            "scan_engine", "nmap_version_intensity", "nmap_timing",
            "runs_on", "outpost_id", "outpost", "follow_neighbours", "use_public_address",
            "auto_accept", "accepts", "auto_map", "maps", "accept_note",
            "authorisation", "authorised", "authorised_by_name",
            "authorised_at", "blocked_reason", "last_run_at", "last_run",
            "last_runs", "next_run_at",
            "created_at", "updated_at", "permissions",
        ]
        read_only_fields = ["id", "numid", "authorised_by_name", "authorised_at",
                            "last_run_at", "created_at", "updated_at"]

    def _shown(self, obj, field) -> list:
        return visible_children(
            getattr(obj, field), self.context, SITE_BOUND_SCOPE[field], "tenant")

    def to_representation(self, obj):
        data = super().to_representation(obj)
        # Only the members the reader may view, as in ``scope`` (#637).
        for field in SITE_BOUND_SCOPE:
            data[ID_FIELDS[field]] = [o.pk for o in self._shown(obj, field)]
        return data

    def update(self, instance, validated_data):
        keep_hidden(instance, validated_data, self.context,
                    {f: (slug, "tenant") for f, slug in SITE_BOUND_SCOPE.items()})
        return super().update(instance, validated_data)

    def get_scope(self, obj) -> dict:
        shown = {field: self._shown(obj, field) for field in SITE_BOUND_SCOPE}
        return {
            "sites": [_ref(s) for s in shown["sites"]],
            "prefixes": [_ref(p, "cidr") for p in shown["prefixes"]],
            "devices": [_ref(d) for d in shown["devices"]],
            "virtual_machines": [_ref(v) for v in shown["virtual_machines"]],
            # It covers more than the reader may view.
            "hidden": any(len(rows) != len(getattr(obj, f).all())
                          for f, rows in shown.items()),
            "regions": [_ref(r) for r in obj.regions.all()],
            "vrfs": [_ref(v) for v in obj.vrfs.all()],
            "platforms": [_ref(p) for p in obj.platforms.all()],
            "device_types": [_ref(t) for t in obj.device_types.all()],
            "device_roles": [_ref(r) for r in obj.device_roles.all()],
            "global": obj.scope_global,
        }

    def get_outpost(self, obj) -> dict | None:
        return None if obj.outpost is None else outpost_dict(obj.outpost)

    def get_shared_credential(self, obj) -> dict | None:
        c = obj.shared_credential
        return None if c is None else {"id": str(c.pk), "name": c.name, "kind": c.kind}

    def get_authorised_by_name(self, obj) -> str:
        return people_now().stored(obj.authorised_by_name, obj.authorised_by_id)

    def get_rate_cap(self, obj) -> int:
        return services.rate_cap()

    def validate_kind(self, value):
        if self.instance is not None and value != self.instance.kind \
                and "kinds" not in self.initial_data:
            raise ValidationError("Send kinds to change what a profile does.")
        return value

    def validate_kinds(self, value):
        if not value:
            raise ValidationError("Choose at least one.")
        return value

    def validate_ports(self, value):
        try:
            service_scan.parse_ports(value)
        except ValueError as exc:
            raise ValidationError(str(exc)) from None
        return value or []

    def validate_connects_per_second(self, value):
        cap = services.rate_cap()
        if not 1 <= value <= cap:
            raise ValidationError(f"From 1 to {cap} (this deployment's cap).")
        return value

    def validate_nmap_version_intensity(self, value):
        lo, hi = danbyte_nmap.INTENSITY_RANGE
        if not lo <= value <= hi:
            raise ValidationError(f"From {lo} to {hi}.")
        return value

    def validate_nmap_timing(self, value):
        lo, hi = danbyte_nmap.TIMING_RANGE
        if not lo <= value <= hi:
            raise ValidationError(f"From {lo} to {hi} (-T{lo} to -T{hi}).")
        return value

    def get_blocked_reason(self, obj) -> str:
        return runner.can_run(obj)

    def _tenant_levels(self, obj) -> tuple[str, str]:
        known = self.context.setdefault("_auto_accept", {})
        if obj.tenant_id not in known:
            row = DiscoverySettings.for_tenant(obj.tenant)
            known[obj.tenant_id] = (row.auto_accept, row.auto_map)
        return known[obj.tenant_id]

    def get_accepts(self, obj) -> str:
        return automatic.level(obj, self._tenant_levels(obj)[0])

    def get_maps(self, obj) -> str:
        return automatic.map_level(obj, *self._tenant_levels(obj))

    def get_accept_note(self, obj) -> str:
        return automatic.note(obj, *self._tenant_levels(obj))

    @extend_schema_field(OpenApiTypes.DATETIME)
    def get_next_run_at(self, obj):
        # Asked once for the whole list.
        if "job_on" not in self.context:
            self.context["job_on"] = job_state("inventory").on
        return runner.next_run_at(obj) if self.context["job_on"] else None

    @staticmethod
    def _last(obj) -> list:
        """The last run of each kind, the newest first."""
        if not hasattr(obj, "_last_runs"):
            obj._last_runs = sorted(
                obj.runs.filter(kind__in=obj.kinds).order_by("kind", "-created_at")
                .distinct("kind"), key=lambda r: r.created_at, reverse=True)
        return [{"id": str(r.pk), "kind": r.kind, "status": r.status,
                 "created_at": r.created_at, "finished_at": r.finished_at,
                 "counts": r.counts or {}} for r in obj._last_runs]

    def get_last_run(self, obj) -> dict | None:
        return next(iter(self._last(obj)), None)

    def get_last_runs(self, obj) -> list[dict]:
        order = obj.kinds
        return sorted(self._last(obj), key=lambda r: order.index(r["kind"]))

    def validate_name(self, value):
        value = (value or "").strip()
        if not value:
            raise ValidationError("Required.")
        return value

    def validate_interval_hours(self, value):
        if not 0 <= value <= 24 * 90:
            raise ValidationError("From 0 to 2160 hours.")
        return value

    def validate_max_concurrency(self, value):
        if not 1 <= value <= runner.CONCURRENCY_MAX:
            raise ValidationError(f"From 1 to {runner.CONCURRENCY_MAX}.")
        return value

    def validate_timeout_seconds(self, value):
        lo, hi = runner.TIMEOUT_RANGE
        if not lo <= value <= hi:
            raise ValidationError(f"From {lo} to {hi} seconds.")
        return value

    def validate_authorisation(self, value):
        value = (value or "").strip()
        if len(value) > 2000:
            raise ValidationError("At most 2000 characters.")
        return value

    def validate(self, attrs):
        request = self.context["request"]
        tenant = gate.require(request)
        user = request.user
        # Every scope member must be one the caller may view: a site role
        # scopes a profile only to what it can see (its own sites).
        if not user.is_superuser:
            for field, (model, slug) in SCOPE_MEMBERS.items():
                picked = attrs.get(field)
                if not picked:
                    continue
                visible = rbac.restrict_queryset(
                    model.objects.filter(tenant=tenant), user, tenant, slug, "view")
                ids = {o.pk for o in picked}
                if visible.filter(pk__in=ids).count() != len(ids):
                    raise ValidationError({ID_FIELDS[field]: "Not found."})
        if "kinds" in attrs:
            if attrs.get("kind", attrs["kinds"][0]) not in attrs["kinds"]:
                raise ValidationError({"kind": "Not among kinds. Send one of the two."})
            attrs.pop("kind", None)
            kinds = attrs["kinds"]
        else:
            kinds = self.instance.kinds if self.instance else [attrs.get("kind", "inventory")]
        self._check_wide_scope(attrs, tenant, user, kinds)
        runs_on = attrs.get("runs_on") or (self.instance.runs_on if self.instance else "server")
        if runs_on == "outpost":
            outpost = attrs["outpost"] if "outpost" in attrs else (
                self.instance.outpost if self.instance else None)
            if outpost is None:
                raise ValidationError({"outpost_id": "Pick the Outpost it runs on."})
        else:
            attrs["outpost"] = None
        if runs_on != "server" and attrs.get("use_public_address", bool(
                self.instance and self.instance.use_public_address)):
            raise ValidationError({"use_public_address":
                                   "Only when it runs on the server. An Outpost reaches the "
                                   "private address."})
        engine = attrs.get("scan_engine")
        moved = self.instance is not None and runs_on != self.instance.runs_on
        if engine == "nmap" and (self.instance is None or moved
                                 or self.instance.scan_engine != "nmap"):
            if "service_scan" not in kinds:
                raise ValidationError({"scan_engine": "Only a scan of ports has an engine."})
            # On the server, the server's nmap; on Outposts, theirs (a run
            # says per host when one has none).
            reason = nmap_engine.why_not(tenant) if runs_on == "server" \
                else outposts.nmap_why_not(tenant)
            if reason:
                raise ValidationError({"scan_engine": reason})
        pinned = attrs.get("shared_credential")
        if pinned is not None:
            if pinned.kind not in (*scope.SSH_KINDS, scope.WINRM_KIND):
                raise ValidationError({"shared_credential_id":
                                       "Pick an SSH key, SSH password or WinRM certificate."})
            if not user.is_superuser and not rbac.restrict_queryset(
                    SharedCredential.objects.filter(tenant=tenant, pk=pinned.pk), user,
                    tenant, "sharedcredential", "view").exists():
                raise ValidationError({"shared_credential_id": "Not found."})
        return attrs

    def _check_wide_scope(self, attrs, tenant, user, kinds):
        """Global is chosen on purpose, and the kinds not tied to one site are
        added only by someone who sees every host they can reach: a site
        role may add a region only when every site in it is theirs."""
        inst = self.instance
        if attrs.get("scope_global") and not (inst and inst.scope_global):
            confirm = self.context["request"].data.get("confirm_global")
            if confirm is not True:
                raise ValidationError({"scope_global": "Confirm scanning everything in "
                                                       "the tenant (confirm_global)."})
        added = {}
        scans = "service_scan" in kinds
        new_scan = scans and inst is not None and "service_scan" not in inst.kinds
        if attrs.get("scope_global") and not (inst and inst.scope_global):
            added["scope_global"] = True
        for field in WIDE_FIELDS:
            if field not in attrs:
                continue
            # Addresses are new to a profile that starts to scan them.
            before = set(getattr(inst, field).values_list("pk", flat=True)) \
                if inst and not new_scan else set()
            new = [o for o in attrs[field] if o.pk not in before]
            if new:
                added[field] = new
        if not added or user.is_superuser:
            return
        slugs = ["device", "virtualmachine"] + (["ipaddress"] if scans else [])
        if all(rbac.row_filter(user, tenant, s, "view") is True for s in slugs):
            return
        for field in added:
            if field == "regions":
                sites = set(shared_scope.region_site_ids(tenant, [r.pk for r in added[field]]))
                scopes = [rbac.site_scope(user, tenant, s, "view") for s in slugs]
                # Every granting permission is site-scoped and those sites
                # cover the region (site_scope None = unscoped or no site).
                if all(sc is not None and sites <= sc for sc in scopes) and all(
                        rbac.row_filter(user, tenant, s, "view") is not None for s in slugs):
                    continue
                raise ValidationError({"region_ids": "Only a region whose sites are all "
                                                     "yours."})
            key = "scope_global" if field == "scope_global" else ID_FIELDS[field]
            raise ValidationError({key: "Needs access to every site."})


def _wider(profile, before) -> bool:
    """Whether it now does what :func:`_covers` said it didn't. Leaving a kind
    out is no reason to sign again."""
    if before is None:
        return False
    ids, kinds, scan = _covers(profile)
    return ids != before[0] or bool(kinds - before[1]) \
        or (scan is not None and before[2] is not None and scan != before[2])


def _covers(profile) -> tuple:
    """What an authorisation covers: the scope, what is done there, and for
    ports which and how."""
    # The engine decides what is sent to each host (built-in connects or nmap's
    # probes), so a change of engine is a new authorisation too.
    scan = (json.dumps(profile.ports or [], sort_keys=True), profile.scan_engine) \
        if "service_scan" in profile.kinds else None
    return _scope_ids(profile), frozenset(profile.kinds), scan


def _scope_ids(profile) -> tuple:
    """Which hosts, and from where."""
    ids = (*(frozenset(getattr(profile, f).values_list("pk", flat=True))
             for f in SCOPE_MEMBERS), profile.scope_global)
    # Where it runs is part of what was authorised: another vantage point
    # reaches other networks.
    return (*ids, profile.runs_on, str(profile.outpost_id or ""))


def _nmap_rose(profile, before: tuple | None) -> bool:
    """Whether an nmap service scan now probes harder than when it was
    authorised: a higher version intensity or a faster timing template."""
    if before is None or "service_scan" not in profile.kinds or profile.scan_engine != "nmap":
        return False
    intensity, timing = before
    return (profile.nmap_version_intensity or 0) > (intensity or 0) \
        or (profile.nmap_timing or 0) > (timing or 0)


#: Profiles in one bulk run.
RUN_MAX = 100
AUTHORISED = ["authorised_by", "authorised_by_name", "authorised_at", "authorised_accept",
              "authorised_map"]


class InventoryProfileViewSet(BulkEditMixin, TenantScopedViewSet):
    """Inventory profiles of the active tenant: what discovery reads, when,
    and who authorised it. Writing ``authorisation`` (a non-empty statement)
    records the caller and the time as the authoriser; a change to what it
    covers without one - the scope, Runs on, for a service scan the ports,
    the engine, or a higher nmap intensity or timing, following neighbours or
    using the public address switched on, accepting more by itself, one more kind - clears the
    authorisation, and a profile without one never runs. Filters:
    ``enabled``, ``search``. ``bulk-update`` sets ``enabled`` only;
    ``bulk-delete`` removes profiles with their runs, as the single delete."""

    queryset = InventoryProfile.objects.select_related(
        "shared_credential", "outpost").prefetch_related(
        "sites", "prefixes", "devices", "virtual_machines", "regions", "vrfs", "platforms",
        "device_types", "device_roles")
    serializer_class = InventoryProfileSerializer
    rbac_action_map = {**BulkEditMixin.rbac_action_map,
                       "run": "scan", "bulk_run": "scan", "hosts": "view", "host_keys": "view"}
    bulk_edit = BulkEditSpec(fields=("enabled",), tags=False)

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        gate.require(request)

    def get_queryset(self):
        qs = super().get_queryset()
        p = self.request.query_params
        enabled = (p.get("enabled") or "").strip().lower()
        if enabled in ("true", "1"):
            qs = qs.filter(enabled=True)
        elif enabled in ("false", "0"):
            qs = qs.filter(enabled=False)
        q = (p.get("search") or "").strip()
        if q:
            qs = qs.filter(Q(name__icontains=q) | Q(description__icontains=q))
        kind = (p.get("kind") or "").strip()
        if kind and self.action != "hosts":
            kinds = [k for k in kind.split(",") if k]
            qs = qs.filter(Q(kind__in=kinds) | Q(also_kind__in=kinds))
        policy = (p.get("policy") or "").strip()
        if policy:
            # Profiles whose own scope names what this monitoring policy is
            # about - the policy page's Discovery line.
            target = _visible_policy(self.request, gate.require(self.request), policy)
            q = shared_scope.covered_by_policy_q(target) if target is not None else None
            qs = qs.filter(q).distinct() if q is not None else qs.none()
        return qs.order_by("name", "pk")

    def _may_scan(self, profile) -> bool:
        user = self.request.user
        return user.is_superuser or rbac.can_act_on(
            user, profile.tenant, "inventoryprofile", "scan", profile)

    @staticmethod
    def _on_schedule(profile) -> bool:
        return bool(profile.enabled and profile.interval_hours and profile.authorised)

    def _ask_to_start(self, profile, was_on: bool, signed: bool) -> None:
        """A schedule runs with nobody's rights but its own, so what sets one
        going takes what pressing Run now takes: ``scan``."""
        if (signed or (self._on_schedule(profile) and not was_on)) \
                and not self._may_scan(profile):
            raise PermissionDenied(
                "scan on the profile required to authorise it or to start its schedule.")

    def _stamp(self, profile, data, before_scope, before_nmap=None, followed=True,
               was_on=False, accepted=None, public=True):
        """The authorisation rule (see the class doc)."""
        user = self.request.user
        given = "authorisation" in data
        text = text_of(data, "authorisation") if given else profile.authorisation
        changed_scope = _wider(profile, before_scope) \
            or _nmap_rose(profile, before_nmap) \
            or (profile.follow_neighbours and not followed) \
            or (profile.use_public_address and not public) \
            or (accepted is not None and accepted != (profile.auto_accept, profile.auto_map)
                and (automatic.wider(profile) or automatic.maps_wider(profile)))
        fields = []
        if given and text:
            profile.authorised_by = user
            profile.authorised_by_name = user.get_username()[:150]
            profile.authorised_at = timezone.now()
            profile.authorised_accept = automatic.wanted(profile)
            profile.authorised_map = automatic.wanted_map(profile)
            profile.accept_problem = ""
            fields = [*AUTHORISED, "accept_problem"]
        elif (given and not text) or changed_scope:
            profile.authorised_by = None
            profile.authorised_by_name = ""
            profile.authorised_at = None
            profile.authorised_accept = profile.authorised_map = "off"
            fields = AUTHORISED
        if fields:
            profile.save(update_fields=fields)
        self._ask_to_start(profile, was_on, signed=bool(given and text))

    def _ask_where(self, profile, before) -> None:
        """What says which hosts a kept login is sent to asks as Set login
        does: choosing one for the profile, its hosts while it has one, and the
        Outpost that is handed the logins (``core.secret_routes``). ``before``:
        ``(credential, scope, where it runs)`` as they were."""
        if "inventory" not in profile.kinds:
            return  # a scan of ports signs in nowhere
        pinned, runs = profile.shared_credential, (profile.runs_on, profile.outpost_id)
        login, scope_was, ran = before
        if runs != ran and profile.runs_on != "server":
            decides_outpost(self.request, profile.tenant,
                            f"have an Outpost read the hosts of {profile.name}")
        if pinned is None:
            beyond = False
        elif (pinned.pk, _scope_ids(profile)) != (login, scope_was):
            decides(self.request, f"send {pinned.name} to the hosts of {profile.name}")
            user = self.request.user
            beyond = user.is_superuser or (
                rbac.can_act_on(user, profile.tenant, "sharedcredential", "change", pinned)
                and shared_credential_site_limit(user, profile.tenant, "change") is None)
        else:
            return
        if beyond != profile.login_beyond_scope:
            profile.login_beyond_scope = beyond
            profile.save(update_fields=["login_beyond_scope"])

    @action(detail=False, methods=["post"], url_path="bulk-update")
    def bulk_update(self, request):
        ids = bulk_ids(request)
        fields = request.data.get("fields")
        if isinstance(fields, dict) and fields.get("enabled") is True:
            for profile in self.get_queryset().filter(pk__in=ids, enabled=False):
                was, profile.enabled = self._on_schedule(profile), True
                self._ask_to_start(profile, was, signed=False)
        return super().bulk_update(request)

    def perform_create(self, serializer):
        try:
            with transaction.atomic():
                super().perform_create(serializer)
                self._ask_where(serializer.instance, (None, None, ("server", None)))
                self._stamp(serializer.instance, self.request.data, None)
        except IntegrityError:
            raise ValidationError({"name": "A profile with this name exists."}) from None

    def perform_update(self, serializer):
        before = _covers(serializer.instance)
        nmap = (serializer.instance.nmap_version_intensity, serializer.instance.nmap_timing)
        followed = serializer.instance.follow_neighbours
        public = serializer.instance.use_public_address
        accepted = (serializer.instance.auto_accept, serializer.instance.auto_map)
        was_on = self._on_schedule(serializer.instance)
        # One that starts to sign in asks as a new one does.
        where = (serializer.instance.shared_credential_id, before[0],
                 (serializer.instance.runs_on, serializer.instance.outpost_id)) \
            if "inventory" in serializer.instance.kinds else (None, None, ("server", None))
        try:
            with transaction.atomic():
                super().perform_update(serializer)
                self._ask_where(serializer.instance, where)
                self._stamp(serializer.instance, self.request.data, before, nmap, followed,
                            was_on, accepted, public)
        except IntegrityError:
            raise ValidationError({"name": "A profile with this name exists."}) from None

    def _may_log_in(self, profile) -> None:
        """An inventory run signs in with the logins the caller may view."""
        if "inventory" in profile.kinds and not self.request.user.is_superuser \
                and not rbac.has_action(self.request.user, profile.tenant, "devicecredential",
                                        "view"):
            text = "This reads installed software, so it needs view on Device credentials."
            if "service_scan" in profile.kinds:
                text += " For the ports alone, use a profile with only Open ports."
            raise PermissionDenied(text)

    @extend_schema(summary="Run several profiles now", tags=["discovery"],
                   request=OpenApiTypes.OBJECT,
                   responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
    @action(detail=False, methods=["post"], url_path="bulk-run")
    def bulk_run(self, request):
        """``{ids: [...]}``, at most 100: queue a run of each, with the rights
        and checks of ``run`` for every one. Answers ``started`` (the runs, two
        of a profile that does both)
        and ``refused`` (``[{id, name, reason}]``); one that cannot run holds
        up none of the others. New host keys are never accepted here."""
        ids = bulk_ids(request, RUN_MAX)
        rows = {str(p.pk): p for p in self.get_queryset().filter(pk__in=ids)}
        started, refused = [], []
        for pk in dict.fromkeys(ids):
            profile = rows.get(pk)
            if profile is None:
                refused.append({"id": pk, "name": "", "reason": "Not found."})
                continue
            try:
                if not self._may_scan(profile):
                    raise PermissionDenied("You may not run this profile.")
                self._may_log_in(profile)
                runs = runner.start_all(profile, user=request.user)
            except PermissionDenied as exc:
                refused.append({"id": pk, "name": profile.name, "reason": str(exc.detail)})
            except runner.RunRefused as exc:
                refused.append({"id": pk, "name": profile.name, "reason": exc.message})
            else:
                for r in runs:
                    r.profile = profile
                    started.append(run_dict(r))
        return Response({"started": started, "refused": refused})

    @extend_schema(summary="Run a profile now", tags=["discovery"], request=None,
                   responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
    @action(detail=True, methods=["post"], url_path="run")
    def run(self, request, pk=None):
        """Queue a run. Needs ``scan`` on the profile and ``view`` on device
        credentials: the run logs in only with credentials the caller may
        view, to hosts they may view. A profile that does both gets two runs:
        the answer is the first, and ``runs`` has them all."""
        profile = self.get_object()
        tenant = profile.tenant
        # A service scan sends no credential; an inventory run logs in.
        self._may_log_in(profile)
        data = request.data if isinstance(request.data, dict) else {}
        first_use = data.get("accept_new_host_keys", False)
        if not isinstance(first_use, bool):
            raise ValidationError({"accept_new_host_keys": "true or false."})
        if first_use and "inventory" not in profile.kinds:
            raise ValidationError({"accept_new_host_keys": "A scan of ports logs in nowhere."})
        if first_use:
            if not gate.first_use_keys_allowed():
                raise ValidationError({"accept_new_host_keys":
                                       "This deployment does not allow it."})
            if not request.user.is_superuser and not rbac.has_action(
                    request.user, tenant, "sshhostkey", "change"):
                raise PermissionDenied("sshhostkey.change required to accept host keys.")
            # It says yes to every new host at once, and logs in to each.
            decides(request, "accept new host keys as they come")
        try:
            runs = runner.start_all(profile, user=request.user,
                                    accept_new_host_keys=first_use)
        except runner.RunRefused as exc:
            return Response({"detail": exc.message}, status=exc.status)
        for r in runs:
            r.profile = profile
        out = [run_dict(r) for r in runs]
        return Response({**out[0], "runs": out}, status=202)

    @extend_schema(summary="The hosts a profile reads", tags=["discovery"],
                   responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
    @action(detail=True, methods=["get"], url_path="hosts")
    def hosts(self, request, pk=None):
        """The scope as it resolves now, as the caller may see it: each host,
        its address, the credential it would use, and why it would be left
        alone. Nothing is contacted. ``inside_address`` is the host's own address when
        ``address`` is the public one a NAT rule gives it. ``kind`` picks one of the profile's: its
        addresses for ``service_scan``, its devices and VMs for ``inventory``."""
        profile = self.get_object()
        kind = request.query_params.get("kind") or profile.kinds[0]
        if kind not in profile.kinds:
            raise ValidationError({"kind": f"One of: {', '.join(profile.kinds)}."})
        user = None if request.user.is_superuser else request.user
        remote = profile.runs_on != "server"
        if kind == "service_scan":
            targets = services.resolve(profile, user=user, outpost=remote)
            where = outposts.preview(profile, targets, kind) if remote else {}
            rows = [{
                "kind": t.kind or "ipaddress", "id": str(t.host.pk if t.host else t.ip.pk),
                "name": str(t.host) if t.host is not None else t.address,
                "ip_address": {"id": str(t.ip.pk), "address": t.address},
                "address": t.address, "inside_address": t.inside,
                "status": t.skip or "ready", "message": t.message,
                "credential": None, "credential_source": "",
                "scan_exempt": bool(t.host.scan_exempt if t.host else t.ip.scan_exempt),
                "engine": where.get(id(t), "server"),
            } for t in targets]
            _mark_exempt_rights(request, profile.tenant, rows)
            return Response({"results": rows, "count": len(rows),
                             "truncated": services.truncated(profile, user=user)})
        out = []
        targets = scope.resolve(profile, user=user, outpost=remote)
        where = outposts.preview(profile, targets, kind) if remote else {}
        for t in targets:
            out.append({
                "kind": t.kind, "id": str(t.host.pk), "name": str(t.host),
                "address": t.address, "inside_address": t.inside,
                "status": t.skip or "ready", "message": t.message,
                "credential": _ref(t.credential), "scan_exempt": t.host.scan_exempt,
                "credential_source": t.logins[0].source if t.logins else "",
                "engine": where.get(id(t), "server"),
            })
        _mark_exempt_rights(request, profile.tenant, out)
        return Response({"results": out, "count": len(out),
                         "truncated": scope.truncated(profile, user=user)})

    @extend_schema(summary="Host keys to review for a profile's hosts", tags=["discovery"],
                   responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
    @action(detail=True, methods=["get"], url_path="host-keys")
    def host_keys(self, request, pk=None):
        """Observed, not yet accepted SSH host keys of the hosts in scope."""
        profile = self.get_object()
        user = None if request.user.is_superuser else request.user
        devices, vms = scope._host_querysets(profile, user)
        rows = pending_host_keys(request, profile.tenant, devices.values("pk"),
                                 vms.values("pk"),
                                 profile)
        return Response({"results": rows, "count": len(rows)})


def _visible_policy(request, tenant, pk):
    """The monitoring policy ``pk`` if the caller may view it - by the policy
    list's own rules (grant, site scope, target visibility)."""
    from monitoring.viewsets import MonitoringPolicyViewSet

    try:
        uuid.UUID(str(pk))
    except ValueError:
        return None
    view = MonitoringPolicyViewSet()
    view.request, view.format_kwarg, view.kwargs, view.action = request, None, {}, "retrieve"
    qs = MonitoringPolicy.objects.filter(tenant=tenant, pk=pk).select_related(
        "vrf", "device_type", "device_role", "device", "prefix", "target_site", "region",
        "platform")
    return view._scope_configuration_queryset(qs, action="view").first()


def policy_scope_dict(policy) -> dict:
    """What copying ``policy``'s scope into a profile gives: the profile
    field, the member, and why it cannot be copied when it cannot."""
    spec = POLICY_SCOPES.get(policy.scope)
    field = shared_scope.COPY_FIELDS.get(policy.scope)
    target = getattr(policy, spec.field) if spec is not None and spec.field else None
    label = "cidr" if policy.scope == "prefix" else "name"
    out = {"id": str(policy.pk), "scope": policy.scope,
           "scope_label": spec.label if spec else policy.scope,
           "target": _ref(target, label), "global": policy.scope == shared_scope.GLOBAL,
           "field": ID_FIELDS.get(field) if field else None,
           "filters": bool(policy.match_tags or policy.match_name or policy.match_interface
                           or policy.match_hardware or policy.target != "all"),
           "copyable": True, "reason": ""}
    if spec is None or (spec.field and target is None):
        out["copyable"] = False
        out["reason"] = ("A Global VRF policy names no VRF to copy." if policy.scope == "vrf"
                         else "This policy names nothing to copy.")
    return out


def _may_shape_profiles(request, tenant) -> None:
    user = request.user
    if not user.is_superuser and not (
            rbac.has_action(user, tenant, "inventoryprofile", "add")
            or rbac.has_action(user, tenant, "inventoryprofile", "change")):
        raise PermissionDenied("inventoryprofile.add or change required.")


@extend_schema(summary="Monitoring policy scopes, to copy into a profile",
               tags=["discovery"], responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def discovery_policy_scopes(request):
    """The monitoring policies the caller may view, each as the profile
    fields copying its scope gives (see ``policy-scopes/<id>/``), for the
    profile dialog's picker. Whoever may add or change profiles. Filter:
    ``search`` (scope or target name)."""
    from monitoring.viewsets import MonitoringPolicyViewSet

    tenant = gate.require(request)
    _may_shape_profiles(request, tenant)
    view = MonitoringPolicyViewSet()
    view.request, view.format_kwarg, view.kwargs, view.action = request, None, {}, "list"
    qs = view._scope_configuration_queryset(
        MonitoringPolicy.objects.filter(tenant=tenant).select_related(
            "vrf", "device_type", "device_role", "device", "prefix", "target_site", "region",
            "platform"), action="view")
    q = (request.query_params.get("search") or "").strip().lower()
    rows = []
    for policy in qs.order_by("scope", "created_at")[:2000]:
        row = policy_scope_dict(policy)
        text = f"{row['scope_label']} {(row['target'] or {}).get('name', '')}".lower()
        if q and q not in text:
            continue
        rows.append(row)
        if len(rows) >= 500:
            break
    return Response({"results": rows, "count": len(rows)})


@extend_schema(summary="A monitoring policy's scope, to copy into a profile",
               tags=["discovery"], responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def discovery_policy_scope(request, pk):
    """The scope of monitoring policy ``pk`` as profile fields (``field`` and
    ``target``, or ``global``), for the profile dialog's copy. Whoever may
    add or change profiles, for a policy they may view. A copy, never a
    link: nothing here changes when the policy does."""
    tenant = gate.require(request)
    _may_shape_profiles(request, tenant)
    policy = _visible_policy(request, tenant, pk)
    if policy is None:
        raise NotFound()
    return Response(policy_scope_dict(policy))


# ─── runs ────────────────────────────────────────────────────────────────────


def _visible_profiles(request, tenant):
    qs = InventoryProfile.objects.filter(tenant=tenant)
    if request.user.is_superuser:
        return qs
    return rbac.restrict_queryset(qs, request.user, tenant, "inventoryprofile", "view")


def _visible_hosts_q(request, tenant, prefix="", *, addresses=False):
    """Rows whose device or VM the caller may view; with ``addresses``
    (service-scan rows), also rows of an address with no host that the
    caller may view."""
    if request.user.is_superuser:
        return Q()
    devices = rbac.restrict_queryset(Device.objects.filter(tenant=tenant), request.user,
                                     tenant, "device", "view")
    vms = rbac.restrict_queryset(VirtualMachine.objects.filter(tenant=tenant), request.user,
                                 tenant, "virtualmachine", "view")
    q = (Q(**{f"{prefix}device__in": devices.values("pk")})
         | Q(**{f"{prefix}virtual_machine__in": vms.values("pk")}))
    if addresses:
        ips = rbac.restrict_queryset(IPAddress.objects.filter(tenant=tenant), request.user,
                                     tenant, "ipaddress", "view")
        q |= Q(**{f"{prefix}device__isnull": True, f"{prefix}virtual_machine__isnull": True,
                  f"{prefix}ip_address__in": ips.values("pk")})
    return q


def _found_q(request, tenant) -> Q:
    """Rows of neighbours that are no device, found from a device the caller
    may view."""
    devices = rbac.restrict_queryset(Device.objects.filter(tenant=tenant), request.user,
                                     tenant, "device", "view")
    return Q(device__isnull=True, virtual_machine__isnull=True, ip_address__isnull=True,
             found_from__in=devices.values("pk"))


def _hide_public(request, tenant, page) -> None:
    """Take the public address off the results (never saved) of whoever may not
    view it, or the NAT rule that led there."""
    from api.models import NATRule

    rows, user = [h for h in page if h.inside_address], request.user
    if not rows or user.is_superuser:
        return
    pairs = {(h.address, h.inside_address) for h in rows}
    ends = ("external_ip__ip_address", "internal_ip__ip_address")
    rules = NATRule.objects.filter(tenant=tenant, external_ip__ip_address__in={
        outside for outside, _in in pairs})
    ips = rbac.restrict_queryset(IPAddress.objects.filter(tenant=tenant, ip_address__in={
        a for pair in pairs for a in pair}), user, tenant, "ipaddress", "view")
    seen = set(ips.values_list("ip_address", flat=True))
    # A rule that is gone since hides nothing from who may view rules.
    hidden = set(rules.values_list(*ends)) - set(rbac.restrict_queryset(
        rules, user, tenant, "natrule", "view").values_list(*ends))
    may = rbac.has_action(user, tenant, "natrule", "view")
    for h in rows:
        pair = (h.address, h.inside_address)
        if may and pair not in hidden and seen.issuperset(pair):
            continue
        h.message = h.message.replace(h.address, "the public address")
        h.attempts = [{**a, "reason": str(a.get("reason") or "").replace(
            h.address, "the public address")} for a in h.attempts or []]
        if h.ip_address_id is None or h.address not in seen:
            h.address = ""
        h.inside_address = ""


class InventoryRunViewSet(viewsets.ViewSet):
    """Runs of the profiles the caller may view, newest first. Filters:
    ``profile``, ``status``."""

    permission_classes = [IsAuthenticated]

    def _qs(self, request):
        tenant = gate.require(request)
        if not request.user.is_superuser and not rbac.has_action(
                request.user, tenant, "inventoryprofile", "view"):
            raise PermissionDenied("inventoryprofile.view required.")
        # A run whose worker died is not shown as running.
        follow.give_up_silent()
        return tenant, InventoryRun.objects.filter(
            tenant=tenant, profile__in=_visible_profiles(request, tenant).values("pk")
        ).select_related("profile")

    @extend_schema(summary="Discovery runs", tags=["discovery"],
                   responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
    def list(self, request):
        _tenant, qs = self._qs(request)
        p = request.query_params
        profile = (p.get("profile") or "").strip()
        status = (p.get("status") or "").strip()
        if profile:
            try:
                qs = qs.filter(profile_id=uuid.UUID(profile))
            except ValueError:
                raise ValidationError({"profile": "Not a valid id."}) from None
        if status:
            qs = qs.filter(status__in=[s for s in status.split(",") if s])
        kind = (p.get("kind") or "").strip()
        if kind:
            qs = qs.filter(kind__in=[k for k in kind.split(",") if k])
        return _paginate(request, qs.order_by("-created_at", "pk"),
                         lambda page: [run_dict(r) for r in page])

    def _get(self, request, pk):
        _tenant, qs = self._qs(request)
        try:
            r = qs.filter(pk=pk).first()
        except (ValueError, DjangoValidationError):
            r = None
        if r is None:
            raise NotFound("Not found.")
        return r

    @extend_schema(summary="One discovery run", tags=["discovery"],
                   responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
    def retrieve(self, request, pk=None):
        """One run; ``advisories`` says whether the vulnerability store has
        advisory data for the packages it brought (``discovery.advisories``),
        null when that does not apply."""
        from .advisories import run_state

        r = self._get(request, pk)
        return Response({**run_dict(r), "advisories": run_state(r, request)})

    @extend_schema(summary="Per-host results of a run", tags=["discovery"],
                   responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
    @action(detail=True, methods=["get"], url_path="hosts")
    def hosts(self, request, pk=None):
        """The hosts the run considered that the caller may view: status,
        transport, address, package counts. ``address`` is the one that was used;
        when that is the public one of the host, ``inside_address`` is its own, both
        only for who may view them and the NAT rule. Filter: ``status``."""
        r = self._get(request, pk)
        visible = _visible_hosts_q(request, r.tenant, addresses=r.kind == "service_scan")
        if r.kind == "follow" and not request.user.is_superuser:
            visible |= _found_q(request, r.tenant)
        qs = InventoryHostResult.objects.filter(run=r).filter(visible).select_related("device", "virtual_machine")
        status = (request.query_params.get("status") or "").strip()
        if status:
            qs = qs.filter(status__in=[s for s in status.split(",") if s])

        who = Accepters(r.tenant, request.user)

        def rows(page):
            page = list(page)
            _hide_public(request, r.tenant, page)
            return [{
                "id": str(h.pk),
                "device": _ref(h.device), "virtual_machine": _ref(h.virtual_machine),
                "name": h.name, "step": h.step,
                "address": h.address, "inside_address": h.inside_address,
                "status": h.status, "transport": h.transport,
                "credential_source": h.credential_source, "key_first_use": h.key_first_use,
                "attempts": h.attempts or [],
                "message": h.message, "can_accept_key": _who_can_accept(who, h),
                "packages": h.packages, "added": h.added,
                "removed": h.removed, "updated": h.updated, "finished_at": h.finished_at,
                "ip_address": str(h.ip_address_id) if h.ip_address_id else None,
                "services": h.services, "connects": h.connects, "engine": h.engine,
            } for h in page]

        order = ("status", "address", "pk")
        if r.kind == "follow":
            # The way it went; the phones it left alone last.
            qs = qs.annotate(_left=Case(When(status="not_followed", then=1), default=0))
            order = ("_left", "step", *order)
        return _paginate(request, qs.order_by(*order), rows)

    @extend_schema(summary="Cancel a run that follows neighbours", tags=["discovery"],
                   request=None, responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
    @action(detail=True, methods=["post"], url_path="cancel")
    def cancel(self, request, pk=None):
        """Stops before the next device is read. Needs ``scan`` on the run's
        profile. 409 when the run is over, or of another kind."""
        r = self._get(request, pk)
        if not request.user.is_superuser and not rbac.can_act_on(
                request.user, r.tenant, "inventoryprofile", "scan", r.profile):
            raise PermissionDenied("scan on the profile required.")
        if r.kind != "follow":
            return Response({"detail": "Only following neighbours can be cancelled."},
                            status=409)
        if not follow.cancel(r):
            return Response({"detail": "The run is over."}, status=409)
        r.refresh_from_db()
        return Response(run_dict(r))

    @extend_schema(summary="Host keys to review for a run's hosts", tags=["discovery"],
                   responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
    @action(detail=True, methods=["get"], url_path="host-keys")
    def host_keys(self, request, pk=None):
        """Observed, not yet accepted SSH host keys of the hosts this run
        considered."""
        r = self._get(request, pk)
        hosts = InventoryHostResult.objects.filter(run=r)
        rows = pending_host_keys(
            request, r.tenant,
            hosts.filter(device__isnull=False).values("device_id"),
            hosts.filter(virtual_machine__isnull=False).values("virtual_machine_id"), r.profile)
        return Response({"results": rows, "count": len(rows)})


# ─── following neighbours ────────────────────────────────────────────────────


@extend_schema(summary="Follow neighbours from a switch", tags=["discovery"],
               request=OpenApiTypes.OBJECT, methods=["GET", "POST"],
               responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def discovery_follow(request):
    """``GET``: the profiles the caller may run that allow following
    neighbours (``follow_neighbours``), each with the reason it can't carry a run now (``""`` when it can), and the limits. ``POST {profile,
    devices: [id] | prefix: id, steps, limit}`` queues a run (202). It needs
    ``scan`` on the profile and *change* on the devices it starts from, as
    Poll now does. It creates nothing: what it finds is under Neighbours."""
    tenant = gate.require(request)
    user = request.user
    profiles = InventoryProfile.objects.filter(tenant=tenant)
    if not user.is_superuser:
        profiles = rbac.restrict_queryset(profiles, user, tenant, "inventoryprofile", "scan")
    if request.method == "GET":
        return Response({
            "profiles": [{"id": str(p.pk), "name": p.name, "reason": follow.usable(p)}
                         for p in profiles.filter(follow_neighbours=True).order_by("name")],
            "steps": {"default": follow.STEPS_DEFAULT, "max": follow.STEPS_MAX},
            "limit": {"default": follow.LIMIT_DEFAULT, "max": follow.LIMIT_MAX},
        })
    data = request.data if isinstance(request.data, dict) else {}
    errors, options = {}, {"devices": [], "prefix": None}
    for name, default, top in (("steps", follow.STEPS_DEFAULT, follow.STEPS_MAX),
                               ("limit", follow.LIMIT_DEFAULT, follow.LIMIT_MAX)):
        value = data.get(name, default)
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= top:
            errors[name] = f"From 1 to {top}."
        options[name] = value
    profile = None
    try:
        profile = profiles.filter(pk=uuid.UUID(str(data.get("profile") or ""))).first()
    except ValueError:
        pass
    if profile is None:
        errors["profile"] = "Pick a profile you may run."
    raw = data.get("devices") or []
    prefix = data.get("prefix") or None
    if not isinstance(raw, list) or len(raw) > follow.STARTS_MAX:
        errors["devices"] = f"At most {follow.STARTS_MAX} devices."
    elif bool(raw) == bool(prefix):
        errors["devices"] = "Pick a device or a prefix to start from."
    else:
        try:
            options["devices"] = sorted({str(uuid.UUID(str(i))) for i in raw})
            options["prefix"] = str(uuid.UUID(str(prefix))) if prefix else None
        except ValueError:
            errors["prefix" if prefix else "devices"] = "Not a valid id."
    if not errors:
        found = follow.start_devices(profile, options, user)
        if options["devices"] and len(found) != len(options["devices"]):
            errors["devices"] = "Pick devices you may change."
        elif not found:
            errors["prefix"] = "No device you may change has its address in this prefix."
    if errors:
        raise ValidationError(errors)
    try:
        r = follow.start(profile, options, user=user)
    except runner.RunRefused as exc:
        return Response({"detail": exc.message}, status=exc.status)
    r.profile = profile
    return Response(run_dict(r), status=202)


# ─── host keys to review ─────────────────────────────────────────────────────

ACCEPT_MAX = 500


def pending_host_keys(request, tenant, dev_ids, vm_ids, profile=None) -> list[dict]:
    """Observed host keys not yet accepted for where their host is reached now,
    on the given hosts, that the caller may view (``sshhostkey`` view, site scope included). ``mismatch``:
    the host already has an accepted key of the same type - this one
    differs, so it is never bulk-accepted. ``address`` is where ``profile``
    reaches the host, as far as the caller may know: its public address with
    ``use_public_address``."""
    from monitoring.host_key_trust import Reach, address_of, bare
    from monitoring.models import SSHHostKey

    user = request.user
    if not user.is_superuser and not rbac.has_action(user, tenant, "sshhostkey", "view"):
        raise PermissionDenied("sshhostkey.view required.")
    host_q = Q(device_id__in=dev_ids) | Q(virtual_machine_id__in=vm_ids)
    keys = SSHHostKey.objects.filter(tenant=tenant).filter(host_q).filter(
        _visible_hosts_q(request, tenant)).select_related(
        "device__primary_ip", "device__oob_ip", "virtual_machine__primary_ip",
    ).prefetch_related("acceptances")
    if not user.is_superuser:
        keys = rbac.restrict_queryset(keys, user, tenant, "sshhostkey", "view")
        changeable = set(rbac.restrict_queryset(
            SSHHostKey.objects.filter(tenant=tenant).filter(host_q), user, tenant,
            "sshhostkey", "change").values_list("pk", flat=True)) if rbac.has_action(
            user, tenant, "sshhostkey", "change") else set()
    else:
        changeable = None
    keys = list(keys)
    accepted = {(k.device_id, k.virtual_machine_id, k.key_type) for k in keys if k.uploaded}
    # Accepted keys the caller cannot see still make a new one a mismatch.
    accepted |= set(SSHHostKey.objects.filter(tenant=tenant, uploaded=True).filter(
        host_q).values_list("device_id", "virtual_machine_id", "key_type"))
    out = []
    reach = Reach(tenant, also=(profile.shared_credential.port,) if (
        profile and profile.login_beyond_scope and profile.shared_credential_id) else ())
    public = scope.public_addresses(profile, dict.fromkeys(
        ("device" if k.device_id else "virtual_machine", k.host) for k in keys),
        None if user.is_superuser else user) if profile else {}
    for k in keys:
        host = k.device or k.virtual_machine
        found = public.get(("device" if k.device_id else "virtual_machine", host.pk), ())
        if len(found) > 1:
            continue  # it is left alone, so no address waits for its key
        address = bare(found[0].ip_address) if found else address_of(host)
        # One accepted for another address or port waits for a person again.
        moved = k.uploaded and not reach.counts_here(k, address)
        if (k.uploaded and not moved) or not (k.observed or moved):
            continue
        if moved and not address:
            continue
        mismatch = not moved and (k.device_id, k.virtual_machine_id, k.key_type) in accepted
        out.append({
            "id": str(k.pk),
            "device": _ref(k.device), "virtual_machine": _ref(k.virtual_machine),
            "address": address, "inside_address": address_of(host) if found else "",
            "accepted_for": sorted({bare(p.address) for p in k.acceptances.all()
                                    if not p.checks_only}) if moved else [],
            "key_type": k.key_type, "fingerprint": k.fingerprint_sha256,
            "first_seen": k.first_seen, "last_seen": k.last_seen,
            "mismatch": mismatch,
            "can_accept": not mismatch and (changeable is None or k.pk in changeable),
        })
    out.sort(key=lambda r: (r["mismatch"], (r["device"] or r["virtual_machine"])["name"],
                            r["key_type"]))
    return out


@extend_schema(summary="Accept observed SSH host keys", tags=["discovery"],
               request=OpenApiTypes.OBJECT,
               responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def discovery_accept_host_keys(request):
    """``{ids: [...]}``: mark observed host keys accepted, as **accept
    observed** on the host-key list does one at a time. Needs ``change`` on
    SSH host keys (row and site scope included). A key that differs from an
    accepted key of the same type on its host is refused, never accepted in
    bulk; ids of another tenant or out of the caller's scope count as not
    found. Each acceptance is change-logged.

    ``addresses`` (``{id: address}``, as the list gave them) says for which
    address: the host's own, or a public one that a NAT rule gives it and the
    caller may view. One that is neither any more is refused. Without it, the
    host's own."""
    from monitoring.connect_addresses import outside_of
    from monitoring.host_key_trust import accepted_already, address_of, bare, guard
    from monitoring.models import SSHHostKey
    from monitoring.ssh_host_keys import accept_observed

    tenant = gate.require(request)
    user = request.user
    data = request.data if isinstance(request.data, dict) else {}
    ids = data.get("ids")
    if not isinstance(ids, list) or not ids or len(ids) > ACCEPT_MAX:
        raise ValidationError({"ids": f"A list of 1 to {ACCEPT_MAX} ids."})
    try:
        ids = [uuid.UUID(str(i)) for i in ids]
    except ValueError:
        raise ValidationError({"ids": "Not a valid id."}) from None
    qs = SSHHostKey.objects.filter(tenant=tenant, pk__in=ids)
    if not user.is_superuser:
        if not rbac.has_action(user, tenant, "sshhostkey", "change"):
            raise PermissionDenied("sshhostkey.change required.")
        qs = rbac.restrict_queryset(qs, user, tenant, "sshhostkey", "change")
    asked = data.get("addresses") or {}
    if not isinstance(asked, dict):
        raise ValidationError({"addresses": "An object of an address for each id."})
    asked = {str(k): bare(v) for k, v in asked.items()}
    keys = list(qs.select_related("device__primary_ip", "device__oob_ip",
                                  "virtual_machine__primary_ip", "ip_address"))
    seen = len(keys)
    outside = outside_of(tenant, dict.fromkeys(
        ("device" if k.device_id else "virtual_machine", k.host) for k in keys
        if str(k.pk) in asked and not k.ip_address_id), None if user.is_superuser else user)
    at, gone = {}, []
    for k in keys:
        at[k.pk] = asked.get(str(k.pk)) or address_of(k.host)
        kind = "device" if k.device_id else "virtual_machine"
        if at[k.pk] not in {address_of(k.host), *(
                bare(ip.ip_address) for ip in outside.get((kind, k.host.pk), ()))}:
            gone.append(k.pk)
    new = [k.host for k in keys if k.pk not in gone and not accepted_already(k, at[k.pk])]
    if new:
        guard(request, new)
    accepted, refused = [], []
    with transaction.atomic():
        for k in qs.select_for_update(of=("self",)):
            if k.pk in gone:
                refused.append({"id": str(k.pk),
                                "reason": "The address of the host has changed. Load the list "
                                          "again."})
                continue
            if k.uploaded:
                # For the address its host has now.
                accept_observed(k, address=at.get(k.pk, ""), by=user)
                accepted.append(str(k.pk))
                continue
            if SSHHostKey.objects.filter(
                    tenant=tenant, device_id=k.device_id, virtual_machine_id=k.virtual_machine_id,
                    key_type=k.key_type, uploaded=True).exclude(pk=k.pk).exists():
                refused.append({"id": str(k.pk),
                                "reason": "Differs from the host's accepted key."})
                continue
            accept_observed(k, address=at.get(k.pk, ""), by=user)
            accepted.append(str(k.pk))
    return Response({"accepted": accepted, "refused": refused,
                     "not_found": len(set(ids)) - seen})


# ─── exempt flag ─────────────────────────────────────────────────────────────

_EXEMPT_KINDS = {
    "device": (Device, "device"),
    "virtual_machine": (VirtualMachine, "virtualmachine"),
    "ipaddress": (IPAddress, "ipaddress"),
    "prefix": (Prefix, "prefix"),
}


#: Objects per ``discovery/exempt/`` call (``objects``).
EXEMPT_MAX = 500


def _exempt_querysets(request, tenant, kinds):
    """``{kind: queryset}`` of the rows of each kind the caller may change
    (row and site scope included), in ``tenant``. A kind the caller holds no
    ``change`` grant for at all is refused."""
    out = {}
    for kind in kinds:
        model, slug = _EXEMPT_KINDS[kind]
        qs = model.objects.filter(tenant=tenant)
        if not request.user.is_superuser:
            if not rbac.has_action(request.user, tenant, slug, "change"):
                raise PermissionDenied(f"{slug}.change required.")
            qs = rbac.restrict_queryset(qs, request.user, tenant, slug, "change")
        out[kind] = qs
    return out


def _mark_exempt_rights(request, tenant, rows) -> None:
    """Add ``permissions: {change}`` to each scope-preview row: whether the
    caller may set its ``scan_exempt`` (``discovery/exempt/``'s rule). One
    query per kind."""
    by_kind: dict[str, list[str]] = {}
    for r in rows:
        by_kind.setdefault(r["kind"], []).append(r["id"])
    allowed: set = set()
    for kind, ids in by_kind.items():
        if kind not in _EXEMPT_KINDS:
            continue
        model, slug = _EXEMPT_KINDS[kind]
        qs = model.objects.filter(tenant=tenant, pk__in=ids)
        if not request.user.is_superuser:
            if not rbac.has_action(request.user, tenant, slug, "change"):
                continue
            qs = rbac.restrict_queryset(qs, request.user, tenant, slug, "change")
        allowed.update((kind, str(pk)) for pk in qs.values_list("pk", flat=True))
    for r in rows:
        r["permissions"] = {"change": (r["kind"], r["id"]) in allowed}


def _set_exempt(obj, exempt: bool) -> None:
    if obj.scan_exempt != exempt:
        obj.scan_exempt = exempt
        obj.save(update_fields=["scan_exempt", "updated_at"])


@extend_schema(summary="Exempt hosts, addresses or prefixes from discovery",
               tags=["discovery"], request=OpenApiTypes.OBJECT,
               responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def discovery_exempt(request):
    """``{kind: device|virtual_machine|ipaddress|prefix, id, exempt}``, or
    ``{objects: [{kind, id}, ...], exempt}`` for up to ``EXEMPT_MAX`` at
    once. Needs ``change`` on each object (row and site scope included).
    One object not found is a 404; in a list, objects of another tenant or
    out of the caller's scope count as ``not_found`` and the rest are set
    (as the host-key accept does). Each change is change-logged like any
    edit of the object."""
    tenant = gate.require(request)
    data = request.data if isinstance(request.data, dict) else {}
    if not isinstance(data.get("exempt"), bool):
        raise ValidationError({"exempt": "true or false."})
    exempt = data["exempt"]
    if "objects" in data:
        return _exempt_many(request, tenant, data["objects"], exempt)
    kind = data.get("kind")
    if kind not in _EXEMPT_KINDS:
        raise ValidationError({"kind": f"One of: {', '.join(_EXEMPT_KINDS)}."})
    qs = _exempt_querysets(request, tenant, [kind])[kind]
    try:
        obj = qs.filter(pk=data.get("id")).first()
    except (ValueError, DjangoValidationError):
        obj = None
    if obj is None:
        raise NotFound("Not found.")
    _set_exempt(obj, exempt)
    return Response({"kind": kind, "id": str(obj.pk), "scan_exempt": obj.scan_exempt})


def _exempt_many(request, tenant, objects, exempt: bool):
    if not isinstance(objects, list) or not objects or len(objects) > EXEMPT_MAX:
        raise ValidationError({"objects": f"A list of 1 to {EXEMPT_MAX} objects."})
    wanted: dict[str, set] = {}
    for o in objects:
        if not isinstance(o, dict) or o.get("kind") not in _EXEMPT_KINDS:
            raise ValidationError({"objects": f"Each {{kind, id}}, kind one of: "
                                              f"{', '.join(_EXEMPT_KINDS)}."})
        try:
            pk = uuid.UUID(str(o.get("id")))
        except ValueError:
            raise ValidationError({"objects": "Not a valid id."}) from None
        wanted.setdefault(o["kind"], set()).add(pk)
    querysets = _exempt_querysets(request, tenant, wanted)
    updated, seen = [], 0
    with transaction.atomic():
        for kind, ids in wanted.items():
            pks = set(querysets[kind].filter(pk__in=ids).values_list("pk", flat=True))
            model = _EXEMPT_KINDS[kind][0]
            rows = list(model.objects.filter(pk__in=pks).order_by("pk").select_for_update())
            seen += len(rows)
            for obj in rows:
                _set_exempt(obj, exempt)
                updated.append({"kind": kind, "id": str(obj.pk)})
    total = sum(len(ids) for ids in wanted.values())
    return Response({"updated": updated, "scan_exempt": exempt, "not_found": total - seen})


# ─── packages ────────────────────────────────────────────────────────────────

_HOSTS = {"device": (Device, "device"), "virtual_machine": (VirtualMachine, "virtualmachine")}


def os_dict(f: HostOsFact | None) -> dict | None:
    if f is None:
        return None
    return {"os_id": f.os_id, "version_id": f.version_id, "codename": f.codename,
            "pretty_name": f.pretty_name, "ecosystem": f.ecosystem,
            "package_manager": f.package_manager, "build": f.build, "ubr": f.ubr,
            "edition": f.edition, "display_version": f.display_version,
            "installation_type": f.installation_type, "architecture": f.architecture,
            "hotfixes": f.hotfixes or [], "features": f.features or [],
            "windows_parts": f.windows_parts or {},
            "antivirus": f.antivirus, "antivirus_programs": host_antivirus.as_dict(f),
            "transport": f.transport, "collected_at": f.collected_at}


_SEVERITY_RANK = {"critical": 4, "high": 3, "medium": 2, "low": 1, "none": 0, "": -1}


class _PackageLinks:
    """Per page of a host's packages: the application each one is
    (``Application.package_names``) and its open vulnerability matches - two
    queries per page whatever its size (the tenant's applications that name
    packages, the page's open matches grouped by package and severity)."""

    def __init__(self, request, tenant, kind, host):
        from vulnerabilities.models import VulnerabilitySettings

        self.request, self.tenant, self.kind, self.host = request, tenant, kind, host
        self.vulns_on = VulnerabilitySettings.objects.filter(pk=1, enabled=True).exists()
        user = request.user
        self.apps_visible = user.is_superuser or rbac.has_action(user, tenant, "application",
                                                                 "view")
        self.matcher = None
        self.apps: dict = {}
        self.cves: dict = {}

    def load(self, page) -> None:
        from django.db.models import Count

        from api.models import Application
        from api.package_names import matcher_for

        if self.apps_visible and self.matcher is None:
            self.matcher = matcher_for(self.tenant)
            if self.matcher:
                self.apps = {a.pk: a for a in Application.objects.filter(
                    tenant=self.tenant, pk__in=list(self.matcher.app_ids)).only("pk", "name")}
        self.cves = {}
        if not self.vulns_on or not page:
            return
        from vulnerabilities.models import VulnerabilityMatch

        for pkg, severity, n in VulnerabilityMatch.objects.filter(
                tenant=self.tenant, resolved_at__isnull=True, excepted__isnull=True,
                host_package_id__in=[p.pk for p in page], **{self.kind: self.host}).values_list(
                "host_package_id", "cve__cvss_severity").annotate(n=Count("pk")).order_by():
            have = self.cves.setdefault(pkg, {"count": 0, "severity": ""})
            have["count"] += n
            if _SEVERITY_RANK.get(severity or "", -1) > _SEVERITY_RANK.get(have["severity"], -1):
                have["severity"] = severity or ""

    def row(self, p) -> dict:
        app = None
        if self.matcher:
            hits = sorted(self.matcher.match(p.purl_type, p.name), key=lambda h: h[1])
            for app_id, _rank in hits:
                a = self.apps.get(app_id)
                if a is not None:
                    app = {"id": str(a.pk), "name": a.name}
                    break
        cves = self.cves.get(p.pk) if self.vulns_on else None
        return {"application": app,
                "cves": (cves or {"count": 0, "severity": ""}) if self.vulns_on else None}


def host_packages(request, kind: str, pk):
    tenant = gate.require(request)
    model, slug = _HOSTS[kind]
    qs = model.objects.filter(tenant=tenant)
    if not request.user.is_superuser:
        if not rbac.has_action(request.user, tenant, "installedsoftware", "view"):
            raise PermissionDenied("installedsoftware.view required.")
        qs = rbac.restrict_queryset(qs, request.user, tenant, slug, "view")
    host = qs.filter(pk=pk).first()
    if host is None:
        raise NotFound("Not found.")
    rows = HostPackage.objects.filter(tenant=tenant, removed_at__isnull=True, **{kind: host})
    q = (request.query_params.get("search") or "").strip()
    if q:
        rows = rows.filter(Q(name__icontains=q) | Q(source_name__icontains=q)
                           | Q(publisher__icontains=q))
    fact = HostOsFact.objects.filter(**{kind: host}).first()
    links = _PackageLinks(request, tenant, kind, host)

    def page_rows(page):
        page = list(page)
        links.load(page)
        return [{
            "id": str(p.pk), "name": p.name, "version": p.version, "arch": p.arch,
            "source_name": p.source_name, "source_version": p.source_version,
            "type": p.purl_type, "ecosystem": p.ecosystem, "purl": p.purl,
            "publisher": p.publisher,
            "first_seen": p.first_seen, "last_seen": p.last_seen,
            **links.row(p),
        } for p in page]

    response = _paginate(request, rows.order_by("name", "arch", "pk"), page_rows)
    response.data["os"] = os_dict(fact)
    updates = host_updates.state(fact)
    if updates is not None:
        response.data["os"]["updates"] = {
            **updates, "count": HostUpdate.objects.filter(tenant=tenant, **{kind: host}).count()}
    from .advisories import host_state

    # Whether the store holds advisory data for these packages yet.
    response.data["advisories"] = host_state(tenant, kind, host, request)
    from .packages import no_advisory_source

    distro = no_advisory_source(fact.os_id, fact.pretty_name, fact.package_manager) \
        if fact is not None else ""
    if distro:
        # Its packages are never matched: say so instead of a fetch state.
        response.data["advisories"] = {
            **(response.data["advisories"] or {"mode": "", "last_fetch": None}),
            "state": "no_source", "distribution": distro}
    from vulnerabilities.matching import os_build_summary

    # Windows: the Microsoft product it matches as and its open OS-build CVEs.
    response.data["os_build"] = os_build_summary(tenant, kind, host, fact)
    return response


def _packages_view(kind: str):
    @extend_schema(summary=f"Inventoried packages of one {kind.replace('_', ' ')}",
                   tags=["discovery"],
                   responses=OpenApiResponse(response=OpenApiTypes.OBJECT))
    @api_view(["GET"])
    @permission_classes([IsAuthenticated])
    def view(request, pk):
        return host_packages(request, kind, pk)

    view.__name__ = f"{kind}_packages"
    return view


device_packages = _packages_view("device")
virtual_machine_packages = _packages_view("virtual_machine")
