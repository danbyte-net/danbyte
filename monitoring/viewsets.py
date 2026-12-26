"""CRUD viewsets for monitoring templates + assignments.

Both are tenant-scoped via the shared ``TenantScopedViewSet`` base (active
tenant stamped on create, cross-tenant rows hidden). Assignments validate that
every referenced IP/prefix belongs to the active tenant.
"""
from __future__ import annotations

import logging
import uuid
from datetime import timedelta
from secrets import token_urlsafe

from django.core.exceptions import FieldError
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction
from django.db.models import Exists, OuterRef, Prefetch, Q
from django.utils import timezone
from rest_framework import permissions, viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.response import Response

from api.bulk_delete import SafeBulkDeleteMixin
from api.bulk_edit import BulkEditMixin, BulkEditSpec
from api.edit_version import EditVersionMixin
from api.models import Device, VirtualMachine
from api.parsers import ObjectJSONParser
from api.views import _get_active_tenant
from api.viewsets import TenantScopedReadViewSet, TenantScopedViewSet
from auth_api import rbac
from auth_api.permissions import can_manage_admin
from auth_api.prove import reader, require_reader
from core.secret_routes import (
    decides,
    decides_outpost,
    outposts_get_any,
    outposts_that_get_it,
)

from . import gaps, host_key_trust, policy_scopes
from .models import (
    PortUtilizationRule,
    AlertRule,
    Certificate,
    AcmeOrder,
    CertificateAssignment,
    CertificateRequest,
    ConnectProtocol,
    DeviceCredential,
    SharedCredential,
    Issuer,
    SSHHostKey,
    CertificateBinding,
    CheckAssignment,
    CheckState,
    CheckTemplate,
    MonitoringDenySubnet,
    MonitoringEngine,
    MonitoringGap,
    MonitoringPolicy,
    MonitoringProfile,
    NotificationChannel,
    NotificationSubscription,
    OutpostRelease,
    Silence,
    SnmpProfile,
    SnmpSensor,
    WatchedEndpoint,
)
from .outpost_ssh import own_address
from .serializers import (
    PortUtilizationRuleSerializer,
    AlertRuleSerializer,
    AcmeOrderSerializer,
    CertificateAssignmentSerializer,
    CertificateRequestSerializer,
    ConnectProtocolSerializer,
    DeviceCredentialSerializer,
    SharedCredentialSerializer,
    IssuerSerializer,
    CertificateBindingSerializer,
    CertificateSerializer,
    SSHHostKeySerializer,
    CertificateUploadSerializer,
    CheckAssignmentSerializer,
    CheckTemplateSerializer,
    MonitoringDenySubnetSerializer,
    MonitoringEngineSerializer,
    MonitoringGapSerializer,
    MonitoringPolicySerializer,
    MonitoringProfileSerializer,
    NotificationChannelSerializer,
    NotificationSubscriptionSerializer,
    OutpostReleaseSerializer,
    SilenceSerializer,
    SnmpProfileSerializer,
    SnmpSensorSerializer,
    WatchedEndpointSerializer,
)

logger = logging.getLogger("monitoring.viewsets")


class _EnginePermission(permissions.BasePermission):
    """Anyone signed into the tenant may *read* the engine list (the site /
    location forms need it for the assignment dropdown); only admins may create,
    edit, enroll, or delete - a deployment-admin surface like Users / Email."""

    message = "Admin access required."

    def has_permission(self, request, view):
        if not (request.user and request.user.is_authenticated):
            return False
        if request.method in permissions.SAFE_METHODS:
            return True
        return can_manage_admin(request.user, _get_active_tenant(request))


class MonitoringEngineViewSet(EditVersionMixin, viewsets.ModelViewSet):
    """Monitoring engines (Outposts) - admin-gated, tenant-scoped. The built-in
    local engine is ensured on read; it can't be created or deleted here."""

    serializer_class = MonitoringEngineSerializer
    permission_classes = [_EnginePermission]

    def get_queryset(self):
        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return MonitoringEngine.objects.none()
        MonitoringEngine.local_for(tenant)  # ensure the built-in row exists
        return MonitoringEngine.objects.filter(tenant=tenant)

    def perform_create(self, serializer):
        # An Outpost unless a driver kind was asked for - the serializer has
        # already checked it against the registry. `local` is the built-in
        # singleton and is never created through the API.
        if self._leads_elsewhere(MonitoringEngine(), serializer.validated_data):
            decides_outpost(self.request, _get_active_tenant(self.request),
                            "add an Outpost")
        serializer.save(
            tenant=_get_active_tenant(self.request),
            kind=serializer.validated_data.get("kind") or MonitoringEngine.REMOTE,
        )

    @staticmethod
    def _leads_elsewhere(old, new: dict) -> bool:
        """Whether an Outpost reached over SSH is somewhere else after this."""
        ssh = new.get("transport", old.transport) == MonitoringEngine.SSH
        return ssh and any(f in new and new[f] != getattr(old, f) for f in (
            "transport", "ssh_host", "ssh_port", "ssh_user", "ssh_host_key"))

    def perform_update(self, serializer):
        if self._leads_elsewhere(serializer.instance, serializer.validated_data):
            decides_outpost(self.request, serializer.instance.tenant,
                            f"move the Outpost {serializer.instance.name}")
        super().perform_update(serializer)

    def perform_destroy(self, instance):
        if instance.is_local:
            raise ValidationError("The built-in local engine can't be deleted.")
        with transaction.atomic():
            # What it missed stays with the checks it ran.
            gaps.moved(list(CheckState.objects.filter(engine=instance).select_related("engine")),
                       timezone.now())
            CheckState.objects.filter(engine=instance).update(engine_since=timezone.now())
            instance.delete()

    @action(detail=True, methods=["get", "post"], url_path="not-measured")
    def not_measured(self, request, pk=None):
        """When this engine could not look: the times Danbyte noticed, newest
        first, and those an administrator marked (POST ``starts_at``, ``ends_at``,
        ``reason``), for an Outpost that ran but was cut off from its network."""
        engine = self.get_object()
        if request.method == "GET":
            rows = MonitoringGap.objects.filter(removed_at__isnull=True, states__isnull=True)
            rows = rows.filter(
                Q(kind=MonitoringGap.SERVER) & (Q(tenant=None) | Q(tenant=engine.tenant))
                if engine.is_local else Q(engine=engine)).select_related("created_by")[:50]
            return Response({"results": MonitoringGapSerializer(rows, many=True).data})
        serializer = MonitoringGapSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        gap = serializer.save(
            kind=MonitoringGap.SERVER if engine.is_local else MonitoringGap.ENGINE,
            tenant=engine.tenant, engine=engine, name=engine.name, by_hand=True, lane_too=True,
            created_by=request.user)
        return Response(MonitoringGapSerializer(gap).data, status=201)

    @action(detail=True, methods=["delete"], url_path=r"not-measured/(?P<gap_id>[0-9a-f-]{36})")
    def measured_after_all(self, request, pk=None, gap_id=None):
        """Take back a time that was marked by hand."""
        gap = MonitoringGap.objects.filter(
            pk=gap_id, engine=self.get_object(), by_hand=True, removed_at__isnull=True).first()
        if gap is None:
            raise NotFound("Only a time somebody marked can be taken back.")
        gap.removed_at, gap.rolled, gap.rolled_to = timezone.now(), False, None
        gap.save(update_fields=["removed_at", "rolled", "rolled_to"])
        return Response(status=204)

    @action(detail=True, methods=["post"])
    def enroll(self, request, pk=None):
        """(Re)generate this Outpost's token - returned **once**; afterwards the
        API exposes only ``token_set``."""
        engine = self.get_object()
        if engine.is_local:
            raise ValidationError("The local engine has no token.")
        # Whoever holds the token is handed the logins of what it checks.
        decides_outpost(request, engine.tenant, f"enrol the Outpost {engine.name}")
        token = token_urlsafe(32)
        engine.token = {"secret": token}
        engine.save(update_fields=["token", "updated_at"])
        return Response({"token": token, "engine_id": str(engine.id)})

    @action(detail=True, methods=["get"], url_path="own-address")
    def own_address(self, request, pk=None):
        """The address Danbyte reaches this Outpost from over SSH, for the list
        of who may use SSH there. Empty when Danbyte can't know it."""
        engine = self.get_object()
        if not can_manage_admin(request.user, engine.tenant):
            raise PermissionDenied("Admin access required.")
        found = ""
        if engine.transport == MonitoringEngine.SSH:
            found = own_address(engine.ssh_host, engine.ssh_port)
        return Response({"address": found})

    @action(detail=True, methods=["get"])
    def stats(self, request, pk=None):
        """Detail-page stats for one engine: what it monitors + how it's doing."""
        from django.db.models import Count

        from api.models import Location, Site
        from auth_api import rbac

        from .models import (
            CheckState,
            MonitoringEngineBinding,
            MonitoringSettings,
            StateTransition,
        )
        from .views import _scope_ip_keyed

        engine = self.get_object()
        tenant = engine.tenant
        default_id = MonitoringSettings.for_tenant(tenant).default_engine_id
        # Row/site scope: an engine spans every site in the tenant. Without this
        # a Site-A viewer read Site-B IP addresses (via `recent`) plus site /
        # location names off any engine id. Restrict the check data to IPs the
        # caller may view, and the bound site/location names to their scope.
        states = _scope_ip_keyed(
            request, tenant, CheckState.objects.filter(engine=engine)
        )
        by_status = {
            r["status"]: r["n"]
            for r in states.values("status").annotate(n=Count("id"))
        }
        bindings = list(
            MonitoringEngineBinding.objects.filter(engine=engine)
        )
        site_ids = [b.object_id for b in bindings if b.scope == "site"]
        loc_ids = [b.object_id for b in bindings if b.scope == "location"]
        sites = list(
            rbac.restrict_queryset(
                Site.objects.filter(id__in=site_ids), request.user, tenant,
                "site", "view",
            ).values("id", "name")
        )
        locations = list(
            rbac.restrict_queryset(
                Location.objects.filter(id__in=loc_ids), request.user, tenant,
                "location", "view",
            ).values("id", "name")
        )
        recent = (
            StateTransition.objects.filter(
                target_ip_id__in=states.values("target_ip_id")
            )
            .select_related("target_ip", "engine")
            .order_by("-at")[:12]
        )
        return Response({
            "total_checks": states.count(),
            "is_default": str(default_id) == str(engine.id),
            "by_status": by_status,
            "sites": [{"id": str(s["id"]), "name": s["name"]} for s in sites],
            "locations": [
                {"id": str(l["id"]), "name": l["name"]} for l in locations
            ],
            "recent": [
                {
                    "ip": t.target_ip.ip_address if t.target_ip_id else None,
                    "from_status": t.from_status,
                    "to_status": t.to_status,
                    "at": t.at,
                }
                for t in recent
            ],
        })


