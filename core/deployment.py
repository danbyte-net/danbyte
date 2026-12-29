"""Deployment-wide Email & Delivery settings - SPA JSON endpoints.

A singleton (``DeploymentSettings``) edited only by users with ``users.manage``.
The SMTP password is write-only and stored Fernet-encrypted; reads expose
``smtp_password_set`` (a boolean) instead of the secret.
"""
from __future__ import annotations

import re

from django.conf import settings
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiResponse,
    extend_schema,
    inline_serializer,
)
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes, permission_classes
from rest_framework.parsers import FormParser, MultiPartParser
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from auth_api.permissions import can_manage_deployment

from .email import send_test_mail
from .models import DeploymentSettings
from .public_url import public_url
from .stored_secret import require_again, require_mail_server, require_smtp_password


def ask_one_timezone(attrs: dict) -> dict:
    """A zone sent without ``one_timezone`` is for everybody: what the field
    meant before there was a choice, so older scripts still do that."""
    if attrs.get("display_timezone") and "one_timezone" not in attrs:
        attrs["one_timezone"] = True
    return attrs


def clean_display_timezone(value: str) -> str:
    """Validate an IANA timezone name, canonicalising legacy ones. Blank =
    inherit (server / deployment). Shared by the deployment and tenant
    settings serializers."""
    from .timezones import resolve_timezone

    canonical = resolve_timezone(value)
    if canonical is None:
        raise serializers.ValidationError(
            f"'{(value or '').strip()}' is not a valid IANA timezone "
            "(e.g. Europe/Copenhagen)."
        )
    return canonical


def clean_vector_url(value: str) -> str:
    """One https TileJSON or style URL with a host, no credentials and no
    tile placeholders; blank stays blank (the default source)."""
    from urllib.parse import urlsplit

    value = (value or "").strip()
    if not value:
        return ""
    try:
        parts = urlsplit(value)
        parts.port  # noqa: B018 - raises on a port that is not a number
    except ValueError:
        raise serializers.ValidationError("Not a valid URL.") from None
    if parts.scheme != "https":
        raise serializers.ValidationError("Vector source URL must be https://.")
    if not parts.hostname or parts.username or parts.password:
        raise serializers.ValidationError(
            "Give a host, without a user name or password in the URL."
        )
    if re.search(r"[{}<>\"'\\\s]", value):
        raise serializers.ValidationError(
            "One TileJSON or style URL, without {z}/{x}/{y} placeholders "
            "(e.g. https://tiles.example.com/shortbread/tilejson.json)."
        )
    return value


