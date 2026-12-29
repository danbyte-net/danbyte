"""Per-tenant settings overrides - SPA JSON endpoints.

Tenant admins (``can_manage_admin`` in the active tenant) edit their tenant's
:class:`~core.models.TenantSettings` here: each group carries an ``override_*``
toggle; off = inherit the deployment default. The GET payload embeds the
non-secret deployment defaults so the UI can show what "inherit" means without
a second (deployment-admin-gated) fetch. Secrets are write-only, stored
Fernet-encrypted; reads expose ``*_set`` booleans. LDAP overrides live in
``auth_api/ldap_api.py`` (same model, directory-specific endpoints).
"""
from __future__ import annotations

from django.conf import settings
from django.http import HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiResponse,
    extend_schema,
    inline_serializer,
)
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from auth_api.permissions import can_manage_admin
from core.json_body import text_of

from .deployment import DEVICE_FIELD_VISIBILITY_DEFAULTS
from .effective_settings import effective_device_fields, effective_email
from .email import send_test_mail
from .models import DeploymentSettings, TenantSettings
from .public_url import public_url
from .stored_secret import require_mail_server, require_smtp_password


class TenantSettingsSerializer(serializers.ModelSerializer):
    json_texts = ("floorplan_popover_fields",)
    #: A list of ids, or {"v": 2, "items": [...]}.
    json_unchecked = ("default_dashboard_widgets",)

    smtp_password = serializers.CharField(
        write_only=True, required=False, allow_blank=True, trim_whitespace=False
    )
    smtp_password_set = serializers.SerializerMethodField()
    # One switch for the two above, until 0.22. Written, it still sets both.
    override_ui = serializers.BooleanField(required=False)
    report_cover_image_set = serializers.SerializerMethodField()
    document_builtin_extensions = serializers.SerializerMethodField()

    class Meta:
        model = TenantSettings
        fields = [
            "override_email",
            "override_human_ids",
            "override_device_fields",
            "override_ui",
            "override_sharing",
            # email (mirrors DeploymentSettings)
            "email_enabled",
            "smtp_host",
            "smtp_port",
            "smtp_security",
            "smtp_username",
            "smtp_password",
            "smtp_password_set",
            "email_from",
            # UI policy
            "device_field_visibility",
            "human_ids_enabled",
            # floor-plan popover (its own override group)
            "override_floorplan_popover",
            "floorplan_popover_fields",
            "floorplan_popover_tile_overrides",
            # topology card lines (its own override group)
            "override_topology_card",
            "topology_card_fields",
            "topology_card_role_overrides",
            # site separation (its own override group)
            "override_separation",
            "enhanced_site_separation",
            "allow_site_settings",
            "people_visibility",
            "people_pages",
            # sharing & delegation
            "allow_site_editor_delegation",
            # deliveries between sites
            "sites_may_send",
            # the on-call badge in the top bar (#245)
            "oncall_badge",
            "oncall_badge_hide_empty",
            # whether change sets need approval (the rules: change-sets/rules/),
            # and what one must say before a business approval
            "change_sets_need_approval",
            "change_set_fields",
            "max_token_mode",
            "max_script_mode",
            "max_agent_mode",
            # date & time display (its own override group)
            "override_datetime",
            "date_format",
            "time_style",
            "display_timezone",
            "one_timezone",
            # email digest (its own override group)
            "override_digest",
            "digest_enabled",
            "digest_frequency",
            "digest_weekday",
            "digest_recipients",
            "digest_last_run",
            "cert_digest_enabled",
            "cert_digest_recipients",
            "cert_digest_last_run",
            # default dashboard preset for new users
            "default_dashboard_widgets",
            # rack capacity levels
            "capacity_warn_pct",
            "capacity_critical_pct",
            # support coverage warning window (#421)
            "coverage_warning_days",
            # floor-plan cable lengths
            "cable_slack_pct",
            "cable_service_loop_mm",
            "cable_length_step_mm",
            "cable_standalone_height_mm",
            # cable ways in racks (api.cable_ways)
            "cable_ways_mode",
            # document file types on top of the built-in list (#545)
            "document_extra_extensions",
            "document_builtin_extensions",
            # stored device config retention (integrations.stored_configs)
            "config_retention_days",
            "config_retention_versions",
            # report cover page (api/reports/cover.py)
            "report_cover_style",
            "report_cover_horizon",
            "report_cover_wave",
            "report_cover_crest",
            "report_cover_image_set",
            "report_cover_image_type",
            "updated_at",
        ]
        read_only_fields = [
            "updated_at",
            "digest_last_run",
            "cert_digest_last_run",
            "report_cover_image_type",
        ]

    def get_smtp_password_set(self, obj) -> bool:
        return bool((obj.secrets or {}).get("password"))

    def get_report_cover_image_set(self, obj) -> bool:
        return bool(obj.report_cover_image)

    def get_document_builtin_extensions(self, obj) -> list[str]:
        from api.document_files import BUILTIN_EXTENSIONS

        return sorted(BUILTIN_EXTENSIONS)

    @staticmethod
    def _colour(value):
        from api.reports.cover import HEX

        if not HEX.match(value or ""):
            raise serializers.ValidationError("Enter a color such as #1f6feb.")
        return value.lower()

    def validate_report_cover_horizon(self, value):
        return self._colour(value)

    def validate_report_cover_wave(self, value):
        return self._colour(value)

    def validate_report_cover_crest(self, value):
        return self._colour(value)

    # Same allowlist as the deployment editor - a tenant must not be able to
    # store a field key the popover registry doesn't know.
    def validate_floorplan_popover_fields(self, value):
        from core.deployment import clean_popover_fields

        return clean_popover_fields(value)

    def validate_default_dashboard_widgets(self, value):
        if value and not isinstance(value, (list, dict)):
            raise serializers.ValidationError("Expected a list or a JSON object.")
        return value or []

    def validate_floorplan_popover_tile_overrides(self, value):
        from core.deployment import clean_popover_overrides

        return clean_popover_overrides(value)

    def validate_topology_card_fields(self, value):
        from core.deployment import validate_topology_card_list

        return None if value is None else validate_topology_card_list(value)

    def validate_topology_card_role_overrides(self, value):
        from core.deployment import validate_topology_card_overrides

        return validate_topology_card_overrides(value)

    def validate(self, attrs):
        from core.deployment import ask_one_timezone

        attrs = ask_one_timezone(super().validate(attrs))
        inst = self.instance
        require_smtp_password(inst, attrs)
        require_mail_server(inst, attrs)
        warn = attrs.get("capacity_warn_pct", getattr(inst, "capacity_warn_pct", 80))
        crit = attrs.get("capacity_critical_pct", getattr(inst, "capacity_critical_pct", 95))
        if warn >= crit:
            raise serializers.ValidationError(
                {"capacity_critical_pct": "Must be above the warning level."}
            )
        if attrs.get("report_cover_style") == "upload" and not (
            inst is not None and inst.report_cover_image
        ):
            raise serializers.ValidationError(
                {"report_cover_style": "Upload a cover image first."}
            )
        return attrs

    def validate_change_set_fields(self, value):
        from planning.approval_rules import FIELDS

        if value is None:
            return None
        if not isinstance(value, list) or set(map(str, value)) - set(FIELDS):
            raise serializers.ValidationError(f"Choose from: {', '.join(FIELDS)}.")
        return [f for f in FIELDS if f in value]

    def validate_document_extra_extensions(self, value):
        from api.document_files import clean_extra_extensions

        try:
            return clean_extra_extensions(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def validate_display_timezone(self, value):
        from core.deployment import clean_display_timezone

        return clean_display_timezone(value)

    def to_representation(self, instance):
        # Card lines read the way the topology-card endpoints read them: keys
        # the vocabulary lost are dropped, so a GET written straight back is
        # never refused by the strict write validation above.
        from core.deployment import clean_topology_card_overrides, topology_card_list

        data = super().to_representation(instance)
        # As it counts: a field the tenant never set has the server's default.
        data["device_field_visibility"] = DEVICE_FIELD_VISIBILITY_DEFAULTS | {
            k: bool(v) for k, v in (instance.device_field_visibility or {}).items()
            if k in DEVICE_FIELD_VISIBILITY_DEFAULTS}
        data["topology_card_fields"] = topology_card_list(instance.topology_card_fields)
        data["topology_card_role_overrides"] = clean_topology_card_overrides(
            instance.topology_card_role_overrides
        )
        return data

    def update(self, instance, validated_data):
        pw = validated_data.pop("smtp_password", None)
        if pw:
            secrets = dict(instance.secrets or {})
            secrets["password"] = pw
            instance.secrets = secrets
        # The old switch over the API. One read and sent back unchanged is no
        # wish to change either.
        both = validated_data.pop("override_ui", None)
        if both is not None and both != instance.override_ui:
            validated_data = {
                "override_human_ids": both, "override_device_fields": both, **validated_data}
        # Behind the old switch are the rules now: on makes the one it stood
        # for, off takes that one away.
        asks = validated_data.pop("change_sets_need_approval", None)
        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.save()
        if asks is not None and asks != instance.change_sets_need_approval:
            from planning.approval_rules import set_simple

            set_simple(instance.tenant, asks)
            instance.refresh_from_db()
        return instance


def _deployment_defaults() -> dict:
    """Non-secret deployment values of the overridable groups, for the UI's
    "inherit" summaries. Never includes secrets."""
    dep = DeploymentSettings.load()
    merged_fields = dict(DEVICE_FIELD_VISIBILITY_DEFAULTS)
    merged_fields.update({
        k: bool(v)
        for k, v in (dep.device_field_visibility or {}).items()
        if k in merged_fields
    })
    return {
        "email_enabled": dep.email_enabled,
        "smtp_host": dep.smtp_host,
        "smtp_port": dep.smtp_port,
        "smtp_security": dep.smtp_security,
        "smtp_username": dep.smtp_username,
        "email_from": dep.email_from,
        "links_to": public_url(),
        "device_field_visibility": merged_fields,
        "human_ids_enabled": dep.human_ids_enabled,
        "enhanced_site_separation": dep.enhanced_site_separation,
        "allow_site_settings": dep.allow_site_settings,
        "people_visibility": dep.people_visibility,
        "people_pages": dep.people_pages,
        "allow_site_editor_delegation": dep.allow_site_editor_delegation,
        "ldap_enabled": dep.ldap_enabled,
        "ldap_server_uri": dep.ldap_server_uri,
        "date_format": dep.date_format,
        "time_style": dep.time_style,
        # Resolved for the "inherit" summary - blank means the server default.
        "display_timezone": dep.display_timezone or settings.TIME_ZONE,
        "one_timezone": dep.one_timezone,
        "digest_enabled": dep.digest_enabled,
        "digest_frequency": dep.digest_frequency,
        "digest_weekday": dep.digest_weekday,
        "cert_digest_enabled": dep.cert_digest_enabled,
    }


def _tenant_or_403(request):
    from api.views import _get_active_tenant

    tenant = _get_active_tenant(request)
    if tenant is None:
        return None, Response({"detail": "Choose a tenant first."}, status=400)
    if not can_manage_admin(request.user, tenant):
        return None, Response({"detail": "Only tenant administrators can do this."}, status=403)
    return tenant, None


@extend_schema(
    methods=["GET"],
    summary="Get the active tenant's settings overrides (tenant-admin only)",
    tags=["tenant-settings"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description=(
            "Tenant settings fields plus a `deployment_defaults` object "
            "describing the inherited deployment values."
        ),
    ),
)
@extend_schema(
    methods=["PUT"],
    summary="Update the active tenant's settings overrides (tenant-admin only)",
    tags=["tenant-settings"],
    request=TenantSettingsSerializer,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description=(
            "Updated tenant settings fields plus a `deployment_defaults` object."
        ),
    ),
)
@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def tenant_settings(request):
    """The active tenant's settings overrides. Both verbs are tenant-admin-only
    (the payload carries SMTP configuration)."""
    tenant, err = _tenant_or_403(request)
    if err:
        return err
    obj = TenantSettings.for_tenant(tenant)
    if request.method == "PUT":
        ser = TenantSettingsSerializer(obj, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
    data = TenantSettingsSerializer(obj).data
    data["deployment_defaults"] = _deployment_defaults()
    return Response(data)


@extend_schema(
    methods=["GET"],
    summary="The active tenant's report cover image (tenant-admin only)",
    tags=["tenant-settings"],
    request=None,
    responses={(200, "image/*"): OpenApiTypes.BINARY, 404: OpenApiTypes.OBJECT},
)
@extend_schema(
    methods=["POST"],
    summary="Upload the active tenant's report cover image (tenant-admin only)",
    tags=["tenant-settings"],
    request={"multipart/form-data": {"type": "object", "properties": {
        "image": {"type": "string", "format": "binary"}}}},
    responses=OpenApiTypes.OBJECT,
)
@extend_schema(
    methods=["DELETE"],
    summary="Remove the active tenant's report cover image (tenant-admin only)",
    tags=["tenant-settings"],
    request=None,
    responses=OpenApiTypes.OBJECT,
)
@api_view(["GET", "POST", "DELETE"])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser])
def tenant_report_cover(request):
    """The image a PDF report's cover can show (``api/report_cover.py``):
    PNG, JPEG or SVG, at most 2 MB. A raster upload must be the image it
    claims to be; an SVG is rebuilt by the sanitiser and only the clean copy
    is kept. It is stored in the tenant's settings row - never under the
    unauthenticated media path - and ``GET`` serves it back to tenant admins
    for the Settings preview, sandboxed."""
    tenant, err = _tenant_or_403(request)
    if err:
        return err
    from api.reports.cover import MAX_IMAGE_BYTES, CoverImageRejected, clean_image

    obj = TenantSettings.for_tenant(tenant)
    if request.method == "GET":
        if not obj.report_cover_image:
            return Response({"detail": "No cover image."}, status=404)
        resp = HttpResponse(bytes(obj.report_cover_image), content_type=obj.report_cover_image_type)
        resp["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
        resp["X-Content-Type-Options"] = "nosniff"
        resp["Cache-Control"] = "private, no-cache"
        return resp
    if request.method == "DELETE":
        obj.report_cover_image = b""
        obj.report_cover_image_type = ""
        fields = ["report_cover_image", "report_cover_image_type", "updated_at"]
        if obj.report_cover_style == "upload":
            obj.report_cover_style = "waves"
            fields.append("report_cover_style")
        obj.save(update_fields=fields)
    else:
        upload = request.FILES.get("image")
        if not upload:
            return Response({"image": ["No image file provided."]}, status=400)
        if upload.size > MAX_IMAGE_BYTES:
            return Response({"image": ["The image is over 2 MB."]}, status=400)
        try:
            data, mime = clean_image(upload.read(MAX_IMAGE_BYTES + 1), upload.content_type)
        except CoverImageRejected as exc:
            return Response({"image": [str(exc)]}, status=400)
        obj.report_cover_image = data
        obj.report_cover_image_type = mime
        obj.save(update_fields=["report_cover_image", "report_cover_image_type", "updated_at"])
    data = TenantSettingsSerializer(obj).data
    data["deployment_defaults"] = _deployment_defaults()
    return Response(data)


@extend_schema(
    summary="Send a test email through the tenant's effective SMTP config",
    tags=["tenant-settings"],
    request=inline_serializer(
        name="TenantTestEmailRequest",
        fields={
            "to": serializers.EmailField(
                required=False,
                help_text="Recipient; defaults to the requester's email.",
            ),
        },
    ),
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Result: `{ok, to, via}` on success, `{ok: false, error}` on failure.",
    ),
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def tenant_test_email(request):
    """Send a test email through the tenant's EFFECTIVE SMTP config (its
    override when on, else the deployment relay). ``{"to": "..."}``."""
    tenant, err = _tenant_or_403(request)
    if err:
        return err
    from monitoring.notify import build_email_connection

    eff = effective_email(tenant)
    to = (request.data or {}).get("to") or request.user.email
    if not to:
        return Response({"ok": False, "error": "No recipient address."}, status=400)
    try:
        conn = build_email_connection(eff)
        send_test_mail(
            conn, eff.email_from, to, f"the email settings of {tenant.name}")
    except Exception as exc:  # noqa: BLE001 - surface the SMTP error to the admin
        from core.email import describe_smtp_error, smtp_error_text

        return Response(
            {"ok": False, "detail": describe_smtp_error(exc), "error": smtp_error_text(exc)},
            status=502,
        )
    return Response({
        "ok": True,
        "to": to,
        "via": "tenant" if getattr(eff, "tenant_id", None) else "deployment",
    })


@extend_schema(
    summary="Send the active tenant's monitoring digest now (tenant-admin only)",
    tags=["tenant-settings"],
    request=inline_serializer(
        name="TenantTestDigestRequest",
        fields={
            "to": serializers.CharField(
                required=False,
                help_text=(
                    "Recipient(s); falls back to configured digest recipients, "
                    "then the requester."
                ),
            ),
        },
    ),
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="`{ok: true}` on success, `{ok: false, error}` when there are no recipients.",
    ),
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def tenant_test_digest(request):
    """Send the active tenant's monitoring digest right now (tenant-admin only),
    ignoring the enabled flag and schedule. Goes to ``{"to": "..."}`` if given,
    else the configured digest recipients, else the requester."""
    tenant, err = _tenant_or_403(request)
    if err:
        return err
    from core.email import parse_recipients
    from monitoring.digest import send_tenant_digest

    to = text_of(request.data or {}, "to")
    recipients = parse_recipients(to) if to else None
    if not recipients and not request.user.email:
        recipients = None  # fall through to configured recipients
    ok = send_tenant_digest(
        tenant, force=True, recipients=recipients or ([request.user.email] if request.user.email else None)
    )
    if not ok:
        return Response(
            {"ok": False, "error": "No recipients. Add an email address."},
            status=400,
        )
    return Response({"ok": True})


@extend_schema(
    summary="Get the effective optional-device-field visibility for the active tenant",
    tags=["tenant-settings"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Map of optional device-field keys to their effective visibility booleans.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def device_fields_view(request):
    """The EFFECTIVE optional-device-field visibility for the active tenant -
    readable by any member (the device form needs it), unlike the
    deployment-default editor which is deployment-admin-only."""
    from api.views import _get_active_tenant

    tenant = _get_active_tenant(request)
    return Response(effective_device_fields(tenant))


@extend_schema(
    summary="Get the default prefix for new addresses from the user's home site",
    tags=["tenant-settings"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description=(
            "`{prefix: null}` when there is no single home-site default, else "
            "`{prefix: {id, cidr}, site: {id, name}}`."
        ),
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def my_default_prefix(request):
    """The prefix this user's site says new addresses should come from.

    "Staff assigned to a site" = the sites they can EDIT (``editable_sites``) -
    a read-only viewer of ten sites has no home site, so no default. Resolves
    only when they edit exactly ONE site AND that site sets a default; anything
    else is ambiguous, and guessing would be worse than leaving the picker
    empty. Returns ``{"prefix": null}`` in that case rather than 404, so the
    form can treat "no default" as a normal answer.
    """
    from api.models import Site
    from api.views import _get_active_tenant
    from auth_api.rbac import editable_sites

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"prefix": None})
    sites = editable_sites(request.user, tenant)
    # None = edits every site (admin) → no single home site to default from.
    if not sites or len(sites) != 1:
        return Response({"prefix": None})
    site = (
        Site.objects.filter(tenant=tenant, id=next(iter(sites)))
        .select_related("default_prefix")
        .first()
    )
    if site is None or site.default_prefix_id is None:
        return Response({"prefix": None})
    return Response(
        {
            "prefix": {
                "id": str(site.default_prefix_id),
                "cidr": site.default_prefix.cidr,
            },
            "site": {"id": str(site.id), "name": site.name},
        }
    )


@extend_schema(
    summary="Get the effective floor-plan popover config for the active tenant",
    tags=["tenant-settings"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Effective floor-plan popover configuration for the active tenant.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def floorplan_popover_view(request):
    """The EFFECTIVE floor-plan popover config for the active tenant - readable
    by any member, since the canvas needs it to render a popover at all."""
    from api.views import _get_active_tenant
    from core.effective_settings import effective_floorplan_popover

    tenant = _get_active_tenant(request)
    return Response(effective_floorplan_popover(tenant))


@extend_schema(
    methods=["GET"],
    summary="Get this tenant's floor-plan popover config (tenant-admin only)",
    tags=["tenant-settings"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description=(
            "`{override, popover_fields, tile_overrides, available, defaults, "
            "deployment_defaults}` describing this tenant's popover config."
        ),
    ),
)
@extend_schema(
    methods=["PUT"],
    summary="Update this tenant's floor-plan popover config (tenant-admin only)",
    tags=["tenant-settings"],
    request=inline_serializer(
        name="TenantFloorplanPopoverUpdateRequest",
        fields={
            "override": serializers.BooleanField(
                required=False,
                help_text="This tenant's own popover override switch.",
            ),
            "popover_fields": serializers.ListField(
                child=serializers.CharField(), required=False
            ),
            "tile_overrides": serializers.DictField(required=False),
        },
    ),
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Updated popover config (same shape as GET).",
    ),
)
@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def tenant_floorplan_popover(request):
    """THIS TENANT's popover config - tenant-admin gated.

    Mirrors the deployment editor's payload, plus `override` (this tenant's own
    switch, independent of the UI-policy group) and the read-only
    `deployment_defaults` so the UI can show what it would inherit.
    """
    from core.deployment import (
        FLOORPLAN_POPOVER_FIELD_DEFAULTS,
        FLOORPLAN_POPOVER_FIELDS,
        FloorplanPopoverSerializer,
        clean_popover_fields,
        clean_popover_overrides,
    )
    from core.models import DeploymentSettings

    tenant, err = _tenant_or_403(request)
    if err:
        return err
    obj = TenantSettings.for_tenant(tenant)

    if request.method == "PUT":
        if "override" in request.data:
            obj.override_floorplan_popover = bool(request.data["override"])
            obj.save(update_fields=["override_floorplan_popover", "updated_at"])
        ser = FloorplanPopoverSerializer(obj, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()

    dep = DeploymentSettings.load()
    return Response(
        {
            "override": obj.override_floorplan_popover,
            "popover_fields": clean_popover_fields(obj.floorplan_popover_fields)
            or list(FLOORPLAN_POPOVER_FIELD_DEFAULTS),
            "tile_overrides": clean_popover_overrides(
                obj.floorplan_popover_tile_overrides
            ),
            "available": list(FLOORPLAN_POPOVER_FIELDS),
            "defaults": list(FLOORPLAN_POPOVER_FIELD_DEFAULTS),
            "deployment_defaults": {
                "popover_fields": clean_popover_fields(dep.floorplan_popover_fields)
                or list(FLOORPLAN_POPOVER_FIELD_DEFAULTS),
                "tile_overrides": clean_popover_overrides(
                    dep.floorplan_popover_tile_overrides
                ),
            },
        }
    )


@extend_schema(
    summary="Get the effective topology card lines for the active tenant",
    tags=["tenant-settings"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description=(
            "`{fields, role_overrides, source, available, pills, defaults, "
            "max_fields}` - the card lines devices inherit in this tenant."
        ),
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def topology_card_view(request):
    """The EFFECTIVE topology card lines for the active tenant - readable by
    any member: the Diagram and the device form's "inherit" preview need it."""
    from api.views import _get_active_tenant
    from core.deployment import topology_card_vocabulary
    from core.effective_settings import effective_topology_card

    tenant = _get_active_tenant(request)
    return Response({**effective_topology_card(tenant), **topology_card_vocabulary()})


@extend_schema(
    methods=["GET"],
    summary="Get this tenant's topology card lines (tenant-admin only)",
    tags=["tenant-settings"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description=(
            "`{override, card_fields, is_default, role_overrides, available, "
            "pills, defaults, max_fields, deployment_defaults}`."
        ),
    ),
)
@extend_schema(
    methods=["PUT"],
    summary="Update this tenant's topology card lines (tenant-admin only)",
    tags=["tenant-settings"],
    request=inline_serializer(
        name="TenantTopologyCardUpdateRequest",
        fields={
            "override": serializers.BooleanField(
                required=False,
                help_text="This tenant's own card-lines override switch.",
            ),
            "card_fields": serializers.ListField(
                child=serializers.CharField(),
                required=False,
                allow_null=True,
                help_text="Global list; null = built-in default, [] = name only.",
            ),
            "role_overrides": serializers.DictField(
                required=False,
                help_text='{"role:<slug>": [...]}; absent inherits, [] = name only.',
            ),
        },
    ),
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Updated card-line config (same shape as GET).",
    ),
)
@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def tenant_topology_card(request):
    """THIS TENANT's topology card lines - tenant-admin gated.

    The deployment editor's payload plus `override` (this tenant's own
    switch) and the read-only `deployment_defaults` the tenant inherits
    while the switch is off.
    """
    from core.deployment import TopologyCardSerializer

    tenant, err = _tenant_or_403(request)
    if err:
        return err
    obj = TenantSettings.for_tenant(tenant)

    if request.method == "PUT":
        ser = TopologyCardSerializer(obj, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        extra = {}
        if "override" in request.data:
            try:
                extra["override"] = serializers.BooleanField().to_internal_value(
                    request.data["override"]
                )
            except serializers.ValidationError as exc:
                return Response({"override": exc.detail}, status=400)
        ser.save(**extra)

    dep = TopologyCardSerializer(DeploymentSettings.load()).data
    return Response(
        {
            "override": obj.override_topology_card,
            **TopologyCardSerializer(obj).data,
            "deployment_defaults": {
                "card_fields": dep["card_fields"],
                "is_default": dep["is_default"],
                "role_overrides": dep["role_overrides"],
            },
        }
    )


@extend_schema(
    methods=["GET"],
    summary="First-run onboarding state for the active tenant",
    tags=["tenant-settings"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="`{dismissed, has_sites}` - drives whether the setup wizard opens.",
    ),
)
@extend_schema(
    methods=["POST"],
    summary="Dismiss (complete/skip) the first-run wizard for the active tenant",
    tags=["tenant-settings"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT, description="`{dismissed: true}`."
    ),
)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def onboarding_state(request):
    """First-run wizard state - readable and dismissable by any tenant member
    (not just admins): the wizard only creates a member's own first objects and
    stores no secrets. GET returns ``{dismissed, has_sites}``; POST sets the
    per-tenant ``onboarding_dismissed`` flag so it never reopens."""
    from api.models import Site
    from api.views import _get_active_tenant

    tenant = _get_active_tenant(request)
    if tenant is None:
        return Response({"detail": "No active tenant."}, status=400)
    obj = TenantSettings.for_tenant(tenant)
    if request.method == "POST":
        if not obj.onboarding_dismissed:
            obj.onboarding_dismissed = True
            obj.save(update_fields=["onboarding_dismissed", "updated_at"])
        return Response({"dismissed": True})
    return Response({
        "dismissed": obj.onboarding_dismissed,
        "has_sites": Site.objects.filter(tenant=tenant).exists(),
    })