class _TellsOnce:
    """What the first login kept means, said once, as ``notice`` in the answer:
    that Outposts are handed it, and how many host keys were accepted while there
    was none to protect."""

    def create(self, request, *args, **kwargs):
        return self._told(super().create, request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        return self._told(super().update, request, *args, **kwargs)

    def _told(self, save, request, *args, **kwargs):
        tenant = _get_active_tenant(request)
        had = tenant is None or outposts_get_any(tenant)
        had_ssh = tenant is None or host_key_trust.keeps_ssh_logins(tenant)
        response = save(request, *args, **kwargs)
        if response.status_code >= 300:
            return response
        said = [outposts_that_get_it(tenant)] if not had and outposts_get_any(tenant) else []
        if not had_ssh and host_key_trust.keeps_ssh_logins(tenant) and (
                keys := host_key_trust.accepted_before(tenant)):
            said.append(keys)
            response.data = {**response.data, "notice_page": "/audit-log?type=monitoring.sshhostkey",
                             "notice_label": "Show them"}
        if text := " ".join(filter(None, said)):
            response.data = {**response.data, "notice": text}
        return response


class SnmpProfileViewSet(_TellsOnce, TenantScopedViewSet):
    queryset = SnmpProfile.objects.all().order_by("name")
    serializer_class = SnmpProfileSerializer


class CertificateViewSet(BulkEditMixin, TenantScopedViewSet):
    """Certificates - tenant-scoped, authenticated, and authored-or-observed.

    Observed rows are written by the collector; uploaded rows are authored by an
    operator (source of truth). The write surface is deliberately narrow:

    * **create** is *upload only* - POST a public PEM (see ``CertificateUpload``);
      the facts are extracted from the bytes, and a private key is a clean 400.
      There is no way to POST fact fields directly.
    * **update** touches only ``name`` / ``notes`` - every intrinsic fact is
      ``read_only`` on the serializer, so a PATCH can never rewrite the bytes'
      properties.
    * **delete** removes the tenant's row. An *observed* certificate that is
      still being served will simply be re-created on the next poll (identity is
      the fingerprint); an *uploaded-only* row is gone. Deleting is thus safe and
      non-destructive to reality, so it is allowed for either origin.

    Filters: ``?expiring_in_days=N`` (expiring within N days, expired included),
    ``?expired=1|0``, ``?self_signed=1|0``, ``?origin=observed|uploaded|both``,
    ``?assigned=1|0``, ``?search=`` over subject / issuer / fingerprint.
    """

    queryset = Certificate.objects.all()
    serializer_class = CertificateSerializer
    parser_classes = [ObjectJSONParser, FormParser, MultiPartParser]
    # Importing a bundle creates rows, so it needs an ``add`` grant, not the
    # ``change`` a custom mutating action defaults to.
    rbac_action_map = {**BulkEditMixin.rbac_action_map, "import_bundle": "add"}
    # The one authored field a list edits at once; the name is per certificate
    # and every fact is read-only.
    bulk_edit = BulkEditSpec(fields=("notes",), tags=False)

    def normalize_bulk_updates(self, updates: dict) -> dict:
        """The bulk write skips ``Certificate.save()`` and its key guard, so
        the same refusal runs here."""
        from .models import contains_private_key_material

        for key, value in updates.items():
            if contains_private_key_material(value):
                raise ValidationError({key: "Private key material must never be stored "
                                            "on a certificate. Certificates hold public "
                                            "data only."})
        return updates

    def get_queryset(self):
        from django.db.models import Count
        from django.utils import timezone

        # Aggregation drops Meta.ordering (Django ≥3.1), so restate it - an
        # unordered paginated list silently reshuffles between pages.
        qs = (
            super().get_queryset()
            .annotate(
                binding_count=Count("bindings", distinct=True),
                assignment_count=Count("assignments", distinct=True),
            )
            .order_by("not_after", "subject_cn")
        )
        params = self.request.query_params
        now = timezone.now()

        days = params.get("expiring_in_days")
        if days:
            try:
                qs = qs.filter(not_after__lte=now + timedelta(days=float(days)))
            except ValueError:
                pass
        expired = params.get("expired")
        if expired in ("1", "true"):
            qs = qs.filter(not_after__lte=now)
        elif expired in ("0", "false"):
            qs = qs.filter(not_after__gt=now)
        self_signed = params.get("self_signed")
        if self_signed in ("1", "true"):
            qs = qs.filter(self_signed=True)
        elif self_signed in ("0", "false"):
            qs = qs.filter(self_signed=False)
        is_ca = params.get("is_ca")
        if is_ca in ("1", "true"):
            qs = qs.filter(is_ca=True)
        elif is_ca in ("0", "false"):
            qs = qs.filter(is_ca=False)
        issued_by = params.get("issued_by")
        if issued_by:
            qs = qs.filter(issuer_certificate_id=issued_by)
        origin = params.get("origin")
        if origin == "observed":
            qs = qs.filter(observed=True)
        elif origin == "uploaded":
            qs = qs.filter(uploaded=True)
        elif origin == "both":
            qs = qs.filter(observed=True, uploaded=True)
        assigned = params.get("assigned")
        if assigned in ("1", "true"):
            qs = qs.filter(assignments__isnull=False).distinct()
        elif assigned in ("0", "false"):
            qs = qs.filter(assignments__isnull=True)
        search = (params.get("search") or "").strip()
        if search:
            qs = qs.filter(
                Q(subject__icontains=search)
                | Q(issuer__icontains=search)
                | Q(name__icontains=search)
                | Q(fingerprint_sha256__istartswith=search)
            )
        return qs

    @action(detail=False, methods=["get"])
    def health(self, request):
        """At-a-glance certificate + key health for the monitoring overview.

        Expiry buckets against the tenant's own thresholds, the self-signed
        count, SSH host-key drift, and the tenant's firing-alert total - one
        tenant-scoped read instead of a fistful of list calls the client would
        have to bucket itself. Each count maps to an existing filtered list view.
        """
        from django.utils import timezone

        from .cert_expiry import thresholds
        from .models import Alert, AlertStatus, MonitoringSettings

        tenant = self._tenant_or_403()
        now = timezone.now()
        limits = thresholds(MonitoringSettings.objects.filter(tenant=tenant).first())
        warn = now + timedelta(days=limits["warning_days"])
        crit = now + timedelta(days=limits["critical_days"])

        certs = Certificate.objects.filter(tenant=tenant)
        firing = Alert.objects.filter(tenant=tenant, status=AlertStatus.FIRING)
        return Response(
            {
                "total": certs.count(),
                "expired": certs.filter(not_after__lte=now).count(),
                "expiring_critical": certs.filter(
                    not_after__gt=now, not_after__lte=crit
                ).count(),
                "expiring_warning": certs.filter(
                    not_after__gt=crit, not_after__lte=warn
                ).count(),
                "healthy": certs.filter(not_after__gt=warn).count(),
                "self_signed": certs.filter(self_signed=True).count(),
                "warning_days": limits["warning_days"],
                "critical_days": limits["critical_days"],
                "ssh_host_key_drift": firing.filter(kind="ssh").count(),
                "firing_alerts": firing.count(),
            }
        )

    @action(detail=True, methods=["get"])
    def chain(self, request, pk=None):
        """The issuer chain for this certificate - leaf → intermediate → root.

        Walks ``issuer_certificate`` up from this row within the tenant, capped
        and cycle-guarded. Each hop is the full certificate serialisation so the
        UI can show CN + expiry per link.
        """
        leaf = self.get_object()
        chain, seen, node = [], set(), leaf
        while node is not None and node.pk not in seen and len(chain) < 16:
            seen.add(node.pk)
            chain.append(node)
            node = node.issuer_certificate
        return Response({"chain": self.get_serializer(chain, many=True).data})

    @action(detail=False)
    def authorities(self, request):
        """The tenant's Certificate Authorities - every CA certificate with how
        many certs it has issued and its own expiry, soonest-expiring first."""
        from django.db.models import Count

        tenant = self._tenant_or_403()
        cas = (
            Certificate.objects.filter(tenant=tenant, is_ca=True)
            .annotate(
                binding_count=Count("bindings", distinct=True),
                assignment_count=Count("assignments", distinct=True),
                issued_count=Count("issued_certificates", distinct=True),
            )
            .order_by("not_after", "subject_cn")
        )
        page = self.paginate_queryset(cas)
        data = self.get_serializer(page if page is not None else cas, many=True).data
        # Splice the issued-cert count onto each row (not a model field).
        for row, obj in zip(data, page if page is not None else cas):
            row["issued_count"] = obj.issued_count
        if page is not None:
            return self.get_paginated_response(data)
        return Response(data)

    @action(detail=False, methods=["post"], url_path="import-bundle")
    def import_bundle(self, request):
        """Import every certificate in a PEM bundle - leaf, intermediates, root
        - as its own row, so a whole chain lands at once and its issuer links
        resolve. Body: ``{"pem": "<concatenated PEM>", "name"?, "notes"?}``.
        Public-only: a private-key block anywhere is a clean 400.
        """
        from .certificates import CertificateUploadError
        from .certificates import import_bundle as run_import

        tenant = self._tenant_or_403()
        upload = CertificateUploadSerializer(data=request.data)
        upload.is_valid(raise_exception=True)
        try:
            result = run_import(tenant, upload.validated_data["pem"],
                                name=upload.validated_data["name"],
                                notes=upload.validated_data["notes"])
        except CertificateUploadError as exc:
            raise ValidationError({"pem": str(exc)}) from exc
        return Response(
            {
                "created": result.created,
                "existing": result.existing,
                "total": result.total,
                "errors": result.errors,
            }
        )

    def create(self, request, *args, **kwargs):
        """Author a certificate from an uploaded public PEM (dedups by
        fingerprint; refuses a private key with a 400)."""
        from .certificates import CertificateUploadError, upload_certificate

        tenant = self._tenant_or_403()
        upload = CertificateUploadSerializer(data=request.data)
        upload.is_valid(raise_exception=True)
        try:
            row, created = upload_certificate(
                tenant,
                upload.validated_data["pem"],
                name=upload.validated_data.get("name", ""),
                notes=upload.validated_data.get("notes", ""),
            )
        except CertificateUploadError as exc:
            raise ValidationError({"pem": str(exc)}) from exc

        # Re-fetch through the annotated, tenant-scoped queryset so the response
        # carries binding_count / assignment_count like every other read.
        row = self.get_queryset().get(pk=row.pk)
        data = self.get_serializer(row).data
        return Response(data, status=201 if created else 200)


class SSHHostKeyViewSet(TenantScopedViewSet):
    """A device's SSH host keys - tenant-scoped, public data only.

    * **create** is *upload only* - POST ``{device, public_key_line}`` with an
      OpenSSH public-key line; the type/blob/fingerprint are parsed from it, a
      private key or PEM cert is a clean 400, and an existing fingerprint dedups
      (marked uploaded, 200) rather than duplicating.
    * There is no edit: a key belongs to the device it was uploaded or
      observed on, so PUT/PATCH answer 405 (#458). Delete it and upload it on
      the other device instead.
    * **delete** removes the row (an observed key re-appears on the next poll).
    * **accept-observed** declares an observed key as the expected one, clearing
      any ``ssh_host_key_mismatch`` for that device+type.

    Filters: ``?device=<id>``, ``?virtual_machine=<id>`` (a VM's keys, #451),
    ``?ip_address=<id>`` (an address of no machine, for the checks on it),
    ``?origin=observed|uploaded|both``, ``?key_type=``.
    """
    # Unambiguous id aliases (core.query_params).
    query_param_aliases = {"device_id": "device", "virtual_machine_id": "virtual_machine"}

    queryset = SSHHostKey.objects.select_related(
        "device__primary_ip", "device__oob_ip", "virtual_machine__primary_ip",
        "ip_address__prefix",
    ).prefetch_related("acceptances").all()
    serializer_class = SSHHostKeySerializer
    parser_classes = [ObjectJSONParser, FormParser, MultiPartParser]
    http_method_names = ["get", "post", "delete", "head", "options"]

    def get_queryset(self):
        qs = super().get_queryset().order_by("device_id", "key_type")
        p = self.request.query_params
        if p.get("device"):
            qs = qs.filter(device_id=p["device"])
        if p.get("virtual_machine"):
            qs = qs.filter(virtual_machine_id=p["virtual_machine"])
        if p.get("ip_address"):
            qs = qs.filter(ip_address_id=p["ip_address"])
        if p.get("key_type"):
            qs = qs.filter(key_type=p["key_type"])
        origin = p.get("origin")
        if origin == "observed":
            qs = qs.filter(observed=True)
        elif origin == "uploaded":
            qs = qs.filter(uploaded=True)
        elif origin == "both":
            qs = qs.filter(observed=True, uploaded=True)
        return qs

    def create(self, request, *args, **kwargs):
        from api.models import Device, IPAddress, VirtualMachine

        from .ssh_host_keys import HostKeyUploadError, known_host_key, upload_host_key

        tenant = self._tenant_or_403()
        line = request.data.get("public_key_line")
        given = [(field, model, request.data[field]) for field, model in (
            ("device", Device), ("virtual_machine", VirtualMachine), ("ip_address", IPAddress))
            if request.data.get(field)]
        if not given:
            raise ValidationError({"device": "This field is required."})
        if len(given) > 1:
            raise ValidationError({"device": "Give a device or a virtual machine, not both."})
        if not line:
            raise ValidationError({"public_key_line": "This field is required."})
        field, model, pk = given[0]
        try:
            device = model.objects.filter(pk=pk, tenant=tenant).first()
        except (ValueError, DjangoValidationError):
            device = None  # not a UUID
        if device is None:
            raise ValidationError({field: "Not found in this tenant."})
        if field == "ip_address" and (device.assigned_device_id or device.assigned_vm_id):
            raise ValidationError({field: "This address belongs to a machine. Add the key there."})
        if (row := known_host_key(tenant, device, line)) and host_key_trust.accepted_already(row):
            response = Response(self.get_serializer(row).data)
            with transaction.atomic():
                self._assert_write_in_site_scope(response, "add")
            return response
        host_key_trust.guard(request, [device])
        verb = "change" if host_key_trust.needs_change(tenant, device) else "add"
        # This create skips the base create(), so it runs the same post-save
        # site-scope guard itself: a site-scoped user may only put a key on a
        # device in their sites (#458).
        with transaction.atomic():
            try:
                row, created = upload_host_key(tenant, device, line, by=request.user)
            except HostKeyUploadError as exc:
                raise ValidationError({"public_key_line": str(exc)}) from exc
            response = Response(
                self.get_serializer(row).data, status=201 if created else 200
            )
            self._assert_write_in_site_scope(response, verb)
        return response

    def perform_destroy(self, instance):
        from auth_api.prove import in_browser

        # Without the accepted key another one would be the first again.
        if not in_browser(self.request):
            require_reader(self.request, "remove a host key")
        super().perform_destroy(instance)

    @action(detail=True, methods=["post"], url_path="accept-observed")
    def accept_observed(self, request, pk=None):
        """Accept this host key for the address its machine is reached at now;
        clears its mismatch. Also for a key accepted at another address."""
        from .ssh_host_keys import accept_observed

        key = self.get_object()
        if not host_key_trust.accepted_already(key):
            host_key_trust.guard(request, [key.host])
            accept_observed(key, by=request.user)
            key = self.get_object()
        return Response(self.get_serializer(key).data)


class DeviceCredentialViewSet(_TellsOnce, TenantScopedViewSet):
    """A device's login credentials - each references an externally-stored secret.

    Standard tenant-scoped CRUD (the secret value is never serialised, only its
    provider + path). The extra **reveal** action fetches the actual secret from
    the configured store at call-time - gated on the ``reveal`` RBAC verb (which
    is independent of ``change``: a user who can edit a credential still can't
    reveal it without the verb), re-checks that the caller may view the target
    device, audits the disclosure, and fails closed when no store is enabled.

    Filter: ``?device=<id>``, ``?virtual_machine=<id>`` - a credential logs
    in to a device or (#451) a VM.
    """
    # Unambiguous id aliases (core.query_params).
    query_param_aliases = {"device_id": "device", "virtual_machine_id": "virtual_machine"}

    queryset = DeviceCredential.objects.select_related("device", "virtual_machine").all()
    serializer_class = DeviceCredentialSerializer
    # reveal is its own capability verb; everything else uses the CRUD defaults.
    rbac_action_map = {"reveal": "reveal"}

    def get_queryset(self):
        qs = super().get_queryset()
        device_id = self.request.query_params.get("device")
        if device_id:
            qs = qs.filter(device_id=device_id)
        vm_id = self.request.query_params.get("virtual_machine")
        if vm_id:
            qs = qs.filter(virtual_machine_id=vm_id)
        return qs

    def _validate_device(self, serializer):
        """A credential's device or VM must belong to the active tenant - never
        trust a posted UUID to be in-tenant (the picker is only a convenience)."""
        tenant = self._tenant_or_403()
        for field in ("device", "virtual_machine"):
            host = serializer.validated_data.get(field)
            if host is not None and host.tenant_id != tenant.id:
                raise ValidationError({field: "Not found in this tenant."})

    def _validate_external_path(self, serializer):
        """Pointing a credential at an external path is a deployment-admin act.

        An external path is read with the deployment's one store token, which
        every tenant shares, so a tenant operator naming one could name any
        path that token can reach (#315). Creating an external credential,
        turning a managed one external, or re-pointing an external one
        therefore needs deployment-admin rights; editing the login details of
        an existing external credential does not."""
        from auth_api.permissions import can_manage_deployment

        vd = serializer.validated_data
        inst = serializer.instance
        managed = vd.get("secret_managed", getattr(inst, "secret_managed", True))
        if managed:
            return
        path = vd.get("secret_path", getattr(inst, "secret_path", ""))
        provider = vd.get("secret_provider", getattr(inst, "secret_provider", ""))
        # The store an external path is read from is part of where it points.
        if (inst is not None and not inst.secret_managed and path == inst.secret_path
                and provider == inst.secret_provider):
            return
        if not can_manage_deployment(self.request.user):
            raise PermissionDenied(
                "Only an administrator can point a login at an "
                "external secret path."
            )
        # From here on what the store has at that path is sent for this login.
        decides(self.request, "point this login at an external path")

    def _pop_secret(self, serializer):
        """Pull the write-only secret material out of validated_data (it is not
        model fields) and return the assembled value dict, or None if nothing was
        supplied. Blanks are dropped so a plain edit doesn't wipe the stored
        secret."""
        vd = serializer.validated_data
        password = vd.pop("password", None)
        private_key = vd.pop("private_key", None)
        passphrase = vd.pop("passphrase", None)
        certificate = vd.pop("certificate", None)
        value = {}
        if password:
            value["password"] = password
        if private_key:
            value["private_key"] = private_key
        if passphrase:
            value["passphrase"] = passphrase
        if certificate:
            value["certificate"] = certificate
        return value or None

    def _store_secret(self, cred, value):
        """Persist a managed credential's secret, surfacing store errors as 400."""
        from .secret_store import SecretStoreDisabled, SecretStoreError

        if value is None or not cred.secret_managed:
            return
        try:
            cred.store_managed_secret(value)
        except SecretStoreDisabled as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        except SecretStoreError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        cred.save(update_fields=["secret_path", "secret_provider"])

    def perform_create(self, serializer):
        from django.db import transaction

        self._validate_device(serializer)
        self._validate_external_path(serializer)
        value = self._pop_secret(serializer)
        # Atomic: if writing the managed secret fails (e.g. no store enabled),
        # roll back the row so no orphaned credential is left behind - otherwise
        # a retry collides on the (tenant, device, name) unique constraint.
        with transaction.atomic():
            super().perform_create(serializer)
            self._store_secret(serializer.instance, value)

    #: What says where a login goes. Moving it without typing its secret again
    #: is a way to have the secret sent somewhere, so it asks for a proof.
    _where = ("device", "virtual_machine", "kind", "port")
    #: An edit that also sets a shared login on more hosts.
    _more_hosts = False

    def _ask_before_moving(self, serializer, value) -> None:
        inst = serializer.instance
        managed = serializer.validated_data.get("secret_managed", inst.secret_managed)
        # Typed again is only what Danbyte keeps itself: for a login that points
        # at an external path, whatever was typed is thrown away.
        typed = value is not None and inst.secret_managed and managed
        if typed or not inst.secret_path:
            return

        def now(field):
            is_many = inst._meta.get_field(field).many_to_many or field == "tags"
            return {o.pk for o in getattr(inst, field).all()} if is_many \
                else getattr(inst, field)

        def new(field, given):
            return {getattr(o, "pk", o) for o in given} if isinstance(now(field), set) else given

        if self._more_hosts or any(
               field in serializer.validated_data
               and new(field, serializer.validated_data[field]) != now(field)
               for field in self._where):
            decides(self.request, f"have {inst.name} sent somewhere else")

    def perform_update(self, serializer):
        from django.db import transaction

        from . import login_log
        from .secret_refs import discard_secret

        self._validate_device(serializer)
        self._validate_external_path(serializer)
        value = self._pop_secret(serializer)
        self._ask_before_moving(serializer, value)
        inst = serializer.instance
        # Only the derived ref is ever removed, never a path taken from the row.
        was_managed = inst.secret_managed and inst.secret_path == inst.managed_secret_ref()
        old_provider = inst.secret_provider
        with transaction.atomic():
            super().perform_update(serializer)
            self._store_secret(serializer.instance, value)
            if value and serializer.instance.secret_managed:
                login_log.secret_replaced(serializer.instance)
            if was_managed and not serializer.instance.secret_managed:
                # Turned external: the secret Danbyte filed is no longer used.
                discard_secret(inst.tenant_id, inst.managed_secret_ref(), old_provider)

    def _audit_reveal(self, cred):
        """Record who was shown which credential's secret: on the credential,
        and on its device or VM. Showing a secret writes no model change, so
        nothing else logs it."""
        from audit import events
        from audit.models import ChangeAction
        from auth_api.prove import reader

        from . import login_log

        by = reader(self.request)
        events.record(cred, ChangeAction.REVEAL, {"revealed": "secret", **by},
                      user=self.request.user, label=str(cred._meta.verbose_name).capitalize())
        if isinstance(cred, DeviceCredential):
            login_log.shown(cred, self.request.user, by)

    @action(detail=True, methods=["post"], url_path="reveal")
    def reveal(self, request, pk=None):
        """Fetch and return the referenced secret. Requires the ``reveal`` verb
        (enforced by ``rbac_action_map`` at both the type and row gates) plus
        view access to the credential's device; audited; fail-closed when no
        secret store is enabled."""
        from .secret_store import SecretStoreDisabled, SecretStoreError

        require_reader(request)
        cred = self.get_object()  # tenant- + reveal-row-scoped already
        tenant = self._tenant_or_403()
        if cred.virtual_machine_id:
            host_ok = rbac.can_act_on(request.user, tenant, "virtualmachine", "view",
                                      cred.virtual_machine)
        else:
            host_ok = rbac.can_act_on(request.user, tenant, "device", "view", cred.device)
        if not host_ok:
            raise PermissionDenied("You do not have access to this credential's device.")
        try:
            secret = cred.resolve_secret()
        except SecretStoreDisabled as exc:
            # No store configured - fail closed with an actionable message.
            raise ValidationError({"detail": str(exc)}) from exc
        except SecretStoreError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        self._audit_reveal(cred)
        return Response({"secret": secret})


class SharedCredentialViewSet(DeviceCredentialViewSet):
    """Shared credentials: one login for every host its scope matches
    (``monitoring.credentials``). The secret handling, the managed/external
    rules and ``reveal`` are the device credential's (inherited), with this
    type's own RBAC slug ``sharedcredential``.

    A person whose ``sharedcredential`` grant is limited to sites sees and
    changes only sets scoped to those sites, and cannot create a tenant-wide
    one (the serializer refuses it).

    * ``preview`` (POST, ``view``): how many hosts a scope would match, from
      the same body as a create - nothing is written;
    * ``matches`` (GET): the hosts a saved set matches now.

    Filters: ``?kind=``, ``?enabled=``, ``?search=``, and ``?device=`` or
    ``?virtual_machine=`` for the ones that cover a machine."""

    query_param_aliases = {}
    queryset = SharedCredential.objects.prefetch_related(
        "roles", "device_types", "platforms", "sites", "tags",
        Prefetch("devices", Device.objects.only("pk")),
        Prefetch("virtual_machines", VirtualMachine.objects.only("pk")))
    serializer_class = SharedCredentialSerializer
    rbac_action_map = {"reveal": "reveal", "preview": "view", "matches": "view",
                       "hosts": "change", "used_on": "view", "who": "view"}

    def _read_rows(self, rows):
        from . import shared_login_hosts

        self.of_rows = shared_login_hosts.facts(rows, self.request.user, self._tenant_or_403())
        return rows

    def paginate_queryset(self, queryset):
        page = super().paginate_queryset(queryset)
        return page if page is None or self.action != "list" else self._read_rows(page)

    def get_object(self):
        row = super().get_object()
        if self.action == "retrieve":
            self._read_rows([row])
        return row

    @action(detail=True, methods=["get"], url_path="used-on")
    def used_on(self, request, pk=None):
        """The hosts this login is used on that the caller may view, a page at a time,
        each with why, when it was last used there and whether its SSH host key is
        accepted. ``?search=``, ``?kind=device|virtualmachine``, ``?site=``, ``?role=``,
        ``?by=hand|rule``, ``?page=``, ``?page_size=``."""
        from . import shared_login_hosts

        return Response(shared_login_hosts.page(
            self.get_object(), request.user, self._tenant_or_403(), request.query_params))

    @action(detail=True, methods=["get"], url_path="who")
    def who(self, request, pk=None):
        """The users and groups that may use or show this login, for administrators."""
        from auth_api.permissions import can_manage_admin

        from . import shared_login_hosts

        tenant = self._tenant_or_403()
        if not can_manage_admin(request.user, tenant):
            raise PermissionDenied("Only administrators see who can use a login.")
        return Response({"results": shared_login_hosts.holders(
            self.get_object(), request.user, tenant)})

    def get_queryset(self):
        from .serializers import shared_credential_site_limit

        qs = TenantScopedViewSet.get_queryset(self)
        verb = {"reveal": "reveal", "destroy": "delete", "update": "change",
                "partial_update": "change", "hosts": "change"}.get(getattr(self, "action", ""), "view")
        limit = shared_credential_site_limit(self.request.user, self._tenant_or_403(), verb)
        if limit is not None:
            from api.models import Site

            qs = qs.filter(all_hosts=False, sites__isnull=False).exclude(
                sites__in=Site.objects.exclude(pk__in=limit)).distinct()
            # Nor one that was given to a machine elsewhere.
            for model, relation in ((Device, "devices"), (VirtualMachine, "virtual_machines")):
                elsewhere = model.objects.filter(tenant=self._tenant_or_403()).exclude(
                    site__in=limit)
                qs = qs.exclude(pk__in=SharedCredential.objects.filter(
                    **{f"{relation}__in": elsewhere}).values("pk"))
        if self.action != "list":
            # The page of one has filters of its own, over its hosts.
            return qs.order_by("weight", "name", "pk")
        p = self.request.query_params
        if p.get("kind"):
            qs = qs.filter(kind=p["kind"])
        for param, model, slug in (("device", Device, "device"),
                                   ("virtual_machine", VirtualMachine, "virtualmachine")):
            if p.get(param):
                qs = qs.filter(pk__in=self._covering(param, p[param], model, slug))
        enabled = (p.get("enabled") or "").lower()
        if enabled in ("1", "true"):
            qs = qs.filter(enabled=True)
        elif enabled in ("0", "false"):
            qs = qs.filter(enabled=False)
        q = (p.get("search") or "").strip()
        if q:
            qs = qs.filter(Q(name__icontains=q) | Q(username__icontains=q)
                           | Q(description__icontains=q))
        return qs.order_by("weight", "name", "pk")

    def _covering(self, param, host_id, model, slug) -> list:
        """The enabled logins that cover one machine the caller may view."""
        from .credentials import CredentialResolver

        tenant = self._tenant_or_403()
        try:
            host = rbac.restrict_queryset(
                model.objects.filter(tenant=tenant, pk=uuid.UUID(host_id)),
                self.request.user, tenant, slug, "view").first()
        except ValueError:
            raise ValidationError({param: "Not an id."}) from None
        if host is None:
            return []
        kinds = [k for k, _label in SharedCredential._meta.get_field("kind").flatchoices]
        #: The serializer says it with each login (``why``).
        self.why_here = {row.pk: why for row, why in CredentialResolver(
            tenant, kinds=kinds).shared_with_why(host)}
        return list(self.why_here)

    _where = ("kind", "port", "enabled", "all_hosts", "applies_to_devices", "applies_to_vms",
              "roles", "device_types", "platforms", "sites", "tags")

    def _validate_device(self, serializer):
        """No host on a shared credential; the scope ids are tenant-checked
        by their fields."""

    #: Hosts an answer names; the count is of all.
    SAMPLE = 100

    def _hosts_payload(self, devices, vms):
        user = self.request.user
        tenant = self._tenant_or_403()
        if not user.is_superuser:
            devices = rbac.restrict_queryset(devices, user, tenant, "device", "view")
            vms = rbac.restrict_queryset(vms, user, tenant, "virtualmachine", "view")
        sample = [{"kind": "device", "id": str(d.pk), "name": d.name}
                  for d in devices.order_by("name")[:self.SAMPLE]]
        sample += [{"kind": "virtual_machine", "id": str(v.pk), "name": v.name}
                   for v in vms.order_by("name")[:max(0, self.SAMPLE - len(sample))]]
        return {"count": devices.count() + vms.count(), "sample": sample}

    @action(detail=False, methods=["post"], url_path="preview")
    def preview(self, request):
        """The hosts a scope in the request body would match. Writes nothing."""
        tenant = self._tenant_or_403()
        ser = self.get_serializer(data={**request.data, "name": request.data.get("name") or "x",
                                        "kind": request.data.get("kind") or "ssh_key",
                                        "username": request.data.get("username") or "x"},
                                  partial=True)
        ser.is_valid(raise_exception=True)
        vd = ser.validated_data
        shell = SharedCredential(
            tenant=tenant, applies_to_devices=vd.get("applies_to_devices", True),
            applies_to_vms=vd.get("applies_to_vms", True),
            all_hosts=vd.get("all_hosts", False))
        from .credentials import matching_hosts_for

        devices, vms = matching_hosts_for(shell, {
            "roles": [o.pk for o in vd.get("roles", [])],
            "device_types": [o.pk for o in vd.get("device_types", [])],
            "platforms": [o.pk for o in vd.get("platforms", [])],
            "sites": [o.pk for o in vd.get("sites", [])],
            "tags": [o.pk for o in vd.get("tags", [])],
            "devices": vd.get("device_ids", []),
            "virtual_machines": vd.get("virtual_machine_ids", []),
        })
        return Response(self._hosts_payload(devices, vms))

    @action(detail=True, methods=["get"], url_path="matches")
    def matches(self, request, pk=None):
        """The hosts this set's scope matches now (those the caller may view)."""
        from .credentials import matching_hosts

        devices, vms = matching_hosts(self.get_object())
        return Response(self._hosts_payload(devices, vms))

    @action(detail=True, methods=["get", "post"], url_path="hosts")
    def hosts(self, request, pk=None):
        """The hosts this login was set on one by one, besides its scope.

        ``GET`` lists those the caller may view. ``POST {"device_ids": [],
        "virtual_machine_ids": [], "remove": false}`` sets it on more, or
        stops using it on some. Needs ``change`` on the login and on each host:
        its password is sent there from now on."""
        cred = self.get_object()
        user, tenant = request.user, self._tenant_or_403()
        if request.method == "GET":
            out = []
            for _model, slug, relation in self._HOSTS.values():
                rows = rbac.restrict_queryset(
                    getattr(cred, relation).all(), user, tenant, slug, "view")
                out += [{"kind": slug, "id": str(o.pk), "name": o.name}
                        for o in rows.order_by("name")[:1000]]
            return Response({"hosts": out})

        chosen = {field: self._ids(request.data.get(field) or [], field) for field in self._HOSTS}
        if not any(chosen.values()):
            raise ValidationError({"detail": "Pick a host first."})
        remove = request.data.get("remove") is True
        moves = self._check_hosts(cred, *((None, chosen) if remove else (chosen, None)))
        if not remove:
            decides(request, f"set {cred.name} on more hosts")
        with transaction.atomic():
            return Response({"changed": self._move_hosts(cred, moves)})

    #: The fields that name hosts one by one: model, RBAC type, relation.
    _HOSTS = {"device_ids": (Device, "device", "devices"),
              "virtual_machine_ids": (VirtualMachine, "virtualmachine", "virtual_machines")}

    @staticmethod
    def _ids(ids, field) -> set:
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            raise ValidationError({field: "A list of ids."})
        try:
            ids = {uuid.UUID(i) for i in ids}
        except ValueError:
            raise ValidationError({field: "A list of ids."}) from None
        if len(ids) > 1000:
            raise ValidationError({field: "1000 at a time at most."})
        return ids

    def _check_hosts(self, cred, add=None, remove=None) -> list:
        """``[(relation, remove?, rows)]`` for the hosts that move, once the caller
        may *change* each of them: the login's password is sent there from
        then on. ``add`` and ``remove`` are ``{field: ids}``."""
        from .serializers import shared_credential_site_limit

        user, tenant = self.request.user, self._tenant_or_403()
        limit = None if user.is_superuser else shared_credential_site_limit(
            user, tenant, "add" if cred is None else "change")
        moves = []
        for wanted, removes in ((add, False), (remove, True)):
            for field, ids in (wanted or {}).items():
                model, slug, relation = self._HOSTS[field]
                rows = list(rbac.restrict_queryset(
                    model.objects.filter(tenant=tenant, pk__in=ids), user, tenant, slug,
                    "change"))
                if len(rows) != len(ids) or (limit is not None and any(
                        r.site_id not in limit for r in rows)):
                    raise ValidationError({field: "You can't change some of these hosts."})
                have = set() if cred is None else set(getattr(cred, relation).filter(
                    pk__in=ids).values_list("pk", flat=True))
                moves.append((relation, removes, [r for r in rows if (r.pk in have) == removes]))
        return moves

    def _move_hosts(self, cred, moves) -> int:
        """Set the login on these hosts, or stop using it there, and say so in the
        change log of each and of the login."""
        from audit import events
        from audit.models import ChangeAction

        from .login_log import describe

        text = f"{describe(cred)}, shared"
        for removes in (False, True):
            moved = []
            for relation, takes, rows in moves:
                if takes != removes or not rows:
                    continue
                (getattr(cred, relation).remove if removes else getattr(cred, relation).add)(*rows)
                moved += rows
            for row in moved:
                events.record(row, ChangeAction.UPDATE, {"login": {
                    "old": text if removes else None, "new": None if removes else text}})
            if moved:
                names = sorted(r.name or str(r) for r in moved)
                events.record(cred, ChangeAction.UPDATE, {
                    "machines_removed" if removes else "machines_added": len(moved),
                    "machines": ", ".join(names[:20]) + ("…" if len(names) > 20 else "")})
        return sum(len(rows) for _rel, _takes, rows in moves)

    def _pop_hosts(self, serializer) -> list:
        """The hosts named in a create or an edit, as moves. An edit says which it
        is set on; one the caller can't see is not theirs to leave out."""
        user, tenant, cred = self.request.user, self._tenant_or_403(), serializer.instance
        add, remove = {}, {}
        for field, (_model, slug, relation) in self._HOSTS.items():
            given = serializer.validated_data.pop(field, None)
            if given is None:
                continue
            now = set() if cred is None else set(rbac.restrict_queryset(
                getattr(cred, relation).all(), user, tenant, slug, "view").values_list(
                    "pk", flat=True))
            add[field], remove[field] = set(given) - now, now - set(given)
        return self._check_hosts(cred, add, remove)

    def perform_create(self, serializer):
        moves = self._pop_hosts(serializer)
        with transaction.atomic():
            super().perform_create(serializer)
            self._move_hosts(serializer.instance, moves)
        self._read_again(serializer)

    def perform_update(self, serializer):
        moves = self._pop_hosts(serializer)
        self._more_hosts = any(rows for _rel, takes, rows in moves if not takes)
        with transaction.atomic():
            super().perform_update(serializer)
            self._move_hosts(serializer.instance, moves)
        self._read_again(serializer)

    @staticmethod
    def _read_again(serializer) -> None:
        """The answer counts the hosts as they are now."""
        serializer.instance = SharedCredentialViewSet.queryset.get(pk=serializer.instance.pk)

    def reveal(self, request, pk=None):
        """As a device credential's, without the host check: a shared
        credential has no host. Needs ``reveal`` on it; audited."""
        from .secret_store import SecretStoreDisabled, SecretStoreError

        require_reader(request)
        cred = self.get_object()
        try:
            secret = cred.resolve_secret()
        except (SecretStoreDisabled, SecretStoreError) as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        self._audit_reveal(cred)
        return Response({"secret": secret})

    reveal = action(detail=True, methods=["post"], url_path="reveal")(reveal)


class ConnectProtocolViewSet(TenantScopedViewSet):
    """A tenant's Connect launch templates - plain tenant-scoped CRUD.

    No secret is involved: a protocol is a URL template the Connect menu renders
    client-side. Managing them uses the CRUD verbs; *using* one (the Connect
    menu on a device or VM) is gated separately on that type's ``connect`` verb.

    Filter: ``?enabled=1`` to list only enabled protocols (what a menu shows);
    ``?device=<id>`` or ``?virtual_machine=<id>`` to those that apply to a host.
    """
    # Unambiguous id aliases (core.query_params).
    query_param_aliases = {"device_id": "device", "virtual_machine_id": "virtual_machine"}

    queryset = ConnectProtocol.objects.prefetch_related("device_types", "roles")
    serializer_class = ConnectProtocolSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        enabled = self.request.query_params.get("enabled")
        if enabled in ("1", "true", "True"):
            qs = qs.filter(enabled=True)
        device_id = self.request.query_params.get("device")
        if device_id:
            qs = self._scope_to_device(qs, device_id)
        vm_id = self.request.query_params.get("virtual_machine")
        if vm_id:
            qs = self._scope_to_vm(qs, vm_id)
        return qs

    def _scope_to_vm(self, qs, vm_id):
        """The VM form of :meth:`_scope_to_device`: untargeted protocols, plus
        any whose ``roles`` include the VM's role. A VM has no device type, so
        that half of the match never applies."""
        import uuid

        from api.models import VirtualMachine

        tenant = self._tenant_or_403()
        try:
            uuid.UUID(str(vm_id))
        except ValueError:
            return qs.none()
        vm = VirtualMachine.objects.filter(pk=vm_id, tenant_id=tenant.id).first()
        if vm is None:
            return qs.none()
        clauses = Q(device_types__isnull=True) & Q(roles__isnull=True)
        if vm.role_id:
            clauses |= Q(roles=vm.role_id)
        return qs.filter(clauses).distinct()

    def _scope_to_device(self, qs, device_id):
        """Only protocols applicable to this device: untargeted ones, plus any
        whose ``device_types`` includes the device's type OR whose ``roles``
        includes its role. The device is tenant-checked; an out-of-tenant or
        missing id yields nothing rather than leaking the whole catalog."""
        from api.models import Device

        tenant = self._tenant_or_403()
        device = Device.objects.filter(pk=device_id, tenant_id=tenant.id).first()
        if device is None:
            return qs.none()
        untargeted = Q(device_types__isnull=True) & Q(roles__isnull=True)
        clauses = untargeted
        if device.device_type_id:
            clauses |= Q(device_types=device.device_type_id)
        if device.role_id:
            clauses |= Q(roles=device.role_id)
        return qs.filter(clauses).distinct()


class CertificateBindingViewSet(TenantScopedReadViewSet):
    """Which endpoints served which certificate - tenant-scoped and read-only.

    This is the "what breaks when it expires" surface: filter by
    ``?certificate=<id>`` for a certificate's blast radius, or by
    ``?target_ip=<id>`` for everything one address has ever presented.

    Bindings are history, so nothing here is deleted when an endpoint stops
    serving a certificate - use ``?stale=1`` / ``?stale=0`` to separate what is
    still being observed from what used to be.
    """

    queryset = CertificateBinding.objects.select_related("certificate", "target_ip")
    serializer_class = CertificateBindingSerializer

    def get_queryset(self):
        from django.utils import timezone

        from .cert_expiry import DEFAULTS

        qs = super().get_queryset()
        params = self.request.query_params

        certificate = params.get("certificate")
        if certificate:
            qs = qs.filter(certificate_id=certificate)
        target_ip = params.get("target_ip")
        if target_ip:
            qs = qs.filter(target_ip_id=target_ip)
        endpoint_key = params.get("endpoint_key")
        if endpoint_key:
            qs = qs.filter(endpoint_key=endpoint_key)
        leaf = params.get("leaf")
        if leaf in ("1", "true"):
            qs = qs.filter(chain_depth=0)
        elif leaf in ("0", "false"):
            qs = qs.filter(chain_depth__gt=0)

        stale = params.get("stale")
        if stale in ("1", "true", "0", "false"):
            tenant = _get_active_tenant(self.request)
            row = None
            if tenant is not None:
                from .models import MonitoringSettings

                row = MonitoringSettings.objects.filter(tenant=tenant).first()
            days = (
                int(row.cert_binding_stale_days) if row else DEFAULTS["stale_days"]
            )
            cutoff = timezone.now() - timedelta(days=days)
            qs = (
                qs.filter(last_seen__lt=cutoff)
                if stale in ("1", "true")
                else qs.filter(last_seen__gte=cutoff)
            )
        return qs


def _assignment_model(object_type):
    """The model a certificate assignment's ``object_type`` names: an
    ``app.model`` label, or a bare model name for an ``api`` model."""
    from django.apps import apps

    parts = str(object_type or "").strip().lower().split(".")
    app_label, model_name = ("api", parts[0]) if len(parts) == 1 else parts[:2]
    try:
        return apps.get_model(app_label, model_name)
    except (LookupError, ValueError):
        return None


class CertificateAssignmentViewSet(TenantScopedViewSet):
    """Declare which object should present a certificate - the intent a drift
    check compares against. Writable, tenant-scoped, default-closed.

    Filter by ``?certificate=<id>`` (a certificate's declared objects),
    ``?object_type=&?object_id=`` (an object's declared certificates), so a
    device/IP detail page can list what it's supposed to serve.

    The generic ``(object_type, object_id)`` target is validated to exist **in
    the active tenant** on create and update - mirroring ``ContactAssignment`` -
    so a certificate can never be attached to another tenant's object.
    """

    queryset = CertificateAssignment.objects.select_related("certificate")
    serializer_class = CertificateAssignmentSerializer
    # accept_served creates/replaces an assignment, so it needs an `add` grant -
    # not the default `change` a custom action would otherwise demand.
    rbac_action_map = {"accept_served": "add"}

    def get_queryset(self):
        qs = super().get_queryset()
        params = self.request.query_params if self.request else {}
        certificate = params.get("certificate")
        if certificate:
            qs = qs.filter(certificate_id=certificate)
        ot = params.get("object_type")
        if ot:
            qs = qs.filter(object_type=ot.strip().lower())
        oid = params.get("object_id")
        if oid:
            qs = qs.filter(object_id=str(oid))
        # Only assignments on objects the caller may view, row- and
        # site-scoped whatever the separation setting.
        from audit.api import scope_generic_links

        return scope_generic_links(self.request, qs, resolve=_assignment_model)

    def _check_current_target(self, instance):
        from audit.api import _can_view_object

        model = _assignment_model(instance.object_type)
        if model is None or not _can_view_object(
            self.request, model._meta.label_lower, str(instance.object_id)
        ):
            raise NotFound("Not found.")

    def _check_certificate_tenant(self, serializer):
        """The referenced certificate must belong to the active tenant."""
        cert = serializer.validated_data.get("certificate") or (
            serializer.instance.certificate if serializer.instance else None
        )
        if cert is not None and cert.tenant_id != self._tenant_or_403().id:
            raise ValidationError({"certificate": "Not found in this tenant."})

    def _check_target(self, serializer):
        """The generic ``(object_type, object_id)`` target must belong to the
        active tenant - otherwise a certificate could be declared on another
        tenant's object (cross-tenant reference)."""
        from django.apps import apps

        ot = serializer.validated_data.get("object_type") or (
            serializer.instance.object_type if serializer.instance else None
        )
        oid = serializer.validated_data.get("object_id") or (
            serializer.instance.object_id if serializer.instance else None
        )
        if not ot or not oid:
            return
        tenant = self._tenant_or_403()
        if ot == "core.tenant":
            if str(oid) != str(tenant.id):
                raise ValidationError({"object_id": "Not found in this tenant."})
            return
        # Stored as "app.model"; the app label may be omitted for api models.
        parts = ot.split(".")
        app_label, model_name = ("api", parts[0]) if len(parts) == 1 else parts
        try:
            model = apps.get_model(app_label, model_name)
        except (LookupError, ValueError):
            raise ValidationError({"object_type": "Unknown object type."}) from None
        if not model.objects.filter(pk=oid, tenant=tenant).exists():
            raise ValidationError({"object_id": "Not found in this tenant."})
        from audit.api import _can_view_object

        if not _can_view_object(self.request, model._meta.label_lower, str(oid)):
            raise PermissionDenied(
                "You can't declare a certificate on an object you can't view."
            )

    def perform_create(self, serializer):
        self._check_certificate_tenant(serializer)
        self._check_target(serializer)
        super().perform_create(serializer)
        self._reevaluate_sot_expiry()

    def perform_update(self, serializer):
        self._check_current_target(serializer.instance)
        self._check_certificate_tenant(serializer)
        self._check_target(serializer)
        super().perform_update(serializer)
        self._reevaluate_sot_expiry()

    def perform_destroy(self, instance):
        self._check_current_target(instance)
        super().perform_destroy(instance)
        self._reevaluate_sot_expiry()

    def _reevaluate_sot_expiry(self):
        """Fire the source-of-truth expiry pass now, so assigning/unassigning a
        declared cert opens or resolves its expiry alert immediately instead of
        waiting for the nightly sweep. Best-effort - never breaks the write."""
        from .cert_expiry import evaluate_unbound

        try:
            tenant = self._tenant_or_403()
            evaluate_unbound(tenant_ids=[tenant.id])
        except Exception:  # noqa: BLE001
            logger.exception("reactive SoT cert expiry evaluation failed")

    @action(detail=False, methods=["post"], url_path="accept-served")
    def accept_served(self, request):
        """Accept a ``cert_mismatch`` drift: declare the served certificate on
        the endpoint's IP, so intent matches reality (the observe→accept pattern).

        Body: ``{"binding": "<CertificateBinding id>"}``. Creates/replaces the
        IP-level assignment and re-evaluates the endpoint (the alert clears at
        once). Requires an ``add`` grant on certificate assignments.
        """
        from .cert_drift import accept_cert_mismatch

        tenant = self._tenant_or_403()
        binding_id = request.data.get("binding")
        if not binding_id:
            raise ValidationError({"binding": "This field is required."})
        binding = (
            CertificateBinding.objects.filter(tenant=tenant, pk=binding_id)
            .select_related("certificate", "target_ip")
            .first()
        )
        if binding is None:
            raise ValidationError({"binding": "Not found in this tenant."})
        try:
            assignment = accept_cert_mismatch(
                tenant, binding, notes=request.data.get("notes", "")[:255]
            )
        except ValueError as exc:
            raise ValidationError({"binding": str(exc)}) from exc
        return Response(self.get_serializer(assignment).data, status=201)


class CertificateRequestViewSet(BulkEditMixin, TenantScopedViewSet):
    """Certificate signing requests - Danbyte generates the key + CSR.

    * **create** generates a key pair and CSR from the posted subject/SANs/key
      spec, stores the private key in the secret store, and returns the CSR plus
      the private key **once** (the caller's only chance to receive it inline).
      Disabled with a 400 when no secret store is enabled (fail closed).
    * **csr** downloads the public CSR; **private-key** re-fetches the stored key
      (change grant); **import-issued** attaches the CA-signed certificate.
    * **delete** removes the request and its stored private key.
    """

    queryset = CertificateRequest.objects.select_related(
        "issued_certificate", "created_by"
    )
    serializer_class = CertificateRequestSerializer
    # Notes are the one writable field. A bulk delete goes row by row through
    # perform_destroy, so each request's stored private key goes with it.
    bulk_edit = BulkEditSpec(fields=("notes",), tags=False)
    # create defaults to `add`; the key-revealing + issue actions need `change`,
    # and downloading the public CSR is a read.
    rbac_action_map = {
        **BulkEditMixin.rbac_action_map,
        "csr": "view",
        "private_key": "change",
        "import_issued": "change",
        "acme_order": "change",
        "acme_finalize": "change",
        "acme_issue": "change",
    }

    def get_queryset(self):
        qs = super().get_queryset()
        status_f = self.request.query_params.get("status")
        if status_f:
            qs = qs.filter(status=status_f)
        return qs

    def _audit_key_reveal(self, req):
        """Leave a trail whenever stored private-key material is handed out."""
        from audit import events
        from audit.models import ChangeAction

        events.record(req, ChangeAction.REVEAL, {"revealed": "private_key", **reader(self.request)},
                      user=self.request.user, label="Certificate request")

    def create(self, request, *args, **kwargs):
        from .csr import CsrError, generate
        from .secret_store import SecretStoreDisabled, SecretStoreError

        tenant = self._tenant_or_403()
        d = request.data
        try:
            req, private_key = generate(
                tenant=tenant,
                user=request.user,
                common_name=d.get("common_name") or "",
                organization=d.get("organization") or "",
                organizational_unit=d.get("organizational_unit") or "",
                country=d.get("country") or "",
                state=d.get("state") or "",
                locality=d.get("locality") or "",
                san_dns=d.get("san_dns") or [],
                san_ip=d.get("san_ip") or [],
                key_spec=d.get("key_spec") or "rsa-2048",
                notes=d.get("notes") or "",
            )
        except SecretStoreDisabled as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        except SecretStoreError as exc:
            # Store enabled but the write failed (e.g. Vault unreachable). The
            # row rolled back in generate(); surface an actionable 400, not a 500.
            raise ValidationError({"detail": str(exc)}) from exc
        except CsrError as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        data = self.get_serializer(req).data
        # The private key is returned exactly once - it is not stored on the row
        # and this response is the operator's chance to save it locally.
        data["private_key"] = private_key
        self._audit_key_reveal(req)
        return Response(data, status=201)

    @action(detail=True, methods=["get"])
    def csr(self, request, pk=None):
        req = self.get_object()
        return Response({"csr_pem": req.csr_pem})

    @action(detail=True, methods=["get"], url_path="private-key")
    def private_key(self, request, pk=None):
        """The stored key, to a person who just proved it's them or a token that
        may read stored secrets (audited)."""
        from .csr import get_private_key
        from .secret_store import SecretStoreDisabled

        require_reader(request)
        req = self.get_object()
        try:
            key = get_private_key(req)
        except SecretStoreDisabled as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        if not key:
            raise ValidationError(
                {"detail": "The private key is no longer available for this request."}
            )
        self._audit_key_reveal(req)
        return Response({"private_key": key})

    @action(detail=True, methods=["post"], url_path="import-issued")
    def import_issued(self, request, pk=None):
        from .csr import CsrError, import_issued

        req = self.get_object()
        try:
            cert = import_issued(req, request.data.get("pem") or "")
        except CsrError as exc:
            raise ValidationError({"pem": str(exc)}) from exc
        req.refresh_from_db()
        data = self.get_serializer(req).data
        data["issued_certificate_id"] = str(cert.id)
        return Response(data, status=201)

    @action(detail=True, methods=["post"], url_path="acme-order")
    def acme_order(self, request, pk=None):
        """Open an ACME order for this request against an issuer.

        Creates the :class:`AcmeOrder`, calls the CA's newOrder, and returns the
        order with the challenges the operator (or a publisher) must satisfy. The
        issuer is looked up scoped to the active tenant - a cross-tenant issuer id
        can't be used.
        """
        from .acme_engine import AcmeError, acme_error_response, create_order
        from .secret_store import SecretStoreDisabled

        req = self.get_object()
        tenant = self._tenant_or_403()
        issuer = Issuer.objects.filter(
            tenant=tenant, id=request.data.get("issuer")
        ).first()
        if issuer is None:
            raise ValidationError({"issuer": "Unknown issuer for this tenant."})
        challenge_type = request.data.get("challenge_type") or AcmeOrder.Challenge.DNS01
        if challenge_type not in AcmeOrder.Challenge.values:
            raise ValidationError({"challenge_type": "Unknown challenge type."})

        order = AcmeOrder(
            tenant=tenant,
            issuer=issuer,
            request=req,
            challenge_type=challenge_type,
            created_by=(
                request.user
                if getattr(request.user, "is_authenticated", False)
                else None
            ),
        )
        order.save()
        try:
            create_order(order)
        except SecretStoreDisabled as exc:
            order.delete()
            raise ValidationError({"detail": str(exc)}) from exc
        except AcmeError as exc:
            order.status = AcmeOrder.Status.ERRORED
            order.error = exc.message
            order.save(update_fields=["status", "error", "updated_at"])
            return acme_error_response(exc)
        return Response(AcmeOrderSerializer(order).data, status=201)

    @action(detail=True, methods=["post"], url_path="acme-finalize")
    def acme_finalize(self, request, pk=None):
        """Finalize a previously opened ACME order (challenges now published).

        Runs asynchronously (it polls the CA) - enqueues the finalize job and
        returns the order at its current state. The order must belong to this
        request and tenant.
        """
        import django_rq

        req = self.get_object()
        tenant = self._tenant_or_403()
        order = AcmeOrder.objects.filter(
            tenant=tenant, request=req, id=request.data.get("order")
        ).first()
        if order is None:
            raise ValidationError({"order": "Unknown order for this request."})
        if not order.order_url:
            raise ValidationError(
                {"order": "This order was never opened - create it first."}
            )
        order.status = AcmeOrder.Status.PROCESSING
        order.error = ""
        order.save(update_fields=["status", "error", "updated_at"])
        try:
            django_rq.get_queue("default").enqueue(
                "monitoring.acme_engine.finalize_order_job", str(order.id)
            )
        except Exception as exc:  # noqa: BLE001 - Redis down: report, don't 500
            from core.errors import public_error

            raise ValidationError({"detail": public_error(
                exc, "Could not queue the issuance job. Is Redis running?"
            )}) from exc
        return Response(AcmeOrderSerializer(order).data, status=202)

    @action(detail=True, methods=["post"], url_path="acme-issue")
    def acme_issue(self, request, pk=None):
        """Fully-automated issuance: open the order, auto-publish the DNS-01
        challenge, finalize, and import - all on the worker queue.

        Requires the issuer to have a DNS-01 auto-publisher configured; without
        one, use ``acme-order`` + ``acme-finalize`` (operator-published).
        """
        import django_rq

        req = self.get_object()
        tenant = self._tenant_or_403()
        issuer = Issuer.objects.filter(
            tenant=tenant, id=request.data.get("issuer")
        ).first()
        if issuer is None:
            raise ValidationError({"issuer": "Unknown issuer for this tenant."})
        if not issuer.dns_provider:
            raise ValidationError(
                {
                    "issuer": "This issuer has no DNS-01 auto-publisher configured. "
                    "Use an order + manual publish, or configure DNS auto-publish."
                }
            )
        order = AcmeOrder(
            tenant=tenant,
            issuer=issuer,
            request=req,
            challenge_type=AcmeOrder.Challenge.DNS01,
            status=AcmeOrder.Status.PROCESSING,
            created_by=(
                request.user
                if getattr(request.user, "is_authenticated", False)
                else None
            ),
        )
        order.save()
        try:
            django_rq.get_queue("default").enqueue(
                "monitoring.acme_engine.issue_order_job", str(order.id)
            )
        except Exception as exc:  # noqa: BLE001 - Redis down: report, don't 500
            order.delete()
            from core.errors import public_error

            raise ValidationError({"detail": public_error(
                exc, "Could not queue the issuance job. Is Redis running?"
            )}) from exc
        return Response(AcmeOrderSerializer(order).data, status=202)


class IssuerViewSet(BulkEditMixin, TenantScopedViewSet):
    """External CA connectors (ACME directories). The EAB HMAC is write-only and
    stored encrypted; the ACME account key never leaves the secret store."""

    queryset = Issuer.objects.all()
    serializer_class = IssuerSerializer
    # Registering the ACME account mutates the issuer (stores the account key +
    # URI), so it needs `change`, not the default read.
    rbac_action_map = {**BulkEditMixin.rbac_action_map, "register_account": "change"}
    # Plain settings only: the directory, DNS-01 setup and the write-only
    # secrets stay per issuer.
    bulk_edit = BulkEditSpec(fields=("enabled", "contact_email", "verify_tls"), tags=False)

    def perform_create(self, serializer):
        serializer.save(
            tenant=self._tenant_or_403(),
            created_by=(
                self.request.user
                if getattr(self.request.user, "is_authenticated", False)
                else None
            ),
        )

    @action(detail=True, methods=["post"], url_path="register-account")
    def register_account(self, request, pk=None):
        """Create (or re-register) the issuer's ACME account and store its key.

        Synchronous - it is a handful of round trips and the operator wants the
        success/failure immediately. Fail-closed if no secret store is enabled.
        A CA that is unreachable, untrusted or refuses answers 502 with
        ``detail``; an issuer setting the caller can fix answers 400 on its field.
        """
        from .acme_engine import AcmeError, acme_error_response, register_account
        from .secret_store import SecretStoreDisabled

        issuer = self.get_object()
        try:
            uri = register_account(issuer)
        except SecretStoreDisabled as exc:
            raise ValidationError({"detail": str(exc)}) from exc
        except AcmeError as exc:
            return acme_error_response(exc)
        return Response({"account_uri": uri, **self.get_serializer(issuer).data})


class AcmeOrderViewSet(TenantScopedReadViewSet):
    """ACME issuance orders - read-only here; created and driven by the ACME
    engine. Filter with ``?issuer=`` / ``?request=`` / ``?status=``."""

    queryset = AcmeOrder.objects.select_related(
        "issuer", "request", "issued_certificate"
    )
    serializer_class = AcmeOrderSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        p = self.request.query_params
        for field in ("issuer", "request", "status"):
            if p.get(field):
                qs = qs.filter(**{field: p[field]})
        return qs


class SnmpSensorViewSet(TenantScopedViewSet):
    queryset = SnmpSensor.objects.select_related("device_type").order_by("name")
    serializer_class = SnmpSensorSerializer

    # A sensor is a portable definition - an OID, a value map, a naming rule -
    # with no secrets and no per-device state, which is exactly what makes it
    # worth moving between deployments. Version the envelope so a future shape
    # change can be detected rather than silently mis-imported.
    PACK_VERSION = 1
    # Importing creates sensors, so it demands `add`; overwriting an existing
    # one is a change and checked separately below. Without this the shared
    # mapping would let an add-only grant replace a tuned definition.
    rbac_action_map = {"import_pack": "add"}
    PACK_FIELDS = (
        "name", "slug", "description", "oid", "walk", "item_kind",
        "name_template", "value_map", "absent_status", "apply_mode", "enabled",
    )

    def get_queryset(self):
        qs = super().get_queryset()
        dt = self.request.query_params.get("device_type")
        if dt:
            # A device's applicable sensors: this type or all-types.
            from django.db.models import Q

            if dt == "none":
                qs = qs.filter(device_type__isnull=True)
            else:
                qs = qs.filter(Q(device_type__isnull=True) | Q(device_type_id=dt))
        # `only=1` narrows to sensors bound to exactly this type - the device
        # TYPE page manages its own, where inheriting the all-types rows would
        # invite editing a shared definition by accident.
        only = self.request.query_params.get("device_type_only")
        if only:
            qs = qs.filter(device_type_id=only)
        return qs

    @action(detail=False, methods=["get"])
    def export(self, request):
        """The tenant's sensors as a portable JSON pack.

        Device types travel as their NAME, not their id: ids are per-deployment,
        names are what a human recognises on the far side. A sensor bound to a
        type Danbyte doesn't have on import stays unbound rather than failing the
        whole pack.
        """
        qs = self.filter_queryset(self.get_queryset())
        sensors = []
        for s in qs:
            row = {f: getattr(s, f) for f in self.PACK_FIELDS}
            row["device_type_name"] = s.device_type.name if s.device_type_id else None
            sensors.append(row)
        return Response({
            "danbyte_snmp_sensor_pack": self.PACK_VERSION,
            "count": len(sensors),
            "sensors": sensors,
        })

    @action(detail=False, methods=["post"], url_path="import")
    def import_pack(self, request, *args, **kwargs):
        """Load a pack exported here or hand-written.

        Matched by `slug` within the tenant: re-importing updates in place
        instead of piling up duplicates. `?replace=0` (the default) skips a slug
        that already exists so an import can't quietly rewrite a sensor someone
        tuned; `?replace=1` updates it.
        """
        from api.models import DeviceType

        tenant = self._tenant_or_403()
        payload = request.data if isinstance(request.data, dict) else {}
        version = payload.get("danbyte_snmp_sensor_pack")
        if version is None:
            raise ValidationError(
                {"danbyte_snmp_sensor_pack": "Not a sensor pack - the key is missing."}
            )
        if version != self.PACK_VERSION:
            raise ValidationError({
                "danbyte_snmp_sensor_pack":
                    f"Pack version {version} isn't supported (this build reads "
                    f"{self.PACK_VERSION}).",
            })
        rows = payload.get("sensors")
        if not isinstance(rows, list):
            raise ValidationError({"sensors": "Expected a list of sensors."})

        replace = str(request.query_params.get("replace", "")).lower() in (
            "1", "true", "yes",
        )
        if replace and not (
            request.user.is_superuser
            or rbac.has_action(request.user, tenant, "snmpsensor", "change")
        ):
            raise PermissionDenied(
                "Overwriting existing sensors needs change access; import "
                "without ?replace=1 to add only the new ones."
            )
        # Resolved once, and only within this tenant - a pack naming another
        # tenant's device type must not reach across.
        types = {
            name.strip().lower(): pk
            for pk, name in DeviceType.objects.filter(tenant=tenant).values_list(
                "id", "name"
            )
        }
        created, updated, skipped, unbound, errors = 0, 0, 0, [], []
        for i, row in enumerate(rows):
            if not isinstance(row, dict):
                errors.append({"index": i, "error": "Not an object."})
                continue
            data = {f: row.get(f) for f in self.PACK_FIELDS if f in row}
            dt_name = row.get("device_type_name")
            if dt_name:
                pk = types.get(str(dt_name).strip().lower())
                if pk is None:
                    # Keep the sensor, lose the binding, say so - better than
                    # dropping a definition the user can rebind in one click.
                    unbound.append(dt_name)
                data["device_type"] = pk
            else:
                data["device_type"] = None

            slug = (data.get("slug") or "").strip()
            existing = (
                SnmpSensor.objects.filter(tenant=tenant, slug=slug).first()
                if slug else None
            )
            if existing and not replace:
                skipped += 1
                continue
            ser = self.get_serializer(existing, data=data, partial=bool(existing))
            if not ser.is_valid():
                errors.append({
                    "index": i, "name": row.get("name"), "error": ser.errors,
                })
                continue
            ser.save(tenant=tenant)
            if existing:
                updated += 1
            else:
                created += 1
        return Response({
            "created": created, "updated": updated, "skipped": skipped,
            "unbound_device_types": sorted(set(unbound)),
            "errors": errors,
        })


class CheckTemplateViewSet(_TellsOnce, TenantScopedViewSet):
    queryset = CheckTemplate.objects.all().order_by("name")
    serializer_class = CheckTemplateSerializer

    def get_queryset(self):
        from django.db.models import Count

        qs = super().get_queryset().annotate(assignment_count=Count("assignments"))
        kind = self.request.query_params.get("kind")
        if kind:
            qs = qs.filter(kind=kind)
        return qs


class _TargetScopedConfigurationMixin:
    """Scope polymorphic monitoring configuration through its inventory target.

    These models have no single ORM site path, so their ObjectPermission site
    scope cannot be expressed in ``SITE_PATHS``. Compose each granting
    permission's constraints with a model-specific target-site predicate here,
    then intersect it with the target rows the caller may view.
    """

    def _site_target_q(self, site_ids) -> Q:
        raise NotImplementedError

    def _filter_visible_targets(self, qs, tenant, user):
        raise NotImplementedError

    def _scope_configuration_queryset(self, qs, action: str | None = None):
        from auth_api import rbac
        from auth_api.drf import _action_for

        tenant = _get_active_tenant(self.request)
        if tenant is None:
            return qs.none()
        user = self.request.user
        action = action or _action_for(self, self.request)

        if not user.is_superuser:
            slug = qs.model._meta.model_name
            grant_q = None
            grant_opens_all = False
            for perm in rbac._granting_perms(user, tenant, slug, action):
                # Reuse the canonical constraint parser, but map the permission's
                # sites through this configuration model's effective target.
                permission_q = rbac._perm_q(perm, None, action)
                site_ids = [site.pk for site in perm.sites.all()]
                if site_ids:
                    permission_q &= self._site_target_q(site_ids)
                if not permission_q:
                    grant_opens_all = True
                    break
                grant_q = permission_q if grant_q is None else grant_q | permission_q
            if not grant_opens_all:
                if grant_q is None:
                    return qs.none()
                try:
                    qs = qs.filter(grant_q)
                except FieldError:
                    return qs.none()

        return self._filter_visible_targets(qs, tenant, user).distinct()

    def _assert_saved_configuration_scope(self, instance, action: str):
        tenant = self._tenant_or_403()
        base = type(instance)._default_manager.filter(pk=instance.pk, tenant=tenant)
        if not self._scope_configuration_queryset(base, action=action).exists():
            raise PermissionDenied(
                "The configuration target is outside your tenant or site scope."
            )

    @staticmethod
    def _effective_value(serializer, field_name, *, many=False):
        if field_name in serializer.validated_data:
            return serializer.validated_data[field_name]
        instance = serializer.instance
        if instance is None:
            return [] if many else None
        value = getattr(instance, field_name)
        return list(value.all()) if many else value


class CheckAssignmentViewSet(_TargetScopedConfigurationMixin, TenantScopedViewSet):
    queryset = (
        CheckAssignment.objects.select_related("template", "ip_address", "prefix")
        .prefetch_related("exclusions")
        .all()
    )
    serializer_class = CheckAssignmentSerializer

    def _site_target_q(self, site_ids):
        return Q(ip_address__site_id__in=site_ids) | Q(prefix__site_id__in=site_ids)

    def _filter_visible_targets(self, qs, tenant, user):
        from api.models import IPAddress, Prefix
        from auth_api import rbac

        visible_ips = rbac.restrict_queryset(
            IPAddress.objects.filter(tenant=tenant), user, tenant, "ipaddress", "view"
        ).values("pk")
        visible_prefixes = rbac.restrict_queryset(
            Prefix.objects.filter(tenant=tenant), user, tenant, "prefix", "view"
        ).values("pk")
        inaccessible_exclusion = IPAddress.objects.filter(
            check_assignment_exclusions=OuterRef("pk")
        ).exclude(pk__in=visible_ips)
        return (
            qs.filter(
                Q(ip_address_id__in=visible_ips) | Q(prefix_id__in=visible_prefixes)
            )
            .annotate(_has_inaccessible_exclusion=Exists(inaccessible_exclusion))
            .filter(_has_inaccessible_exclusion=False)
        )

    def get_queryset(self):
        qs = self._scope_configuration_queryset(super().get_queryset())
        for key, field in (("ip", "ip_address_id"), ("prefix", "prefix_id"),
                           ("template", "template_id")):
            v = self.request.query_params.get(key)
            if v:
                qs = qs.filter(**{field: v})
        return qs

    def _validate_targets(self, serializer):
        """Every target the assignment references - the IP/prefix it monitors,
        its template, and each exclusion IP - must be in the caller's row/site
        VIEW scope, not merely the same tenant. Otherwise a Site-A user could
        attach a check to a Site-B IP/prefix, and the ``exclusions`` list (which
        was queryset=IPAddress.objects.all()) could pull in a foreign-tenant IP
        by id entirely unchecked."""
        from auth_api import rbac

        tenant = self._tenant_or_403()
        user = self.request.user
        ip = self._effective_value(serializer, "ip_address")
        prefix = self._effective_value(serializer, "prefix")
        template = self._effective_value(serializer, "template")
        exclusions = self._effective_value(serializer, "exclusions", many=True) or []
        if template is not None and template.tenant_id != tenant.id:
            raise ValidationError({"template": "Not in the active tenant."})
        # Tenant ownership is absolute (rejected even for superusers); site scope
        # is the extra row-level gate for non-superusers.
        if ip is not None:
            if ip.tenant_id != tenant.id:
                raise ValidationError({"ip_address": "Not in the active tenant."})
            if not rbac.can_act_on(user, tenant, "ipaddress", "view", ip):
                raise ValidationError({"ip_address": "Not in your scope."})
        if prefix is not None:
            if prefix.tenant_id != tenant.id:
                raise ValidationError({"prefix": "Not in the active tenant."})
            if not rbac.can_act_on(user, tenant, "prefix", "view", prefix):
                raise ValidationError({"prefix": "Not in your scope."})
        for ex in exclusions:
            if ex.tenant_id != tenant.id:
                raise ValidationError(
                    {"exclusions": "Contains an IP from another tenant."}
                )
            if not rbac.can_act_on(user, tenant, "ipaddress", "view", ex):
                raise ValidationError(
                    {"exclusions": "Contains an IP outside your scope."}
                )

    def perform_create(self, serializer):
        self._validate_targets(serializer)
        super().perform_create(serializer)
        self._assert_saved_configuration_scope(serializer.instance, "add")
        self._materialise(serializer.instance)

    def perform_update(self, serializer):
        self._validate_targets(serializer)
        super().perform_update(serializer)
        self._assert_saved_configuration_scope(serializer.instance, "change")
        self._materialise(serializer.instance)

    def perform_destroy(self, instance):
        ip = instance.ip_address if instance.ip_address_id else None
        super().perform_destroy(instance)
        if ip is not None:
            from .scheduler import materialise_ip

            materialise_ip(ip)

    @staticmethod
    def _materialise(assignment) -> None:
        """A check put on one address starts now, not on the next five-minute
        materialise pass: the row already shows on the tab, and "never run"
        for five minutes reads as broken. A prefix check can cover a /16,
        so that one is left to the pass."""
        if assignment.ip_address_id:
            from .scheduler import materialise_ip

            materialise_ip(assignment.ip_address)


def _assert_tenant_objects(tenant, **objects):
    for name, value in objects.items():
        if value is None:
            continue
        values = value if isinstance(value, (list, tuple)) else [value]
        for obj in values:
            if hasattr(obj, "tenant_id") and obj.tenant_id != tenant.id:
                raise ValidationError({name: "Not in the active tenant."})


class MonitoringProfileViewSet(TenantScopedViewSet):
    queryset = MonitoringProfile.objects.prefetch_related("templates").all().order_by("name")
    serializer_class = MonitoringProfileSerializer

    def _validate_tenant(self, serializer):
        tenant = self._tenant_or_403()
        _assert_tenant_objects(
            tenant,
            templates=list(serializer.validated_data.get("templates", [])),
        )

    def perform_create(self, serializer):
        self._validate_tenant(serializer)
        super().perform_create(serializer)

    def perform_update(self, serializer):
        self._validate_tenant(serializer)
        serializer.save()


class MonitoringPolicyViewSet(_TargetScopedConfigurationMixin, TenantScopedViewSet):
    queryset = (
        MonitoringPolicy.objects.select_related(
            "vrf", "device_type", "device_role", "device", "prefix",
            "target_site", "region", "platform",
        )
        .prefetch_related("profiles", "templates")
        .all()
    )
    serializer_class = MonitoringPolicySerializer

    #: From the registry. Kept as a name because the queries below read better
    #: for it - but never hand-maintained: a non-nullable field slipped into
    #: this tuple makes `global_q` match nothing, which hides **every** global
    #: policy from every non-superuser with no error to say so.
    _TARGET_FIELDS = policy_scopes.TARGET_FIELDS

    def _site_target_q(self, site_ids):
        from core.effective_settings import separation_enabled

        q = (
            Q(scope=MonitoringPolicy.SCOPE_DEVICE, device__site_id__in=site_ids)
            | Q(scope=MonitoringPolicy.SCOPE_PREFIX, prefix__site_id__in=site_ids)
        )
        if separation_enabled(_get_active_tenant(self.request)):
            q |= Q(
                scope=MonitoringPolicy.SCOPE_VRF,
                vrf__owning_site_id__in=site_ids,
            ) | Q(
                scope=MonitoringPolicy.SCOPE_DEVICE_TYPE,
                device_type__owning_site_id__in=site_ids,
            )
        # Global and device-role policies, plus policies on global catalog rows,
        # can affect every site and therefore require a site-unscoped grant.
        return q

    def _filter_visible_targets(self, qs, tenant, user):
        from auth_api import rbac
        from auth_api.object_types import model_for

        # Each scope names the catalog behind it, so adding one cannot leave a
        # target unfiltered here - an unfiltered target is a policy somebody
        # sees that names an object they may not.
        visible = {}
        for scope in policy_scopes.SCOPES:
            if not scope.field:
                continue
            model = model_for(scope.rbac_slug)
            if model is None:
                # No RBAC type for this target: fail closed rather than show
                # every policy of that scope to everybody.
                visible[scope.field] = []
                continue
            visible[scope.field] = rbac.restrict_queryset(
                model.objects.filter(tenant=tenant), user, tenant,
                scope.rbac_slug, "view",
            ).values("pk")

        global_q = Q(scope=MonitoringPolicy.SCOPE_GLOBAL)
        for field in self._TARGET_FIELDS:
            global_q &= Q(**{f"{field}__isnull": True})
        visibility_q = global_q
        for scope in policy_scopes.SCOPES:
            field = scope.field
            if not field:
                continue
            # `scope=scope.value`, not `scope=field`: they are equal today for
            # every scope, and relying on that is how a scope whose value
            # differs from its field name silently matches nothing.
            scope_q = Q(
                scope=scope.value, **{f"{field}_id__in": visible[field]}
            )
            for other in self._TARGET_FIELDS:
                if other != field:
                    scope_q &= Q(**{f"{other}__isnull": True})
            visibility_q |= scope_q
        return qs.filter(visibility_q)

    def get_queryset(self):
        qs = self._scope_configuration_queryset(super().get_queryset())
        scope = self.request.query_params.get("scope")
        if scope:
            qs = qs.filter(scope=scope)
        for key in policy_scopes.TARGET_FIELDS:
            value = self.request.query_params.get(key)
            if value:
                qs = qs.filter(**{f"{key}_id": value})
        return qs

    def _validate_tenant(self, serializer):
        from auth_api import rbac

        tenant = self._tenant_or_403()
        # Every target the registry knows, so a new scope cannot arrive with
        # its object unchecked - which would let a caller point a policy at a
        # site, region or platform they may not even see.
        targets = {
            scope.field: (scope.rbac_slug, self._effective_value(serializer, scope.field))
            for scope in policy_scopes.SCOPES
            if scope.field
        }
        _assert_tenant_objects(
            tenant,
            profiles=list(serializer.validated_data.get("profiles", [])),
            templates=list(serializer.validated_data.get("templates", [])),
            **{field: value for field, (_slug, value) in targets.items()},
        )
        for field, (slug, target) in targets.items():
            if target is not None and not rbac.can_act_on(
                self.request.user, tenant, slug, "view", target
            ):
                raise ValidationError({field: "Not in your scope."})

    def perform_create(self, serializer):
        self._validate_tenant(serializer)
        super().perform_create(serializer)
        self._assert_saved_configuration_scope(serializer.instance, "add")

    def perform_update(self, serializer):
        self._validate_tenant(serializer)
        serializer.save()
        self._assert_saved_configuration_scope(serializer.instance, "change")


class MonitoringDenySubnetViewSet(TenantScopedViewSet):
    queryset = MonitoringDenySubnet.objects.select_related("vrf").all().order_by("cidr")
    serializer_class = MonitoringDenySubnetSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        vrf = self.request.query_params.get("vrf")
        if vrf:
            qs = qs.filter(vrf_id=vrf)
        return qs

    def _validate_tenant(self, serializer):
        tenant = self._tenant_or_403()
        _assert_tenant_objects(tenant, vrf=serializer.validated_data.get("vrf"))

    def perform_create(self, serializer):
        self._validate_tenant(serializer)
        super().perform_create(serializer)

    def perform_update(self, serializer):
        self._validate_tenant(serializer)
        serializer.save()


class NotificationChannelViewSet(TenantScopedViewSet):
    queryset = NotificationChannel.objects.order_by("name").prefetch_related(
        "match_sites", "match_roles", "match_tags", "oncall_teams")
    serializer_class = NotificationChannelSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        # Auto-created per-prefix/IP watch channels are managed from the
        # prefix/IP page + the Notifications "for you" view - keep them out of
        # the manual channel list unless explicitly asked for.
        if self.request.query_params.get("auto") != "1":
            qs = qs.filter(auto_created=False)
        return qs

    @action(detail=True, methods=["post"])
    def test(self, request, pk=None):
        """Send a synthetic test alert through this channel."""
        from rest_framework.response import Response

        from .notify import send_test

        channel = self.get_object()
        try:
            send_test(channel)
        except Exception as exc:  # noqa: BLE001 - surface the transport error
            from core.email import SMTP_EXPECTED_ERRORS, describe_smtp_error, smtp_error_text
            from core.errors import public_error

            if channel.kind == "email":
                detail, error = describe_smtp_error(exc), smtp_error_text(exc)
            else:
                detail = error = public_error(
                    exc, "The test alert could not be sent. The details are in the server log.",
                    expected=SMTP_EXPECTED_ERRORS,
                )
            return Response(
                {"ok": False, "detail": detail, "error": error}, status=502
            )
        return Response({"ok": True})


class NotificationSubscriptionViewSet(TenantScopedViewSet):
    """Admin CRUD for channel subscriptions - a user or a group attached to a
    channel. Tenant-scoped + RBAC via the registered object type. Ordinary users
    manage their own via the self-service endpoints below, not this viewset."""

    queryset = NotificationSubscription.objects.select_related(
        "channel", "user__profile", "group"
    ).order_by("channel__name")
    serializer_class = NotificationSubscriptionSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        channel = self.request.query_params.get("channel")
        if channel:
            qs = qs.filter(channel_id=channel)
        # Per-prefix/IP watch subscriptions (on auto channels) are personal and
        # numerous - keep them out of the admin overview unless asked for.
        elif self.request.query_params.get("auto") != "1":
            qs = qs.filter(channel__auto_created=False)
        return qs

    def perform_create(self, serializer):
        tenant = self._tenant_or_403()
        channel = serializer.validated_data.get("channel")
        if channel is None or channel.tenant_id != tenant.id:
            raise ValidationError({"channel": "Channel is not in this tenant."})
        serializer.save(tenant=tenant, created_by=self.request.user)


def _channel_summary(ch) -> dict:
    """The compact channel shape the Notifications page shows for each row -
    including the monitored object so the UI can deep-link to it."""
    scope_kind = scope_id = scope_label = None
    if ch.match_ip_id:
        scope_kind, scope_id = "ip", str(ch.match_ip_id)
        scope_label = str(ch.match_ip.ip_address)
    elif ch.match_device_id:
        scope_kind, scope_id = "device", str(ch.match_device_id)
        scope_label = ch.match_device.name
    elif ch.match_prefix_id:
        scope_kind, scope_id = "prefix", str(ch.match_prefix_id)
        scope_label = ch.match_prefix.cidr
    return {
        "id": str(ch.id),
        "name": ch.name,
        "kind": ch.kind,
        "min_severity": ch.min_severity,
        "on_statuses": ch.on_statuses or [],
        "send_status_changes": ch.send_status_changes,
        "status_change_mode": ch.status_change_mode,
        "match_prefix_cidr": scope_label if scope_kind == "prefix" else None,
        "scope_kind": scope_kind,
        "scope_id": scope_id,
        "scope_label": scope_label,
    }


def _can_subscribe(user, tenant) -> bool:
    return rbac.has_action(user, tenant, "notificationchannel", "subscribe")


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def notifications_me(request):
    """What the current user is signed up for (their own + their groups'
    subscriptions, plus any channel that lists their address directly), and the
    self-subscribable channels they could join. Visible to any signed-in user;
    the ``subscribe`` permission only gates whether they can act."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        raise PermissionDenied("No active tenant selected.")
    user = request.user
    can_sub = _can_subscribe(user, tenant)
    group_ids = list(user.groups.values_list("id", flat=True))
    subs = (
        NotificationSubscription.objects.filter(tenant=tenant)
        .select_related(
            "channel", "channel__match_prefix", "channel__match_ip",
            "channel__match_device", "group"
        )
        .filter(Q(user=user) | Q(group_id__in=group_ids))
    )
    rows, subscribed_ids = [], set()
    for s in subs:
        subscribed_ids.add(s.channel_id)
        if s.user_id == user.id:
            source = "assigned" if s.mandatory else "self"
        else:
            source = f"group:{s.group.name}"
        rows.append({
            "channel": _channel_summary(s.channel),
            "source": source,
            "mandatory": s.mandatory,
            "can_unsubscribe": source == "self" and can_sub,
        })
    # Channels that list the user's address directly in config.recipients - shown
    # read-only (admin-managed), not a subscription row.
    email = (user.email or "").strip().lower()
    if email:
        for ch in NotificationChannel.objects.filter(
            tenant=tenant, kind="email", enabled=True
        ).select_related("match_prefix", "match_ip", "match_device"):
            if ch.id in subscribed_ids:
                continue
            recips = [r.lower() for r in (ch.config or {}).get("recipients") or []]
            if email in recips:
                rows.append({
                    "channel": _channel_summary(ch),
                    "source": "direct",
                    "mandatory": True,
                    "can_unsubscribe": False,
                })
                subscribed_ids.add(ch.id)
    available = [
        _channel_summary(ch)
        for ch in NotificationChannel.objects.filter(
            tenant=tenant, self_subscribable=True, enabled=True
        ).select_related("match_prefix", "match_ip", "match_device")
        if ch.id not in subscribed_ids
    ]
    return Response(
        {"subscriptions": rows, "available": available, "can_subscribe": can_sub}
    )


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def notifications_subscribe(request):
    """Opt myself into a self-subscribable channel. Gated by the ``subscribe``
    verb on notification channels."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        raise PermissionDenied("No active tenant selected.")
    if not _can_subscribe(request.user, tenant):
        return Response({"detail": "notificationchannel:subscribe required."},
                        status=403)
    channel = NotificationChannel.objects.filter(
        tenant=tenant, id=(request.data or {}).get("channel"),
        self_subscribable=True, enabled=True,
    ).first()
    if channel is None:
        raise ValidationError(
            {"channel": "Channel is not available for self-subscription."}
        )
    _, created = NotificationSubscription.objects.get_or_create(
        tenant=tenant, channel=channel, user=request.user,
        defaults={"mandatory": False, "created_by": request.user},
    )
    return Response({"ok": True, "created": created})


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def notifications_unsubscribe(request):
    """Drop my own self-assigned subscription. Admin/group-assigned ones cannot
    be self-removed - they return a clear 400."""
    tenant = _get_active_tenant(request)
    if tenant is None:
        raise PermissionDenied("No active tenant selected.")
    if not _can_subscribe(request.user, tenant):
        return Response({"detail": "notificationchannel:subscribe required."},
                        status=403)
    sub = NotificationSubscription.objects.filter(
        tenant=tenant, channel_id=(request.data or {}).get("channel"),
        user=request.user, mandatory=False,
    ).first()
    if sub is None:
        raise ValidationError({
            "detail": "No self-assigned subscription to remove. Group or "
            "admin-assigned subscriptions can't be removed here."
        })
    sub.delete()
    return Response({"ok": True})


# ─── per-prefix / per-IP "Notify me" shortcut ────────────────────────────────
# The simple case: "email me when this prefix/IP changes". Backed by a shared,
# auto-created email channel scoped to that prefix/IP (one per scope, reused by
# every watcher) plus a self subscription - so channels stay invisible here.


def _watch_scope(request, create=False):
    """Resolve the (prefix, ip, device) target from the request and the auto
    channel for it. Returns (tenant, channel|None). ``create`` makes the
    channel. Exactly one of ``prefix`` / ``ip`` / ``device`` must be given."""
    from api.models import Device, IPAddress, Prefix

    tenant = _get_active_tenant(request)
    if tenant is None:
        raise PermissionDenied("No active tenant selected.")
    data = request.data if request.method == "POST" else request.query_params
    given = {k: data.get(k) for k in ("prefix", "ip", "device") if data.get(k)}
    if len(given) != 1:
        raise ValidationError(
            {"detail": "Provide exactly one of prefix, ip or device."}
        )

    if "prefix" in given:
        obj = Prefix.objects.filter(tenant=tenant, id=given["prefix"]).first()
        if obj is None:
            raise ValidationError({"prefix": "Not found."})
        scope_q, name = {"match_prefix": obj}, f"Prefix {obj.cidr}"
    elif "ip" in given:
        obj = IPAddress.objects.filter(tenant=tenant, id=given["ip"]).first()
        if obj is None:
            raise ValidationError({"ip": "Not found."})
        scope_q, name = {"match_ip": obj}, f"IP {obj.ip_address}"
    else:
        obj = Device.objects.filter(tenant=tenant, id=given["device"]).first()
        if obj is None:
            raise ValidationError({"device": "Not found."})
        scope_q, name = {"match_device": obj}, f"Device {obj.name}"

    channel = NotificationChannel.objects.filter(
        tenant=tenant, auto_created=True, kind="email", **scope_q
    ).first()
    if channel is None and create:
        channel = NotificationChannel.objects.create(
            tenant=tenant, name=name, kind="email", config={},
            auto_created=True, send_status_changes=True,
            status_change_mode="instant", created_by=request.user, **scope_q,
        )
    return tenant, channel


@api_view(["GET"])
@permission_classes([permissions.IsAuthenticated])
def notifications_watch_state(request):
    """Whether the current user is watching a given prefix/IP, and whether they
    may (needs the subscribe verb + an account email)."""
    tenant, channel = _watch_scope(request)
    watching = bool(channel) and NotificationSubscription.objects.filter(
        channel=channel, user=request.user
    ).exists()
    return Response({
        "watching": watching,
        "can_watch": _can_subscribe(request.user, tenant)
        and bool((request.user.email or "").strip()),
    })


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def notifications_watch(request):
    """Start emailing the current user about a prefix/IP's status changes."""
    tenant, _channel = _watch_scope(request)
    if not _can_subscribe(request.user, tenant):
        return Response({"detail": "notificationchannel:subscribe required."},
                        status=403)
    if not (request.user.email or "").strip():
        raise ValidationError(
            {"detail": "Your account has no email address to notify."}
        )
    _tenant, channel = _watch_scope(request, create=True)
    NotificationSubscription.objects.get_or_create(
        tenant=tenant, channel=channel, user=request.user,
        defaults={"mandatory": False, "created_by": request.user},
    )
    return Response({"ok": True, "watching": True})


@api_view(["POST"])
@permission_classes([permissions.IsAuthenticated])
def notifications_unwatch(request):
    """Stop the current user's per-prefix/IP watch (only their own self row)."""
    tenant, channel = _watch_scope(request)
    if not _can_subscribe(request.user, tenant):
        return Response({"detail": "notificationchannel:subscribe required."},
                        status=403)
    if channel is None:
        return Response({"ok": True, "watching": False})
    NotificationSubscription.objects.filter(
        channel=channel, user=request.user, mandatory=False
    ).delete()
    # Tidy up: an auto channel with no subscribers left and no direct recipients
    # serves nobody - remove it so it doesn't linger.
    if (
        channel.auto_created
        and not channel.subscriptions.exists()
        and not (channel.config or {}).get("recipients")
    ):
        channel.delete()
    return Response({"ok": True, "watching": False})


class PortUtilizationRuleViewSet(TenantScopedViewSet):
    queryset = (
        PortUtilizationRule.objects.select_related(
            "device", "device_type", "role"
        )
        .all()
        .order_by("name")
    )
    serializer_class = PortUtilizationRuleSerializer


class AlertRuleViewSet(_TargetScopedConfigurationMixin, TenantScopedViewSet):
    queryset = (
        AlertRule.objects.select_related("match_prefix")
        .all()
        .order_by("weight", "name")
    )
    serializer_class = AlertRuleSerializer

    def _site_target_q(self, site_ids):
        return Q(match_prefix__site_id__in=site_ids)

    def _filter_visible_targets(self, qs, tenant, user):
        from api.models import Prefix
        from auth_api import rbac

        visible_prefixes = rbac.restrict_queryset(
            Prefix.objects.filter(tenant=tenant), user, tenant, "prefix", "view"
        ).values("pk")
        return qs.filter(
            Q(match_prefix__isnull=True) | Q(match_prefix_id__in=visible_prefixes)
        )

    def get_queryset(self):
        # The firing count per rule comes with the page, not per row (#189).
        from django.db.models import Count

        qs = self._scope_configuration_queryset(super().get_queryset())
        return qs.annotate(
            firing_n=Count("alerts", filter=Q(alerts__status="firing"), distinct=True)
        )

    def _check_prefix(self, serializer):
        from auth_api import rbac

        tenant = self._tenant_or_403()
        prefix = self._effective_value(serializer, "match_prefix")
        # Tenant ownership (absolute) + row/site scope (a Site-A user must not
        # target a Site-B prefix in an alert rule).
        if prefix is not None:
            if prefix.tenant_id != tenant.id:
                raise ValidationError({"match_prefix": "Not in the active tenant."})
            if not rbac.can_act_on(self.request.user, tenant, "prefix", "view", prefix):
                raise ValidationError({"match_prefix": "Not in your scope."})

    def perform_create(self, serializer):
        self._check_prefix(serializer)
        super().perform_create(serializer)
        self._assert_saved_configuration_scope(serializer.instance, "add")

    def perform_update(self, serializer):
        self._check_prefix(serializer)
        serializer.save()
        self._assert_saved_configuration_scope(serializer.instance, "change")


class SilenceViewSet(_TargetScopedConfigurationMixin, TenantScopedViewSet):
    queryset = (
        Silence.objects.select_related("match_prefix", "match_ip", "created_by")
        .all()
        .order_by("-starts_at")
    )
    serializer_class = SilenceSerializer

    def _site_target_q(self, site_ids):
        return (
            (Q(match_prefix__isnull=True) | Q(match_prefix__site_id__in=site_ids))
            & (Q(match_ip__isnull=True) | Q(match_ip__site_id__in=site_ids))
            & (Q(match_prefix__isnull=False) | Q(match_ip__isnull=False))
        )

    def _filter_visible_targets(self, qs, tenant, user):
        from api.models import IPAddress, Prefix
        from auth_api import rbac

        visible_prefixes = rbac.restrict_queryset(
            Prefix.objects.filter(tenant=tenant), user, tenant, "prefix", "view"
        ).values("pk")
        visible_ips = rbac.restrict_queryset(
            IPAddress.objects.filter(tenant=tenant), user, tenant, "ipaddress", "view"
        ).values("pk")
        return qs.filter(
            (Q(match_prefix__isnull=True) | Q(match_prefix_id__in=visible_prefixes))
            & (Q(match_ip__isnull=True) | Q(match_ip_id__in=visible_ips))
        )

    def get_queryset(self):
        qs = self._scope_configuration_queryset(super().get_queryset())
        when = self.request.query_params.get("active")
        if when == "true":
            from django.utils import timezone

            now = timezone.now()
            qs = qs.filter(starts_at__lte=now, ends_at__gt=now)
        return qs

    def _check_targets(self, serializer):
        from auth_api import rbac

        tenant = self._tenant_or_403()
        prefix = self._effective_value(serializer, "match_prefix")
        ip = self._effective_value(serializer, "match_ip")
        # Tenant ownership (absolute) + row/site scope (no Site-B targets).
        if prefix is not None:
            if prefix.tenant_id != tenant.id:
                raise ValidationError({"match_prefix": "Not in the active tenant."})
            if not rbac.can_act_on(self.request.user, tenant, "prefix", "view", prefix):
                raise ValidationError({"match_prefix": "Not in your scope."})
        if ip is not None:
            if ip.tenant_id != tenant.id:
                raise ValidationError({"match_ip": "Not in the active tenant."})
            if not rbac.can_act_on(self.request.user, tenant, "ipaddress", "view", ip):
                raise ValidationError({"match_ip": "Not in your scope."})

    def perform_create(self, serializer):
        self._check_targets(serializer)
        user = self.request.user if self.request.user.is_authenticated else None
        # TenantScopedViewSet stamps tenant; add the creator.
        super().perform_create(serializer)
        if user is not None and serializer.instance.created_by_id is None:
            serializer.instance.created_by = user
            serializer.instance.save(update_fields=["created_by"])
        self._assert_saved_configuration_scope(serializer.instance, "add")

    def perform_update(self, serializer):
        self._check_targets(serializer)
        serializer.save()
        self._assert_saved_configuration_scope(serializer.instance, "change")


class _IsAdminOnly(permissions.BasePermission):
    message = "Admin access required."

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and can_manage_admin(request.user, _get_active_tenant(request))
        )