class DeploymentSettingsSerializer(serializers.ModelSerializer):
    # Write-only secret; never serialised back. A blank value on update leaves
    # the stored password untouched (so the form needn't re-enter it).
    smtp_password = serializers.CharField(
        write_only=True, required=False, allow_blank=True, trim_whitespace=False
    )
    smtp_password_set = serializers.SerializerMethodField()
    # Release-repo token for private update repos (write-only, in `secrets`).
    release_repo_token = serializers.CharField(
        write_only=True, required=False, allow_blank=True, trim_whitespace=False
    )
    release_repo_token_set = serializers.SerializerMethodField()
    # Vault token for the secret store (write-only, in `secrets`).
    vault_token = serializers.CharField(
        write_only=True, required=False, allow_blank=True, trim_whitespace=False
    )
    vault_token_set = serializers.SerializerMethodField()
    # DANBYTE_TERMINAL_ALLOWED on the server forbids the terminal.
    ssh_terminal_locked = serializers.SerializerMethodField()

    def get_ssh_terminal_locked(self, obj) -> bool:
        return not settings.TERMINAL_ALLOWED

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["ssh_terminal_enabled"] = instance.terminal_on
        return data

    def validate_ssh_terminal_enabled(self, value):
        """Forbidden on the server: nobody turns it on. Off is what the page
        was shown, so sending that back keeps what is stored."""
        if settings.TERMINAL_ALLOWED:
            return value
        if value:
            raise serializers.ValidationError("Turned off on the server (.env).")
        return self.instance.ssh_terminal_enabled if self.instance else False

    #: What a scheduled drift check starts, in every tenant.
    config_drift_targets = serializers.SerializerMethodField()

    def get_config_drift_targets(self, obj) -> list[dict]:
        from integrations.dispatch_drift import drift_targets

        return [{"id": str(t.pk), "name": t.name, "tenant": t.tenant.name}
                for t in drift_targets()]

    def validate_upgrade_backups_keep(self, value):
        # The run that just finished prunes with this number, so 0 would
        # delete the backup the upgrade had just made.
        if value < 1:
            raise serializers.ValidationError(
                "Keep at least 1 backup."
            )
        return value

    def validate_changelog_detail(self, value):
        user = getattr(self.context.get("request"), "user", None)
        if (self.instance is None or value != self.instance.changelog_detail) and not getattr(
                user, "is_superuser", False):
            raise serializers.ValidationError("Only a superuser can change this.")
        return value

    # Key Vault app-registration secret for the secret store (write-only).
    azure_client_secret = serializers.CharField(
        write_only=True, required=False, allow_blank=True, trim_whitespace=False
    )
    azure_client_secret_set = serializers.SerializerMethodField()
    # Absolute URL of the custom favicon (read-only); null = the Danbyte
    # default. Uploaded via the dedicated multipart endpoint below.
    favicon_url = serializers.SerializerMethodField()
    # Same shape for the login-page logo.
    login_logo_url = serializers.SerializerMethodField()
    # Where links in messages lead now; "" = they go out without links.
    links_to = serializers.SerializerMethodField()
    # The address the asking administrator's browser uses, to confirm with one
    # press; "" once one is set or when it can't be trusted (core.public_url).
    address_proposed = serializers.SerializerMethodField()

    class Meta:
        model = DeploymentSettings
        fields = [
            "session_idle_timeout_minutes",
            "email_enabled",
            "smtp_host",
            "smtp_port",
            "smtp_security",
            "smtp_username",
            "smtp_password",
            "smtp_password_set",
            "email_from",
            "public_base_url",
            "links_to",
            "address_proposed",
            "webhook_timeout",
            "outbound_proxy",
            "deployment_name",
            "changelog_retention_days",
            "access_log_retention_days",
            "changelog_detail",
            "routine_log_retention_days",
            "upgrade_backups_keep",
            "log_retention_days",
            "favicon_url",
            "login_logo_url",
            "ssrf_allowlist",
            "secrets_provider",
            "vault_addr",
            "vault_mount",
            "vault_verify_tls",
            "vault_allow_http",
            "vault_token",
            "vault_token_set",
            "azure_vault_url",
            "azure_directory_id",
            "azure_client_id",
            "azure_authority",
            "azure_client_secret",
            "azure_client_secret_set",
            "map_tile_url",
            "map_tile_attribution",
            "map_satellite_url",
            "map_satellite_attribution",
            "map_basemap",
            "map_vector_url",
            "map_vector_attribution",
            "map_label_language",
            "default_theme",
            "default_menu_style",
            "default_menu_spacing",
            "enhanced_site_separation",
            "people_visibility",
            "people_pages",
            "show_last_seen",
            "allow_site_settings",
            "allow_site_editor_delegation",
            "config_drift_enabled",
            "config_drift_interval_minutes",
            "config_drift_last_run",
            "config_drift_targets",
            "ssh_terminal_enabled",
            "ssh_terminal_locked",
            "ssh_terminal_per_person",
            "ssh_terminal_total",
            "ssh_terminal_idle_minutes",
            "ssh_terminal_max_minutes",
            "ssh_terminal_keep_minutes",
            "tokens_may_read_secrets",
            "personal_logins",
            "personal_login_max_age_days",
            "personal_login_show_own",
            "hide_local_login",
            "digest_enabled",
            "digest_frequency",
            "digest_weekday",
            "digest_recipients",
            "cert_digest_enabled",
            "cert_digest_recipients",
            "human_ids_enabled",
            "faceplate_mark_connected_lit",
            "faceplate_group_labels",
            "faceplate_port_labels",
            "faceplate_port_label_color",
            "port_count_virtual",
            "date_format",
            "time_style",
            "display_timezone",
            "one_timezone",
            "release_repo_url",
            "release_repo_token",
            "release_repo_token_set",
            "disable_update_check",
            "hide_update_badge",
            "auto_update_enabled",
            "update_channel",
            "update_window_days",
            "update_window_start",
            "update_window_end",
            "upgrade_notes_done",
            "whats_new_enabled",
            "updated_at",
        ]
        read_only_fields = ["updated_at", "config_drift_last_run", "config_drift_targets",
                        "favicon_url",
                        "links_to", "address_proposed",
                        "login_logo_url", "upgrade_notes_done", "ssh_terminal_locked"]

    def get_links_to(self, obj) -> str:
        return public_url()

    def get_address_proposed(self, obj) -> str:
        from .public_url import proposed

        return proposed(self.context.get("request"))

    def validate_public_base_url(self, value):
        """Refuse what no link can be put on. The page sends the whole form
        back, so one stored before this rule stays until somebody edits it."""
        from .public_url import clean

        if self.instance is not None and value == self.instance.public_base_url:
            return value
        try:
            return clean(value)
        except ValueError as exc:
            raise serializers.ValidationError(str(exc)) from None

    # Same-origin paths: an absolute URL built from the request loses a
    # non-443 port behind nginx (#557).
    def get_favicon_url(self, obj) -> str | None:
        return obj.favicon.url if obj.favicon else None

    def get_login_logo_url(self, obj) -> str | None:
        return obj.login_logo.url if obj.login_logo else None

    def validate_ssrf_allowlist(self, value):
        """Each entry must parse as an address/CIDR - a typo that silently
        never matches would look like the setting is broken."""
        import ipaddress

        if not isinstance(value, list):
            raise serializers.ValidationError("Enter a list of addresses.")
        cleaned = []
        for entry in value:
            entry = str(entry).strip()
            if not entry:
                continue
            try:
                ipaddress.ip_network(entry, strict=False)
            except ValueError:
                raise serializers.ValidationError(
                    f"'{entry}' is not a valid address or CIDR "
                    "(e.g. 10.0.0.100 or 10.0.0.0/24)."
                )
            cleaned.append(entry)
        return cleaned

    def validate_map_tile_url(self, value):
        """Blank = OSM default. Otherwise it must be an https template with
        the {z}/{x}/{y} placeholders a raster tile layer needs."""
        value = (value or "").strip()
        if not value:
            return ""
        if not value.startswith("https://"):
            raise serializers.ValidationError("The tile URL must start with https://.")
        for ph in ("{z}", "{x}", "{y}"):
            if ph not in value:
                raise serializers.ValidationError(
                    "Tile URL must contain the {z}, {x} and {y} placeholders "
                    "(e.g. https://tiles.example.com/{z}/{x}/{y}.png)."
                )
        return value

    def validate_map_satellite_url(self, value):
        return self.validate_map_tile_url(value)

    def validate_map_vector_url(self, value):
        """Blank = the OSMF Shortbread tiles. Otherwise one https URL of a
        TileJSON or a MapLibre style. The browser fetches it, not the server,
        so the SSRF guard is not the rule here; scheme and host are (#467)."""
        return clean_vector_url(value)

    def validate_show_last_seen(self, value):
        user = getattr(self.context.get("request"), "user", None)
        if self.instance is not None and value != self.instance.show_last_seen and not (
                getattr(user, "is_superuser", False)):
            raise serializers.ValidationError("Only a superuser may change this.")
        return value

    def _whole_window(self, attrs):
        """A start without an end would be ignored (core.auto_upgrade), and
        updates would run at any time."""
        names = ("update_window_start", "update_window_end")
        if not any(n in attrs for n in names):
            return
        given = [attrs.get(n, getattr(self.instance, n, "")) or "" for n in names]
        start, end = (v.strip() for v in given)
        if start and not end:
            raise serializers.ValidationError({names[1]: "Fill in an end too."})
        if end and not start:
            raise serializers.ValidationError({names[0]: "Fill in a start too."})

    def validate(self, attrs):
        attrs = ask_one_timezone(super().validate(attrs))
        require_smtp_password(self.instance, attrs)
        require_mail_server(self.instance, attrs)
        self._whole_window(attrs)
        stored = (self.instance.secrets or {}) if self.instance else {}
        # The release token only ever goes to api.github.com, whatever the
        # repository says; these two go to the address beside them.
        require_again(
            "vault_token", self.instance, attrs, given=attrs.get("vault_token"),
            stored=stored.get("vault_token"), urls=("vault_addr",), checks=("vault_verify_tls",),
        )
        require_again(
            "azure_client_secret", self.instance, attrs,
            given=attrs.get("azure_client_secret"),
            stored=stored.get("azure_client_secret"),
            urls=("azure_authority", "azure_vault_url"),
        )
        if "vault_addr" in attrs or "vault_allow_http" in attrs:
            from monitoring.secret_store_vault import vault_addr_problem

            inst = self.instance
            addr = attrs.get("vault_addr", getattr(inst, "vault_addr", "") or "")
            allow = attrs.get("vault_allow_http", getattr(inst, "vault_allow_http", False))
            addr = (addr or "").strip()
            if addr:
                problem = vault_addr_problem(addr, allow_http=bool(allow))
                if problem:
                    raise serializers.ValidationError({"vault_addr": problem})
        return attrs

    def validate_azure_vault_url(self, value):
        """Blank = not configured. Otherwise https only: the bearer token and
        the secret values travel to it (#512)."""
        from .entra import https_url_problem

        value = (value or "").strip()
        if value:
            problem = https_url_problem(value, "Key Vault URL")
            if problem:
                raise serializers.ValidationError(problem)
        return value

    def validate_azure_authority(self, value):
        """Blank = the public cloud. Otherwise https only: the client secret
        is posted to it (#512)."""
        from .entra import https_url_problem

        value = (value or "").strip()
        if value:
            problem = https_url_problem(value, "Sign-in endpoint")
            if problem:
                raise serializers.ValidationError(problem)
        return value

    def validate_display_timezone(self, value):
        return clean_display_timezone(value)

    def validate_secrets_provider(self, value):
        value = (value or "").strip()
        if not value:
            return ""
        from monitoring.secret_store import secret_store_kinds

        if value not in secret_store_kinds():
            raise serializers.ValidationError(
                f"Unknown secret store '{value}'. Registered: "
                + ", ".join(sorted(secret_store_kinds()))
            )
        return value

    def get_smtp_password_set(self, obj) -> bool:
        return bool((obj.secrets or {}).get("password"))

    def get_release_repo_token_set(self, obj) -> bool:
        return bool((obj.secrets or {}).get("release_repo_token"))

    def get_vault_token_set(self, obj) -> bool:
        return bool((obj.secrets or {}).get("vault_token"))

    def get_azure_client_secret_set(self, obj) -> bool:
        return bool((obj.secrets or {}).get("azure_client_secret"))

    def update(self, instance, validated_data):
        secrets = dict(instance.secrets or {})
        pw = validated_data.pop("smtp_password", None)
        if pw:
            secrets["password"] = pw
        tok = validated_data.pop("release_repo_token", None)
        if tok:
            secrets["release_repo_token"] = tok
        vtok = validated_data.pop("vault_token", None)
        if vtok:
            secrets["vault_token"] = vtok
        akey = validated_data.pop("azure_client_secret", None)
        if akey:
            secrets["azure_client_secret"] = akey
        instance.secrets = secrets
        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.save()
        return instance


def _require_manage(request):
    # Deployment-wide settings: a tenant-narrowed admin grant does NOT pass -
    # only superusers / global users.manage / unscoped user-change grants.
    # Tenant admins get /api/tenant-settings/ instead.
    return can_manage_deployment(request.user)


@extend_schema(
    summary="List the secret-store providers the Security card can offer",
    tags=["deployment"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Registered providers: kind, label, description, and the "
        "settings fields each one needs (text | password | checkbox); plus "
        "monitoring_keys, how many MONITORING_SECRET_KEY entries are configured; "
        "and secret_counts, how many managed secrets each store holds.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def secret_store_providers_view(request):
    if not _require_manage(request):
        return Response({"detail": "Only administrators can do this."}, status=403)
    from django.core.exceptions import ImproperlyConfigured

    from monitoring.secret_store import secret_store_providers
    from monitoring.secrets import monitoring_keys

    # How many MONITORING_SECRET_KEY entries are configured (#493) - a count
    # only, never a key, so an operator can see a rotation is in progress.
    try:
        key_count = len(monitoring_keys())
    except ImproperlyConfigured:
        key_count = 0
    from monitoring.secret_refs import secret_counts

    return Response({
        "providers": [p.payload() for p in secret_store_providers()],
        "monitoring_keys": key_count,
        # How many managed secrets each store holds (#511) - counts only, so
        # the card can warn before a switch leaves them in the old store.
        "secret_counts": secret_counts(),
    })


@extend_schema(
    methods=["GET"],
    summary="Read deployment-wide Email & Delivery settings",
    tags=["deployment"],
    request=None,
    responses=DeploymentSettingsSerializer,
)
@extend_schema(
    methods=["PUT"],
    summary="Update deployment-wide Email & Delivery settings",
    tags=["deployment"],
    request=DeploymentSettingsSerializer,
    responses=DeploymentSettingsSerializer,
)
@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def deployment_settings(request):
    if not _require_manage(request):
        return Response({"detail": "Only administrators can do this."}, status=403)
    obj = DeploymentSettings.load()
    ctx = {"request": request}
    if request.method == "PUT":
        ser = DeploymentSettingsSerializer(
            obj, data=request.data, partial=True, context=ctx)
        ser.is_valid(raise_exception=True)
        # Another store gets every login that is kept from now on.
        if obj.secrets_provider and any(
                f in ser.validated_data and ser.validated_data[f] != getattr(obj, f)
                for f in ("secrets_provider", "vault_addr", "vault_mount", "vault_verify_tls",
                          "azure_vault_url", "azure_authority")):
            from .secret_routes import decides

            decides(request, "keep secrets in another store")
        ser.save()
        # A changed idle timeout must take effect promptly, not after the cache
        # TTL - drop the cached value so the next request re-reads it.
        from core.middleware import clear_idle_timeout_cache

        clear_idle_timeout_cache()
        return Response(DeploymentSettingsSerializer(obj, context=ctx).data)
    return Response(DeploymentSettingsSerializer(obj, context=ctx).data)


@extend_schema(
    methods=["POST"],
    summary="Sign out every browser session (force re-login for all users)",
    tags=["deployment"],
    request=None,
    responses=inline_serializer(
        name="EndAllSessionsResult", fields={"ended": serializers.IntegerField()}
    ),
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def deployment_end_all_sessions(request):
    """Delete all active sessions - an emergency "log everyone out" switch (e.g.
    after a suspected compromise or a permissions overhaul). This signs out the
    caller too. API tokens are unaffected. Deployment admins only."""
    if not _require_manage(request):
        return Response({"detail": "Only administrators can do this."}, status=403)
    from django.contrib.sessions.models import Session

    count = Session.objects.count()
    Session.objects.all().delete()
    # Flush the caller's own session too. Without this, SessionMiddleware
    # re-saves it at response time (the idle-timeout middleware marks it
    # modified), resurrecting the very session we just deleted - so the admin
    # who hit this button would stay logged in.
    request.session.flush()
    return Response({"ended": count})


# Upload cap - a favicon is tiny; anything larger is a mistake or abuse.
FAVICON_MAX_BYTES = 1024 * 1024
FAVICON_MAX_DIM = 1024
LOGO_MAX_BYTES = 2 * 1024 * 1024
LOGO_MAX_DIM = 2400


@extend_schema(
    methods=["POST"],
    summary="Upload the custom browser-tab favicon",
    tags=["deployment"],
    request=inline_serializer(
        name="DeploymentFaviconUpload",
        fields={"favicon": serializers.ImageField()},
    ),
    responses=DeploymentSettingsSerializer,
)
@extend_schema(
    methods=["DELETE"],
    summary="Clear the custom browser-tab favicon",
    tags=["deployment"],
    request=None,
    responses=DeploymentSettingsSerializer,
)
@api_view(["POST", "DELETE"])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser])
def deployment_favicon(request):
    """Set (POST multipart ``favicon``) or clear (DELETE) the custom browser-tab
    icon. Deployment-wide branding, so ``users.manage`` only. Rejects anything
    Pillow can't open as a raster image - which also rules out SVG, keeping a
    script-carrying SVG off the same-origin media path."""
    if not _require_manage(request):
        return Response({"detail": "Only administrators can do this."}, status=403)
    obj = DeploymentSettings.load()
    ctx = {"request": request}

    if request.method == "DELETE":
        if obj.favicon:
            obj.favicon.delete(save=False)
            obj.favicon = None
            obj.save(update_fields=["favicon", "updated_at"])
        return Response(DeploymentSettingsSerializer(obj, context=ctx).data)

    upload = request.FILES.get("favicon")
    if not upload:
        return Response({"detail": "No favicon file provided."}, status=400)
    if upload.size > FAVICON_MAX_BYTES:
        return Response(
            {"detail": "The icon is too large. At most 1 MB."}, status=400
        )
    # Validate it's a real raster image (also rejects SVG - Pillow can't open
    # it - so no active content lands on the media origin).
    try:
        from PIL import Image

        image = Image.open(upload)
        image.verify()
        if max(image.size) > FAVICON_MAX_DIM:
            return Response(
                {"detail": f"The icon is too large. At most {FAVICON_MAX_DIM} px."},
                status=400,
            )
    except Exception:
        return Response(
            {"detail": "Not a valid image. Use a PNG or ICO file."}, status=400
        )
    upload.seek(0)

    if obj.favicon:
        obj.favicon.delete(save=False)
    obj.favicon = upload
    obj.save(update_fields=["favicon", "updated_at"])
    return Response(DeploymentSettingsSerializer(obj, context=ctx).data)


@extend_schema(
    methods=["POST"],
    summary="Set the login-page logo",
    tags=["deployment"],
    request={"multipart/form-data": {"type": "object", "properties": {
        "logo": {"type": "string", "format": "binary"}}}},
    responses=DeploymentSettingsSerializer,
)
@extend_schema(
    methods=["DELETE"],
    summary="Clear the login-page logo",
    tags=["deployment"],
    request=None,
    responses=DeploymentSettingsSerializer,
)
@api_view(["POST", "DELETE"])
@permission_classes([IsAuthenticated])
@parser_classes([MultiPartParser, FormParser])
def deployment_logo(request):
    """Set (POST multipart ``logo``) or clear (DELETE) the login-page logo.
    Same rules as the favicon: users.manage only, raster images only (no
    SVG on the same-origin media path), just roomier size limits for a wide
    wordmark."""
    if not _require_manage(request):
        return Response({"detail": "Only administrators can do this."}, status=403)
    obj = DeploymentSettings.load()
    ctx = {"request": request}

    if request.method == "DELETE":
        if obj.login_logo:
            obj.login_logo.delete(save=False)
            obj.login_logo = None
            obj.save(update_fields=["login_logo", "updated_at"])
        return Response(DeploymentSettingsSerializer(obj, context=ctx).data)

    upload = request.FILES.get("logo")
    if not upload:
        return Response({"detail": "No logo file provided."}, status=400)
    if upload.size > LOGO_MAX_BYTES:
        return Response({"detail": "The logo is too large. At most 2 MB."}, status=400)
    try:
        from PIL import Image

        image = Image.open(upload)
        image.verify()
        if max(image.size) > LOGO_MAX_DIM:
            return Response(
                {"detail": f"The logo is too large. At most {LOGO_MAX_DIM} px."},
                status=400,
            )
    except Exception:
        return Response(
            {"detail": "Not a valid image. Use a PNG file."}, status=400
        )
    upload.seek(0)

    if obj.login_logo:
        obj.login_logo.delete(save=False)
    obj.login_logo = upload
    obj.save(update_fields=["login_logo", "updated_at"])
    return Response(DeploymentSettingsSerializer(obj, context=ctx).data)


# ── optional built-in device fields - admin-controlled visibility ────────
# Server-side defaults applied when a key is absent from the stored dict.
DEVICE_FIELD_VISIBILITY_DEFAULTS = {
    "comments": True,
    "location": True,
    "cluster": False,
    "airflow": False,
    # A device's own cooling method (#434). Off by default like airflow: the
    # type's method is what most estates set, and racks check it either way.
    "cooling_method": False,
    # The site map is a first-class surface - coordinates default to visible
    # so a device can be placed without a settings hunt. (Deployments that
    # stored an explicit False keep their choice; stored values win.)
    "latitude": True,
    "longitude": True,
}


# ── floor-plan tile popover ─────────────────────────────────────────────────
# The field vocabulary the popover can render. Must stay in step with the
# registry in frontend/src/components/floorplan/tile-popover.tsx - this list is
# what the settings UI offers and what the API will persist.
#
# Custom fields are NOT listed: they're user-defined, so they're accepted
# generically as `cf_<key>` (see CF_FIELD_RE). Hard-coding them here would
# violate the zero-pre-filled-data rule.
FLOORPLAN_POPOVER_FIELDS = [
    # ── the tile itself ──
    "name",
    "type",
    "status",
    "linked",
    "position",
    "size",
    "orientation",
    "mounting",
    "color",
    "fov",
    "plan",
    "created",
    "updated",
    # ── live state (already polled; no fetch) ──
    "utilization",
    "power",
    "cooling",
    "weight",
    "device_count",
    "rail_count",
    "check",
    # ── rack capacity, from the plan's racks (/api/racks/?floor_plan=…&include=
    # ports) - fetched once for the plan when on, never part of the 30 s poll ──
    "ports",
    # ── the linked rack/device (lazily fetched when one of these is on) ──
    "linked_status",
    "linked_role",
    "linked_site",
    "linked_description",
    "linked_tags",
    "linked_numid",
    "linked_primary_ip",
    "linked_serial",
    "linked_asset_tag",
    # A picture of the box, for device-linked tiles (#102). Off by default:
    # it fetches the device's ports, and the default popover is fetch-free.
    "faceplate",
]

# Custom fields ride a generic `cf_<key>` convention rather than being enumerated
# - the key set is whatever the tenant defined.
CF_FIELD_RE = re.compile(r"^cf_[A-Za-z0-9_-]{1,64}$")

# Scope keys for per-type overrides: "tt:<tile-type-slug>" / "role:<role-slug>".
# A tile carries a tile_type XOR a role_type, so one namespace each. A scope that
# is ABSENT inherits the global list.
SCOPE_KEY_RE = re.compile(r"^(tt|role):[a-z0-9-]{1,100}$")

# Shown when nothing is configured.
FLOORPLAN_POPOVER_FIELD_DEFAULTS = [
    "name",
    "type",
    "status",
    "linked",
    "mounting",
    "utilization",
    "position",
    "size",
    "faceplate",
]

# ─── topology card lines ──────────────────────────────────────────────────
# What a device card on the topology Diagram shows under its bold name, one
# line per key in order. `status` and `monitor` are not lines: they draw the
# pill in the card's top-left corner. Custom fields ride `cf_<key>`.
TOPOLOGY_CARD_FIELDS = [
    "status",  # lifecycle status pill
    "monitor",  # monitoring pill, only while down or degraded
    "primary_ip",
    "secondary_ip",
    "oob_ip",
    "loopback",  # addresses whose IP role is `loopback`
    "serial",
    "asset_tag",
    "device_type",
    "manufacturer",
    "platform",
    "software_version",
    "warranty_end",
    "role",
    "description",
    "cluster",  # printed only while the cluster device field is shown
    "virtual_chassis",  # the stack's name and the member's position
    "region",  # the site's region
    "site",
    "location",
    "room",
    "rack",
    "cabinet",  # and the DIN rail
    "tags",
]
TOPOLOGY_CARD_PILLS = ("status", "monitor")
# Shown when nothing is configured: the monitoring pill, IP, Loopback, Serial.
TOPOLOGY_CARD_FIELD_DEFAULTS = ["monitor", "primary_ip", "loopback", "serial"]
TOPOLOGY_CARD_MAX_FIELDS = 8
# Per-role lists are keyed "role:<slug>". DeviceRole.slug is a
# SlugField(max_length=128), so underscores and capitals are legal - the
# floor-plan SCOPE_KEY_RE would silently drop those roles.
TOPOLOGY_CARD_SCOPE_RE = re.compile(r"^role:[-a-zA-Z0-9_]{1,128}$")
TOPOLOGY_CARD_MAX_SCOPES = 500


class DeviceFieldVisibilitySerializer(serializers.Serializer):
    """Exposes the optional device-field visibility booleans
    (``DEVICE_FIELD_VISIBILITY_DEFAULTS``).

    On read, stored values are merged over the documented defaults. On write,
    only the known keys are persisted back to ``device_field_visibility``;
    unknown keys are ignored.
    """

    comments = serializers.BooleanField(required=False)
    location = serializers.BooleanField(required=False)
    cluster = serializers.BooleanField(required=False)
    airflow = serializers.BooleanField(required=False)
    cooling_method = serializers.BooleanField(required=False)
    latitude = serializers.BooleanField(required=False)
    longitude = serializers.BooleanField(required=False)

    def to_representation(self, instance):
        stored = instance.device_field_visibility or {}
        return {
            key: bool(stored.get(key, default))
            for key, default in DEVICE_FIELD_VISIBILITY_DEFAULTS.items()
        }

    def update(self, instance, validated_data):
        merged = dict(DEVICE_FIELD_VISIBILITY_DEFAULTS)
        merged.update(instance.device_field_visibility or {})
        for key in DEVICE_FIELD_VISIBILITY_DEFAULTS:
            if key in validated_data:
                merged[key] = bool(validated_data[key])
        # Persist only the known keys (strips any previously-stored junk too).
        instance.device_field_visibility = {
            key: merged[key] for key in DEVICE_FIELD_VISIBILITY_DEFAULTS
        }
        instance.save(update_fields=["device_field_visibility", "updated_at"])
        return instance


#: The groups a tenant can hold values of its own for: name in the answer →
#: the switch on TenantSettings.
OWN_VALUES = {
    "email": "override_email",
    "human_ids": "override_human_ids",
    "device_fields": "override_device_fields",
    "sharing": "override_sharing",
    "separation": "override_separation",
    "datetime": "override_datetime",
    "floorplan_popover": "override_floorplan_popover",
    "topology_card": "override_topology_card",
    "digest": "override_digest",
}


@extend_schema(
    summary="Which tenants have values of their own",
    description="Per group of settings, the names of the tenants that do not "
                "follow the deployment's value.",
    tags=["deployment"],
    request=None,
    responses=inline_serializer(
        name="TenantsWithOwnValues",
        fields={k: serializers.ListField(child=serializers.CharField()) for k in OWN_VALUES},
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def tenants_with_own_values(request):
    if not _require_manage(request):
        return Response({"detail": "users.manage required."}, status=403)
    from .models import TenantSettings

    out: dict[str, list[str]] = {k: [] for k in OWN_VALUES}
    for row in TenantSettings.objects.order_by("tenant__name").values(
            "tenant__name", *OWN_VALUES.values()):
        for group, switch in OWN_VALUES.items():
            if row[switch]:
                out[group].append(row["tenant__name"])
    return Response(out)


@extend_schema(
    methods=["GET"],
    summary="Read optional device-field visibility toggles",
    tags=["deployment"],
    request=None,
    responses=DeviceFieldVisibilitySerializer,
)
@extend_schema(
    methods=["PUT"],
    summary="Update optional device-field visibility toggles",
    tags=["deployment"],
    request=DeviceFieldVisibilitySerializer,
    responses=DeviceFieldVisibilitySerializer,
)
@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def device_field_visibility(request):
    if not _require_manage(request):
        return Response({"detail": "Only administrators can do this."}, status=403)
    obj = DeploymentSettings.load()
    if request.method == "PUT":
        ser = DeviceFieldVisibilitySerializer(obj, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
        return Response(DeviceFieldVisibilitySerializer(obj).data)
    return Response(DeviceFieldVisibilitySerializer(obj).data)


def clean_field_list(value, known, *, limit=None) -> list:
    """Keep only usable field keys, in the given order, deduped.

    A key is usable if it's in the ``known`` vocabulary OR is a `cf_<key>`
    custom field. Custom fields are matched by shape, not by an enumerated list
    - the tenant defines them, so anything else would mean shipping their data.
    ``limit`` caps the length, keeping the first keys.
    """
    if not isinstance(value, list):
        return []
    known = set(known)
    out = list(
        dict.fromkeys(
            k
            for k in value
            if isinstance(k, str) and (k in known or CF_FIELD_RE.match(k))
        )
    )
    return out if limit is None else out[:limit]


def clean_scope_overrides(
    value,
    known,
    *,
    scope_re=SCOPE_KEY_RE,
    allow_empty=False,
    limit=None,
    max_scopes=None,
) -> dict:
    """Per-scope field lists, keyed by whatever ``scope_re`` accepts.

    Drops scope keys that don't match and lists that clean to nothing - an
    absent scope inherits the global list. With ``allow_empty`` a list that was
    stored empty on purpose survives as "name only"; a list whose keys were all
    unknown still inherits, so a key leaving the vocabulary never silently
    turns into "show nothing".
    """
    if not isinstance(value, dict):
        return {}
    out = {}
    for scope, fields in value.items():
        if max_scopes is not None and len(out) >= max_scopes:
            break
        scope = str(scope)
        if not scope_re.match(scope):
            continue
        cleaned = clean_field_list(fields, known, limit=limit)
        if cleaned or (allow_empty and isinstance(fields, list) and not fields):
            out[scope] = cleaned
    return out


def clean_popover_fields(value) -> list:
    """The floor-plan popover vocabulary through :func:`clean_field_list`."""
    return clean_field_list(value, FLOORPLAN_POPOVER_FIELDS)


def clean_popover_overrides(value) -> dict:
    """Per-scope popover lists, keyed "tt:<slug>" / "role:<slug>".

    Drops unknown scope shapes and empty lists - an absent scope inherits the
    global list, so storing an empty one would be a silent "show nothing".
    """
    return clean_scope_overrides(value, FLOORPLAN_POPOVER_FIELDS)


class FloorplanPopoverSerializer(serializers.Serializer):
    """The floor-plan tile popover config.

    ``popover_fields`` is the global ordered list; ``tile_overrides`` maps a
    tile-type slug → its own list. A slug that is ABSENT inherits the global
    list, so the two never drift apart (unlike copying the list onto every type).

    Unknown keys are dropped on read *and* write, so removing a field from the
    registry can't leave stale config behind. (Not named ``fields`` - that
    collides with ``Serializer.fields``.)
    """

    popover_fields = serializers.ListField(
        child=serializers.CharField(), required=False
    )
    tile_overrides = serializers.DictField(
        child=serializers.ListField(child=serializers.CharField()), required=False
    )

    def validate_popover_fields(self, value):
        return clean_popover_fields(value)

    def validate_tile_overrides(self, value):
        return clean_popover_overrides(value)

    def to_representation(self, instance):
        stored = clean_popover_fields(instance.floorplan_popover_fields)
        return {
            "popover_fields": stored or list(FLOORPLAN_POPOVER_FIELD_DEFAULTS),
            "tile_overrides": clean_popover_overrides(
                instance.floorplan_popover_tile_overrides
            ),
            # The vocabulary the UI renders its checklist from, so the field list
            # lives in one place (here) rather than being duplicated client-side.
            # `cf_*` keys aren't listed - the UI adds those from the tenant's own
            # custom-field definitions.
            "available": list(FLOORPLAN_POPOVER_FIELDS),
            "defaults": list(FLOORPLAN_POPOVER_FIELD_DEFAULTS),
        }

    def update(self, instance, validated_data):
        if "popover_fields" in validated_data:
            instance.floorplan_popover_fields = validated_data["popover_fields"]
        if "tile_overrides" in validated_data:
            instance.floorplan_popover_tile_overrides = validated_data[
                "tile_overrides"
            ]
        instance.save(
            update_fields=[
                "floorplan_popover_fields",
                "floorplan_popover_tile_overrides",
                "updated_at",
            ]
        )
        return instance


@extend_schema(
    methods=["GET"],
    summary="Read deployment-wide floor-plan tile popover config",
    tags=["deployment"],
    request=None,
    responses=FloorplanPopoverSerializer,
)
@extend_schema(
    methods=["PUT"],
    summary="Update deployment-wide floor-plan tile popover config",
    tags=["deployment"],
    request=FloorplanPopoverSerializer,
    responses=FloorplanPopoverSerializer,
)
@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def floorplan_popover(request):
    """Deployment-wide popover config - the default every tenant inherits."""
    if not _require_manage(request):
        return Response({"detail": "Only administrators can do this."}, status=403)
    obj = DeploymentSettings.load()
    if request.method == "PUT":
        ser = FloorplanPopoverSerializer(obj, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
    return Response(FloorplanPopoverSerializer(obj).data)


def clean_topology_card_fields(value) -> list:
    """The topology card vocabulary through :func:`clean_field_list`."""
    return clean_field_list(
        value, TOPOLOGY_CARD_FIELDS, limit=TOPOLOGY_CARD_MAX_FIELDS
    )


def clean_topology_card_overrides(value) -> dict:
    """Per-role card-line lists keyed "role:<slug>"; ``[]`` = name only."""
    return clean_scope_overrides(
        value,
        TOPOLOGY_CARD_FIELDS,
        scope_re=TOPOLOGY_CARD_SCOPE_RE,
        allow_empty=True,
        limit=TOPOLOGY_CARD_MAX_FIELDS,
        max_scopes=TOPOLOGY_CARD_MAX_SCOPES,
    )


def topology_card_list(value) -> list | None:
    """A stored card-line list on the read path, or None to inherit.

    None (or anything that isn't a list) inherits; ``[]`` is "name only"; a
    list is cleaned. A non-empty list that cleans to nothing - every key left
    the vocabulary - inherits rather than turning into "name only".
    """
    if not isinstance(value, list):
        return None
    cleaned = clean_topology_card_fields(value)
    if cleaned or not value:
        return cleaned
    return None


def validate_topology_card_list(value) -> list:
    """Write-side check of one card-line list. Unlike the read path it
    refuses rather than drops: an unknown key or a list longer than
    TOPOLOGY_CARD_MAX_FIELDS is a 400. Duplicates collapse, order is kept."""
    if not isinstance(value, list) or not all(isinstance(k, str) for k in value):
        raise serializers.ValidationError("Expected a list of field keys.")
    known = set(TOPOLOGY_CARD_FIELDS)
    unknown = [k for k in value if k not in known and not CF_FIELD_RE.match(k)]
    if unknown:
        raise serializers.ValidationError(
            f"Unknown card field: {', '.join(unknown)}."
        )
    cleaned = list(dict.fromkeys(value))
    if len(cleaned) > TOPOLOGY_CARD_MAX_FIELDS:
        raise serializers.ValidationError(
            f"At most {TOPOLOGY_CARD_MAX_FIELDS} card lines."
        )
    return cleaned


def validate_topology_card_overrides(value) -> dict:
    """Write-side check of the per-role lists: keys must be "role:<slug>",
    each list passes :func:`validate_topology_card_list`, at most
    TOPOLOGY_CARD_MAX_SCOPES scopes. ``[]`` is kept (name only)."""
    if not isinstance(value, dict):
        raise serializers.ValidationError("Expected an object of role scopes.")
    if len(value) > TOPOLOGY_CARD_MAX_SCOPES:
        raise serializers.ValidationError(
            f"At most {TOPOLOGY_CARD_MAX_SCOPES} role scopes."
        )
    out, errors = {}, {}
    for scope, fields in value.items():
        scope = str(scope)
        if not TOPOLOGY_CARD_SCOPE_RE.match(scope):
            errors[scope] = ["Scope keys are role:<slug>."]
            continue
        try:
            out[scope] = validate_topology_card_list(fields)
        except serializers.ValidationError as exc:
            errors[scope] = exc.detail
    if errors:
        raise serializers.ValidationError(errors)
    return out


class TopologyCardSerializer(serializers.Serializer):
    """The topology card-line config, on DeploymentSettings or TenantSettings.

    ``card_fields`` is the global ordered list: null resets it to the built-in
    default, ``[]`` shows the name only. ``role_overrides`` maps
    "role:<slug>" to that role's own list; an absent role inherits
    ``card_fields`` and ``[]`` is name only. Reads also carry the vocabulary so
    the settings UI and the device form build their pickers from one place.
    """

    card_fields = serializers.ListField(
        child=serializers.CharField(), required=False, allow_null=True
    )
    role_overrides = serializers.DictField(
        child=serializers.ListField(child=serializers.CharField()), required=False
    )

    def validate_card_fields(self, value):
        return None if value is None else validate_topology_card_list(value)

    def validate_role_overrides(self, value):
        return validate_topology_card_overrides(value)

    def to_representation(self, instance):
        stored = topology_card_list(instance.topology_card_fields)
        return {
            "card_fields": (
                stored if stored is not None else list(TOPOLOGY_CARD_FIELD_DEFAULTS)
            ),
            "is_default": stored is None,
            "role_overrides": clean_topology_card_overrides(
                instance.topology_card_role_overrides
            ),
            **topology_card_vocabulary(),
        }

    def update(self, instance, validated_data):
        update_fields = ["updated_at"]
        # `override` is passed by the tenant endpoint only (save(override=...)).
        if "override" in validated_data:
            instance.override_topology_card = validated_data["override"]
            update_fields.append("override_topology_card")
        if "card_fields" in validated_data:
            instance.topology_card_fields = validated_data["card_fields"]
            update_fields.append("topology_card_fields")
        if "role_overrides" in validated_data:
            instance.topology_card_role_overrides = validated_data["role_overrides"]
            update_fields.append("topology_card_role_overrides")
        instance.save(update_fields=update_fields)
        return instance


def topology_card_vocabulary() -> dict:
    """What a card-line picker renders from. `cf_*` keys aren't listed - the
    UI adds those from the tenant's own device custom fields."""
    return {
        "available": list(TOPOLOGY_CARD_FIELDS),
        "pills": list(TOPOLOGY_CARD_PILLS),
        "defaults": list(TOPOLOGY_CARD_FIELD_DEFAULTS),
        "max_fields": TOPOLOGY_CARD_MAX_FIELDS,
    }


@extend_schema(
    methods=["GET"],
    summary="Read deployment-wide topology card lines",
    tags=["deployment"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description=(
            "`{card_fields, is_default, role_overrides, available, pills, "
            "defaults, max_fields}`."
        ),
    ),
)
@extend_schema(
    methods=["PUT"],
    summary="Update deployment-wide topology card lines",
    tags=["deployment"],
    request=TopologyCardSerializer,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Updated card-line config (same shape as GET).",
    ),
)
@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def topology_card(request):
    """Deployment-wide topology card lines - the default every tenant inherits."""
    if not _require_manage(request):
        return Response({"detail": "Only administrators can do this."}, status=403)
    obj = DeploymentSettings.load()
    if request.method == "PUT":
        ser = TopologyCardSerializer(obj, data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        ser.save()
    return Response(TopologyCardSerializer(obj).data)


# The faceplate component-popover vocabulary - what a port's hover card can
# show. Same idea as the tile popover: an ordered, curated key list; unknown
# keys are dropped on read AND write so removed fields never linger in config.
COMPONENT_POPOVER_FIELDS = [
    "name",        # interface name, linked
    "type",        # connector/interface type
    "state",       # disabled / enabled·no cable / up · speed · cable type
    "peer",        # "Far end": the device and port at the cable's other end
    "vlan",        # access VLAN or trunk summary
    "live",        # observed oper status + speed (SNMP), when present
    "ips",         # up to three assigned addresses, linked
    "description",
    "mac",         # the interface's MAC address
    "mtu",
    "lag",         # LAG membership
    "tags",
]

COMPONENT_POPOVER_FIELD_DEFAULTS = ["name", "type", "state", "peer", "vlan", "live", "ips"]


def clean_component_popover_fields(value) -> list:
    if not isinstance(value, list):
        return []
    known = set(COMPONENT_POPOVER_FIELDS)
    return list(dict.fromkeys(k for k in value if isinstance(k, str) and k in known))


@extend_schema(
    methods=["GET", "PUT"],
    summary="Get/replace the faceplate component-popover field list",
    tags=["deployment"],
    request=OpenApiTypes.OBJECT,
    responses=OpenApiTypes.OBJECT,
)
@api_view(["GET", "PUT"])
@permission_classes([IsAuthenticated])
def component_popover(request):
    """Deployment-wide faceplate popover config (users.manage to change)."""
    if not _require_manage(request):
        return Response({"detail": "Only administrators can do this."}, status=403)
    obj = DeploymentSettings.load()
    if request.method == "PUT":
        obj.component_popover_fields = clean_component_popover_fields(
            request.data.get("popover_fields")
        )
        obj.save(update_fields=["component_popover_fields"])
    stored = clean_component_popover_fields(obj.component_popover_fields)
    return Response({
        "popover_fields": stored or list(COMPONENT_POPOVER_FIELD_DEFAULTS),
        "is_default": not stored,
        "available": COMPONENT_POPOVER_FIELDS,
        "defaults": COMPONENT_POPOVER_FIELD_DEFAULTS,
    })


@extend_schema(
    methods=["GET"],
    summary="The effective component-popover field list (any member)",
    tags=["deployment"],
    request=None,
    responses=OpenApiTypes.OBJECT,
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def component_popover_effective(request):
    """What the faceplate should render - readable by anyone signed in."""
    stored = clean_component_popover_fields(
        DeploymentSettings.load().component_popover_fields
    )
    return Response({"fields": stored or list(COMPONENT_POPOVER_FIELD_DEFAULTS)})


@extend_schema(
    summary="Liveness/readiness probe with version and DB status",
    tags=["deployment"],
    request=None,
    responses=inline_serializer(
        name="HealthResponse",
        fields={
            "status": serializers.CharField(),
            "database": serializers.BooleanField(),
            "maintenance": serializers.BooleanField(),
            "scheduler": inline_serializer(name="SchedulerHealth", fields={
                "state": serializers.ChoiceField(choices=["running", "stopped", "unknown"]),
                "age_seconds": serializers.IntegerField(allow_null=True),
                "last_run": serializers.DateTimeField(
                    required=False, allow_null=True, help_text="Only when signed in."),
            }),
            "version": serializers.CharField(),
        },
    ),
)
@api_view(["GET"])
@permission_classes([AllowAny])
def health(request):
    """Liveness/readiness probe - unauthenticated, cheap. Confirms the app is
    up and the DB answers, and reports the running version. Used by the release
    install-smoke and handy for nginx / a load balancer."""
    from django.db import connection

    from .version import system_version

    try:
        with connection.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
        db_ok = True
    except Exception:  # noqa: BLE001 - any DB error → not ready
        db_ok = False
    from backups.maintenance import active

    from .version import migration_drift, pending_migrations

    code_behind_db = bool(db_ok and migration_drift())
    db_behind_code = bool(db_ok and pending_migrations())
    return Response(
        {"status": "ok" if db_ok and not (code_behind_db or db_behind_code) else "degraded",
         "database": db_ok,
         # #45: applied migrations this process's code does not ship - a
         # half-finished upgrade. Still 200: the app IS serving; a probe
         # restart-loop would make the situation worse, not better.
         "code_behind_db": code_behind_db,
         # The mirror: migrations this code ships that were never run - new
         # code on an old schema, which fails on the first missing column.
         "db_behind_code": db_behind_code,
         # A restore or an upgrade holds the site: everything but this probe
         # and the status endpoints answers 503 (core.middleware).
         "maintenance": active() is not None,
         # Never changes the status, nor `status`: without the scheduler the
         # site still answers, and taking it away helps nobody (#620).
         "scheduler": _scheduler_health(request),
         "version": system_version()["version"]},
        status=200 if db_ok else 503,
    )


def _scheduler_health(request) -> dict:
    """Whether the scheduler runs and how long ago it last did. An outsider gets
    no more than that."""
    from . import scheduler_watch

    scheduler_watch.glance()
    try:
        now = scheduler_watch.state()
    except Exception:  # noqa: BLE001 - the run log is in the database
        now = scheduler_watch.State(scheduler_watch.UNKNOWN)
    said = {"state": now.state, "age_seconds": now.age()}
    return {**said, "last_run": now.last} if request.user.is_authenticated else said


@extend_schema(
    summary="Network-free runtime info (versions of Python/Django/PostgreSQL/Redis)",
    tags=["deployment"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Version plus Python/Django/PostgreSQL/Redis environment info.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def system_info(request):
    """Instant, network-free runtime info (version + Python/Django/PostgreSQL/
    Redis) for the Updates page. Deliberately separate from ``system_updates``
    so the version + environment always render immediately, even when the
    release-repo check is slow, failing, or disabled (airgapped)."""
    if not _require_manage(request):
        return Response({"detail": "Only administrators can do this."}, status=403)
    from .version import system_info as _system_info

    return Response(_system_info())


@extend_schema(
    summary="Download Danbyte's own SBOM (CycloneDX 1.6 JSON)",
    tags=["deployment"],
    request=None,
    responses={
        (200, "application/vnd.cyclonedx+json"): OpenApiResponse(
            response=OpenApiTypes.BINARY,
            description="The SBOM this release shipped with, as an attachment.",
        ),
        404: OpenApiResponse(description="This install has no SBOM (a source checkout)."),
    },
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def system_sbom(request):
    """Danbyte's own software bill of materials: every Python and npm package
    this release runs on, with version, licence and supplier. The release
    bundle and the container image ship it; it is served as shipped, never
    generated here, so it describes the build rather than a modified tree.
    Same gate as ``system_info``: exact versions are useful reconnaissance."""
    if not _require_manage(request):
        return Response({"detail": "Only administrators can do this."}, status=403)
    from django.http import FileResponse

    from danbyte import __version__

    from .version import sbom_path

    path = sbom_path()
    try:
        fh = path.open("rb")
    except OSError:
        return Response(
            {"detail": "This install has no SBOM. Release bundles and container "
             "images ship one; on a source checkout run `make sbom`."},
            status=404,
        )
    resp = FileResponse(fh, as_attachment=True, filename=f"danbyte-{__version__}.cdx.json",
                        content_type="application/vnd.cyclonedx+json")
    resp["Cache-Control"] = "no-store"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


@extend_schema(
    summary="Available release versions and whether an update exists",
    tags=["deployment"],
    request=None,
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Current version, release-repo versions with changelog, and update-available flag.",
    ),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def upgrade_notes(request):
    """Operator steps the running version still needs (core/upgrade_notes.py).
    Network-free; deployment admins only."""
    if not _require_manage(request):
        return Response({"detail": "Only administrators can do this."}, status=403)
    from .upgrade_notes import payload

    return Response(payload(DeploymentSettings.load()))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def upgrade_notes_ack(request):
    """Mark steps done: ``{"ids": [...]}`` or ``{"all": true}``."""
    if not _require_manage(request):
        return Response({"detail": "Only administrators can do this."}, status=403)
    from .upgrade_notes import acknowledge, payload

    dep = DeploymentSettings.load()
    if request.data.get("all"):
        acknowledge(dep, None)
    else:
        ids = request.data.get("ids")
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            return Response({"ids": ["Expected a list of step ids."]}, status=400)
        acknowledge(dep, ids)
    return Response(payload(dep))


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def system_updates(request):
    """Current version + the release repo's versions (with changelog), and
    whether a newer one exists. Read-only; ``users.manage`` only.

    Answers from the cached release list only (#478, ``core.update_check``):
    a cold cache answers ``checking`` and enqueues one background refresh, so
    a page load never waits on the release repo."""
    if not _require_manage(request):
        return Response({"detail": "Only administrators can do this."}, status=403)

    from . import advisories, update_check
    from .auto_upgrade import newest_release
    from .version import DEFAULT_RELEASE_REPO, compare_versions, system_version

    cur = system_version()
    dep = DeploymentSettings.load()
    repo = dep.release_repo_url or DEFAULT_RELEASE_REPO
    # Airgapped: never reach the release repo. Report the current version only;
    # bundles are uploaded and applied manually.
    if dep.disable_update_check:
        return Response({
            "current": cur, "repo_url": repo, "releases": [],
            "update_available": False, "disabled": True,
            "badge_hidden": dep.hide_update_badge,
        })
    entry = update_check.cached(dep)
    if entry is None:
        update_check.request_refresh(dep)
        return Response({
            "current": cur, "repo_url": repo, "releases": [],
            "update_available": False, "checking": True,
            "badge_hidden": dep.hide_update_badge,
        })
    releases = [dict(r) for r in entry.get("releases", [])]
    if dep.update_channel == "stable":
        releases = [r for r in releases if not r["prerelease"]]
    for r in releases:
        # Same release, pre-release suffix included: 0.17.0-dev1 is not 0.17.0.
        order = compare_versions(r["tag"], cur["version"])
        r["is_current"] = order == 0
        r["is_older"] = order < 0
    # What the page offers, the timer installs and ``--newest`` takes.
    newest = newest_release(releases, dep.update_channel, cur["version"])
    out = {
        "current": cur,
        "repo_url": repo,
        "releases": releases,
        "update_available": bool(newest),
        "newest": newest,
        "badge_hidden": dep.hide_update_badge,
        "checked_at": entry.get("checked_at"),
        "advisories": advisories.affecting(cur["version"], entry.get("advisories")),
    }
    if entry.get("error"):
        out["error"] = entry["error"]
    return Response(out)


@extend_schema(
    summary="Send a test email to verify SMTP configuration",
    tags=["deployment"],
    request=inline_serializer(
        name="DeploymentTestEmailRequest",
        fields={"to": serializers.EmailField(required=False)},
    ),
    responses=OpenApiResponse(
        response=OpenApiTypes.OBJECT,
        description="Delivery result: {ok: bool, to?: str, error?: str}.",
    ),
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def deployment_test_email(request):
    """Send a test email to verify SMTP config. Accepts ``{"to": "..."}``."""
    if not _require_manage(request):
        return Response({"detail": "Only administrators can do this."}, status=403)
    from monitoring.notify import build_email_connection

    settings_obj = DeploymentSettings.load()
    to = (request.data or {}).get("to") or request.user.email
    if not to:
        return Response({"ok": False, "error": "No recipient address."}, status=400)
    try:
        conn = build_email_connection(settings_obj)
        send_test_mail(conn, settings_obj.email_from, to, "Danbyte's email settings")
    except Exception as exc:  # noqa: BLE001 - surface the SMTP error to the admin
        from core.email import describe_smtp_error, smtp_error_text

        return Response(
            {"ok": False, "detail": describe_smtp_error(exc), "error": smtp_error_text(exc)},
            status=502,
        )
    return Response({"ok": True, "to": to, "links": bool(public_url())})


@extend_schema(
    summary="List the email templates available to preview",
    tags=["deployment"],
    request=None,
    responses=OpenApiResponse(response=OpenApiTypes.OBJECT),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def email_templates(request):
    """The templates a user can send a sample of, for the preview UI."""
    if not _require_manage(request):
        return Response({"detail": "Only administrators can do this."}, status=403)
    from core.email_samples import SAMPLES

    return Response({"templates": [
        {"key": s.key, "label": s.label, "group": s.group} for s in SAMPLES]})


@extend_schema(
    summary="Render one email template with sample data",
    tags=["deployment"],
    request=None,
    responses=OpenApiResponse(response=OpenApiTypes.STR, description="The mail as HTML."),
)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def email_template_html(request, key: str):
    """The rendered sample, for the Settings preview frame - the same HTML a
    recipient gets, with the inline logo made visible to a browser."""
    from django.http import HttpResponse

    if not _require_manage(request):
        return Response({"detail": "Only administrators can do this."}, status=403)
    from core.email import inline_logo_for_preview
    from core.email_samples import TEMPLATE_KEYS, render_sample

    if key not in TEMPLATE_KEYS:
        return Response({"detail": "Unknown template."}, status=404)
    _subject, html, _text = render_sample(key)
    resp = HttpResponse(inline_logo_for_preview(html), content_type="text/html; charset=utf-8")
    # The settings page fetches this and shows it in a sandboxed srcdoc frame
    # with the same policy inlined (#401). The headers still lock the URL down
    # when it is opened or framed directly.
    resp["Content-Security-Policy"] = "default-src 'none'; img-src data:; style-src 'unsafe-inline'"
    resp["X-Frame-Options"] = "SAMEORIGIN"
    return resp


@extend_schema(
    summary="Send a sample of one (or all) email templates to preview it",
    tags=["deployment"],
    request=inline_serializer(
        name="EmailPreviewRequest",
        fields={
            "to": serializers.EmailField(required=False),
            "template": serializers.CharField(required=False),
        },
    ),
    responses=OpenApiResponse(response=OpenApiTypes.OBJECT),
)
@api_view(["POST"])
@permission_classes([IsAuthenticated])
def email_send_preview(request):
    """Render one template (or ``"all"``) with sample data and send it, using
    Danbyte's effective SMTP config, so an admin can see how the emails look."""
    if not _require_manage(request):
        return Response({"detail": "Only administrators can do this."}, status=403)
    from core.email import send_html_email
    from core.email_samples import TEMPLATE_KEYS, render_sample

    to = (request.data or {}).get("to") or request.user.email
    if not to:
        return Response({"ok": False, "error": "No recipient address."}, status=400)
    template = (request.data or {}).get("template") or "all"
    keys = TEMPLATE_KEYS if template == "all" else [template]
    if template != "all" and template not in TEMPLATE_KEYS:
        return Response({"ok": False, "error": "Unknown template."}, status=400)

    # Use the active tenant's effective SMTP (falls back to the deployment relay),
    # so the preview reflects the config the operator is actually testing.
    from api.views import _get_active_tenant
    from core.email import describe_smtp_error

    tenant = _get_active_tenant(request)
    sent, errors = [], {}
    for key in keys:
        try:
            subject, html, text = render_sample(key)
            send_html_email(
                f"[Preview] {subject}", [to],
                html_body=html, text_body=text, tenant=tenant,
                fail_silently=False,
            )
            sent.append(key)
        except Exception as exc:  # noqa: BLE001 - report per-template
            errors[key] = describe_smtp_error(exc)
            # An SMTP-level failure will fail every template the same way -
            # stop instead of hammering the relay (repeated failed attempts
            # can get this server's IP temporarily blocked).
            break
    if not sent and errors:
        detail = next(iter(errors.values()))
        return Response(
            {"ok": False, "detail": detail, "to": to, "sent": sent,
             "errors": errors},
            status=502,
        )
    return Response({"ok": True, "to": to, "sent": sent, "errors": errors})