class _IsDeploymentAdminOnly(permissions.BasePermission):
    """Deployment-wide admin, for GLOBAL (tenant-less) resources. A
    tenant-scoped ``change-user`` grant does NOT pass - otherwise a tenant
    admin could upload/select the software distributed to every outpost
    (fleet RCE / supply-chain escalation)."""

    message = "Only administrators can do this."

    def has_permission(self, request, view):
        from auth_api.permissions import can_manage_deployment

        return bool(
            request.user
            and request.user.is_authenticated
            and can_manage_deployment(request.user)
        )


def _fetch_github_binary(git_url, ref, token="", asset_name="danbyte-outpost"):
    """Download a release asset (the CI-built binary) from a GitHub repo's
    release for ``ref``. Returns ``(filename, bytes)``. Works for private repos
    with a token. Factored out (module-level) so it's mockable in tests."""
    import re

    import httpx

    m = re.search(r"github\.com[/:]([^/]+)/([^/.]+)", git_url or "")
    if not m:
        raise ValidationError("Only github.com repositories are supported here.")
    owner, repo = m.group(1), m.group(2)
    headers = {"Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    api = f"https://api.github.com/repos/{owner}/{repo}/releases/tags/{ref}"
    with httpx.Client(timeout=30, follow_redirects=True) as client:
        r = client.get(api, headers=headers)
        if r.status_code == 404:
            raise ValidationError(f"No release tagged '{ref}' (or repo is private - add a token).")
        r.raise_for_status()
        assets = r.json().get("assets", [])
        # Prefer the named binary; else the first non-source-archive asset.
        asset = next((a for a in assets if a["name"] == asset_name), None)
        if asset is None:
            asset = next(
                (a for a in assets
                 if not a["name"].endswith((".tar.gz", ".zip", ".whl"))),
                None,
            )
        if asset is None:
            raise ValidationError("That release has no binary asset to fetch.")
        # httpx strips Authorization on the cross-host redirect to storage.
        dl = client.get(
            asset["url"],
            headers={**headers, "Accept": "application/octet-stream"},
        )
        dl.raise_for_status()
        return asset["name"], dl.content


def _list_github_releases(git_url, token=""):
    """A repo's releases (newest first) - thin wrapper over the shared helper."""
    from core.github import list_releases

    return list_releases(git_url, token)


class OutpostReleaseViewSet(viewsets.ModelViewSet):
    """Deployment-wide Outpost builds (admin) - the package store. Upload a
    build file, point at a git repo + ref, or fetch the repo's built binary."""

    queryset = OutpostRelease.objects.all()
    serializer_class = OutpostReleaseSerializer
    # Global resource: DEPLOYMENT admin only. A tenant-scoped change-user
    # grant must not let a tenant admin push software to every outpost.
    permission_classes = [_IsDeploymentAdminOnly]
    parser_classes = [MultiPartParser, FormParser, ObjectJSONParser]

    # What an Outpost runs, and so who sees the logins it is handed.
    def perform_create(self, serializer):
        decides(self.request, "change what Outposts run")
        self._stamp_size(serializer.save())

    def perform_update(self, serializer):
        decides(self.request, "change what Outposts run")
        self._stamp_size(serializer.save())

    def _stamp_size(self, obj):
        size = obj.artifact.size if obj.artifact else 0
        if obj.size_bytes != size:
            obj.size_bytes = size
            obj.save(update_fields=["size_bytes"])

    @action(detail=False, methods=["get"])
    def available(self, request):
        """Releases in the tenant's configured Outpost repo - for the version
        dropdown. Marks which tags are already imported."""
        from .models import MonitoringSettings

        s = MonitoringSettings.for_tenant(_get_active_tenant(request))
        if not s.outpost_repo_url:
            return Response({"repo_url": "", "versions": []})
        token = (s.outpost_repo_token or {}).get("token", "")
        try:
            rels = _list_github_releases(s.outpost_repo_url, token)
        except Exception as e:  # noqa: BLE001 - surface a friendly reason
            from core.errors import NETWORK_ERRORS, public_error

            error = public_error(e, "The release list could not be read.",
                                 expected=NETWORK_ERRORS)
            return Response({"repo_url": s.outpost_repo_url, "versions": [], "error": error})
        imported = set(OutpostRelease.objects.values_list("version", flat=True))
        for r in rels:
            r["imported"] = r["tag"] in imported or r["tag"].lstrip("v") in imported
        return Response({"repo_url": s.outpost_repo_url, "versions": rels})

    @action(detail=False, methods=["post"])
    def fetch_binary(self, request):
        """Grab the CI-built binary from a GitHub release and store it as a
        version - so a repo link becomes a served binary, no manual download.
        The git URL + token default to the tenant's configured Outpost repo."""
        from django.core.files.base import ContentFile

        from .models import MonitoringSettings

        decides(request, "change what Outposts run")
        git_url = (request.data.get("git_url") or "").strip()
        ref = (request.data.get("ref") or "").strip()
        token = (request.data.get("token") or "").strip()
        if not git_url:  # fall back to the configured repo
            s = MonitoringSettings.for_tenant(_get_active_tenant(request))
            git_url = s.outpost_repo_url
            token = token or (s.outpost_repo_token or {}).get("token", "")
        if not git_url or not ref:
            raise ValidationError("A git URL and a ref (tag) are required.")
        version = request.data.get("version") or ref
        if OutpostRelease.objects.filter(version=version).exists():
            raise ValidationError(f"Version '{version}' already exists.")
        name, content = _fetch_github_binary(git_url, ref, token)
        release = OutpostRelease(
            version=version, source=OutpostRelease.FILE,
            git_url=git_url, git_ref=ref,
            is_default=not OutpostRelease.objects.exists(),
        )
        release.artifact.save(name, ContentFile(content), save=False)
        release.size_bytes = len(content)
        release.save()
        return Response(
            OutpostReleaseSerializer(release).data, status=201
        )


class WatchedEndpointViewSet(SafeBulkDeleteMixin, TenantScopedViewSet):
    """CRUD for bare TLS endpoints watched on a schedule (host:port + SNI, no
    device). Tenant-scoped + RBAC via the registered object type. A ``check
    now`` action reads the certificate immediately; ``bulk-delete`` is the
    shared one (api.bulk_delete) and needs ``delete``."""

    rbac_action_map = {"bulk_delete": "delete"}

    queryset = WatchedEndpoint.objects.select_related("last_certificate").order_by(
        "host", "port"
    )
    serializer_class = WatchedEndpointSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        cert = self.request.query_params.get("certificate")
        if cert:
            qs = qs.filter(last_certificate_id=cert)
        return qs

    def perform_update(self, serializer):
        super().perform_update(serializer)
        # Switched off, or another host: its alert follows at once.
        from .cert_expiry import evaluate_unbound

        try:
            evaluate_unbound(tenant_ids=[serializer.instance.tenant_id])
        except Exception:  # noqa: BLE001 - never breaks the write
            logger.exception("certificate alerts of a watched endpoint: evaluation failed")

    @action(detail=True, methods=["post"], url_path="check-now")
    def check_now(self, request, pk=None):
        ep = self.get_object()  # tenant + RBAC scoped by get_queryset
        from .watched_endpoints import run_watched_endpoint

        try:
            run_watched_endpoint(ep)
        except Exception as exc:  # noqa: BLE001
            from core.errors import NETWORK_ERRORS, public_error

            reason = public_error(exc, "The details are in the server log.",
                                  expected=NETWORK_ERRORS)
            raise ValidationError({"detail": f"Check failed: {reason}"}) from exc
        ep.refresh_from_db()
        return Response(self.get_serializer(ep).data)

